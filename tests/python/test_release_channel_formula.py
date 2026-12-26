# SPDX-License-Identifier: MIT
"""Which versions a Homebrew formula installs (#1937)."""

from __future__ import annotations

from textwrap import indent

import pytest
import release_channels as stubs
from assertpy import assert_that
from release_channel_formula import formula_versions
from release_channel_http import Response
from release_channel_probes import ChannelState, Target, check

NEW, OLD = "1.2.3", "1.2.2"
SDIST = "https://files.pythonhosted.org/packages/ab/cd/0123"
RELEASES = f"https://github.com/{stubs.REPO}/releases/download"
FOREIGN = 'url "https://github.com/other/dep/releases/download/v9.9.9/x"'


def _asset(version: str) -> str:
    """Return the url line of a release asset."""
    return f'url "{RELEASES}/v{version}/tool"'


def _sdist(version: str, project: str = "tool") -> str:
    """Return the url line of a PyPI sdist."""
    return f'url "{SDIST}/{project}-{version}.tar.gz"'


def _block(opener: str, *lines: str) -> str:
    """Return a Ruby block holding ``lines``."""
    return "\n".join((opener, *(indent(line, "  ") for line in lines), "end"))


def _formula(*parts: str) -> str:
    """Return a formula holding ``parts``."""
    return _block("class Tool < Formula", *parts)


def _state(source: str) -> ChannelState:
    """Check a formula against the new version."""
    return check(
        Target("homebrew", "tool"),
        stubs.config(),
        NEW,
        stubs.stub({stubs.FORMULA_URL: Response(source, {})}),
    )


@pytest.mark.parametrize(
    ("parts", "versions"),
    [
        ([_asset(NEW).replace("example/tool", "Example/Tool")], (NEW,)),
        ([f'version "{NEW}"'], (NEW,)),
        ([f'version "{OLD}"', _asset(NEW)], (NEW,)),
        ([_sdist(NEW)], (NEW,)),
        ([_sdist("4.16.0", "anyio")], ()),
        ([FOREIGN], ()),
        ([_asset(NEW).replace("url", "URL")], ()),
        ([_asset(NEW).replace("example/tool", "exampleXtool")], ()),
        ([f'version "{NEW}"', FOREIGN], (NEW,)),
        ([f'version "{NEW}"', _asset("#{version}")], (NEW,)),
        ([_asset("#{version}")], ()),
        ([_block('resource "dep" do', FOREIGN), _sdist(NEW)], (NEW,)),
        ([_block('resource "dep" do', 'version "9.9.9"'), _sdist(NEW)], (NEW,)),
        ([_block('resource "dep" do', 'version "9.9.9"')], ()),
        ([_block("head do", FOREIGN), _asset(NEW)], (NEW,)),
        ([_block("livecheck do", "url :stable"), _asset(NEW)], (NEW,)),
    ],
)
def test_only_the_formulas_own_urls_count(
    parts: list[str],
    versions: tuple[str, ...],
) -> None:
    """Resources never count, and an unknown install url gives no version."""
    found = formula_versions(_formula(*parts), stubs.REPO, ("tool",))

    assert_that(found).is_equal_to(versions)


@pytest.mark.parametrize(
    ("arm", "intel"),
    [
        (_asset(NEW), _asset(OLD)),
        (_asset(OLD), _asset(NEW)),
        (_asset(NEW), _sdist(OLD)),
        (f'version "{NEW}"\n{FOREIGN}', f'version "{OLD}"\n{FOREIGN}'),
    ],
)
def test_a_platform_left_behind_is_a_problem(arm: str, intel: str) -> None:
    """One updated platform does not make the formula current."""
    state = _state(_formula(_block("on_arm do", arm), _block("on_intel do", intel)))

    assert_that(state.problem).contains(f"{OLD}, {NEW}", f"expected {NEW}")
    assert_that(state.error).is_none()


def test_nested_platforms_that_agree_are_current() -> None:
    """Every platform counts, whatever its own resources pin."""
    resource = _block('resource "dep" do', FOREIGN, 'version "9.9.9"')
    source = _formula(
        _block(
            "on_macos do",
            _block("on_arm do", _asset(NEW)),
            _block("on_intel do", _sdist(NEW), resource),
        ),
        _block("on_linux do", _asset(NEW)),
    )

    assert_that(_state(source).settled).is_true()
    behind = _state(source.replace(_sdist(NEW), _sdist(OLD)))
    assert_that(behind.problem).contains(OLD, NEW)


def test_a_platform_without_a_readable_version_gives_no_verdict() -> None:
    """A url that cannot be compared is not silently passed over."""
    source = _formula(_block("on_arm do", _asset(NEW)), _block("on_intel do", FOREIGN))

    assert_that(_state(source).error).contains("no readable version")


@pytest.mark.parametrize(
    "resource",
    ['resource "dep" do\n  url "x"\n    end', 'resource "dep" do\n  url "x"'],
)
def test_a_block_that_seems_to_go_on_hides_nothing(resource: str) -> None:
    """A misplaced or missing ``end`` must not swallow an install url."""
    source = _formula(_asset(NEW), resource, _block("on_intel do", _asset(OLD)))

    assert_that(formula_versions(source, stubs.REPO)).is_empty()

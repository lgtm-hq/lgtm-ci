# SPDX-License-Identifier: MIT
"""Which versions a Homebrew formula installs (#1937)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from textwrap import indent
from types import ModuleType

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
        ([f'version "{NEW}"', _block("on_intel do", FOREIGN)], (NEW,)),
        (
            [_block("on_macos do", f'version "{NEW}"', _block("on_arm do", FOREIGN))],
            (NEW,),
        ),
        ([f'version "{NEW}" if Hardware::CPU.arm?', FOREIGN], ()),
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
    "parts",
    [
        (
            _block("on_arm do", f'version "{NEW}"', FOREIGN),
            _block("on_intel do", FOREIGN),
        ),
        (
            _block("on_arm do", f'version "{NEW}"', _asset("#{version}")),
            _block("on_intel do", FOREIGN),
        ),
        (
            _block("on_macos do", _block("on_arm do", f'version "{NEW}"', FOREIGN)),
            _block("on_linux do", FOREIGN),
        ),
        (f'if Hardware::CPU.arm?\n  version "{NEW}"\nelse\n  {FOREIGN}\nend',),
        (
            _block("on_arm do", "# comment", f'version "{NEW}"', FOREIGN),
            "# a comment in the first column\n" + _block("on_intel do", FOREIGN),
        ),
    ],
)
def test_a_platform_version_does_not_cover_a_sibling(parts: tuple[str, ...]) -> None:
    """An unreadable url is not vouched for by another platform's version."""
    state = _state(_formula(*parts))

    assert_that(state.settled).is_false()
    assert_that(state.error).contains("no readable version")


@pytest.mark.parametrize("tag", ["vv1.2.3", "vv1.2.3-1"])
def test_a_doubled_v_in_a_release_url_is_not_read(tag: str) -> None:
    """Only one ``v`` of a tag is a prefix."""
    source = _formula(f'url "{RELEASES}/{tag}/tool"')

    assert_that(_state(source).error).contains("no readable version")


@pytest.mark.parametrize(
    "resource",
    ['resource "dep" do\n  url "x"\n    end', 'resource "dep" do\n  url "x"'],
)
def test_a_block_that_seems_to_go_on_hides_nothing(resource: str) -> None:
    """A misplaced or missing ``end`` must not swallow an install url."""
    source = _formula(_asset(NEW), resource, _block("on_intel do", _asset(OLD)))

    assert_that(formula_versions(source, stubs.REPO)).is_empty()


def test_a_version_in_its_openers_column_does_not_cover_a_sibling() -> None:
    """Ruby keeps the version inside ``on_arm``, however it is indented."""
    source = _formula(
        f'on_arm do\nversion "{NEW}"\n  {FOREIGN}\nend',
        _block("on_intel do", FOREIGN),
    )

    state = _state(source)

    assert_that(state.settled).is_false()
    assert_that(state.error).contains("no readable version")


@pytest.mark.parametrize(
    "parts",
    [
        (f"on_arm do\n{_asset(NEW)}\nend",),
        (f"on_arm do\n  {_asset(NEW)}",),
        (_asset(NEW), "end"),
        (f"on_arm {{\n  {_asset(NEW)}\n}}",),
        (f"on_arm do {_asset(OLD)} end", _asset(NEW)),
        (f'if Hardware::CPU.arm?\n  version "{NEW}"\n  else\n  {FOREIGN}\nend',),
        ("def caveats\n  <<~EOS\n    text\nend", _asset(NEW)),
    ],
)
def test_ambiguous_nesting_gives_no_version(parts: tuple[str, ...]) -> None:
    """A layout whose blocks cannot be told apart is not guessed at."""
    assert_that(formula_versions(_formula(*parts), stubs.REPO)).is_empty()


@pytest.mark.parametrize(
    "part",
    [
        _block("def install", 'bin.install "tool" if build.stable?'),
        _block(
            "def install",
            "args = if OS.mac?",
            '  ["a"]',
            "else",
            '  ["b"]',
            "end",
        ),
        _block("def caveats", "<<~EOS", "  if you use do", "end", "EOS"),
        _block("test do", '(testpath/"a.py").write <<~PY', "  def f():", "PY"),
        _block('%w[bash zsh].each do |shell| # what "do" we do', "system shell"),
        _block("test do", 'system "true; end" # the end; really'),
    ],
)
def test_ordinary_ruby_is_read(part: str) -> None:
    """Methods, conditions and heredocs do not hide the version."""
    source = _formula(f'version "{NEW}"', part, _block("on_intel do", FOREIGN))

    assert_that(formula_versions(source, stubs.REPO)).is_equal_to((NEW,))


@pytest.mark.parametrize(
    "tail",
    [
        "on_arm do\nend; end",
        f"on_arm do\nend; on_intel do {_asset(OLD)} end",
        f"if Hardware::CPU.intel?; {_asset(OLD)}; end",
        f"if Hardware::CPU.intel? then {_asset(OLD)} end",
        f"{_asset(NEW)}; {_asset(OLD)}",
        "def odie_unless_built; end",
    ],
)
def test_a_second_statement_on_a_line_gives_no_verdict(
    load_script: Callable[[str], ModuleType],
    tail: str,
) -> None:
    """What follows ``;`` or shares a line with ``end`` is never passed over."""
    cli = load_script("scripts/ci/release/check-release-channels.py")
    source = _formula(_asset(NEW), tail)
    replies = {**stubs.registries(NEW), stubs.FORMULA_URL: Response(source, {})}

    outcome = cli.audit(
        stubs.config(EXPECTED_VERSION=NEW),
        stubs.stub(replies),
        datetime.now(UTC),
    )

    assert_that(outcome.exit_code).is_equal_to(2)
    assert_that(outcome.message).contains("Homebrew")
    assert_that(_state(source).error).contains("no readable version")


def test_data_after_the_formula_is_not_read() -> None:
    """A ``patch :DATA`` diff is not Ruby."""
    source = _formula(_asset(NEW), "patch :DATA") + "\n__END__\nend\nif do\n"

    assert_that(formula_versions(source, stubs.REPO)).is_equal_to((NEW,))

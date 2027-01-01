# SPDX-License-Identifier: MIT
"""Tests for ``setup-ruby.sh``, the steps of the ``setup-ruby`` action (#1424)."""

from __future__ import annotations

from pathlib import Path

import pytest
from assertpy import assert_that
from bash_script import BashScript

BASH_UNDER_TEST = "scripts/ci/actions/setup-ruby.sh"


@pytest.fixture(name="script")
def fixture_script(tmp_path: Path) -> BashScript:
    """Return the script with a Ruby and a Bundler that log their calls."""
    script = BashScript(BASH_UNDER_TEST, tmp_path)
    script.stub("ruby", "printf 3.3.6")
    script.stub(
        "bundle",
        'echo "$*" >>calls\n[ "$1" != --version ] || echo "Bundler version 2.5.22"',
    )
    return script


@pytest.mark.parametrize(
    ("step", "version"),
    [("ruby-version", "3.3.6"), ("bundler-version", "2.5.22")],
)
def test_version_steps_write_the_bare_version(
    script: BashScript,
    step: str,
    version: str,
) -> None:
    """Each version step writes only the version number as its output."""
    assert_that(script.run(STEP=step).returncode).is_equal_to(0)
    assert_that(script.lines("GITHUB_OUTPUT")).is_equal_to([f"version={version}"])


@pytest.mark.parametrize(
    ("said", "version"),
    [
        ("Bundler version 2.3.27", "2.3.27"),
        ("4.1.4", "4.1.4"),
        ("4.2.0.beta1", "4.2.0.beta1"),
        ("Bundler version 2.7.0 (simulating Bundler 4)", "2.7.0"),
        ("no number here", ""),
    ],
)
def test_bundler_names_its_version_in_either_form(
    script: BashScript, said: str, version: str
) -> None:
    """Bundler 4 leaves out the words (#2224); without a number the log says so."""
    script.stub("bundle", f"echo '{said}'")
    result = script.run(STEP="bundler-version")
    assert_that(result.returncode).is_equal_to(0)
    assert_that(script.lines("GITHUB_OUTPUT")).is_equal_to([f"version={version}"])
    assert_that(result.stdout).contains(f"Bundler version: {version or 'unknown'}")


def test_bundle_config_keeps_gems_in_the_cached_directory(script: BashScript) -> None:
    """The gem path is the one the action caches, set for this project only."""
    assert_that(script.run(STEP="bundle-config").returncode).is_equal_to(0)
    calls = (script.cwd / "calls").read_text(encoding="utf-8").splitlines()
    assert_that(calls).contains("config set --local path vendor/bundle")
    assert_that([call for call in calls if "--local" not in call]).is_empty()


@pytest.mark.parametrize("manifest", ["Gemfile", "Gemfile.lock", "gems.rb", None])
def test_deps_installs_only_with_a_gem_manifest(
    script: BashScript,
    manifest: str | None,
) -> None:
    """Any of the three manifests starts an install; without one, none runs."""
    if manifest:
        (script.cwd / manifest).touch()
    assert_that(script.run(STEP="deps").returncode).is_equal_to(0)
    assert_that((script.cwd / "calls").exists()).is_equal_to(manifest is not None)


def test_unknown_step_fails(script: BashScript) -> None:
    """A step the script does not know fails and is named."""
    result = script.run(STEP="nope")
    assert_that(result.returncode).is_equal_to(1)
    assert_that(result.stdout).contains("Unknown step: nope")

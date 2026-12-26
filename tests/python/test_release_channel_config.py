# SPDX-License-Identifier: MIT
"""Which inputs the release channel check accepts (#1937)."""

from __future__ import annotations

import pytest
import release_channels as stubs
from assertpy import assert_that
from release_channel_config import ConfigError, load_config

NEW = "1.2.3"


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("CHECK_MODE", "watch"),
        ("EXPECTED_VERSION", "main"),
        ("EXPECTED_VERSION", "1.2.3oops"),
        ("EXPECTED_VERSION", "1.2.3-"),
        ("EXPECTED_VERSION", "5"),
        ("EXPECTED_VERSION", "1.2.3/../x"),
        ("EXPECTED_VERSION", "1.2.3\nstatus=ok"),
        ("EXPECTED_VERSION", "1" + ".1" * 40 + "/"),
        ("PYPI_PACKAGES", "../simple"),
        ("PYPI_PACKAGES", "https://evil.example/x"),
        ("NPM_PACKAGES", "-g"),
        ("NPM_PACKAGES", "@scope/a/b"),
        ("NPM_PACKAGES", "tool@latest"),
        ("NPM_DIST_TAG", "--tag"),
        ("NPM_DIST_TAG", "a/b"),
        ("RELEASE_ASSETS", "../x"),
        ("RELEASE_ASSETS", "{tag}.zip"),
        ("RELEASE_ASSETS", "a|b"),
        ("TAP_FORMULAS", "../tool"),
        ("TAP_FORMULAS", "Formula/tool.rb"),
        ("TAP_REPOSITORY", "https://github.com/a/b"),
        ("TAP_REPOSITORY", "owner/.."),
        ("TAP_REPOSITORY", "owner"),
        ("GHCR_IMAGES", "docker.io/library/x:1"),
        ("GHCR_IMAGES", "tool"),
        ("GHCR_IMAGES", "a/b?x=1"),
        ("GHCR_CHECK_LATEST", "yes"),
        ("PRERELEASE_CHANNELS", "pypi gem"),
        ("SETTLE_MINUTES", "-1"),
        ("SETTLE_MINUTES", "1.5"),
        ("RELEASE_WORKFLOW", "../publish.yml"),
        ("RELEASE_WORKFLOW", "publish"),
        ("NPM_JOB_PREFIX", "a\nb"),
        ("POLL_TIMEOUT_MINUTES", "0"),
        ("POLL_INTERVAL_SECONDS", "1"),
        ("GITHUB_REPOSITORY", ""),
    ],
)
def test_unsafe_inputs_are_refused(name: str, value: str) -> None:
    """Flags, paths, URLs and line breaks never reach a request."""
    with pytest.raises(ConfigError, match=name):
        load_config({**stubs.ENV, name: value})


@pytest.mark.parametrize(
    ("env", "reason"),
    [
        ({"CHECK_MODE": "audit"}, "no channel"),
        ({"TAP_FORMULAS": "tool"}, "TAP_REPOSITORY"),
        ({"GHCR_IMAGES": "example/tool"}, "alone needs EXPECTED_VERSION"),
        ({"CHECK_MODE": "release-gate", "PYPI_PACKAGES": "tool"}, "EXPECTED_VERSION"),
        (
            {
                "CHECK_MODE": "release-gate",
                "PYPI_PACKAGES": "tool",
                "EXPECTED_VERSION": NEW,
                "POLL_TIMEOUT_MINUTES": "41",
                "JOB_TIMEOUT_MINUTES": "45",
            },
            "timeout-minutes",
        ),
    ],
)
def test_inputs_that_cannot_reach_a_verdict_are_refused(
    env: dict[str, str],
    reason: str,
) -> None:
    """A gate that would always pass, or never report, does not start."""
    base = {"CHECK_MODE": "audit", "GITHUB_REPOSITORY": stubs.REPO}

    with pytest.raises(ConfigError, match=reason):
        load_config({**base, **env})


def test_lists_split_on_any_whitespace_without_repeats() -> None:
    """A folded or literal YAML block works, and repeats are asked once."""
    config = stubs.config(
        PYPI_PACKAGES="tool-a\n  tool-b tool-a\n",
        GHCR_IMAGES="ghcr.io/example/tool example/tool",
    )

    assert_that(config.pypi_packages).is_equal_to(("tool-a", "tool-b"))
    assert_that(config.ghcr_images).is_equal_to(("example/tool",))

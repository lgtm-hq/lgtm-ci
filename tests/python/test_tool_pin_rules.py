# SPDX-License-Identifier: MIT
"""Tests for ``scripts/ci/release/tool_pin_rules.py`` (#1946)."""

from __future__ import annotations

from collections.abc import Callable
from types import ModuleType

import pytest
from assertpy import assert_that

OLD = "sha256:" + "1" * 64
NEW = "sha256:" + "2" * 64
VERSIONS_ENV = (
    "@@ -1,2 +1,2 @@\n"
    " # renovate: datasource=pypi depName=lintro\n"
    '-DEFAULT_LINTRO_VERSION="0.190.0"\n'
    '+DEFAULT_LINTRO_VERSION="0.191.0"'
)
IMAGE = (
    "@@ -9 +9 @@\n"
    f'-        default: "ghcr.io/lgtm-hq/py-lintro@{OLD}"\n'
    f'+        default: "ghcr.io/lgtm-hq/py-lintro@{NEW}"'
)
PYPROJECT = '@@ -31 +31 @@\n-  "lintro==0.190.0",\n+  "lintro==0.191.0",'
UV_LOCK = (
    "@@ -10,3 +10,3 @@\n"
    ' name = "lintro"\n'
    '-version = "0.190.0"\n'
    '-sdist = { url = "https://files.pythonhosted.org/packages/ab/cd/'
    + "e" * 56
    + '/lintro-0.190.0.tar.gz", hash = "sha256:'
    + "3" * 64
    + '", size = 1234, upload-time = "2026-12-16T10:32:46Z" }\n'
    '+version = "0.191.0"\n'
    '+sdist = { url = "https://files.pythonhosted.org/packages/0f/9a/'
    + "f" * 56
    + '/lintro-0.191.0.tar.gz", hash = "sha256:'
    + "4" * 64
    + '", size = 1301, upload-time = "2026-12-18T09:00:00Z" }'
)


@pytest.fixture(name="rules", scope="module")
def fixture_rules(load_script: Callable[[str], ModuleType]) -> ModuleType:
    """Load the rules module once."""
    return load_script("scripts/ci/release/tool_pin_rules.py")


@pytest.mark.parametrize(
    ("path", "patch", "paths"),
    [
        ("scripts/ci/versions.env", VERSIONS_ENV, set()),
        (".github/workflows/reusable-quality-lint.yml", IMAGE, set()),
        ("docs/reference/reusable-security-audit.md", IMAGE, set()),
        ("pyproject.toml", PYPROJECT, set()),
        ("uv.lock", UV_LOCK, {"uv.lock", "pyproject.toml"}),
    ],
)
def test_managed_pin_swaps_pass(
    rules: ModuleType, path: str, patch: str, paths: set[str]
) -> None:
    """Version and digest swaps in managed locations are tool-pin bumps."""
    assert_that(rules.file_problems(path, patch, paths)).is_empty()


@pytest.mark.parametrize(
    ("path", "patch", "paths", "reason"),
    [
        (".github/workflows/ci.yml", IMAGE, set(), "not a managed tool-pin location"),
        (
            "scripts/ci/actions/run-ai-review.sh",
            PYPROJECT,
            set(),
            "not a managed tool-pin location",
        ),
        (
            ".github/workflows/reusable-quality-lint.yml",
            "@@ -1 +1 @@\n-  timeout-minutes: 1.2\n+  timeout-minutes: 1.3",
            set(),
            "not its managed pin",
        ),
        (
            "pyproject.toml",
            '@@ -3 +3 @@\n-  "pytest==9.0.1",\n+  "pytest==9.0.2",',
            set(),
            "not its managed pin",
        ),
        (
            "scripts/ci/versions.env",
            '@@ -1 +1 @@\n-DEFAULT_LINTRO_VERSION="0.190.0"\n+DEFAULT_LINTRO_VERSION="0.191.0"',
            set(),
            "without a renovate annotation",
        ),
        (
            "scripts/ci/versions.env",
            VERSIONS_ENV.replace('"0.191.0"', '"0.189.0"'),
            set(),
            "downgrades a pin",
        ),
        (
            "pyproject.toml",
            PYPROJECT + '\n+  "evil==1.0.0",',
            set(),
            "adds or removes lines",
        ),
        ("uv.lock", UV_LOCK, {"uv.lock"}, "changes without pyproject.toml"),
        (
            "uv.lock",
            UV_LOCK.replace(
                "https://files.pythonhosted.org/packages/0f",
                "https://evil.example/packages/0f",
            ),
            {"uv.lock", "pyproject.toml"},
            "URL on evil.example",
        ),
        ("scripts/ci/versions.env", None, set(), "no diff to verify"),
        ("scripts/ci/versions.env", "@@ -1 +1 @@\n x", set(), "no change to verify"),
    ],
)
def test_anything_else_is_refused(
    rules: ModuleType,
    path: str,
    patch: str | None,
    paths: set[str],
    reason: str,
) -> None:
    """Unmanaged paths, other lines, missing annotations, downgrades and odd locks fail."""
    problems = rules.file_problems(path, patch, paths)

    assert_that(problems).is_not_empty()
    assert_that(" ".join(problems)).contains(reason)


def test_double_dash_content_lines_are_changes_not_headers(rules: ModuleType) -> None:
    """A removed line reading '-- x' is a removal; skipping it would fail open."""
    patch = (
        '@@ -1,2 +1,1 @@\n " # renovate: x"\n--- removed config\n-x="1.0.0"\n+x="1.0.1"'
    )

    assert_that(
        rules.line_problems(rules.location("scripts/ci/versions.env"), "v", patch)
    ).contains(
        "v: adds or removes lines, not only swaps pins",
    )


def test_swaps_are_compared_pairwise_not_as_a_bag(rules: ModuleType) -> None:
    """Reordering two pinned lines is not a version swap."""
    patch = (
        "@@ -1,3 +1,3 @@\n # renovate: a\n"
        '-A="1.0.0"\n-B="2.0.0"\n'
        '+B="2.0.1"\n+A="1.0.1"'
    )

    assert_that(
        rules.line_problems(rules.location("scripts/ci/versions.env"), "v", patch)
    ).contains(
        "v: changes more than version or digest tokens",
    )


def test_unexpected_patch_text_is_refused(rules: ModuleType) -> None:
    """Text outside the hunk grammar is a problem, not ignored."""
    problems = rules.file_problems("scripts/ci/versions.env", "@@ -1 +1 @@\n*x", set())

    assert_that(" ".join(problems)).contains("unexpected patch line")

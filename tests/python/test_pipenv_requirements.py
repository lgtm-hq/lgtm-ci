# SPDX-License-Identifier: MIT
"""The hash-locked Pipenv requirements behind package-manager: pipenv (#1972).

scripts/ci/lib/python/pm.sh installs Pipenv with ``--require-hashes
--only-binary :all:`` from scripts/ci/python-tools/pipenv/requirements.txt.
That is a supply-chain control only while the file pins every package,
Pipenv's dependencies included, to one version with sha256 hashes, names no
other index or source, and matches the pin in requirements.in.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from assertpy import assert_that

REPO_ROOT = Path(__file__).resolve().parents[2]
TOOL_DIR = REPO_ROOT / "scripts" / "ci" / "python-tools" / "pipenv"
PM_LIB = REPO_ROOT / "scripts" / "ci" / "lib" / "python" / "pm.sh"
PIN = re.compile(r"^([a-z0-9][a-z0-9._-]*)==([A-Za-z0-9.+!-]+)(?: ; .+)? \\$")
HASH = re.compile(r"^    --hash=sha256:[0-9a-f]{64}(?: \\)?$")


def requirement_blocks() -> dict[str, list[str]]:
    """Split requirements.txt into one block of lines per requirement.

    Returns:
        Requirement line to the lines that follow it, comments excluded.
    """
    blocks: dict[str, list[str]] = {}
    current: list[str] | None = None
    text = (TOOL_DIR / "requirements.txt").read_text(encoding="utf-8")
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if line.startswith(" "):
            if current is None:
                pytest.fail(f"continuation line before any requirement: {line}")
            current.append(line)
            continue
        current = []
        blocks[line] = current
    return blocks


def test_every_requirement_is_pinned_with_sha256_hashes() -> None:
    """Each package has one == version and only sha256 hash lines."""
    blocks = requirement_blocks()
    assert_that(blocks).is_not_empty()
    for requirement, lines in blocks.items():
        assert_that(requirement).matches(PIN.pattern)
        assert_that(lines).described_as(requirement).is_not_empty()
        for line in lines:
            assert_that(line).described_as(requirement).matches(HASH.pattern)
        assert_that(lines[-1]).described_as(requirement).does_not_match(r"\\$")


def test_no_option_can_widen_the_install() -> None:
    """No index, link, editable or option line sits in the lock."""
    for requirement in requirement_blocks():
        assert_that(requirement).does_not_match(r"^-")
        assert_that(requirement).does_not_contain("://", " @ ")


def test_lock_matches_the_input_pin() -> None:
    """requirements.txt pins Pipenv at requirements.in's version."""
    source = (TOOL_DIR / "requirements.in").read_text(encoding="utf-8")
    pins = [line for line in source.splitlines() if line and not line.startswith("#")]
    assert_that(pins).is_length(1)
    assert_that(pins[0]).matches(r"^pipenv==[0-9.]+$")
    locked = [requirement.split(" ", 1)[0] for requirement in requirement_blocks()]
    assert_that(locked).contains(pins[0])


def test_header_names_the_hash_generating_compile() -> None:
    """The header command regenerates hashes, binaries only."""
    header = (TOOL_DIR / "requirements.txt").read_text(encoding="utf-8").splitlines()[1]
    for flag in ("uv pip compile", "--generate-hashes", "--only-binary :all:"):
        assert_that(header).contains(flag)


@pytest.mark.parametrize(
    "flag",
    [
        "--require-hashes",
        "--only-binary :all:",
        "--no-config",
        '-r "$PY_PM_PIPENV_REQUIREMENTS"',
    ],
)
def test_installer_enforces_the_hashes(
    flag: str,
) -> None:
    """pm.sh installs Pipenv only from the lock, hashes required."""
    text = PM_LIB.read_text(encoding="utf-8")
    assert_that(text.count("uv pip install")).is_equal_to(1)
    start = text.index("uv pip install")
    assert_that(text[start : text.index("\n\n", start)]).contains(flag)

# SPDX-License-Identifier: MIT
"""Tests for ``scripts/ci/lib/squash_gate.py`` (#1797).

The gates that end the squash message check before it reads anything: no commitlint
config in the checkout, or an egress allow-list that cannot pull the lintro image.
The Python config finder must agree with ``scripts/ci/lib/commitlint_config.sh``,
which the validate script uses, so both run over the same layouts.
"""

from __future__ import annotations

import subprocess
from collections.abc import Callable
from pathlib import Path
from types import ModuleType

import pytest
from assertpy import assert_that

SCRIPT = "scripts/ci/lib/squash_gate.py"
SHELL_LIB = Path(__file__).resolve().parents[2] / "scripts/ci/lib/commitlint_config.sh"
WILD = "*.githubusercontent.com:443"
PKG = "pkg-containers.githubusercontent.com:443"

# name -> files (relative path -> content) and whether a config is found there.
LAYOUTS: dict[str, tuple[dict[str, str], bool]] = {
    "empty": ({}, False),
    "readme-only": ({"README.md": "x\n"}, False),
    "config-js": ({"commitlint.config.js": ""}, True),
    "config-ts": ({"commitlint.config.ts": ""}, True),
    "rc-yaml": ({".commitlintrc.yaml": ""}, True),
    "rc-bare": ({".commitlintrc": ""}, True),
    "rc-cjs": ({".commitlintrc.cjs": ""}, True),
    "package-json-key": (
        {"package.json": '{"name":"x","commitlint":{"rules":{}}}'},
        True,
    ),
    "package-json-dependency": (
        {"package.json": '{"devDependencies":{"commitlint":"^21.0.0"}}'},
        False,
    ),
    "package-json-unreadable": ({"package.json": "{not json"}, True),
    "package-json-list": ({"package.json": "[]"}, True),
    "package-yaml-key": ({"package.yaml": "name: x\ncommitlint:\n  rules: {}\n"}, True),
    "package-yaml-dependency": (
        {"package.yaml": "name: x\ndevDependencies:\n  commitlint: ^21\n"},
        False,
    ),
}


@pytest.fixture(name="gate")
def gate_fixture(load_script: Callable[[str], ModuleType]) -> ModuleType:
    """Load the gate module."""
    return load_script(SCRIPT)


def build(root: Path, files: dict[str, str]) -> Path:
    """Write a layout under a directory and return it."""
    root.mkdir(parents=True, exist_ok=True)
    for name, content in files.items():
        (root / name).write_text(content, encoding="utf-8")
    return root


def shell_finds(root: Path) -> bool:
    """Ask the shell twin whether it finds a config in a directory."""
    result = subprocess.run(
        [
            "bash",
            "-c",
            'source "$1" && has_commitlint_config "$2"',
            "bash",
            str(SHELL_LIB),
            str(root),
        ],
        check=False,
        capture_output=True,
    )
    return result.returncode == 0


@pytest.mark.parametrize("name", sorted(LAYOUTS))
def test_has_commitlint_config_finds_each_location(
    gate: ModuleType, tmp_path: Path, name: str
) -> None:
    """Every config location is found; a dependency named commitlint is not one."""
    files, expected = LAYOUTS[name]
    root = build(tmp_path / name, files)
    assert_that(gate.has_commitlint_config(root)).is_equal_to(expected)


@pytest.mark.parametrize("name", sorted(LAYOUTS))
def test_the_python_and_shell_finders_agree(
    gate: ModuleType,
    tmp_path: Path,
    name: str,
) -> None:
    """Both implementations give the same answer, so they cannot drift apart."""
    files, _ = LAYOUTS[name]
    root = build(tmp_path / name, files)
    assert_that(gate.has_commitlint_config(root)).is_equal_to(shell_finds(root))


def test_a_missing_directory_has_no_config(gate: ModuleType, tmp_path: Path) -> None:
    """A workspace that does not exist is not an error."""
    assert_that(gate.has_commitlint_config(tmp_path / "nope")).is_false()


@pytest.mark.parametrize(
    ("entry", "required", "covers"),
    [
        ("ghcr.io:443", "ghcr.io:443", True),
        ("ghcr.io:443", "ghcr.io:80", False),
        (WILD, PKG, True),
        ("*.githubusercontent.com:443", "a.b.githubusercontent.com:443", True),
        ("*.githubusercontent.com:443", "githubusercontent.com:443", False),
        ("*.githubusercontent.com:443", "evilgithubusercontent.com:443", False),
        (WILD, "pkg-containers.githubusercontent.com:80", False),
        (WILD, "pkg.githubusercontent.com.evil.test:443", False),
        ("*.io:443", "ghcr.io:443", True),
        ("*:443", "ghcr.io:443", False),
        ("ghcr.io", "ghcr.io", True),
    ],
)
def test_endpoint_covers(
    gate: ModuleType,
    entry: str,
    required: str,
    covers: bool,
) -> None:
    """Exact entries match; a leading wildcard needs a label and the same port."""
    assert_that(gate.endpoint_covers(entry, required)).is_equal_to(covers)


def test_missing_endpoints_uses_wildcards_and_lists_what_is_left(
    gate: ModuleType,
) -> None:
    """The unmatched required hosts come back sorted."""
    env = {
        "BASE_ENDPOINTS": "github.com:443",
        "PACKAGES_ENDPOINTS": f"github.com:443 ghcr.io:443 {PKG}",
        "EFFECTIVE_ENDPOINTS": "github.com:443 *.githubusercontent.com:443",
    }
    assert_that(gate.missing_endpoints(env)).is_equal_to(["ghcr.io:443"])

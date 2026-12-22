# SPDX-License-Identifier: MIT
"""Tests for scripts/ci/lib/python/poetry_options.py (#1972).

Poetry passes every key of a project's ``[virtualenvs.options]`` to
virtualenv as a flag, so pm.sh accepts only the three Poetry documents, each
true or false, and refuses the rest, whatever TOML spelling sets them.
"""

import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType

import pytest
from assertpy import assert_that

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = PROJECT_ROOT / "scripts/ci/lib/python/poetry_options.py"


@pytest.fixture(name="module")
def fixture_module(load_script: Callable[[str], ModuleType]) -> ModuleType:
    """Return the script loaded as a module."""
    return load_script("scripts/ci/lib/python/poetry_options.py")


def _run(tmp_path: Path, text: str) -> subprocess.CompletedProcess[str]:
    """Run the script on a poetry.toml holding ``text``."""
    toml = tmp_path / "poetry.toml"
    toml.write_text(text, encoding="utf-8")
    return subprocess.run(
        [sys.executable, "-I", str(SCRIPT), str(toml)],
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.parametrize(
    "text",
    [
        "",
        "[virtualenvs]\ncreate = false\nin-project = true\n",
        "[virtualenvs.options]\nalways-copy = true\nno-pip = true\n"
        "system-site-packages = true\n",
        "[installer]\nparallel = false\n",
    ],
)
def test_documented_options_and_other_settings_pass(
    tmp_path: Path,
    text: str,
) -> None:
    """Only always-copy, no-pip and system-site-packages, or none, print nothing."""
    result = _run(tmp_path=tmp_path, text=text)
    assert_that(result.returncode).described_as(result.stderr).is_equal_to(0)
    assert_that(result.stdout).is_empty()


@pytest.mark.parametrize(
    ("text", "refused"),
    [
        ('[virtualenvs.options]\napp-data = "local-app-data"\n', "'app-data'\n"),
        (
            '[virtualenvs]\noptions = { extra-search-dir = "w", no-pip = true }\n',
            "'extra-search-dir'\n",
        ),
        ('virtualenvs.options.try-first-with = "./python"\n', "'try-first-with'\n"),
        ('[virtualenvs.options.creator]\nname = "venv"\n', "'creator'\n"),
        (
            '[virtualenvs.options]\nseeder = "pip"\napp_data = "x"\n',
            "'app_data'\n'seeder'\n",
        ),
        ('[virtualenvs]\noptions = "app-data"\n', "'virtualenvs.options'\n"),
        ('virtualenvs = "x"\n', "'virtualenvs'\n"),
        ('[virtualenvs.options]\n"" = false\n', "''\n"),
        ('[virtualenvs.options]\n"" = true\n', "''\n"),
        ('[virtualenvs.options]\n"a\\nb" = true\n', "'a\\nb'\n"),
        (
            '[virtualenvs.options.always-copy]\napp-data = "local"\n',
            "'always-copy' (not true or false)\n",
        ),
        (
            '[virtualenvs.options]\nno-pip = "true"\nalways-copy = 1\n',
            "'always-copy' (not true or false)\n'no-pip' (not true or false)\n",
        ),
    ],
)
def test_other_options_are_listed(tmp_path: Path, text: str, refused: str) -> None:
    """Every other key, nested table, non-table or non-boolean value is printed.

    Each key is printed as its repr, sorted, and the script exits 3, so an
    empty key is never lost to a caller that trims trailing newlines.
    """
    result = _run(tmp_path=tmp_path, text=text)
    assert_that(result.returncode).described_as(result.stderr).is_equal_to(3)
    assert_that(result.stdout).is_equal_to(refused)


def test_unparsable_or_missing_file_exits_1(tmp_path: Path) -> None:
    """Invalid TOML or a missing file exits 1 naming the file, printing no key."""
    broken = _run(tmp_path=tmp_path, text="[virtualenvs.options\n")
    assert_that(broken.returncode).is_equal_to(1)
    assert_that(broken.stdout).is_empty()
    assert_that(broken.stderr).contains("poetry.toml")
    missing = subprocess.run(
        [sys.executable, "-I", str(SCRIPT), str(tmp_path / "absent.toml")],
        capture_output=True,
        text=True,
        check=False,
    )
    assert_that(missing.returncode).is_equal_to(1)


def test_wrong_usage_exits_2(module: ModuleType) -> None:
    """No file or two files is a usage error."""
    assert_that(module.main([])).is_equal_to(2)
    assert_that(module.main(["a", "b"])).is_equal_to(2)


def test_refused_options_reads_the_parsed_document(module: ModuleType) -> None:
    """The helper works on a parsed document as well."""
    assert_that(
        module.refused_options({"virtualenvs": {"options": {"no-pip": True}}}),
    ).is_empty()
    assert_that(
        module.refused_options({"virtualenvs": {"options": {"clear": True}}}),
    ).is_equal_to(["'clear'"])
    assert_that(
        module.refused_options({"virtualenvs": {"options": {"no-pip": {}}}}),
    ).is_equal_to(["'no-pip' (not true or false)"])

# SPDX-License-Identifier: MIT
"""Tests for ``scripts/ci/lib/node/read_bun_version.py`` and ``js_json.py``.

The file reader is exercised end to end by
``tests/bats/unit/actions/test_check_bun_version_file.bats``. These tests
cover what that suite does not reach: the ``--exact`` mode the Node test
facades use for ``bun-version`` and the pinned default (#1779), the usage
errors, the escaping of a refused value, the sibling import under
``python3 -I`` (which leaves the script's directory off ``sys.path``) and the
shared JavaScript JSON reading.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from assertpy import assert_that

SCRIPT = "scripts/ci/lib/node/read_bun_version.py"
JS_JSON = "scripts/ci/lib/node/js_json.py"


Run = Callable[..., Any]


@pytest.fixture(name="reader", scope="module")
def fixture_reader(load_script: Callable[[str], ModuleType]) -> ModuleType:
    """Load the reader once per module."""
    return load_script(SCRIPT)


@pytest.mark.parametrize("value", ["0.0.0", "1.4.4", "1.3.5", "10.20.300"])
def test_exact_accepts_an_exact_version(
    value: str,
    tmp_path: Path,
    run_isolated: Run,
) -> None:
    """--exact prints an exact X.Y.Z unchanged, from any working directory."""
    result = run_isolated(SCRIPT, "--exact", value, cwd=tmp_path)
    assert_that(result.returncode).is_equal_to(0)
    assert_that(result.stdout).is_equal_to(f"{value}\n")
    assert_that(result.stderr).is_empty()


@pytest.mark.parametrize(
    "value",
    [
        "latest",
        "canary",
        "^1.3.5",
        "~1.3.5",
        "1.x",
        ">=1.2.0",
        "1.3",
        "v1.3.5",
        "1.3.5+sha512.abc",
        "1.3.5-canary.1",
        " 1.3.5",
        "1.3.5\n",
        "01.3.5",
        "1.3.5.1",
        "1234567.0.0",
    ],
)
def test_exact_refuses_anything_else(
    value: str,
    tmp_path: Path,
    run_isolated: Run,
) -> None:
    """A range, an alias, a prefix, a suffix or whitespace is refused."""
    result = run_isolated(SCRIPT, "--exact", value, cwd=tmp_path)
    assert_that(result.returncode).is_equal_to(1)
    assert_that(result.stdout).is_empty()
    assert_that(result.stderr).contains("which is not an exact version X.Y.Z")


def test_exact_refuses_an_empty_value(tmp_path: Path, run_isolated: Run) -> None:
    """No value is no version, never a default."""
    result = run_isolated(SCRIPT, "--exact", "", cwd=tmp_path)
    assert_that(result.returncode).is_equal_to(1)
    assert_that(result.stderr).is_equal_to("holds no Bun version\n")


def test_a_refused_value_is_escaped(tmp_path: Path, run_isolated: Run) -> None:
    """A newline in the value cannot reach the log as a workflow command."""
    result = run_isolated(SCRIPT, "--exact", "1.3.5\n::warning::forged", cwd=tmp_path)
    assert_that(result.returncode).is_equal_to(1)
    assert_that(result.stderr.splitlines()).is_length(1)
    assert_that(result.stderr).contains(r"'1.3.5\n::warning::forged'")


@pytest.mark.parametrize(
    "arguments",
    [(), ("--exact",), ("a", "b"), ("--exact", "1.0.0", "x"), ("--other", "1.0.0")],
)
def test_usage_errors_exit_2(
    arguments: tuple[str, ...],
    tmp_path: Path,
    run_isolated: Run,
) -> None:
    """Anything but one file or --exact VALUE is a usage error."""
    result = run_isolated(SCRIPT, *arguments, cwd=tmp_path)
    assert_that(result.returncode).is_equal_to(2)
    assert_that(result.stderr).contains("usage: read_bun_version.py")


def test_the_file_mode_still_reads_a_file(tmp_path: Path, run_isolated: Run) -> None:
    """One argument is a file, read as setup-bun reads it."""
    (tmp_path / ".bun-version").write_text("1.3.5\n", encoding="utf-8")
    result = run_isolated(SCRIPT, ".bun-version", cwd=tmp_path)
    assert_that(result.returncode).is_equal_to(0)
    assert_that(result.stdout).is_equal_to("1.3.5\n")


def test_require_exact_returns_the_value(reader: ModuleType) -> None:
    """The function the file reader and --exact share."""
    assert_that(reader.require_exact("1.2.3")).is_equal_to("1.2.3")
    with pytest.raises(reader.Refused, match="not an exact version"):
        reader.require_exact("1.2")


def test_js_json_refuses_what_json_parse_refuses(
    load_script: Callable[[str], ModuleType],
) -> None:
    """NaN and Infinity are not JSON; everything else is Python's json."""
    js_json = load_script(JS_JSON)
    assert_that(js_json.parse('{"a": [1, "b"]}')).is_equal_to({"a": [1, "b"]})
    for text in ('{"a": NaN}', "[Infinity]", "-Infinity", "\ufeff{}"):
        with pytest.raises(ValueError):
            js_json.parse(text)
    assert_that(js_json.JS_WHITESPACE).contains("\ufeff", "\u2028", "\u00a0")
    assert_that(js_json.JS_WHITESPACE).does_not_contain("\u0085", "\x1c")

# SPDX-License-Identifier: MIT
"""Guard against assertpy's multi-item ``does_not_contain`` false pass (#2013).

In assertpy 2.36.1, ``does_not_contain(a, b)`` can pass on a long string that
holds ``a``. The syntax tree does not tell a string from a list, so every call
under ``tests/`` passes one plain item: chain or loop for more.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest
from assertpy import assert_that

TESTS_DIR = Path(__file__).resolve().parents[1]


def unsafe_calls(source: str) -> list[int]:
    """Return the lines of ``does_not_contain`` calls without one plain item."""
    return [
        node.func.end_lineno or node.lineno
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "does_not_contain"
        and (len(node.args) != 1 or isinstance(node.args[0], ast.Starred))
    ]


@pytest.mark.parametrize(
    ("source", "lines"),
    [
        ("assert_that(text).does_not_contain('a')", []),
        ("assert_that(text).does_not_contain('a').does_not_contain('b')", []),
        ("assert_that(text).does_not_contain('a', 'b')", [1]),
        ("assert_that(text).does_not_contain(*items)", [1]),
        ("assert_that(text).does_not_contain('a', *items)", [1]),
        ("(assert_that(text)\n.contains('a')\n.does_not_contain('b', 'c'))", [3]),
    ],
)
def test_guard_flags_multi_item_and_unpacked_calls(
    source: str,
    lines: list[int],
) -> None:
    """The guard reports exactly the calls that can pass falsely."""
    assert_that(unsafe_calls(source)).is_equal_to(lines)


def test_tests_pass_one_item_to_does_not_contain() -> None:
    """No test module outside the fixtures holds an unsafe call."""
    offenders = [
        f"{path.relative_to(TESTS_DIR)}:{line}"
        for path in sorted(TESTS_DIR.rglob("*.py"))
        if path.relative_to(TESTS_DIR).parts[0] != "fixtures"
        for line in unsafe_calls(path.read_text(encoding="utf-8"))
    ]
    assert_that(offenders).is_empty()

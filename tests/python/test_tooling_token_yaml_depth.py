# SPDX-License-Identifier: MIT
"""Too-deep YAML gets one message from either PyYAML parser.

``scripts/ci/quality/tooling_token_yaml.py`` composes with libyaml when it is
built in. The pure-Python composer runs out of recursion on deep nesting; the
libyaml scanner of PyYAML 6.0.4 stops at its own depth limit with a
``ScannerError`` instead. Both must read as the same parse problem.
"""

from __future__ import annotations

from collections.abc import Callable
from types import ModuleType
from typing import Any

import pytest
import yaml
from assertpy import assert_that

DEEP_FLOW = "[" * 50_000


@pytest.fixture(name="reader")
def fixture_reader(load_script: Callable[[str], ModuleType]) -> ModuleType:
    """Load the YAML reader of the tooling token validators."""
    return load_script("scripts/ci/quality/tooling_token_yaml.py")


def test_deep_flow_is_one_stable_problem(reader: ModuleType) -> None:
    """With whichever parser is installed, deep nesting is the stable message."""
    root, problems = reader.parse(DEEP_FLOW)
    assert_that(root).is_none()
    assert_that(problems).is_equal_to([(1, reader.TOO_DEEP)])


def test_pure_python_recursion_is_the_stable_problem(
    reader: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Without libyaml the composer's RecursionError gives the same message."""
    monkeypatch.delattr(yaml, "CSafeLoader", raising=False)
    root, problems = reader.parse(DEEP_FLOW)
    assert_that(root).is_none()
    assert_that(problems).is_equal_to([(1, reader.TOO_DEEP)])


def test_libyaml_depth_limit_is_the_stable_problem(
    reader: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """libyaml's depth ScannerError gives the same message, not its own text."""
    mark = yaml.Mark("<unicode string>", 1000, 0, 1000, None, None)

    def compose(*_args: Any, **_kwargs: Any) -> None:
        """Fail as the PyYAML 6.0.4 libyaml scanner does past its depth limit."""
        raise yaml.scanner.ScannerError(
            None,
            None,
            reader.LIBYAML_TOO_DEEP,
            mark,
        )

    monkeypatch.setattr(yaml, "compose", compose)
    assert_that(reader.parse("[]")).is_equal_to((None, [(1, reader.TOO_DEEP)]))


def test_other_scanner_errors_keep_their_own_problem(reader: ModuleType) -> None:
    """Only the depth limit is mapped; any other parse error says what it is."""
    root, problems = reader.parse("a: [\n")
    assert_that(root).is_none()
    assert_that(problems).is_length(1)
    assert_that(problems[0][1]).starts_with("not valid YAML: ")
    assert_that(problems[0][1]).is_not_equal_to(reader.TOO_DEEP)

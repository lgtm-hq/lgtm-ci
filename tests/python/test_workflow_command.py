# SPDX-License-Identifier: MIT
"""Tests for the shared GitHub workflow command data encoder."""

from collections.abc import Callable
from types import ModuleType

import pytest
from assertpy import assert_that


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("", ""),
        ("a:b,c\\n", "a:b,c\\n"),
        ("%0A%0D%\r\n::error::x", "%250A%250D%25%0D%0A::error::x"),
    ],
)
def test_escape_command_data(
    load_script: Callable[[str], ModuleType], text: str, expected: str
) -> None:
    """Encode percent before line endings and preserve other message text."""
    module = load_script("scripts/ci/lib/workflow_command.py")
    assert_that(module.escape_command_data(text)).is_equal_to(expected)

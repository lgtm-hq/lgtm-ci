# SPDX-License-Identifier: MIT
"""Passing suite of the Poetry consumer fixture (#1982)."""

from poetry_consumer.calc import add


def test_add() -> None:
    """The fixture's one function adds."""
    assert add(2, 3) == 5

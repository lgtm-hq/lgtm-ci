# SPDX-License-Identifier: MIT
"""Passing suite of the Pipenv consumer fixture (#1982)."""

from calc import add


def test_add() -> None:
    """The fixture's one function adds."""
    assert add(2, 3) == 5

"""A run that is killed before pytest can write its reports."""

import os

from sample_calc import add


def test_add() -> None:
    """Two and two make four."""
    assert add(2, 2) == 4


def test_kills_the_run() -> None:
    """End the process at once, as an out-of-memory kill does."""
    os._exit(137)

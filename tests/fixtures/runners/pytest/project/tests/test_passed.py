"""Two passing tests."""

from sample_calc import add, divide


def test_add() -> None:
    """Two and two make four."""
    assert add(2, 2) == 4


def test_divide() -> None:
    """Six by three is two."""
    assert divide(6, 3) == 2

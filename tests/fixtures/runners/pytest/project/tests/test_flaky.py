"""One test that fails on its first attempt and passes on its second."""

from sample_calc import add

ATTEMPTS: list[int] = []


def test_add() -> None:
    """Two and two make four."""
    assert add(2, 2) == 4


def test_passes_on_second_try() -> None:
    """Fail once, then pass."""
    ATTEMPTS.append(1)
    assert len(ATTEMPTS) > 1

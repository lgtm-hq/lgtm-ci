"""One test of every outcome pytest reports."""

import pytest
from sample_calc import add, divide


@pytest.fixture(name="broken")
def _broken() -> int:
    """Fail before the test that asks for it starts."""
    raise RuntimeError("the fixture could not be set up")


def test_add() -> None:
    """Two and two make four."""
    assert add(2, 2) == 4


def test_divide() -> None:
    """Six by three is two."""
    assert divide(6, 3) == 2


def test_add_wrong() -> None:
    """Fail: two and two do not make five."""
    assert add(2, 2) == 5


@pytest.mark.skip(reason="not on this platform")
def test_skipped() -> None:
    """Never run."""


@pytest.mark.xfail(reason="known rounding bug", strict=True)
def test_expected_failure() -> None:
    """Fail as expected."""
    assert divide(1, 3) == 0.33


def test_fixture_error(broken: int) -> None:
    """Never start: its fixture raises."""
    assert broken == 1

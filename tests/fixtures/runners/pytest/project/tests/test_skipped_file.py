"""A file that pytest skips as a whole: what it needs is not installed."""

import pytest

pytest.importorskip("a_module_nobody_has")


def test_first() -> None:
    """Pass, if it were collected."""
    assert True


def test_second() -> None:
    """Pass, if it were collected."""
    assert True

"""Failures whose messages are long, or have a line that looks like a stack."""

import pytest


def test_time_of_day() -> None:
    """A line of the message begins with "at"."""
    raise ValueError("the shop is closed\nat 09:00\nexpected: open\nactual: closed")


def test_many_lines() -> None:
    """pytest keeps the first 500 characters in the JUnit attribute."""
    raise ValueError("\n".join(f"line {n} of the order is wrong" for n in range(1, 25)))


def test_long_line() -> None:
    """It cuts a line that is longer than that."""
    raise ValueError("a wrong piece, " * 40 + "at the very end")


@pytest.fixture
def broken() -> None:
    """Fail before the test, with a long message."""
    raise ValueError("no stock, " * 60 + "says the store")


@pytest.mark.usefixtures("broken")
def test_set_up() -> None:
    """The attribute names the stage before the message."""


def test_two_errors() -> None:
    """The second error comes from the first."""
    try:
        raise KeyError("the first error")
    except KeyError as error:
        raise ValueError("the second error, " * 40 + "the end") from error

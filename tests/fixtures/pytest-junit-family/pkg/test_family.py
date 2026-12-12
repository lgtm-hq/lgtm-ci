# SPDX-License-Identifier: MIT
"""Fixture suite for the JUnit report run-pytest adds (#1833).

Expected failures of every shape the reason lookup reads (marker, run=False,
imperative, teardown, teardown after a failed call, parametrised in a class)
and tests that use record_property, which pytest's default xunit2 family
warns about once a JUnit report is on.
"""

from collections.abc import Callable, Iterator

import pytest

Record = Callable[[str, object], None]


@pytest.fixture
def teardown_xfail() -> Iterator[None]:
    """Mark the test as an expected failure after it ran."""
    yield
    pytest.xfail("teardown reason")


@pytest.mark.xfail(reason="marker reason")
def test_marker(record_property: Record) -> None:
    """Fail as the marker expects, with a recorded property."""
    record_property("key", 1)
    raise AssertionError("expected")


@pytest.mark.xfail(reason="not run", run=False)
def test_not_run() -> None:
    """Never run."""


def test_imperative() -> None:
    """Expected failure raised from the test."""
    pytest.xfail("imperative reason")


@pytest.mark.usefixtures("teardown_xfail")
def test_teardown() -> None:
    """Pass, then become an expected failure in teardown."""


@pytest.mark.usefixtures("teardown_xfail")
def test_teardown_after_failure() -> None:
    """Fail, then meet an expected failure in teardown."""
    raise AssertionError("failed call")


class TestClass:
    """Parametrised expected failures inside a class."""

    @pytest.mark.xfail(reason="param reason")
    @pytest.mark.parametrize("p", [1, 2])
    def test_param(self, p: int) -> None:
        """Fail as the marker expects."""
        raise AssertionError(p)

    def test_in_class(self) -> None:
        """Pass inside the class."""


def test_passes(record_property: Record) -> None:
    """Pass with a recorded property."""
    record_property("key", 2)

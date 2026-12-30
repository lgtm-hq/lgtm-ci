# SPDX-License-Identifier: MIT
"""What the fields of results.v2 are declared with: limits and closed lists (#2123)."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

MAX_LISTED = 50  # tests named in one list, as in results.v1
MAX_MEMBERS = 256  # GitHub's limit of jobs in one matrix
MAX_COUNT = 999_999_999  # the same bound as results.v1
MAX_ID = 2**53 - 1  # the largest whole number every JSON reader keeps exact
SHORT, LONG = 200, 2000  # characters of a name, and of an id, path or message

COMMIT = r"[0-9a-f]{40}([0-9a-f]{24})?"
PERCENT = r"(100(\.0{1,20})?|[0-9]{1,2}(\.[0-9]{1,20})?)"
TIME = r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(\.[0-9]{1,6})?Z"
URL = r"https?://[^\s]+"


class TestsState(StrEnum):
    """What is known about the tests."""

    COUNTED = "counted"
    NONE_FOUND = "none-found"
    NOT_A_TEST_JOB = "not-a-test-job"
    PARTIAL = "partial"
    MISSING = "missing"
    UNREADABLE = "unreadable"


class CoverageState(StrEnum):
    """What is known about the coverage."""

    MEASURED = "measured"
    NOT_REQUESTED = "not-requested"
    NOTHING_TO_MEASURE = "nothing-to-measure"
    MISSING = "missing"
    UNREADABLE = "unreadable"


class Group(StrEnum):
    """How jobs of one group belong together."""

    MATRIX = "matrix"
    SHARDS = "shards"


class Clock(StrEnum):
    """What a duration measures."""

    WALL_CLOCK = "wall-clock"
    SUM_OF_TESTS = "sum-of-tests"


class MetricName(StrEnum):
    """The closed list of coverage metrics, in the order of every report."""

    LINES = "lines"
    BRANCHES = "branches"
    FUNCTIONS = "functions"
    STATEMENTS = "statements"
    REGIONS = "regions"
    INSTRUCTIONS = "instructions"
    LINES_AND_BRANCHES = "lines_and_branches"


@dataclass(frozen=True)
class Say:
    """What a field says and its limits: a number's range or a text's length."""

    about: str
    max: int = 0
    min: int = 0
    pattern: str = ""
    items: int = 0


def refuse(wrong: bool, why: str) -> None:
    """Raise ValueError with the reason when something is wrong."""
    if wrong:
        raise ValueError(why)


def bounded(text: str, limit: int = LONG) -> tuple[str, bool]:
    """Return the text within the limit, unchanged, and whether it was cut."""
    return text[:limit], len(text) > limit


def first_line(text: str) -> str:
    """Return the first line that is not blank, exactly as written."""
    return next((line for line in text.splitlines() if line.strip()), "")

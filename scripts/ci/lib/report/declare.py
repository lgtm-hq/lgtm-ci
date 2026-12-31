# SPDX-License-Identifier: MIT
"""What the fields of results.v2 are declared with: limits and closed lists (#2123).

The package runs with ``python3 -I`` on every runner, ``ubuntu-22.04`` with its
Python 3.10 included, so it uses nothing newer.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum

MAX_LISTED = 50  # tests named in one list
MAX_SKIPPED = 1000  # skipped tests named, so that a report can group them
MAX_MEMBERS = 256  # GitHub's limit of jobs in one matrix
MAX_FILES = 50 * MAX_MEMBERS  # 50 for each shard of the largest group
MAX_COUNT = 999_999_999
MAX_ID = 2**53 - 1  # the largest whole number every JSON reader keeps exact
SHORT, LONG = 200, 2000  # characters of a name, and of an id, path or message

COMMIT = r"[0-9a-f]{40}([0-9a-f]{24})?"
PERCENT = r"(100(\.0{1,30})?|[1-9]?[0-9](\.[0-9]{1,30})?)"
TIME = r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(\.[0-9]{1,6})?Z"
URL = r"https?://[^\s]+"
SERVER = r"https?://[^\s/]+"
REPOSITORY = r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+"


class Word(str, Enum):
    """A text from a closed list; Python 3.10 has no StrEnum."""

    def __str__(self) -> str:
        """Return the text itself."""
        return str(self.value)


class TestsState(Word):
    """What is known about the tests."""

    COUNTED = "counted"
    NONE_FOUND = "none-found"
    NOT_A_TEST_JOB = "not-a-test-job"
    UNTOLD = "untold"
    PARTIAL = "partial"
    MISSING = "missing"
    UNREADABLE = "unreadable"


class CoverageState(Word):
    """What is known about the coverage."""

    MEASURED = "measured"
    NOT_REQUESTED = "not-requested"
    NOTHING_TO_MEASURE = "nothing-to-measure"
    MISSING = "missing"
    UNREADABLE = "unreadable"


class Verdict(Word):
    """What a gate says about a rule of the caller."""

    MET = "met"
    MISSED = "missed"
    NOT_MEASURED = "not-measured"
    SKIPPED = "skipped-by-choice"


class FlakyTests(Word):
    """The caller's choice for tests that pass on a retry (``flaky-tests``)."""

    ALLOW = "pass"
    BLOCK = "fail"


class OnEmpty(Word):
    """The caller's choice for nothing to measure (``coverage-on-empty``)."""

    FAIL = "fail"
    NOT_APPLICABLE = "not-applicable"


class Unmeasured(Word):
    """Why the coverage has no true figure for a file."""

    UNSEEN = "unseen"
    OTHER_SHELL = "other-shell"
    SH = "sh-not-followed"


class Phase(Word):
    """When a step ran."""

    BEFORE_TESTS = "before-tests"
    TESTS = "tests"
    AFTER_TESTS = "after-tests"


class Unreported(Word):
    """What the file of a tool is known not to say (``limits.py``)."""

    SKIPPED = "skipped"
    SKIPPED_NAMES = "skipped-names"
    FLAKY = "flaky"
    EXPECTED_FAILURES = "expected-failures"
    UNEXPECTED_PASSES = "unexpected-passes"
    LOAD_ERRORS = "load-errors"
    UNCAUGHT_ERRORS = "uncaught-errors"


class Group(Word):
    """How jobs of one group belong together."""

    MATRIX = "matrix"
    SHARDS = "shards"


class Clock(Word):
    """What a duration measures."""

    WALL_CLOCK = "wall-clock"
    SUM_OF_TESTS = "sum-of-tests"


class MetricName(Word):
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


def instant(text: str) -> datetime:
    """Return a time of the record; Python 3.10 cannot read the Z itself."""
    form = "%Y-%m-%dT%H:%M:%S.%fZ" if "." in text else "%Y-%m-%dT%H:%M:%SZ"
    return datetime.strptime(text, form).replace(tzinfo=timezone.utc)


def bounded(text: str, limit: int = LONG) -> tuple[str, bool]:
    """Return a text a record can hold, and whether that changed it.

    A longer text is cut. Half a surrogate pair, which no file can hold, becomes
    the replacement character. Every other character stays as it is.
    """
    raw = text.encode("utf-16-le", "surrogatepass")
    kept = raw.decode("utf-16-le", "replace")[:limit]
    return kept, kept != text


def first_line(text: str) -> str:
    """Return the first line that is not blank, exactly as written."""
    return next((line for line in text.splitlines() if line.strip()), "")

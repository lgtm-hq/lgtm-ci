# SPDX-License-Identifier: MIT
"""The results.v2 document: everything one test job reports (#2123).

These classes are the one definition of the document: ``codec.py`` reads and
writes them and generates ``schemas/results.v2.json`` from them. A field that is
None was not reported and is left out of the file; it is never 0, "n/a" or "".
Values are kept as the tool wrote them. A class refuses values that contradict
each other, so no document with such values can be read, built or written.
"""

from __future__ import annotations

from dataclasses import dataclass, fields
from datetime import datetime
from typing import Annotated

from . import figures
from .declare import (
    COMMIT,
    LONG,
    MAX_COUNT,
    MAX_ID,
    MAX_LISTED,
    MAX_MEMBERS,
    SHORT,
    TIME,
    URL,
    Clock,
    Group,
    MetricName,
    Say,
    TestsState,
    refuse,
)
from .measured import Coverage, Tool


@dataclass(frozen=True, kw_only=True)
class Source:
    """The lgtm-ci script that wrote the document."""

    runner: Annotated[str, Say("Script id, such as run-pytest", max=SHORT)]
    version: Annotated[str, Say("Revision of lgtm-ci", max=SHORT)]


@dataclass(frozen=True, kw_only=True)
class Run:
    """The workflow run and the commits it belongs to."""

    id: Annotated[int, Say("Run id", max=MAX_ID)]
    attempt: Annotated[int, Say("Run attempt, from 1", min=1, max=MAX_COUNT)]
    job_url: Annotated[str | None, Say("Link to the job", max=LONG, pattern=URL)] = None
    head_commit: Annotated[
        str | None, Say("Commit of the branch", max=64, pattern=COMMIT)
    ] = None
    tested_commit: Annotated[
        str | None,
        Say(
            "Commit that was tested, on a pull request its merge commit",
            max=64,
            pattern=COMMIT,
        ),
    ] = None


@dataclass(frozen=True, kw_only=True)
class Leg:
    """The place of this job in its matrix or among its shards."""

    leg_id: Annotated[str, Say("This job, such as 3.12", max=SHORT)]
    key: Annotated[
        str | None, Say("Matrix field, such as python-version", max=SHORT)
    ] = None
    group: Annotated[
        Group | None, Say("Kind of group; absent for a job on its own")
    ] = None
    group_name: Annotated[str | None, Say("The group's name", max=SHORT)] = None
    members: Annotated[
        tuple[str, ...],
        Say("leg_id of every job expected in the group", items=MAX_MEMBERS, max=SHORT),
    ] = ()

    def __post_init__(self) -> None:
        """Check that a group knows its members and this job is one of them."""
        refuse(bool(self.members) != bool(self.group), "a group needs its members")
        refuse(len(set(self.members)) < len(self.members), "a member is named twice")
        refuse(
            bool(self.members) and self.leg_id not in self.members,
            f"{self.leg_id!r} is not among the expected members",
        )


@dataclass(frozen=True, kw_only=True)
class Timing:
    """When the tests ran and for how long."""

    started: Annotated[str | None, Say("Start, UTC", max=30, pattern=TIME)] = None
    duration_ms: Annotated[int | None, Say("Whole milliseconds", max=MAX_COUNT)] = None
    measures: Annotated[Clock | None, Say("What the duration measures, when known")] = (
        None
    )
    reported: Annotated[str | None, Say("Duration as the tool wrote it", max=SHORT)] = (
        None
    )

    def __post_init__(self) -> None:
        """Check the start."""
        if self.started is not None:
            datetime.fromisoformat(self.started)
        refuse(
            self.duration_ms is None and self.measures is not None,
            "measures needs duration_ms",
        )


@dataclass(frozen=True, kw_only=True)
class FailedStep:
    """The step that stopped the job, when it was not the tests themselves."""

    name: Annotated[str, Say("Name of the step", max=SHORT)]
    exit_code: Annotated[int | None, Say("Its exit code", max=2**32 - 1)] = None


@dataclass(frozen=True, kw_only=True)
class Counts:
    """How many tests ended how; each test is in exactly one count."""

    passed: Annotated[int, Say("Passed at the first attempt", max=MAX_COUNT)]
    failed: Annotated[int, Say("Failed", max=MAX_COUNT)]
    skipped: Annotated[int, Say("Skipped", max=MAX_COUNT)]
    flaky: Annotated[int | None, Say("Passed on a retry", max=MAX_COUNT)] = None
    expected_failures: Annotated[
        int | None, Say("Failed as declared", max=MAX_COUNT)
    ] = None
    unexpected_passes: Annotated[
        int | None, Say("Declared to fail, passed", max=MAX_COUNT)
    ] = None
    other: Annotated[
        int | None, Say("Any other outcome of the tool", max=MAX_COUNT)
    ] = None

    @property
    def total(self) -> int:
        """Return the number of tests."""
        return sum(getattr(self, item.name) or 0 for item in fields(self))


@dataclass(frozen=True, kw_only=True)
class Title:
    """What a test is called. All text is untrusted."""

    id: Annotated[str, Say("Exactly as the tool wrote it, ready to paste", max=LONG)]
    suite: Annotated[str | None, Say("File, class or suite", max=LONG)] = None
    name: Annotated[str | None, Say("Name of the test alone", max=LONG)] = None
    variant: Annotated[str | None, Say("Browser, parameter or project", max=SHORT)] = (
        None
    )


@dataclass(frozen=True, kw_only=True)
class Test(Title):
    """One named test, or one error outside a test."""

    file: Annotated[str | None, Say("Path in the repository", max=LONG)] = None
    line: Annotated[int | None, Say("Line, from 1", min=1, max=MAX_COUNT)] = None
    message: Annotated[
        str | None,
        Say(
            "First line of the failure as written; for an expected failure its reason",
            max=LONG,
        ),
    ] = None
    attempts: Annotated[int | None, Say("How often it ran", min=1, max=MAX_COUNT)] = (
        None
    )
    cut: Annotated[
        tuple[str, ...], Say("Fields cut at their limit", items=5, max=SHORT)
    ] = ()


@dataclass(frozen=True, kw_only=True)
class Named:
    """The first tests of one kind, and how many more there were."""

    tests: Annotated[tuple[Test, ...], Say("In report order", items=MAX_LISTED)]
    omitted: Annotated[int, Say("How many are not listed", max=MAX_COUNT)]

    @property
    def number(self) -> int:
        """Return how many there are, listed or not."""
        return len(self.tests) + self.omitted


@dataclass(frozen=True, kw_only=True)
class Errors(Named):
    """Errors outside a test: a broken import, a crashed set-up."""

    counted: Annotated[int, Say("How many the tool counts as tests", max=MAX_COUNT)]

    def __post_init__(self) -> None:
        """Check that no more errors are counted than there are."""
        refuse(self.counted > self.number, "more errors counted than there are")


@dataclass(frozen=True, kw_only=True)
class Plan:
    """The number of tests a TAP stream announced and the number it reported."""

    planned: Annotated[int, Say("Announced", max=MAX_COUNT)]
    reported: Annotated[int, Say("Reported", max=MAX_COUNT)]


@dataclass(frozen=True, kw_only=True)
class Counted:
    """What is known about the tests, and their counts."""

    state: Annotated[TestsState, Say("What is known about the tests")]
    reason: Annotated[
        str | None, Say("Why there are no or not all results", max=LONG)
    ] = None
    counts: Annotated[
        Counts | None, Say("Present when counted, possible when partial")
    ] = None


@dataclass(frozen=True, kw_only=True)
class Tests(Counted):
    """The tests: a state, and what was counted and named."""

    failed: Annotated[Named | None, Say("Failed tests")] = None
    flaky: Annotated[Named | None, Say("Tests that passed on a retry")] = None
    expected_failures: Annotated[Named | None, Say("Tests that failed as declared")] = (
        None
    )
    unexpected_passes: Annotated[
        Named | None, Say("Tests declared to fail that passed")
    ] = None
    errors: Annotated[
        Errors | None, Say("Errors outside a test; in none of the counts")
    ] = None
    plan: Annotated[Plan | None, Say("TAP plan")] = None

    def __post_init__(self) -> None:
        """Check the state against the counts, and each list against its count."""
        state, counts = self.state, self.counts
        refuse(state is TestsState.COUNTED and counts is None, "counted, no counts")
        refuse(
            counts is not None
            and state not in (TestsState.COUNTED, TestsState.PARTIAL),
            f"counts do not go with the state {state}",
        )
        refuse(
            state is TestsState.COUNTED
            and not (counts and counts.total)
            and not (self.errors and self.errors.counted),
            "nothing was counted; the state is none-found",
        )
        explained = (TestsState.PARTIAL, TestsState.MISSING, TestsState.UNREADABLE)
        refuse(state in explained and not self.reason, f"{state} needs a reason")
        for kind in NAMED:
            listed, count = getattr(self, kind), getattr(counts, kind, None)
            refuse(
                listed is not None and listed.number != (count or 0),
                f"{kind}: the list and the count disagree",
            )


NAMED = ("failed", "flaky", "expected_failures", "unexpected_passes")


@dataclass(frozen=True, kw_only=True)
class Artifact:
    """A file the run left behind."""

    kind: Annotated[
        str, Say("Such as report or coverage", max=50, pattern="[a-z][a-z0-9-]*")
    ]
    path: Annotated[str | None, Say("Path in the job's workspace", max=LONG)] = None
    name: Annotated[str | None, Say("Name of the uploaded artifact", max=SHORT)] = None
    url: Annotated[str | None, Say("Link to it", max=LONG, pattern=URL)] = None


@dataclass(frozen=True, kw_only=True)
class Claim:
    """What one source says."""

    source: Annotated[str, Say("File or tool", max=LONG)]
    value: Annotated[str, Say("Its value as written", max=LONG)]


@dataclass(frozen=True, kw_only=True)
class Disagreement:
    """Two sources of one run that say different things about the same value."""

    about: Annotated[str, Say("The value, such as tests.counts.failed", max=SHORT)]
    claims: Annotated[
        tuple[Claim, ...], Say("What each source says", items=MAX_MEMBERS)
    ]


@dataclass(frozen=True, kw_only=True)
class Origin:
    """Where a document comes from: the tools, the run and the job."""

    schema: Annotated[str, Say("Always results.v2", max=10, pattern=r"results\.v2")]
    source: Annotated[Source, Say("Who wrote the document")]
    tool: Annotated[Tool, Say("The test runner; for a coverage job the coverage tool")]
    runtime: Annotated[Tool | None, Say("Language runtime, such as Python 3.13")] = None
    package_manager: Annotated[Tool | None, Say("Such as uv")] = None
    run: Annotated[Run | None, Say("Workflow run")] = None
    leg: Annotated[Leg | None, Say("Place in a matrix or among shards")] = None


@dataclass(frozen=True, kw_only=True)
class Document(Origin):
    """Everything one test job reports."""

    timing: Annotated[Timing | None, Say("Start and duration")] = None
    exit_code: Annotated[
        int | None, Say("Exit code of the test runner", max=2**32 - 1)
    ] = None
    failed_step: Annotated[FailedStep | None, Say("Step that stopped the job")] = None
    tests: Annotated[Tests, Say("The tests")]
    coverage: Annotated[Coverage, Say("The coverage")]
    artifacts: Annotated[tuple[Artifact, ...], Say("Files of the run", items=1000)] = ()
    disagreements: Annotated[
        tuple[Disagreement, ...],
        Say("Where two sources of this run differ", items=1000),
    ] = ()

    def __post_init__(self) -> None:
        """Check that a percentage its own counts contradict is recorded as such."""
        recorded = {item.about for item in self.disagreements}
        for name in MetricName:
            metric = getattr(self.coverage.metrics, name, None)
            about = f"coverage.{name}"
            refuse(
                metric is not None
                and not figures.agrees(metric)
                and about not in recorded,
                f"{about}: percentage and counts differ; record the disagreement",
            )

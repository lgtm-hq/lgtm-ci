# SPDX-License-Identifier: MIT
"""The results.v2 record: everything one job reports about its tests (#2123).

These classes are the one definition of the record: ``codec.py`` reads and
writes them and generates ``schemas/results.v2.json`` from them. A field that is
None was not reported and is left out of the file; it is never 0, "n/a" or "".
Values are kept as the tool wrote them. A class refuses values that contradict
each other, so no record with such values can be read, built or written.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated

from . import figures
from .declare import (
    COMMIT,
    DIGEST,
    LONG,
    MAX_COUNT,
    MAX_FILES,
    MAX_ID,
    MAX_MEMBERS,
    REPOSITORY,
    SERVER,
    SHORT,
    TIME,
    URL,
    Clock,
    CoverageState,
    Group,
    MetricName,
    Phase,
    Say,
    TestsState,
    instant,
    refuse,
)
from .measured import Coverage, Tool
from .tested import Tests


@dataclass(frozen=True, kw_only=True)
class Source:
    """The lgtm-ci script that wrote the record."""

    runner: Annotated[str, Say("Script id, such as run-pytest", max=SHORT)]
    version: Annotated[str, Say("Revision of lgtm-ci", max=SHORT)]


@dataclass(frozen=True, kw_only=True)
class Run:
    """The workflow run and the commits it belongs to."""

    id: Annotated[int, Say("Run id", max=MAX_ID)]
    attempt: Annotated[int, Say("Run attempt, from 1", min=1, max=MAX_COUNT)]
    server_url: Annotated[
        str | None, Say("Such as https://github.com", max=SHORT, pattern=SERVER)
    ] = None
    repository: Annotated[
        str | None, Say("Owner and name", max=SHORT, pattern=REPOSITORY)
    ] = None
    job_url: Annotated[str | None, Say("Link to the job", max=LONG, pattern=URL)] = None
    head_commit: Annotated[
        str | None, Say("Commit of the branch", max=64, pattern=COMMIT)
    ] = None
    tested_commit: Annotated[
        str | None,
        Say("Commit that was tested, maybe a merge", max=64, pattern=COMMIT),
    ] = None

    @property
    def url(self) -> str | None:
        """Return the link to this attempt of the run."""
        path = f"actions/runs/{self.id}/attempts/{self.attempt}"
        return self._link(path)

    def commit_url(self, commit: str) -> str | None:
        """Return the link to a commit."""
        return self._link(f"commit/{commit}")

    def _link(self, path: str) -> str | None:
        """Return a link into the repository when its address is known."""
        if self.server_url is None or self.repository is None:
            return None
        return f"{self.server_url}/{self.repository}/{path}"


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
    call_key: Annotated[
        str | None,
        Say("Digest of what says which tests a call runs", max=16, pattern=DIGEST),
    ] = None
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
    finished: Annotated[str | None, Say("End, UTC", max=30, pattern=TIME)] = None
    duration_ms: Annotated[
        int | None, Say("Milliseconds, rounded to the nearest", max=MAX_COUNT)
    ] = None
    measures: Annotated[Clock | None, Say("What the duration measures, when known")] = (
        None
    )
    reported: Annotated[str | None, Say("Duration as the tool wrote it", max=SHORT)] = (
        None
    )

    def __post_init__(self) -> None:
        """Check that the times exist in the calendar."""
        for time in (self.started, self.finished):
            if time is not None:
                instant(time)
        if self.started and self.finished:
            refuse(
                instant(self.finished) < instant(self.started),
                "the end lies before the start; keep one and record the disagreement",
            )
        refuse(
            self.duration_ms is None and self.measures is not None,
            "measures needs duration_ms",
        )


@dataclass(frozen=True, kw_only=True)
class FailedStep:
    """The step that stopped the job, when it was not the tests themselves."""

    name: Annotated[str, Say("Name of the step", max=SHORT)]
    exit_code: Annotated[int | None, Say("Its exit code", max=2**32 - 1)] = None
    phase: Annotated[Phase | None, Say("When it ran, when known")] = None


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
    """Where a record comes from: the tools, the run and the job."""

    schema: Annotated[str, Say("Always results.v2", max=10, pattern=r"results\.v2")]
    source: Annotated[Source, Say("Who wrote the record")]
    tool: Annotated[Tool, Say("The test runner; for a coverage job the coverage tool")]
    runtime: Annotated[Tool | None, Say("Language runtime, such as Python 3.13")] = None
    package_manager: Annotated[Tool | None, Say("Such as uv")] = None
    run: Annotated[Run | None, Say("Workflow run")] = None
    leg: Annotated[Leg | None, Say("Place in a matrix or among shards")] = None


@dataclass(frozen=True, kw_only=True)
class Record(Origin):
    """Everything one job reports about its tests."""

    timing: Annotated[Timing | None, Say("Start, end and duration")] = None
    exit_code: Annotated[
        int | None, Say("Exit code of the test runner", max=2**32 - 1)
    ] = None
    failed_step: Annotated[FailedStep | None, Say("Step that stopped the job")] = None
    tests: Annotated[Tests, Say("The tests")]
    coverage: Annotated[Coverage, Say("The coverage")]
    artifacts: Annotated[
        tuple[Artifact, ...], Say("Files of the run", items=MAX_FILES)
    ] = ()
    disagreements: Annotated[
        tuple[Disagreement, ...],
        Say("Where two sources of this run differ", items=MAX_FILES),
    ] = ()

    def __post_init__(self) -> None:
        """Check that a percentage its own counts contradict is recorded as such."""
        refuse(
            self.tests.state is TestsState.NOT_A_TEST_JOB
            and self.coverage.state is CoverageState.NOT_REQUESTED,
            "a job without tests and without coverage has nothing to report",
        )
        recorded = {item.about for item in self.disagreements}
        for name in MetricName:
            metric = self.coverage.figure(name)
            about = f"coverage.{name}"
            refuse(
                metric is not None
                and not figures.agrees(metric)
                and about not in recorded,
                f"{about}: percentage and counts differ; record the disagreement",
            )

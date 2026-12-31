# SPDX-License-Identifier: MIT
"""``write``: one record from what the test job knows (#2123).

It runs right after the tests, also when they failed, and never changes whether
the job is red: that is ``gate.passes``. The variables it reads are listed in
docs/contract/results-v2-commands.md.
"""

from __future__ import annotations

import os
import time
from collections.abc import Mapping
from dataclasses import replace
from hashlib import sha256
from pathlib import Path

from . import evidence, fresh, github, limits, search, strict
from .codec import RecordError, dumps
from .declare import (
    SHORT,
    CoverageState,
    FlakyTests,
    Group,
    Phase,
    TestsState,
    bounded,
    instant,
)
from .figures import judge_flaky
from .folders import Folders
from .given import Given, Misuse
from .measured import Coverage, RawFile, Tool
from .model import (
    Artifact,
    Claim,
    Disagreement,
    FailedStep,
    Leg,
    Record,
    Source,
    Timing,
)
from .readers import Format
from .readers.coverage_relocate import relocated
from .readers.gather import Report
from .tested import FlakyRule, Tests

MAX_CODE = 2**32 - 1
UNTOLD = "none"  # as TESTS_FORMAT: tests ran, and nobody named their report
JOB_STATES = ("success", "failure", "cancelled", "")


def record(given: Given, covered: evidence.Found | None = None) -> Record:
    """Return the record of this job.

    Args:
        given: The environment.
        covered: Its coverage files, when the caller has them already.
    """
    if given.flag("STRICT"):
        strict.check(given)
    leg, run = place(given), github.run(given)
    if given.text("JOB_STATUS") not in JOB_STATES:
        raise Misuse("JOB_STATUS must be the workflow's job.status")
    untold = given.text("TESTS_FORMAT") == UNTOLD
    form = None if untold else given.pick("TESTS_FORMAT", Format)
    if form is None and not untold and not given.flag("COVERAGE"):
        raise Misuse("set TESTS_FORMAT, COVERAGE: true, or both")
    if leg.group is Group.SHARDS and (
        given.text("COVERAGE_ON_EMPTY")
        or evidence.minimums(given, Coverage(state=CoverageState.NOT_REQUESTED))
    ):
        raise Misuse(
            "a shard has only a part of the coverage; give the thresholds and "
            "COVERAGE_ON_EMPTY to the job that reports all shards"
        )
    exit_code = given.whole("EXIT_CODE", MAX_CODE)
    since, unknown = evidence.began(given)
    found = evidence.find(given, "TESTS_FILES", since, unknown)
    state = TestsState.UNTOLD if untold else TestsState.NOT_A_TEST_JOB
    got = Report(tests=Tests(state=state))
    if form is not None:
        got = evidence.tests(given, found, form, exit_code)
        if given.flag("STRICT"):
            got, exit_code = _strictly(given, got, exit_code)
        elif exit_code == strict.NO_TESTS and got.empty_pytest:
            exit_code = None  # one empty file cannot speak for other invocations
        got = replace(got, tests=_judged(given, got, form, exit_code))
    covered = raw_files(given) if covered is None else covered
    coverage = evidence.coverage(given, covered)
    coverage = strict.covered(given, _after_tests(given, coverage, got.tests))
    if (
        leg.group is Group.SHARDS
        and _empty_shard(form, exit_code, got)
        and not covered.files
        and coverage.state is CoverageState.MISSING
    ):
        # No test fell to this shard, so it ran no code and measured none.
        coverage = Coverage(state=CoverageState.NOTHING_TO_MEASURE)
    if given.flag("INTERRUPTED"):
        got = replace(got, tests=_stopped(got.tests))
        coverage = _unfinished(given, coverage)
    coverage = replace(coverage, raw_files=named(raw_coverage(given, covered)))
    whole = Record(
        schema="results.v2",
        source=Source(
            runner=given.need("RESULTS_RUNNER", "the script that ran the tests"),
            version=given.name("RESULTS_SOURCE_VERSION") or "unknown",
        ),
        tool=_tool(given, got),
        runtime=got.runtime or _named(given, "RUNTIME"),
        package_manager=_named(given, "INSTALLER"),
        run=run,
        leg=leg,
        timing=_timing(given, got.timing, found.written or covered.written),
        exit_code=got.exit_code if exit_code is None else exit_code,
        failed_step=_failed_step(given, exit_code, got.tests),
        tests=got.tests,
        coverage=coverage,
        artifacts=_artifacts(given, found, covered),
        disagreements=_exit_codes(exit_code, got.exit_code),
    )
    return _writable(whole, Folders(given))


def _after_tests(given: Given, coverage: Coverage, tests: Tests) -> Coverage:
    """Return missing coverage with its true reason, where the tests are the reason.

    ``COVERAGE_AFTER_SUCCESS`` is for a tool that measures only when all tests pass.
    """
    failed = tests.errors or (tests.counts and tests.counts.failed)
    lost = coverage.state is CoverageState.MISSING
    if not (given.flag("COVERAGE_AFTER_SUCCESS") and lost and failed):
        return coverage
    tool = given.name("COVERAGE_TOOL") or "The tool"
    reason = f"Not measured, because tests failed: {tool} reports only when all pass"
    return replace(coverage, reason=bounded(reason)[0])


def _strictly(
    given: Given, got: Report, exit_code: int | None
) -> tuple[Report, int | None]:
    """Return results that nothing contradicts, or that they cannot be used."""
    if why := strict.problem(given, got, exit_code):
        broken = Tests(state=TestsState.UNREADABLE, reason=bounded(why)[0])
        got = replace(got, tests=broken)
    ended = strict.ended(got, exit_code)
    return replace(got, exit_code=ended), ended


def _empty_shard(form: Format | None, code: int | None, got: Report) -> bool:
    """A clean empty shard ran no code, including pytest's no-collection exit."""
    if got.tests.state is not TestsState.NONE_FOUND or got.tests.errors:
        return False
    effective = got.exit_code if code is None else code
    return effective == 0 or (form is Format.PYTEST and effective == strict.NO_TESTS)


def _judged(given: Given, got: Report, form: Format, exit_code: int | None) -> Tests:
    """Return the tests with the caller's choice and what their file leaves out."""
    choice = given.pick("FLAKY_TESTS", FlakyTests) or FlakyTests.ALLOW
    tool = _tool(given, got).name
    tests = limits.with_retries(tool, form, got.tests)
    flaky = tests.counts.flaky if tests.counts else None
    rule = FlakyRule(choice=choice, verdict=judge_flaky(choice, flaky))
    code = got.exit_code if exit_code is None else exit_code
    gaps = limits.of(tool, form, tests, code)
    return replace(limits.without_unknown(tests, gaps), flaky_tests=rule)


STOPPED = "the run was stopped before it ended"


def _stopped(tests: Tests) -> Tests:
    """Return the tests of a run that was stopped: there may have been more."""
    if tests.state not in (TestsState.COUNTED, TestsState.NONE_FOUND):
        return tests
    return replace(tests, state=TestsState.PARTIAL, reason=STOPPED.capitalize())


def _unfinished(given: Given, coverage: Coverage) -> Coverage:
    """Return no figure for a run that was stopped: its files hold only a part."""
    known = (CoverageState.MEASURED, CoverageState.NOTHING_TO_MEASURE)
    if coverage.state not in known:
        return coverage
    reason = f"There is no complete coverage: {STOPPED}"
    found = replace(
        coverage,
        state=CoverageState.MISSING,
        reason=reason,
        metrics=None,
        thresholds=(),
        scope=None,
    )
    return evidence.marked(given, found.judged(evidence.minimums(given, found)))


def each_file(given: Given, base: str) -> dict[str, Record]:
    """Return a record of each test file alone, by its path from a folder."""
    lines = given.options("TESTS_FILES")
    paths = [
        path for line in lines for name in line[:1] for path in given.regular(name)
    ]
    folder = Path(os.path.normpath(given.root / base))
    found = {}
    for path in paths:
        whole = Path(os.path.normpath(given.root / path))
        inside = whole.is_relative_to(folder)
        name = whole.relative_to(folder).as_posix() if inside else given.shown(path)
        found[name] = record(Given({**given.env, "TESTS_FILES": str(path)}))
    return found


def raw_files(given: Given) -> evidence.Found:
    """Return the coverage files of this job, each path written from its workspace.

    Only this job knows its workspace, so a path gets its place here, once, before
    a file is read or leaves for the job that joins the shards.
    """
    if not given.flag("COVERAGE"):
        return evidence.Found()
    found = search.find(given)
    here = Folders(given).workspaces()
    files = tuple((name, relocated(raw, here)) for name, raw in found.files)
    return replace(found, files=files)


def left_out(given: Given, covered: evidence.Found) -> list[str]:
    """Name stale alternatives skipped in favour of a file of this run."""
    tests = evidence.find(given, "TESTS_FILES", *evidence.began(given))
    return [f"{why} and is not used" for why in (*tests.old, *covered.old)]


def named(files: Mapping[str, bytes]) -> tuple[RawFile, ...]:
    """Return files as a record names them, so that nobody passes over one."""
    return tuple(
        RawFile(name=name, sha256=sha256(raw).hexdigest())
        for name, raw in files.items()
    )


def raw_coverage(given: Given, found: evidence.Found) -> dict[str, bytes]:
    """Return the coverage files of a shard, which ``report`` merges.

    Totals of shards overlap, so its record alone is not enough.
    """
    shard = place(given).group is Group.SHARDS and given.flag("COVERAGE")
    if not shard or given.flag("INTERRUPTED"):
        return {}
    return {
        f"{number}-{name.rpartition('/')[2]}": raw
        for number, (name, raw) in enumerate(found.files, 1)
    }


def place(given: Given) -> Leg:
    """Return the place of this job among the jobs of its call."""
    artifact = given.artifact() or None
    if field := given.text("ACTION_KEY"):
        # A matrix of the caller's own: no job of it knows the others.
        value = given.text("ACTION_VALUE")
        return Leg(leg_id=value, key=field, group_name=given.call(), artifact=artifact)
    leg = replace(given.jobs(), artifact=artifact)
    if leg.group is None:
        return leg
    name = "MATRIX_VALUE" if leg.key else "SHARD_INDEX"
    value = given.need(name, "which of the jobs this is")
    keys = given.name("MATRIX_KEY") if leg.key else None
    if keys and "," in keys:
        row = tuple(part.strip() for part in value.split(","))
        value = given.matrix(keys)[0].get(row, value)
    if value not in leg.members:
        raise Misuse(
            f"{name} is {value[:40]!r}, but the jobs are {', '.join(leg.members)}"
        )
    return replace(leg, leg_id=value)


def _named(given: Given, name: str) -> Tool | None:
    """Return a program and its version as the workflow names them."""
    program = given.name(name)
    version = given.name(f"{name}_VERSION")
    return Tool(name=program, version=version) if program else None


def _tool(given: Given, got: Report) -> Tool:
    """Return the test tool; its own file knows the version best."""
    given.need("TOOL", "the test tool, such as pytest")
    tool = _named(given, "TOOL") or Tool(name="")
    if got.tool and got.tool.name.casefold() == tool.name.casefold():
        return replace(tool, version=got.tool.version)
    return tool


def _timing(given: Given, own: Timing | None, written: float | None) -> Timing | None:
    """Return the tool's times, and the runner's clock where the tool has none.

    The end is when the tool wrote its file. Without a file the job stopped before,
    and this command runs next, so it is now. A duration only comes from the tool.
    """
    timing = own or Timing()
    known = given.text("STARTED_AT") != fresh.JOB  # else only the job's own start
    started = fresh.moment_of(given) if known else None
    begun = evidence.moment(started / fresh.SECOND) if started else None
    start = timing.started or begun
    end = timing.finished or evidence.moment(written or time.time())
    if start and instant(end) < instant(start):
        start, end = timing.started, timing.finished or ""
    return replace(timing, started=start, finished=end or None)


def _failed_step(
    given: Given, exit_code: int | None, tests: Tests
) -> FailedStep | None:
    """Return the first step that failed, from what GitHub says about each.

    The step of the tests is told by the exit code of the tool when there is one, or
    explained by the tests that failed in it.
    """
    counts = tests.counts
    explained = tests.state is TestsState.COUNTED and bool(
        tests.errors or (counts and counts.failed)
    )
    for phase, name, outcome in evidence.steps(given):
        told = phase is Phase.TESTS and (exit_code is not None or explained)
        if outcome == "failure" and not told:
            return FailedStep(name=bounded(name, SHORT)[0], phase=phase)
    return None


def _artifacts(
    given: Given, tests: evidence.Found, coverage: evidence.Found
) -> tuple[Artifact, ...]:
    """Return the files of the run: those that were read and the uploaded ones."""
    local = [
        Artifact(kind=kind, path=path)
        for kind, found in (("report", tests), ("coverage", coverage))
        for path, _ in found.files[:50]
    ]
    return (*local, *_uploaded(given))


def _uploaded(given: Given) -> tuple[Artifact, ...]:
    """Return the uploads the workflow names; one without an address was not made."""
    rows = given.columns("ARTIFACTS", "'kind | name | artifact-url'")
    return tuple(Artifact(kind=k, name=n or None, url=url) for k, n, url in rows if url)


def with_merged(given: Given, joined: Record) -> Record:
    """Return the record of joined shards with the merged uploads of this job.

    A merged file has all that the shards' files of its kind have, so it takes their
    place in the report. They stay where they are, in the workflow run.
    """
    merged = _uploaded(given)
    kinds = {one.kind for one in merged}
    kept = [one for one in joined.artifacts if not one.url or one.kind not in kinds]
    return replace(joined, artifacts=(*kept, *merged))


def _exit_codes(given: int | None, own: int | None) -> tuple[Disagreement, ...]:
    """Record it when the tool's file has another exit code than its process."""
    if given is None or own is None or given == own:
        return ()
    claims = (
        Claim(source="the process", value=str(given)),
        Claim(source="the test report", value=str(own)),
    )
    return (Disagreement(about="exit_code", claims=claims),)


def _writable(whole: Record, folders: Folders) -> Record:
    """Return the record without the runner's folders, or one that says why not."""
    try:
        clean = folders.clean(whole)
        dumps(clean)
        return clean
    except RecordError as error:
        why = bounded(f"what was read does not fit into a record: {error}")[0]
    tests, coverage = whole.tests, whole.coverage
    if tests.state not in (TestsState.NOT_A_TEST_JOB, TestsState.UNTOLD):
        tests = Tests(state=TestsState.UNREADABLE, reason=why)
    if coverage.state is not CoverageState.NOT_REQUESTED:
        wanted = {item.metric: item.minimum for item in coverage.thresholds}
        coverage = Coverage(state=CoverageState.UNREADABLE, reason=why).judged(wanted)
    bare = replace(whole, tests=tests, coverage=coverage, timing=None, disagreements=())
    try:
        return folders.clean(bare)
    except RecordError as error:
        raise Misuse(f"a value of the workflow does not fit: {error}") from error


def save(path: Path, text: str) -> None:
    """Write a file and the folder it lies in."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")

# SPDX-License-Identifier: MIT
"""``write``: one record from what the test job knows (#2123).

It runs right after the tests, also when they failed, and never changes whether
the job is red: that is ``gate.passes``. The variables it reads are listed in
docs/contract/results-v2-commands.md.
"""

from __future__ import annotations

import time
from dataclasses import replace
from pathlib import Path

from . import evidence, github, limits
from .codec import RecordError, dumps
from .declare import (
    CoverageState,
    FlakyTests,
    Group,
    Phase,
    TestsState,
    bounded,
    instant,
)
from .figures import judge_flaky
from .given import OWN_NAME, Given, Misuse
from .measured import Coverage, Tool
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
from .readers.gather import Report
from .tested import FlakyRule, Tests

MAX_CODE = 2**32 - 1
OUTCOMES = ("success", "failure", "cancelled", "skipped", "")
JOB_STATES = ("success", "failure", "cancelled", "")


def record(given: Given) -> Record:
    """Return the record of this job."""
    leg, run = place(given), github.run(given)
    if given.text("JOB_STATUS") not in JOB_STATES:
        raise Misuse("JOB_STATUS must be the workflow's job.status")
    form = given.pick("TESTS_FORMAT", Format)
    if form is None and not given.flag("COVERAGE"):
        raise Misuse("set TESTS_FORMAT, COVERAGE: true, or both")
    if leg.group is Group.SHARDS and evidence.minimums(
        given, Coverage(state=CoverageState.NOT_REQUESTED)
    ):
        raise Misuse(
            "a shard has only a part of the coverage; "
            "give the thresholds to the job that reports all shards"
        )
    exit_code = given.whole("EXIT_CODE", MAX_CODE)
    found = evidence.find(given, "TESTS_FILES")
    got = Report(tests=Tests(state=TestsState.NOT_A_TEST_JOB))
    if form is not None:
        got = evidence.tests(given, found, form, exit_code)
        got = replace(got, tests=_judged(given, got, form, exit_code))
    coverage, covered = evidence.coverage(given)
    whole = Record(
        schema="results.v2",
        source=Source(
            runner=given.need("RESULTS_RUNNER", "the script that ran the tests"),
            version=given.name("RESULTS_SOURCE_VERSION") or "unknown",
        ),
        tool=_tool(given, got),
        runtime=got.runtime or _named(given, "RUNTIME"),
        package_manager=_named(given, "PACKAGE_MANAGER"),
        run=run,
        leg=leg,
        timing=_timing(given, got.timing, found.written or covered.written),
        exit_code=got.exit_code if exit_code is None else exit_code,
        failed_step=_failed_step(given, exit_code),
        tests=got.tests,
        coverage=coverage,
        artifacts=_artifacts(given),
        disagreements=_exit_codes(exit_code, got.exit_code),
    )
    return _writable(whole)


def _judged(given: Given, got: Report, form: Format, exit_code: int | None) -> Tests:
    """Return the tests with the caller's choice and what their file leaves out."""
    choice = given.pick("FLAKY_TESTS", FlakyTests) or FlakyTests.ALLOW
    flaky = got.tests.counts.flaky if got.tests.counts else None
    rule = FlakyRule(choice=choice, verdict=judge_flaky(choice, flaky))
    code = got.exit_code if exit_code is None else exit_code
    gaps = limits.of(_tool(given, got).name, form, got.tests, code)
    return replace(got.tests, flaky_tests=rule, unreported=gaps)


def place(given: Given) -> Leg:
    """Return the place of this job among the jobs of its call."""
    leg = given.jobs()
    if leg.group is None:
        return leg
    name = "SHARD_INDEX" if leg.group is Group.SHARDS else "MATRIX_VALUE"
    value = given.need(name, "which of the jobs this is")
    if value not in leg.members:
        raise Misuse(
            f"{name} is {value[:40]!r}, but the jobs are {', '.join(leg.members)}"
        )
    return replace(leg, leg_id=value)


def advice(given: Given) -> str:
    """Say what to set when nothing but the name tells this call from another."""
    if given.text("REPORT_CALL_ID"):
        return ""
    return f"Only the name {given.call()!r} tells this call from others. {OWN_NAME}."


def _named(given: Given, name: str) -> Tool | None:
    """Return a program and its version as the workflow names them."""
    program = given.name(name)
    version = given.name(f"{name}_VERSION")
    return Tool(name=program, version=version) if program else None


def _tool(given: Given, got: Report) -> Tool:
    """Return the test tool; its own file knows the version best."""
    given.need("TOOL", "the test tool, such as pytest")
    named = _named(given, "TOOL") or Tool(name="")
    same = got.tool and got.tool.name.casefold() == named.name.casefold()
    return replace(named, version=got.tool.version) if got.tool and same else named


def _timing(given: Given, own: Timing | None, written: float | None) -> Timing | None:
    """Return the tool's times, and the runner's clock where the tool has none.

    The end is when the tool wrote its file. Without a file the job stopped before,
    and this command runs next, so it is now. A duration only comes from the tool.
    """
    timing = own or Timing()
    started = given.whole("STARTED_AT", 10**11)
    start = timing.started or (evidence.moment(started) if started else None)
    end = timing.finished or evidence.moment(written or time.time())
    if start and instant(end) < instant(start):
        start, end = timing.started, timing.finished or ""
    return replace(timing, started=start, finished=end or None)


def _failed_step(given: Given, exit_code: int | None) -> FailedStep | None:
    """Return the first step that failed, from what GitHub says about each.

    The step of the tests is told by the exit code of the tool when there is one.
    """
    rows = given.columns("STEPS", "'before-tests | name of the step | its outcome'")
    failed = None
    for phase, name, outcome in rows:
        if phase not in list(Phase) or outcome not in OUTCOMES or not name:
            raise Misuse(
                f"STEPS: {phase[:20]!r} must be one of {', '.join(Phase)}, "
                f"and {outcome[:20]!r} the step's outcome"
            )
        told = phase == Phase.TESTS and exit_code is not None
        if outcome == "failure" and not told and failed is None:
            failed = FailedStep(name=bounded(name, 200)[0], phase=Phase(phase))
    return failed


def _artifacts(given: Given) -> tuple[Artifact, ...]:
    """Return the files of the run: those in the job and the uploaded ones."""
    local = [
        Artifact(kind=kind, path=path)
        for kind, name in (("report", "TESTS_FILES"), ("coverage", "COVERAGE_FILES"))
        for path in evidence.relative(given, given.files(name))[:50]
    ]
    rows = given.columns("ARTIFACTS", "'kind | name | artifact-url'")
    sent = [Artifact(kind=k, name=n or None, url=url) for k, n, url in rows if url]
    return (*local, *sent)


def _exit_codes(given: int | None, own: int | None) -> tuple[Disagreement, ...]:
    """Record it when the tool's file has another exit code than its process."""
    if given is None or own is None or given == own:
        return ()
    claims = (
        Claim(source="the process", value=str(given)),
        Claim(source="the test report", value=str(own)),
    )
    return (Disagreement(about="exit_code", claims=claims),)


def _writable(whole: Record) -> Record:
    """Return the record, or one that says why this one cannot be written."""
    try:
        dumps(whole)
        return whole
    except RecordError as error:
        why = bounded(f"what was read does not fit into a record: {error}")[0]
    tests, coverage = whole.tests, whole.coverage
    if tests.state is not TestsState.NOT_A_TEST_JOB:
        tests = Tests(state=TestsState.UNREADABLE, reason=why)
    if coverage.state is not CoverageState.NOT_REQUESTED:
        wanted = {item.metric: item.minimum for item in coverage.thresholds}
        coverage = Coverage(state=CoverageState.UNREADABLE, reason=why).judged(wanted)
    bare = replace(whole, tests=tests, coverage=coverage, timing=None, disagreements=())
    try:
        dumps(bare)
    except RecordError as error:
        raise Misuse(f"a value of the workflow does not fit: {error}") from error
    return bare


def save(path: Path, text: str) -> None:
    """Write a file and the folder it lies in."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")

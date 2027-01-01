# SPDX-License-Identifier: MIT
"""``report``: the records of all jobs of a call to the text of its comment (#2123).

Which jobs there are, how each ended and where the report is posted comes from the
workflow, never from a record. Which records count is said in ``accepted.py``. A job
without one says that none arrived, and why.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from typing import NamedTuple

from . import adopt, evidence, github, write
from .accepted import Accepted, Arrived, accepted
from .declare import SHORT, CoverageState, Group, OnEmpty, TestsState, bounded
from .given import Given, Misuse
from .measured import Coverage, Tool
from .merge import MergeError, collect, combine
from .model import Leg, Record, Source
from .rows import together as rows_of
from .table import Job
from .tested import Tests
from .view import Entry, Options

RAW = "coverage"
PAGE = "page.sha256"  # the proof that a text is on a page
STAND_IN = Source(runner="report", version="unknown")  # no job wrote such a record
MOST_NAMED = 5


class Found(NamedTuple):
    """The jobs of a report, how all ended, and what is wrong with what arrived."""

    entries: tuple[Entry, ...]
    overall: Job | None
    refused: list[str]
    #: Why these are not as many results as the caller expects, or nothing.
    miscount: str = ""


def note_page(given: Given, folder: Path, text: str) -> None:
    """Leave the proof in a folder that this text is on a page of this attempt."""
    write.save(folder / PAGE, proof(given, text))


def on_page(given: Given, text: str) -> bool:
    """Tell whether it is proven that this very text is on a page of this attempt.

    The proof lies beside an accepted record, whose job wrote the page, or it is that of
    the job that collects a matrix (``PAGE_PROOF``). In every doubt the answer is no: a
    report that stands there twice is a blemish, and one that is missing is a fault.
    """
    wanted = proof(given, text)
    if given.text("PAGE_PROOF") == wanted:
        return True
    folders = []
    if given.text("RESULTS_DIR"):
        known = given.jobs() if given.text("REPORT_CALL") else None
        calls = accepted(given, known).calls
        folders = [folder for call in calls for folder in call.folders.values()]
    most = len(wanted) + 1
    return any(_read(folder / PAGE, most) == wanted.encode() for folder in folders)


def proof(given: Given, text: str) -> str:
    """Return the digest of a text on a page of this attempt of this run."""
    run, attempt = given.text("GITHUB_RUN_ID"), given.text("GITHUB_RUN_ATTEMPT")
    return sha256(f"{run}\n{attempt}\n{text}".encode()).hexdigest()


def _read(path: Path, most: int) -> bytes:
    """Return the start of a file; one that cannot be read has none."""
    try:
        with path.open("rb") as file:
            return file.read(most)
    except OSError:
        return b""


def entries(given: Given) -> Found:
    """Return one entry for each expected job, how all ended, and what was refused.

    A caller of its own does not say which jobs there are. The records do then, or
    they are made from its files or numbers.
    """
    known = bool(given.text("REPORT_CALL"))
    if given.text("JOB_RESULT") == "unknown":
        given = Given({**given.env, "JOB_RESULT": ""})
    if not (known or given.text("RESULTS_DIR")):
        return Found(*adopt.entries(given))
    found = accepted(given, given.jobs() if known else None)
    found.problems |= dict.fromkeys(found.audits, "an audit is no test run")
    said = _arrived(given, found, known)
    if not found.miscount:
        return said
    return said._replace(
        miscount=found.miscount, refused=[*said.refused, found.counted]
    )


def _arrived(given: Given, found: Accepted, known: bool) -> Found:
    """Return the entries of the one call that a report is about."""
    if known:
        tool = Tool(name=given.need("TOOL", "the test tool, such as pytest"))
        return together(given, found.calls[0], found.problems, tool)
    if len(found.calls) > 1:
        names = [repr(call.name) for call in found.calls]
        raise Misuse(
            f"these are records of {len(names)} calls ({', '.join(names[:5])}); narrow "
            "results-artifact-pattern so that it names the artifacts of one"
        )
    if not found.calls:
        refused = _listed(found.problems)
        nothing = _stopped(given) or adopt.nothing(given, _why(refused))
        return Found((Entry(nothing, adopt.ended(given)),), None, refused)
    return together(given, found.calls[0], found.problems)


def together(
    given: Given, call: Arrived, problems: Mapping[str, str], tool: Tool | None = None
) -> Found:
    """Return the entries of the jobs of one call; its workflow names the ``tool``.

    A problem that no missing job explains gets a row of its own.
    """
    if call.jobs is None:
        raise Misuse("a call without jobs")
    jobs, records = call.jobs, call.records
    ended, overall = _ended(given, jobs)
    names = jobs.members or (jobs.leg_id,)
    if call.refused:
        problems = {call.name or "the call": "; ".join(call.refused), **problems}
    refused = _listed(problems)
    nothing = Record(
        schema="results.v2",
        source=STAND_IN,
        tool=tool or Tool(name=call.tool),
        run=github.run(given),
        leg=jobs,
        tests=Tests(state=TestsState.MISSING, reason=_why(refused)),
        coverage=Coverage(state=CoverageState.NOT_REQUESTED),
    )
    whole_call = all(name in records for name in names)
    if jobs.group is Group.SHARDS:
        call.refused = refused
        return Found(
            (_shards(given, call, nothing, overall, tool is None),), overall, refused
        )
    if given.flag("COVERAGE"):
        raise Misuse("only shards have coverage to merge; other jobs judge their own")
    if given.text("SHARD_KEY"):
        names, records, ended = rows_of(given, jobs, records, ended)
        jobs = replace(jobs, leg_id=names[0], members=names)
    stand_in = {
        name: replace(nothing, leg=replace(jobs, leg_id=name))
        for name in names
        if refused and name not in records
    }
    every = {**stand_in, **records}
    rows = tuple(Entry(every.get(name), ended.get(name), name) for name in names)
    if whole_call:
        rows += tuple(
            Entry(
                replace(
                    nothing,
                    leg=Leg(leg_id=bounded(name, SHORT)[0]),
                    tests=replace(nothing.tests, reason=bounded(why)[0]),
                ),
                None,
                name,
            )
            for name, why in problems.items()
        )
    return Found(rows, overall, refused)


def _shards(
    given: Given, call: Arrived, nothing: Record, overall: Job | None, standalone: bool
) -> Entry:
    """Return the one entry of all shards; from here on it is the record of one job."""
    if standalone and any(
        record.coverage.state is not CoverageState.NOT_REQUESTED
        for record in call.records.values()
    ):
        # The caller's thresholds are for all shards together, and no shard knows them.
        why = (
            "These are the records of single shards, and their coverage is judged only "
            f"together. Name the result of the whole run, such as {call.name}-results-*"
        )
        tests = Tests(state=TestsState.UNREADABLE, reason=bounded(why)[0])
        found: Record | None = replace(nothing, tests=tests)
    else:
        found = whole(given, call, nothing)
    if found:
        artifact = given.artifact() or None
        leg = Leg(leg_id=call.name, group_name=call.name, artifact=artifact)
        found = replace(found, leg=leg, tests=_with_reasons(found.tests, call.refused))
        if artifact and found.run and nothing.run:
            # It is a result of this job, also when no shard ran again.
            now = replace(found.run, attempt=nothing.run.attempt)
            found = replace(found, run=now)
    return Entry(found, overall, call.name)


def _with_reasons(tests: Tests, refused: list[str]) -> Tests:
    """Return the tests of all shards as not whole when anything was refused."""
    if not refused:
        return tests
    known = (TestsState.COUNTED, TestsState.NONE_FOUND)
    reason = bounded("; ".join([tests.reason or "", *refused]).lstrip("; "))[0]
    state = TestsState.PARTIAL if tests.state in known else tests.state
    return replace(tests, state=state, reason=reason)


def alone(given: Given) -> list[Record]:
    """Return the record of every single job of a matrix, also of each shard."""
    if not given.text("SHARD_KEY"):
        return []
    jobs = given.jobs()
    records = accepted(given, jobs).calls[0].records
    return [records[name] for name in jobs.members if name in records]


def options(given: Given) -> Options:
    """Return what the caller chose to show."""
    most = given.whole("MAX_FAILED_TESTS", 10**6)
    return Options(
        title=given.text("COMMENT_TITLE"),
        comment_fields=given.env.get("COMMENT_FIELDS", ""),
        comment_extras=given.text("COMMENT_EXTRAS"),
        max_failed_tests=10 if most is None else most,
        report_url=given.text("REPORT_URL"),
        footer=given.text("COMMENT_FOOTER"),
    )


def _ended(given: Given, jobs: Leg) -> tuple[Mapping[str, Job], Job | None]:
    """Return how each job ended, or GitHub's one word for all of them.

    ``JOB_RESULT`` is ``needs.<job>.result``, or an object with a word for each job
    where the workflow knows them.
    """
    text = given.text("JOB_RESULT")
    if not text.startswith("{"):
        return {}, given.pick("JOB_RESULT", Job)
    try:
        words = json.loads(text)
        ended = {name: Job(word) for name, word in words.items()}
    except (ValueError, RecursionError) as error:
        raise Misuse(f"JOB_RESULT: each job needs one of {', '.join(Job)}") from error
    unknown = set(ended) - set(jobs.members or (jobs.leg_id,))
    if unknown or jobs.group is Group.SHARDS:
        raise Misuse("JOB_RESULT may only name the jobs of the matrix")
    return ended, None


def _stopped(given: Given) -> Record | None:
    """Return a record that names and links the job that failed before the tests.

    ``STOPPED_JOB`` is its name and the id of its check run, with ``|`` between them.
    """
    name, _, number = (
        part.strip() for part in given.text("STOPPED_JOB").partition("|")
    )
    if not name:
        return None
    own = Given({**given.env, "JOB_CHECK_RUN_ID": number})
    return adopt.nothing(own, f"The job “{name}” failed, so no test ran")


def _listed(problems: Mapping[str, str]) -> list[str]:
    """Return each problem as one text."""
    return [f"{name}: {why}" for name, why in problems.items()]


def _why(refused: list[str]) -> str:
    """Say why a job has no record that can be used."""
    return bounded(_list(["No usable record of this job arrived", *refused]))[0]


def _list(whys: list[str]) -> str:
    """Return the first reasons and how many more there are."""
    more = len(whys) - MOST_NAMED - 1
    return "; ".join([*whys[: MOST_NAMED + 1], *([f"{more} more"] if more > 0 else [])])


def _merged(given: Given, arrived: Arrived) -> Coverage:
    """Return the coverage of all shards, from the files that came with their records.

    Each record names its files. When they are not exactly those that arrived, there
    is no figure: that of the rest would be of a part.
    """
    if not given.flag("COVERAGE"):
        return Coverage(state=CoverageState.NOT_REQUESTED)
    files, wrong, tools = [], [], set()
    for name, record in arrived.records.items():
        own, gaps = _raw(given, arrived.folders[name] / RAW, record)
        files += own
        wrong += [f"shard {name}: {why}" for why in gaps]
        if record.coverage.tool:
            tools.add(record.coverage.tool.name)
    if len(tools) == 1:
        given = Given({**given.env, "COVERAGE_TOOL": tools.pop()})
    broken = bounded(_list(wrong))[0]
    found = evidence.coverage(given, evidence.Found(tuple(files), broken=broken))
    states = {record.coverage.state for record in arrived.records.values()}
    if not files and not broken and states == {CoverageState.NOTHING_TO_MEASURE}:
        found = Coverage(state=CoverageState.NOTHING_TO_MEASURE)
    else:
        return _scoped(found, files, arrived)
    found = replace(found, on_empty=given.pick("COVERAGE_ON_EMPTY", OnEmpty))
    return evidence.marked(given, found.judged(evidence.minimums(given, found)))


def _scoped(
    found: Coverage, files: list[tuple[str, bytes]], arrived: Arrived
) -> Coverage:
    """Return the coverage of all shards with what none of them measured.

    One shard can run a script that another only names. A shard without tests ran no
    kcov, so it says nothing about any file.
    """
    scopes = [record.coverage.scope for record in arrived.records.values()]
    known = [scope.not_measured for scope in scopes if scope]
    if not known:
        return found
    missing = set(known[0]).intersection(*known[1:])
    return evidence.scoped(
        found, files, tuple(sorted(missing, key=lambda one: one.file))
    )


def _raw(
    given: Given, folder: Path, record: Record
) -> tuple[list[tuple[str, bytes]], list[str]]:
    """Return the coverage files beside a record, and how they differ from its list."""
    wanted = {file.name: file.sha256 for file in record.coverage.raw_files}
    there = {path.name: path for path in folder.glob("*") if path.is_file()}
    files, gaps = [], [f"{name} did not arrive" for name in wanted if name not in there]
    for name, path in sorted(there.items()):
        if name not in wanted:
            gaps.append(f"{name} is not in the record")
            continue
        try:
            raw = path.read_bytes()
        except OSError as error:
            gaps.append(f"{name}: {error.strerror or 'cannot be read'}")
            continue
        if sha256(raw).hexdigest() != wanted[name]:
            gaps.append(f"{name} is not the file the record was made with")
        files.append((given.shown(path), raw))
    if record.coverage.state is CoverageState.MEASURED and not wanted and not gaps:
        gaps.append("the record names no coverage file")
    return files, gaps


def whole(given: Given, arrived: Arrived, nothing: Record) -> Record | None:
    """Return one record of all shards, with the coverage of their merged files."""
    asked = given.flag("COVERAGE")
    if not arrived.records:
        if asked or arrived.refused:
            return replace(nothing, leg=None, coverage=_merged(given, arrived))
        return None
    try:
        jobs = collect(list(arrived.records.values()), expected=nothing.run)
        joined = combine(jobs, _merged(given, arrived) if asked else None)
        found = write.with_merged(given, joined)
    except MergeError as error:
        arrived.refused.append(str(error))
        reason = bounded(f"The shards do not fit together: {error}")[0]
        tests = Tests(state=TestsState.UNREADABLE, reason=reason)
        coverage = (
            Coverage(state=CoverageState.UNREADABLE, reason=reason)
            if asked
            else nothing.coverage
        )
        run = replace(nothing.run, tested_commit=None) if nothing.run else None
        return replace(nothing, run=run, leg=None, tests=tests, coverage=coverage)
    found = replace(found, coverage=evidence.marked(given, found.coverage))
    return found

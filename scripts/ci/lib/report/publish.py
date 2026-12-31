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
STAND_IN = Source(runner="report", version="unknown")  # no job wrote such a record
MOST_NAMED = 5


Found = tuple[tuple[Entry, ...], Job | None, list[str]]


def entries(given: Given) -> Found:
    """Return one entry for each expected job, how all ended, and what was refused.

    A caller of its own does not say which jobs there are. The records do then, or
    they are made from its files or numbers.
    """
    if given.text("REPORT_CALL"):
        found = accepted(given, given.jobs())
        tool = Tool(name=given.need("TOOL", "the test tool, such as pytest"))
        return _together(given, found.calls[0], found.problems, tool)
    if given.text("JOB_RESULT") == "unknown":
        given = Given({**given.env, "JOB_RESULT": ""})
    if not given.text("RESULTS_DIR"):
        return adopt.entries(given)
    found = accepted(given)
    if found.audits:
        found.problems |= dict.fromkeys(found.audits, "an audit is no test run")
    if len(found.calls) > 1:
        names = [repr(call_name(call)) for call in found.calls]
        raise Misuse(
            f"these are records of {len(names)} calls ({', '.join(names[:5])}); narrow "
            "results-artifact-pattern so that it names the artifacts of one"
        )
    if not found.calls:
        refused = _listed(found.problems)
        nothing = adopt.nothing(given, _why(refused))
        return (Entry(nothing, adopt.ended(given)),), None, refused
    (call,) = found.calls
    rows, overall, refused = _together(given, call, found.problems)
    extra = sum(row.name in found.problems for row in rows)
    # What cannot be used has a row already, and may be the one that is missing.
    lost = adopt.lost(given, len(rows) - extra, "results-artifact-pattern")[extra:]
    if lost and overall is None:
        overall = adopt.ended(given)
    rows += tuple(Entry(None, None, f"record {number}") for number in lost)
    return rows, overall, refused


def call_name(call: Arrived) -> str:
    """Return the name of a call without its id."""
    return ((call.jobs and call.jobs.group_name) or "").partition("#")[0]


def judged_calls(
    given: Given,
) -> tuple[list[tuple[tuple[Entry, ...], Job | None]], Accepted]:
    """Return the entries of each call whose records count, and all that was found.

    A pattern of the required check may name the records of several calls; each is
    judged with the jobs its records expect.
    """
    found = accepted(given)
    return [_together(given, call, {})[:2] for call in found.calls], found


def _together(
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
    refused = [*call.refused, *_listed(problems)]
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
    rows: tuple[Entry, ...]
    if jobs.group is Group.SHARDS:
        rows = (_shards(given, call, nothing, overall, standalone=tool is None),)
    else:
        if given.flag("COVERAGE"):
            raise Misuse(
                "only shards have coverage to merge; other jobs judge their own"
            )
        if given.text("SHARD_KEY"):
            names, records, ended = rows_of(given, jobs, records, ended)
            jobs = replace(jobs, leg_id=names[0], members=names)
        stand_in = {
            name: replace(nothing, leg=replace(jobs, leg_id=name))
            for name in names
            if refused and name not in records
        }
        found = {**stand_in, **records}
        rows = tuple(Entry(found.get(name), ended.get(name), name) for name in names)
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
    return rows, overall, refused


def _shards(
    given: Given,
    call: Arrived,
    nothing: Record,
    overall: Job | None,
    *,
    standalone: bool,
) -> Entry:
    """Return the one entry of all shards; from here on it is the record of one job."""
    name = call_name(call)
    own = nothing.leg.group_name if nothing.leg else None
    if standalone and any(
        record.coverage.state is not CoverageState.NOT_REQUESTED
        for record in call.records.values()
    ):
        # The caller's thresholds are for all shards together, and no shard knows them.
        why = (
            "These are the records of single shards, and their coverage is judged only "
            f"together. Name the artifact of the whole run, such as {name}-results-*"
        )
        tests = Tests(state=TestsState.UNREADABLE, reason=bounded(why)[0])
        found: Record | None = replace(nothing, tests=tests)
    else:
        found = whole(given, call, nothing)
    if found:
        key = next((r.leg.call_key for r in call.records.values() if r.leg), None)
        found = replace(found, leg=Leg(leg_id=name, group_name=own, call_key=key))
    return Entry(found, overall, name)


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
        return found
    found = replace(found, on_empty=given.pick("COVERAGE_ON_EMPTY", OnEmpty))
    return evidence.marked(given, found.judged(evidence.minimums(given, found)))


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
    if found.tests.reason and arrived.refused:
        reason = "; ".join([found.tests.reason, *arrived.refused[:MOST_NAMED]])
        found = replace(found, tests=replace(found.tests, reason=bounded(reason)[0]))
    return found

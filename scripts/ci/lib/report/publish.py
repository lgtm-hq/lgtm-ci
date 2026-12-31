# SPDX-License-Identifier: MIT
"""``report``: the records of all jobs of a call to the text of its comment (#2123).

Which jobs there are, how each ended and where the report is posted comes from the
workflow, never from a record. A record that is damaged, of another run or call, or
there twice is not used. Its job then says that no record arrived, and why.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from hashlib import sha256
from pathlib import Path

from . import adopt, evidence, github, rows, write
from .codec import MAX_BYTES, RecordError, loads
from .declare import CoverageState, Group, OnEmpty, TestsState, bounded
from .folders import Folders
from .given import OWN_NAME, Given, Misuse
from .measured import Coverage, Tool
from .merge import MergeError, collect, combine
from .model import Leg, Record, Run, Source
from .table import Job
from .tested import Tests
from .view import Entry, Options

RECORD, RAW = "results.v2.json", "coverage"
STAND_IN = Source(runner="report", version="unknown")  # no job wrote such a record
MOST_NAMED = 5
ELSEWHERE = "it is from another run or commit"


@dataclass
class Arrived:
    """The records that can be used, and why others cannot."""

    records: dict[str, Record] = field(default_factory=dict)
    folders: dict[str, Path] = field(default_factory=dict)
    refused: list[str] = field(default_factory=list)


def entries(given: Given) -> tuple[tuple[Entry, ...], Job | None, list[str]]:
    """Return one entry for each expected job, how all ended, and what was refused.

    A caller of its own does not say which jobs there are. The records do then, or
    they are made from its files or numbers.
    """
    if not given.text("REPORT_CALL"):
        return _others(given)
    folder = given.root / given.need("RESULTS_DIR", "the folder with the records")
    tool = Tool(name=given.need("TOOL", "the test tool, such as pytest"))
    return _together(given, given.jobs(), tool, folder)


def _others(given: Given) -> tuple[tuple[Entry, ...], Job | None, list[str]]:
    """Return the entries of a caller that is no workflow of this library."""
    known = given.text("JOB_RESULT") != "unknown"
    if not known:
        given = Given({**given.env, "JOB_RESULT": ""})
    if not given.text("RESULTS_DIR"):
        return adopt.entries(given)
    folder = given.root / given.text("RESULTS_DIR")
    records, refused = _all(given, folder)
    if not records:
        nothing = adopt.nothing(given, _why(refused))
        return (Entry(nothing, adopt.ended(given)),), None, refused
    jobs, tool = adopt.jobs_of(records), next(iter(records.values())).tool
    found, overall, more = _together(given, jobs, Tool(name=tool.name), folder)
    lost = adopt.lost(given, len(records), "results-artifact-pattern")
    if lost and overall is None:
        overall = adopt.ended(given)
    found += tuple(Entry(None, None, f"record {number}") for number in lost)
    return found, overall, [*refused, *more]


def _all(given: Given, folder: Path) -> tuple[dict[str, Record], list[str]]:
    """Return every record of this run in a folder, and why others are none."""
    run = github.run(given)
    records, refused = {}, []
    for path in sorted(folder.rglob(RECORD)):
        found = _loaded(path, Folders(given))
        if isinstance(found, Record) and found.leg and _here(found, run):
            records[str(path)] = found
        else:
            why = found if isinstance(found, str) else ELSEWHERE
            refused.append(f"{path.relative_to(folder).as_posix()}: {why}")
    return records, refused


def every_call(
    given: Given,
) -> tuple[list[tuple[tuple[Entry, ...], Job | None]], list[str]]:
    """Return the entries of each call whose records lie in ``RESULTS_DIR``.

    A pattern of the required check may name the records of several calls; each is
    judged with the jobs it expects itself.
    """
    folder = given.root / given.need("RESULTS_DIR", "the folder with the records")
    records, refused = _all(given, folder)
    calls: dict[str, dict[str, Record]] = {}
    for path, record in records.items():
        name = (record.leg.group_name if record.leg else None) or ""
        calls.setdefault(name, {})[path] = record
    found = []
    for own in calls.values():
        tool = Tool(name=next(iter(own.values())).tool.name)
        jobs, overall, _ = _together(given, adopt.jobs_of(own), tool, folder)
        found.append((jobs, overall))
    return found, refused


def _together(
    given: Given, jobs: Leg, tool: Tool, folder: Path
) -> tuple[tuple[Entry, ...], Job | None, list[str]]:
    """Return the entries of the jobs that belong together."""
    run = github.run(given)
    ended, overall = _ended(given, jobs)
    arrived = _arrived(folder, jobs, run, Folders(given))
    names = jobs.members or (jobs.leg_id,)
    lost = [name for name in names if name not in arrived.records]
    nothing = Record(
        schema="results.v2",
        source=STAND_IN,
        tool=tool,
        run=run,
        leg=jobs,
        tests=Tests(state=TestsState.MISSING, reason=_why(arrived.refused)),
        coverage=Coverage(state=CoverageState.NOT_REQUESTED),
    )
    if jobs.group is Group.SHARDS:
        whole_run = whole(given, arrived, nothing)
        if whole_run:  # from here on it is the record of one job
            whole_run = replace(
                whole_run,
                leg=Leg(
                    leg_id=given.need("REPORT_CALL", "it"), group_name=given.call()
                ),
            )
        return (
            (Entry(whole_run, overall, given.text("REPORT_CALL")),),
            overall,
            arrived.refused,
        )
    if given.flag("COVERAGE"):
        raise Misuse("only shards have coverage to merge; other jobs judge their own")
    records = arrived.records
    if given.text("SHARD_KEY"):
        names, records = rows.together(given, jobs, records)
        jobs = replace(jobs, leg_id=names[0], members=names)
        lost = [name for name in names if name not in records]
    stand_in = {
        name: replace(nothing, leg=replace(jobs, leg_id=name))
        for name in lost
        if arrived.refused
    }
    found = {**stand_in, **records}
    return (
        tuple(Entry(found.get(name), ended.get(name), name) for name in names),
        overall,
        arrived.refused,
    )


def alone(given: Given) -> list[Record]:
    """Return the record of every single job of a matrix, also of each shard."""
    if not given.text("SHARD_KEY"):
        return []
    jobs, folder = given.jobs(), given.root / given.text("RESULTS_DIR")
    records = _arrived(folder, jobs, github.run(given), Folders(given)).records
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


def _arrived(folder: Path, jobs: Leg, run: Run, folders: Folders) -> Arrived:
    """Read every record in a folder and keep the latest of each expected job."""
    arrived, twice = Arrived(), set()
    for path in sorted(folder.rglob(RECORD)):
        found = _loaded(path, folders)
        wrong = found if isinstance(found, str) else _foreign(found, jobs, run)
        if wrong or isinstance(found, str) or found.leg is None or found.run is None:
            arrived.refused.append(f"{path.relative_to(folder).as_posix()}: {wrong}")
            continue
        name, attempt = found.leg.leg_id, found.run.attempt
        known = arrived.records.get(name)
        before = known.run.attempt if known and known.run else 0
        if attempt == before and found != known:
            twice.add((name, attempt))
        if attempt > before:
            arrived.records[name] = found
            arrived.folders[name] = path.parent
    for name, attempt in sorted(twice):
        latest = arrived.records[name].run
        if latest and latest.attempt == attempt:
            del arrived.records[name]
            arrived.refused.append(
                f"two different records for {name!r} in attempt {attempt}"
            )
    return arrived


def _loaded(path: Path, folders: Folders) -> Record | str:
    """Return a record, or why its file holds none."""
    try:
        if path.stat().st_size > MAX_BYTES:
            return f"the record is larger than {MAX_BYTES} bytes"
        return folders.clean(loads(path.read_bytes()))
    except OSError as error:
        return error.strerror or "it cannot be read"
    except RecordError as error:
        return str(error)


def _here(found: Record, run: Run, *, shards: bool = False) -> bool:
    """Tell whether a record is from this run and these commits.

    In a pull request the tested commit is a merge, so one head can have several.
    """
    # Compare shard commits together after choosing the latest attempts.
    same: tuple[str, ...] = ("id", "server_url", "repository", "head_commit")
    if not shards:
        same += ("tested_commit",)
    own = found.run
    return own is not None and all(
        getattr(own, name) == getattr(run, name) for name in same
    )


def _foreign(found: Record, jobs: Leg, run: Run) -> str:
    """Say why a record is not one of this call, or return an empty text."""
    own, leg = found.run, found.leg
    if own is None or leg is None:
        return "it does not say which job it is from"
    theirs = (leg.group_name or "").partition("#")[0]
    checks = (
        (not _here(found, run, shards=jobs.group is Group.SHARDS), ELSEWHERE),
        (own.attempt > run.attempt, "it is from a later attempt"),
        (
            leg.group_name != jobs.group_name,
            f"it is from another call, named {theirs!r}. {OWN_NAME}",
        ),
        (
            (leg.group, leg.key, leg.members) != (jobs.group, jobs.key, jobs.members),
            "it was written for other jobs than this report expects",
        ),
        (
            leg.leg_id not in (jobs.members or (jobs.leg_id,)),
            f"it is from the job {leg.leg_id!r}, which this report does not expect",
        ),
    )
    return next((why for wrong, why in checks if wrong), "")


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

# SPDX-License-Identifier: MIT
"""Reports for callers whose tests did not run in a workflow of this library (#2123).

They hand over what they have, and one record for each job is made from it:

- records of a job of theirs that called one of our workflows without the comment,
- JUnit files, one artifact for each job,
- numbers, from a tool without any file.

A coverage file or a percentage can come with the last two. Everything after that is
the same as for our own workflows: the same reader, gate and renderer.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import replace
from glob import escape
from itertools import islice
from pathlib import Path

from . import github, write
from .codec import RecordError
from .declare import (
    MAX_COUNT,
    MAX_MEMBERS,
    CoverageState,
    TestsState,
    bounded,
)
from .evidence import minimums
from .given import Given, Misuse
from .measured import Coverage, Metric, Metrics, Tool
from .model import Leg, Record, Source
from .table import Job
from .tested import Counts, Tests
from .view import Entry

OWN = "publish-test-summary"
COVERAGE = "coverage"
MARK = "lgtm-ci-junit-sentinel"
SENTINEL = re.compile(rf"{MARK}-[0-9]{{1,20}}-[0-9]{{1,10}}-[0-9a-f]{{32}}")
MOST_FILES = 1000
NO_RUN = {
    "GITHUB_RUN_ID": "1",
    "GITHUB_RUN_ATTEMPT": "1",
    "GITHUB_SERVER_URL": "https://github.com",
    "GITHUB_REPOSITORY": "no/run",
}
MOST_ENTRIES = 20_000
MOST_LETTERS = 512
NUMBERS = ("PASSED", "FAILED", "TOTAL", "SKIPPED", "XFAILED", "XPASSED")
Found = tuple[tuple[Entry, ...], Job | None, list[str]]


def entries(given: Given) -> Found:
    """Return one entry for each job of a caller without records of ours."""
    folder = given.text("JUNIT_DIR")
    if folder:
        return _junit(given, given.root / folder)
    record = _single(given)
    return (Entry(record, ended(given)),), None, []


def ended(given: Given) -> Job | None:
    """Return how the caller's job ended; "unknown" is no answer."""
    known = given.text("JOB_RESULT") != "unknown"
    return given.pick("JOB_RESULT", Job) if known else None


def jobs_of(records: Mapping[str, Record]) -> Leg:
    """Return the jobs that the records say there are.

    Args:
        records: The records of this run by the path of their file.

    Returns:
        The place of the first job.

    Raises:
        Misuse: When they are from more than one call.
    """
    legs = [record.leg for record in records.values() if record.leg]
    calls = sorted({leg.group_name or "" for leg in legs})
    if len(calls) > 1:
        named = ", ".join(repr(call.partition("#")[0]) for call in calls[:5])
        raise Misuse(
            f"these are records of {len(calls)} calls ({named}); narrow "
            "results-artifact-pattern so that it names the artifacts of one"
        )
    first = legs[0]
    return replace(first, leg_id=(first.members or (first.leg_id,))[0])


def _with(given: Given, **env: str) -> Given:
    """Return what the writer of a record needs, with more of it."""
    own = {
        "REPORT_CALL": OWN,
        "RESULTS_RUNNER": OWN,
        "TOOL": given.text("TOOL") or "tests",
        "STARTED_AT": "1",  # the download is this run's own
        "EXIT_CODE": "",
        "JOB_STATUS": "",
        "STEPS": "",
    }
    return Given({**given.env, **own, **env})


def _junit(given: Given, folder: Path) -> Found:
    """Return one entry for each artifact with JUnit files."""
    pattern = _pattern(given)
    names = _artifacts(folder, given.text("JUNIT_SENTINEL"))
    if not names:
        reason = f"No artifact is called {given.text('JUNIT_ARTIFACT')!r}"
        return (Entry(nothing(given, reason), ended(given)),), None, []
    if len(names) > MAX_MEMBERS:
        raise Misuse(f"junit-artifact names more than {MAX_MEMBERS} artifacts")
    covered = _has_coverage(given)
    missing = lost(given, len(names), "junit-artifact")
    gone = [f"artifact {number}" for number in missing]
    several = len(names) + len(gone) > 1
    members = [*names, *gone, *([COVERAGE] if covered and several else [])]
    job = ended(given)
    found = []
    for name in members:
        if name in gone:
            found.append(Entry(None, None, name))
            continue
        env = {"COVERAGE": str(covered and (not several or name == COVERAGE)).lower()}
        if several:
            env |= {"MATRIX_KEY": "artifact", "MATRIX_VALUE": name}
            env["MATRIX_JSON"] = json.dumps(members)
        if name in names:
            files = _files(folder / name, pattern)
            env |= {"TESTS_FORMAT": "junit", "TESTS_FILES": files}
        record = _measured(given, write.record(_with(given, **env)))
        found.append(Entry(record, None if several else job, name))
    return tuple(found), job if several else None, []


def _artifacts(folder: Path, sentinel: str) -> list[str]:
    """Return the names of the artifacts that were downloaded.

    The action lays a single match down without a folder, and then nobody knows its
    name. So the workflow adds a sentinel, an artifact of its own, and downloads both.
    That of another call in the same run can be among them.
    """
    if sentinel and not SENTINEL.fullmatch(sentinel):
        raise Misuse("JUNIT_SENTINEL is no name that the workflow gives")
    found = sorted(folder.iterdir()) if folder.is_dir() else []
    if sentinel and _holds(folder, found, sentinel):
        return []  # nothing but the sentinel matched, so it has no folder
    loose = [path for path in found if not path.is_dir()]
    if sentinel and (loose or not (folder / sentinel).is_dir()):
        raise Misuse("the download is not one folder for each artifact")
    return [path.name for path in found if path.is_dir() and not _is_sentinel(path)]


def _is_sentinel(folder: Path) -> bool:
    """Tell whether an artifact is a sentinel: its one file holds its own name."""
    named = bool(SENTINEL.fullmatch(folder.name))
    return named and _holds(folder, list(folder.iterdir()), folder.name)


def _holds(folder: Path, files: list[Path], sentinel: str) -> bool:
    """Tell whether a folder holds the one file of a sentinel and nothing else."""
    place = folder / MARK
    alone = files == [place] and place.is_file() and not place.is_symlink()
    return alone and place.read_bytes() == f"{sentinel}\n".encode()


def _pattern(given: Given) -> str:
    """Return the glob of the files in an artifact; it may not lead out of it."""
    pattern = given.text("JUNIT_PATH") or "**/*.xml"
    parts = pattern.split("/")
    if len(pattern) > MOST_LETTERS or {"", ".", ".."} & set(parts):
        raise Misuse(
            "junit-path must be a relative glob without empty parts, '.' and '..'"
        )
    return pattern


def _files(artifact: Path, pattern: str) -> str:
    """Return the files of an artifact, one on each line.

    A link could show a file of the runner, so only files that lie in the artifact
    count. One that leads out has a line that finds nothing: it is no silent gap.
    """
    root = artifact.resolve()
    there = list(islice(artifact.glob(pattern), MOST_ENTRIES + 1))
    if len(there) > MOST_ENTRIES:
        raise Misuse(f"junit-path names more than {MOST_ENTRIES} in {artifact.name}")
    if not there:
        return f"{escape(str(artifact))}/{pattern}"  # the reader says that none matches
    found = [
        path for path in there if path.is_file() and path.resolve().is_relative_to(root)
    ]
    if len(found) > MOST_FILES:
        raise Misuse(f"{artifact.name} has more than {MOST_FILES} files of junit-path")
    out = [path for path in there if path.is_symlink() and path not in found]
    named = sorted(escape(str(path)) for path in found)
    named += [f"{escape(str(path))}/a link that leads out" for path in out]
    return "\n".join(named) or f"{escape(str(artifact))}/a file, and no link or folder"


def lost(given: Given, number: int, name: str) -> range:
    """Return the places of the artifacts the caller expects and that are not there.

    ``number`` is how many the input ``name`` found.
    """
    expected = given.whole("EXPECTED_COUNT", MAX_MEMBERS) or number
    if number > expected:
        raise Misuse(
            f"{name} names {number} artifacts, and results-expected-count "
            f"is {expected}; narrow the one or correct the other"
        )
    return range(number + 1, expected + 1)


def _has_coverage(given: Given) -> bool:
    """Tell whether the caller gave any coverage."""
    return bool(given.text("COVERAGE_FILES") or given.text("COVERAGE_PERCENT"))


def _single(given: Given) -> Record:
    """Return the record of one job from numbers, a coverage file or a percentage."""
    numbers = {name: given.whole(f"TESTS_{name}", MAX_COUNT) for name in NUMBERS}
    asked = _with(given, COVERAGE=str(bool(given.text("COVERAGE_FILES"))).lower())
    if given.text("COVERAGE_FILES"):
        record = write.record(asked)
    else:
        record = nothing(given, "The caller gave no counts and no report")
    record = _measured(given, record)
    if any(value is not None for value in numbers.values()):
        return replace(record, tests=_counted(numbers))
    if _has_coverage(given):
        return replace(record, tests=Tests(state=TestsState.NOT_A_TEST_JOB))
    return replace(record, tests=Tests(state=TestsState.UNTOLD))


def coverage_alone(given: Given) -> Record:
    """Return the record of coverage without tests, for the actions about it.

    Without any coverage a threshold is not met. Without a threshold there is nothing
    to judge then, and that is fine. No record leaves this, so it needs no run and
    works outside GitHub Actions too.
    """
    known = {name: given.text(name) or word for name, word in NO_RUN.items()}
    record = _single(_with(given, **known))
    tests = Tests(state=TestsState.NOT_A_TEST_JOB)
    if _has_coverage(given) and record.coverage.state is not CoverageState.MISSING:
        return replace(record, tests=tests)
    lost = Coverage(state=CoverageState.MISSING, reason="There is no coverage")
    judged = lost.judged(minimums(given, lost))
    if judged.thresholds:
        return replace(record, tests=tests, coverage=judged)
    nothing = Coverage(state=CoverageState.NOT_REQUESTED)
    return replace(record, tests=Tests(state=TestsState.UNTOLD), coverage=nothing)


def _counted(numbers: Mapping[str, int | None]) -> Tests:
    """Return the tests from the caller's numbers.

    What the total has beyond the others ended in another way.
    """
    known = {name: value or 0 for name, value in numbers.items()}
    rest = known.pop("TOTAL") - sum(known.values())
    if numbers["TOTAL"] is not None and rest < 0:
        raise Misuse("tests-total is less than the sum of the other counts")
    counts = Counts(
        passed=known["PASSED"],
        failed=known["FAILED"],
        skipped=known["SKIPPED"],
        expected_failures=known["XFAILED"] or None,
        unexpected_passes=known["XPASSED"] or None,
        other=rest if rest > 0 else None,
    )
    if not counts.total:
        return Tests(state=TestsState.NONE_FOUND)
    return Tests(state=TestsState.COUNTED, counts=counts)


def _measured(given: Given, record: Record) -> Record:
    """Return the record with the caller's percentage where there is no file."""
    percent = given.percent("COVERAGE_PERCENT")
    file = given.text("COVERAGE_FILES")
    leg = record.leg
    among = leg is not None and len(leg.members) > 1 and leg.leg_id != COVERAGE
    if percent is None or file or among:
        return record
    found = Coverage(
        state=CoverageState.MEASURED,
        metrics=Metrics(lines=Metric(percent=percent)),
    )
    return replace(record, coverage=found.judged(minimums(given, found)))


def nothing(given: Given, reason: str) -> Record:
    """Return the record of a job that is known by name alone."""
    tool = Tool(name=given.name("TOOL") or "tests")
    try:
        return Record(
            schema="results.v2",
            source=Source(runner=OWN, version="unknown"),
            tool=tool,
            run=github.run(given),
            leg=Leg(leg_id=OWN, group_name=OWN),
            tests=Tests(state=TestsState.MISSING, reason=bounded(reason)[0]),
            coverage=Coverage(state=CoverageState.NOT_REQUESTED),
        )
    except RecordError as error:
        raise Misuse(str(error)) from error

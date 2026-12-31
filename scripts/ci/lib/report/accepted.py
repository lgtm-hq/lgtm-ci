# SPDX-License-Identifier: MIT
"""Which of the downloaded results count: the one place that decides it (#2123).

A result is an artifact, and its name is its identity: a job that runs again replaces
its own, and nothing is chosen, dropped or replaced here. GitHub takes a second artifact
with a name that is there, so the list of the run says whether two calls share one.
``report``, ``require`` and ``page`` all ask here, and nobody else counts files. The law
is the table "The cases" in docs/contract/results-v2-accepted.md. The order of files
never matters.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import NamedTuple

from . import audit, github
from .codec import MAX_BYTES, RecordError, loads
from .declare import Group
from .folders import Folders
from .given import Given
from .model import Leg, Record, Run

RECORD, AUDIT = "results.v2.json", "results.json"
MOST_NAMED = 10
TWICE = (
    "this run has {} results with this name. If two calls share it, give each a name "
    "of its own in the workflow file, with artifact-prefix or the input that names its "
    "results; if only one call has it, GitHub kept an old result: re-run all jobs"
)
UNLISTED = (
    "the artifacts of this run could not be listed, so nobody knows which there are. "
    "The step that collects them has the reason, mostly a missing 'actions: read'"
)
ELSEWHERE = "it is from another run or commit"
UNEQUAL = (
    "the records of this call do not expect the same jobs. Two calls have its name: "
    "give each a name of its own. Or its matrix changed between two attempts: start a "
    "new run"
)


class File(NamedTuple):
    """A record that can be read, and the artifact it came in."""

    artifact: str
    record: Record
    leg: Leg
    folder: Path


@dataclass
class Arrived:
    """The records of one call by job, and what is wrong with them together."""

    jobs: Leg | None = None
    #: What people know it by.
    name: str = ""
    tool: str = ""
    records: dict[str, Record] = field(default_factory=dict)
    folders: dict[str, Path] = field(default_factory=dict)
    refused: list[str] = field(default_factory=list)


@dataclass
class Accepted:
    """Everything a download holds. Each problem makes the result red."""

    calls: list[Arrived] = field(default_factory=list)
    problems: dict[str, str] = field(default_factory=dict)
    #: Whether each audit passed, by its file: an artifact can hold several.
    audits: dict[str, bool] = field(default_factory=dict)
    #: The artifacts with a valid result. Each counts once, whatever it holds.
    names: list[str] = field(default_factory=list)
    #: Why this is not the number the caller expects, or nothing.
    miscount: str = ""

    def count(self, wanted: int | None) -> None:
        """Compare the number of results with the one the caller expects."""
        self.names = sorted({*self.names})
        if wanted is not None and wanted != len(self.names):
            results = "result" if wanted == 1 else "results"
            self.miscount = f"{wanted} {results} expected, {len(self.names)} found"

    @property
    def counted(self) -> str:
        """Return the miscount with the names that were found."""
        return f"{self.miscount}: {', '.join(self.names[:MOST_NAMED]) or 'none'}"


def accepted(
    given: Given, own: Leg | None = None, *, together: bool = True
) -> Accepted:
    """Return the results in ``RESULTS_DIR``; every one of them counts.

    Args:
        given: The environment.
        own: The jobs of the only call that is asked for, where the workflow knows
            them. Without it the records say which calls and jobs there are.
        together: Whether the jobs of a caller's own matrix are one call, as in a
            comment. A check judges each of them alone, for none knows the others.
    """
    found = Accepted()
    groups: dict[str, list[File]] = {own.group_name or "": []} if own else {}
    for file in _read(given, found):
        leg = file.leg
        joined = own or leg.group or (together and leg.key)
        name = (leg.group_name or "") if joined else file.artifact
        if own and name not in groups:
            found.problems[file.artifact] = f"it is from another call, named {name!r}"
            continue
        groups.setdefault(name, []).append(file)
    found.calls = [_call(name, files, own) for name, files in sorted(groups.items())]
    found.count(given.whole("EXPECTED_COUNT", 10**6))
    return found


def _read(given: Given, found: Accepted) -> list[File]:
    """Read every artifact on its own; one that holds no result is a problem."""
    folder = given.root / given.need("RESULTS_DIR", "the folder with the records")
    files: list[File] = []
    for artifact in _artifacts(given, folder, found):
        name = artifact.name
        audits, paths = sorted(artifact.rglob(AUDIT)), sorted(artifact.rglob(RECORD))
        if not paths and not audits:
            found.problems[name] = "it holds no test record"
        for path in audits:
            passed, place = audit.passed(path), path.relative_to(folder).as_posix()
            if isinstance(passed, str):
                found.problems[place] = passed
            else:
                found.audits[place] = passed
                found.names.append(name)
        for path in paths:
            record = _loaded(path, given)
            if isinstance(record, str):
                found.problems[path.relative_to(folder).as_posix()] = record
            elif wrong := _misplaced(record, name, files):
                found.problems[name] = wrong
            elif record not in [file.record for file in files]:
                leg = record.leg or Leg(leg_id=name)
                files.append(File(name, record, leg, path.parent))
                found.names.append(name)
    return files


def _misplaced(record: Record, name: str, files: Sequence[File]) -> str:
    """Say why a record cannot be the result of this artifact, or nothing."""
    meant = record.leg.artifact if record.leg else None
    if meant and name != meant:
        return f"its record was written for {meant!r}"
    others = [file.artifact for file in files if file.record == record]
    return f"it holds the same record as {others[0]!r}" if {*others} - {name} else ""


def _artifacts(given: Given, folder: Path, found: Accepted) -> list[Path]:
    """Return the folder of each artifact, and say of every other one what is wrong.

    ``RESULTS_LIST`` is what the run has, from GitHub. Without it the folder is one the
    caller filled itself.
    """
    there = sorted(folder.iterdir()) if folder.is_dir() else []
    folders = {path.name: path for path in there if path.is_dir()}
    if not given.text("RESULTS_LIST"):
        return list(folders.values())
    try:
        text = Path(given.text("RESULTS_LIST")).read_text("utf-8")
        listed = Counter(str(one["name"]) for one in json.loads(text))
    except (OSError, ValueError, TypeError, KeyError):
        found.problems["the results"] = UNLISTED
        return []
    for name, times in sorted(listed.items()):
        if times > 1:
            found.problems[name] = TWICE.format(times)
        elif name not in folders:
            found.problems[name] = "it could not be downloaded"
    return [
        folders[one] for one, n in sorted(listed.items()) if n == 1 and one in folders
    ]


def _loaded(path: Path, given: Given) -> Record | str:
    """Return a record of this run, or why its file holds none."""
    try:
        if path.stat().st_size > MAX_BYTES:
            return f"the record is larger than {MAX_BYTES} bytes"
        record = Folders(given).clean(loads(path.read_bytes()))
        return _foreign(record, github.run(given)) or record
    except OSError as error:
        return error.strerror or "it cannot be read"
    except RecordError as error:
        return str(error)


def _foreign(found: Record, run: Run) -> str:
    """Say why a record is not of this run, or return an empty text.

    In a pull request the tested commit is a merge, so one head can have several.
    Those of shards are compared when they are joined.
    """
    own, leg = found.run, found.leg
    if own is None or leg is None:
        return "it does not say which job it is from"
    same: tuple[str, ...] = ("id", "server_url", "repository", "head_commit")
    if leg.group is not Group.SHARDS:
        same += ("tested_commit",)
    if any(getattr(own, name) != getattr(run, name) for name in same):
        return ELSEWHERE
    return "it is from a later attempt" if own.attempt > run.attempt else ""


def _call(name: str, files: Sequence[File], own: Leg | None) -> Arrived:
    """Return the records of a call by job; what contradicts another is said."""
    legs = [file.leg for file in files]
    first = own or min(legs, key=lambda leg: leg.leg_id)
    jobs = {(leg.group, leg.key, leg.members) for leg in [first, *legs]}
    names = {
        leg.leg_id: [f for f in files if f.leg.leg_id == leg.leg_id] for leg in legs
    }
    call = Arrived(name=name, tool=files[0].record.tool.name if files else "")
    if len(jobs) > 1:
        call.refused.append(UNEQUAL)
    if first.group or first.key or {*names} - {first.leg_id}:
        # Of a caller's own matrix nobody but the records says which jobs it has.
        own_jobs = first.members or (first.leg_id,)
        every = [*own_jobs, *sorted({n for *_, m in jobs for n in m} | {*names})]
        members = tuple(dict.fromkeys(every))
        group = first.group or Group.MATRIX
        first = replace(first, leg_id=members[0], group=group, members=members)
    call.jobs = first
    for job, those in sorted(names.items()):
        if len(those) > 1:
            where = " and ".join(sorted(file.artifact for file in those))
            call.refused.append(
                f"two results for the job {job!r}, in {where}. Name the artifacts of "
                "one call only"
            )
            continue
        call.records[job] = those[0].record
        call.folders[job] = those[0].folder
    return call

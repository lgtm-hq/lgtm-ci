# SPDX-License-Identifier: MIT
"""Which of the downloaded results count: the one place that decides it (#2123).

A result is an artifact, and its name is its identity: a job that runs again replaces
its own, and nothing is chosen, dropped or replaced here. ``report``, ``require`` and
``page`` all ask here, and nobody else counts files. The law is the table "The cases"
in docs/contract/results-v2-accepted.md. The order of files never matters.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import NamedTuple

from . import audit, github, mark
from .codec import MAX_BYTES, RecordError, loads
from .declare import Group
from .folders import Folders
from .given import Given
from .model import Leg, Record, Run

RECORD, AUDIT = "results.v2.json", "results.json"
MOST_NAMED = 10
#: A single artifact is downloaded without its name.
ALONE = "the artifact"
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
    audits: dict[str, bool] = field(default_factory=dict)
    #: The name of every result that counts: one for each artifact with a valid one.
    names: list[str] = field(default_factory=list)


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
        single = leg.artifact or (leg.group_name if file.artifact == ALONE else None)
        name = (leg.group_name or "") if joined else single or file.artifact
        if own and name not in groups:
            found.problems[file.artifact] = f"it is from another call, named {name!r}"
            continue
        groups.setdefault(name, []).append(file)
        found.names.append(file.leg.artifact or file.artifact)
    found.calls = [_call(name, files, own) for name, files in sorted(groups.items())]
    wanted = given.whole("EXPECTED_COUNT", 10**6)
    if wanted is not None and wanted != len(found.names):
        those = ", ".join(sorted(found.names)[:MOST_NAMED]) or "none"
        found.problems["results-expected-count"] = (
            f"{wanted} expected, {len(found.names)} found: {those}"
        )
    return found


def _read(given: Given, found: Accepted) -> list[File]:
    """Read every artifact on its own; one that holds no result is a problem."""
    folder = given.root / given.need("RESULTS_DIR", "the folder with the records")
    files: list[File] = []
    for artifact in _artifacts(folder):
        name = ALONE if artifact == folder else artifact.name
        audits, paths = sorted(artifact.rglob(AUDIT)), sorted(artifact.rglob(RECORD))
        if not paths and not audits:
            found.problems[name] = mark.read(artifact) or "it holds no test record"
        for path in audits:
            passed = audit.passed(path)
            if isinstance(passed, str):
                found.problems[path.relative_to(folder).as_posix()] = passed
            else:
                found.audits[name] = passed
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
    return files


def _misplaced(record: Record, name: str, files: Sequence[File]) -> str:
    """Say why a record cannot be the result of this artifact, or nothing."""
    meant = record.leg.artifact if record.leg else None
    if meant and name not in (meant, ALONE):
        return f"its record was written for {meant!r}"
    others = [file.artifact for file in files if file.record == record]
    return f"it holds the same record as {others[0]!r}" if {*others} - {name} else ""


def _artifacts(folder: Path) -> list[Path]:
    """Return the folder of each artifact.

    The download action makes one for each of several artifacts and none for a single
    one, whose files then lie in the download itself and whose name nobody knows.
    """
    there = sorted(folder.iterdir()) if folder.is_dir() else []
    return there if all(path.is_dir() for path in there) else [folder]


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

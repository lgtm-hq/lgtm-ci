# SPDX-License-Identifier: MIT
"""Which of the downloaded results count: the one place that decides it (#2123).

``report``, ``require`` and ``page`` all ask here, and nobody else counts files. The
law is the table "Which results count" in docs/contract/results-v2-accepted.md. The
order of files and folders never matters.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import NamedTuple

from . import github, identity
from .codec import MAX_BYTES, RecordError, loads
from .declare import Group
from .folders import Folders
from .given import OWN_NAME, Given
from .model import Leg, Record, Run

RECORD, AUDIT = "results.v2.json", "results.json"
#: The scripts that still write ``results.v1``. No test run is among them.
AUDITS = ("run-lintro-audit",)
AUDIT_KEYS = {"tool", "status", "counts", "duration_ms", "artifacts", "source"}
ELSEWHERE = "it is from another run or commit"


class File(NamedTuple):
    """A record that can be read, and where it lay."""

    where: str
    record: Record
    leg: Leg
    folder: Path

    @property
    def attempt(self) -> int:
        """Return the attempt in which the job wrote it."""
        return self.record.run.attempt if self.record.run else 0


@dataclass
class Arrived:
    """The records of one call that count, by job, and why others do not."""

    jobs: Leg | None = None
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

    @property
    def number(self) -> int:
        """Return how many different results count."""
        return sum(len(call.records) for call in self.calls) + len(self.audits)


def accepted(given: Given, own: Leg | None = None) -> Accepted:
    """Return the results in ``RESULTS_DIR`` that count.

    Args:
        given: The environment.
        own: The jobs of the only call that is asked for, where the workflow knows
            them. Without it the records say which calls and jobs there are.
    """
    found = Accepted()
    files = _read(given, found)
    if own:
        ours = [file for file in files if file.leg.group_name == own.group_name]
        call = _call(ours, own, found)
        call.refused += [
            f"{file.where}: it is from another call, named {_name(file.leg)!r}. "
            f"{OWN_NAME}"
            for file in files
            if file.leg.group_name != own.group_name
        ]
        found.calls.append(call)
        return found
    calls: dict[tuple[str, str], dict[str, list[File]]] = {}
    for file in files:
        ids = calls.setdefault((_name(file.leg), file.leg.call_key or ""), {})
        ids.setdefault(file.leg.group_name or "", []).append(file)
    for (name, _), ids in sorted(calls.items()):
        for latest in _current(name, ids, found):
            found.calls.append(_call(ids[latest], None, found))
    return found


def _read(given: Given, found: Accepted) -> list[File]:
    """Read every artifact on its own; one that holds no result is a problem."""
    folder = given.root / given.need("RESULTS_DIR", "the folder with the records")
    run, files = github.run(given), dict[str, File]()
    for artifact in _artifacts(folder):
        paths = sorted(artifact.rglob(RECORD))
        audits = [] if paths else sorted(artifact.rglob(AUDIT))
        name = "the artifact" if artifact == folder else artifact.name
        if not paths and not audits:
            found.problems[name] = "it holds no test record"
        for path in audits:
            where = path.relative_to(folder).as_posix()
            if (passed := _audit(path)) is None:
                found.problems[where] = "it is no results document of an audit"
            else:
                found.audits[where] = passed
        for path in paths:
            where = path.relative_to(folder).as_posix()
            record = _loaded(path, Folders(given))
            wrong = record if isinstance(record, str) else _foreign(record, run)
            if wrong or isinstance(record, str) or record.leg is None:
                found.problems[where] = wrong
            elif all(record != file.record for file in files.values()):
                files[where] = File(where, record, record.leg, path.parent)
    return list(files.values())


def _artifacts(folder: Path) -> list[Path]:
    """Return the folder of each artifact.

    The download action makes one for each of several artifacts and none for a single
    one, whose files then lie in the download itself.
    """
    there = sorted(folder.iterdir()) if folder.is_dir() else []
    return there if all(path.is_dir() for path in there) else [folder]


def _audit(path: Path) -> bool | None:
    """Return whether an audit passed; None when the document is not from one."""
    try:
        data = json.loads(path.read_bytes())
        known = data.keys() == AUDIT_KEYS and data["source"]["runner"] in AUDITS
        numbers = data["counts"].values()
    except (OSError, ValueError, LookupError, TypeError, AttributeError):
        return None
    if not known or not all(isinstance(one, int) and one >= 0 for one in numbers):
        return None
    return data["status"] in ("passed", "no-tests") and not data["counts"].get("failed")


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


def _foreign(found: Record, run: Run) -> str:
    """Say why a record is not of this run, or return an empty text.

    In a pull request the tested commit is a merge, so one head can have several.
    Those of shards are compared when they are joined, after the choice of attempts.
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


def _name(leg: Leg) -> str:
    """Return the name of a call without its id."""
    return (leg.group_name or "").partition("#")[0]


def _current(
    name: str, ids: Mapping[str, Sequence[File]], found: Accepted
) -> list[str]:
    """Return the calls that count of those with one name and the same inputs.

    Those that began in the latest attempt replace the earlier ones. When fewer began
    then than before, one of several equal calls ran again, and nobody can tell which.
    """
    births: dict[int, list[str]] = {}
    for own, files in ids.items():
        first = identity.began(own) or min(file.attempt for file in files)
        births.setdefault(first, []).append(own)
    latest = births.pop(max(births))
    if births and len(latest) < max(map(len, births.values())):
        found.problems[f"the calls named {name!r}"] = (
            "they have the same inputs, and not all of them ran again, so nobody can "
            f"tell which one was replaced. Run all jobs again. {OWN_NAME}"
        )
        return sorted(ids)
    return sorted(latest)


def _call(files: Sequence[File], own: Leg | None, found: Accepted) -> Arrived:
    """Return the latest record of each job of a call.

    The jobs a call expects come from all its records together.
    """
    asked = own is not None
    own = own or _jobs(files, found)
    arrived, twice = Arrived(jobs=own), set[tuple[str, int]]()
    arrived.tool = files[0].record.tool.name if files else ""
    for file in sorted(files, key=lambda file: (file.attempt, file.where)):
        name, attempt = file.leg.leg_id, file.attempt
        if asked and (wrong := _misplaced(file.leg, own)):
            arrived.refused.append(f"{file.where}: {wrong}")
            continue
        known = arrived.records.get(name)
        if known and known.run and known.run.attempt == attempt:
            twice.add((name, attempt))
        arrived.records[name] = file.record
        arrived.folders[name] = file.folder
    for name, attempt in sorted(twice):
        latest = arrived.records[name].run
        if latest and latest.attempt == attempt:
            del arrived.records[name]
            why = f"two different records for {name!r} in attempt {attempt}"
            arrived.refused.append(why)
    return arrived


def _jobs(files: Sequence[File], found: Accepted) -> Leg:
    """Return all jobs that the records of a call expect; they must agree."""
    first = min(files, key=lambda file: file.where).leg
    expected = {(file.leg.group, file.leg.key, file.leg.members) for file in files}
    if len(expected) > 1:
        found.problems[f"the call named {_name(first)!r}"] = (
            "its records do not expect the same jobs. Run all jobs again"
        )
    elif first == replace(first, group=None, key=None, members=()):
        return first
    every = [name for *_, names in sorted(expected, key=str) for name in names]
    # Of the caller's own matrix nobody but the records says which jobs it has.
    every += sorted({file.leg.leg_id for file in files})
    members = tuple(dict.fromkeys(every))
    group = first.group or Group.MATRIX
    return replace(first, leg_id=members[0], group=group, members=members)


def _misplaced(leg: Leg, jobs: Leg) -> str:
    """Say why a record fits none of the expected jobs, or return an empty text."""
    if (leg.group, leg.key, leg.members) != (jobs.group, jobs.key, jobs.members):
        return "it was written for other jobs than this report expects"
    if leg.leg_id not in (jobs.members or (jobs.leg_id,)):
        return f"it is from the job {leg.leg_id!r}, which this report does not expect"
    return ""

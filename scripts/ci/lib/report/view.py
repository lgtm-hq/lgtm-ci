# SPDX-License-Identifier: MIT
"""What a report is made from: the jobs, the caller's options and the room (#2123)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from . import merge
from .declare import MAX_MEMBERS, Group
from .markup import NOTHING, Safe, joined, link
from .model import Record, Run
from .results import GREEN, Result, decide, kind_of
from .table import Fact, Job
from .tested import most

SKIPPED = "skipped"
EXTRAS = (SKIPPED,)


@dataclass(frozen=True)
class Entry(Fact):
    """What is known about one job, and its name among several."""

    name: str = ""


@dataclass(frozen=True, kw_only=True)
class Options:
    """What the caller chooses; the names are those of the workflow inputs."""

    title: str = ""
    comment_fields: str = ""
    comment_extras: str = ""
    max_failed_tests: int = 10
    footer: str = ""

    @property
    def extras(self) -> list[str]:
        """Return the words of comment-extras: one per line or between commas."""
        words = self.comment_extras.replace(",", "\n").splitlines()
        return [word.strip().lower() for word in words if word.strip()]


@dataclass(frozen=True)
class Room:
    """How many entries each part may show; less when a comment is too long."""

    listed: Mapping[str, int] = field(default_factory=dict)
    failed: int = 10
    coverage: int = MAX_MEMBERS * 10
    jobs: int = MAX_MEMBERS

    def of(self, part: str) -> int:
        """Return how many entries of a folded list are shown."""
        return self.listed.get(part, most(part))


@dataclass(frozen=True)
class View:
    """The jobs of one report, their result and what the caller chose."""

    entries: tuple[Entry, ...]
    overall: Job | None
    options: Options
    _joined: dict[str, tuple[merge.Joined, ...]] = field(
        default_factory=dict, compare=False, repr=False
    )

    @property
    def records(self) -> list[Record]:
        """Return the records that arrived, in the order of the jobs."""
        return [entry.record for entry in self.entries if entry.record]

    @property
    def alone(self) -> Record | None:
        """Return the record of a job on its own."""
        several = len(self.entries) > 1
        return None if several else self.entries[0].record

    @property
    def several(self) -> bool:
        """Tell whether the report is about several jobs."""
        return len(self.entries) > 1

    @property
    def kind(self) -> str:
        """Return what the jobs are called, such as version."""
        return kind_of(self.records)

    @property
    def run(self) -> Run | None:
        """Return the run; the jobs of a report share it."""
        return next((record.run for record in self.records if record.run), None)

    def joined(self, kind: str) -> tuple[merge.Joined, ...]:
        """Return the named tests of a kind, each once with its jobs."""
        if kind not in self._joined:
            if self.several:
                found = merge.joined(self.records, kind)
            else:
                named = getattr(self.alone.tests, kind) if self.alone else None
                tests = named.tests if named else ()
                found = tuple(merge.Joined(test=test, legs=()) for test in tests)
            self._joined[kind] = found
        return self._joined[kind]

    def result(self) -> Result:
        """Return the result of all jobs together."""
        return decide(self.entries, self.overall)

    def result_of(self, entry: Entry) -> Result:
        """Return the result of one job, in the words it would have alone."""
        # These two words are true of each job, the others of at least one.
        return decide([entry], self.overall if self.overall in GREEN else None)

    def label(self, name: str) -> str:
        """Return a job's name; a version gets the name of its runtime.

        "3.12" of the matrix key ``python-version`` is "Python 3.12", in the
        spelling of the runtime itself. Any other key leaves the name as it is.
        """
        keys = {record.leg.key or "" for record in self.records if record.leg}
        runtimes = {record.runtime.name for record in self.records if record.runtime}
        if self.kind == "version" and len(runtimes) == 1:
            runtime = runtimes.pop()
            first = keys.pop().lower().replace("_", "-").partition("-")[0]
            plain = runtime.lower().removesuffix(".js")
            if first == plain and not name.lower().startswith(plain):
                return f"{runtime} {name}"
        return name

    def link(self, label: str, url: str | None) -> Safe:
        """Return a link to an address of the run."""
        return link(Safe(label), url, self.run.server_url if self.run else None)

    def log(self) -> Safe:
        """Return the link to the job's log, else to the run."""
        job = self.alone.run if self.alone else None
        found = self.link("job log", job.job_url) if job else NOTHING
        return found or self.link("workflow run", self.run.url if self.run else None)

    def job_links(self, record: Record) -> Safe:
        """Return the links of one job among several."""
        found = [self.link("log", record.run.job_url)] if record.run else []
        kinds = [(item.kind.replace("-", " "), item.url) for item in record.artifacts]
        found += [self.link(kind, url) for kind, url in dict.fromkeys(kinds)][:5]
        return joined(found)


def line_up(
    records: Sequence[Record], ended: Mapping[str, Job] | None = None
) -> tuple[Entry, ...]:
    """Return one entry for each expected job, one that did not report included.

    Args:
        records: One record on its own, the merged record of shards
            (``merge.shards``), or the records of a matrix, all attempts.
        ended: How each job ended, by its ``leg_id``, where that is known.

    Returns:
        The jobs in the order of the matrix.

    Raises:
        ValueError: When nothing is known, or shards were not merged.
    """
    ended = ended or {}
    group = records[0].leg.group if records and records[0].leg else None
    if group is Group.SHARDS:
        raise ValueError("merge the shards first (merge.shards)")
    if group is None and len(records) == 1:
        leg = records[0].leg
        name = leg.leg_id if leg else ""
        job = ended.get(name) or (next(iter(ended.values())) if ended else None)
        return (Entry(record=records[0], job=job, name=name),)
    jobs = merge.collect(records) if records else merge.Jobs((), tuple(ended))
    found = {record.leg.leg_id: record for record in jobs.records if record.leg}
    first = jobs.records[0].leg if jobs.records else None
    names = (first.members if first else ()) or (*found, *jobs.missing)
    if not names:
        raise ValueError("no job to report on; pass a record or how a job ended")
    return tuple(
        Entry(record=found.get(name), job=ended.get(name), name=name) for name in names
    )

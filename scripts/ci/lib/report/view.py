# SPDX-License-Identifier: MIT
"""What a report is made from: the jobs, the caller's options and the room (#2123)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from functools import cached_property

from . import merge
from .declare import MAX_MEMBERS, Group
from .markup import NOTHING, Safe, joined, link, middle, rest, shows, visible
from .model import Disagreement, Record, Run
from .results import Brief, Result, among, brief, decide, kind_of
from .table import Fact, Job
from .tested import Test, most

SKIPPED = "skipped"
EXTRAS = (SKIPPED,)
MOST_LINKS = 10
NO_REASON = "The tool gave no reason"
DETAILS = MAX_MEMBERS * 2  # one line for each job, and more
NAME_ROOM = 32  # characters of a job's name that a table has room for


@dataclass(frozen=True)
class Entry(Fact):
    """What is known about one job, and its name among several."""

    name: str = ""


@dataclass(frozen=True, kw_only=True)
class Options:
    """What the caller chooses; the names are those of the workflow inputs.

    ``report_url`` is a report the caller hosts, on any server. ``miscount`` says why
    these are not as many results as the caller expects.
    """

    title: str = ""
    comment_fields: str = ""
    comment_extras: str = ""
    max_failed_tests: int = 10
    report_url: str = ""
    footer: str = ""
    miscount: str = ""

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
    jobs: int = MAX_MEMBERS * 2
    links: int = 3

    def of(self, part: str) -> int:
        """Return how many entries of a folded list are shown."""
        return self.listed.get(part, DETAILS if part == "details" else most(part))


@dataclass(frozen=True)
class Listed:
    """The tests of one kind in all jobs: how many there are and which are named.

    The number comes from what the jobs count, never from the length of a list. The
    jobs of a matrix run the same tests, so their counts are not added: when a job
    names fewer tests than it counts, only the least possible number is known.
    """

    found: tuple[merge.Joined, ...]
    least: int
    unnamed: tuple[tuple[str, int], ...]
    incomplete: bool

    @property
    def exact(self) -> bool:
        """Tell whether every counted test is named."""
        return not self.unnamed and not self.incomplete

    @cached_property
    def by_reason(self) -> list[tuple[str, list[merge.Joined]]]:
        """Return the named tests of each reason, the most frequent reason first."""
        groups: dict[str, list[merge.Joined]] = {}
        for item in self.found:
            test = item.test
            reason = test.reason if isinstance(test, Test) else None
            reason = reason if reason and shows(reason) else NO_REASON
            if "reason" in test.cut:
                reason += "…"
            groups.setdefault(reason, []).append(item)
        return sorted(groups.items(), key=lambda group: -len(group[1]))


@dataclass(frozen=True)
class View:
    """The jobs of one report, their result and what the caller chose."""

    entries: tuple[Entry, ...]
    overall: Job | None = None
    options: Options = field(default_factory=Options)
    repository: str = ""
    _listed: dict[str, Listed] = field(default_factory=dict, compare=False, repr=False)
    _files: dict[int, list[tuple[str, str]]] = field(
        default_factory=dict, compare=False, repr=False
    )

    @cached_property
    def records(self) -> list[Record]:
        """Return the records that arrived, in the order of the jobs."""
        return [entry.record for entry in self.entries if entry.record]

    @property
    def several(self) -> bool:
        """Tell whether the report is about several jobs."""
        return len(self.entries) > 1

    @property
    def alone(self) -> Record | None:
        """Return the record of a job on its own."""
        return None if self.several else self.entries[0].record

    @cached_property
    def kind(self) -> str:
        """Return what the jobs are called, such as version."""
        return kind_of(self.records)

    @cached_property
    def run(self) -> Run | None:
        """Return the run; the jobs of a report share it."""
        return next((record.run for record in self.records if record.run), None)

    @cached_property
    def differing(self) -> list[tuple[Record, Disagreement]]:
        """Return every value two sources of a job do not agree about."""
        return [
            (record, item) for record in self.records for item in record.disagreements
        ]

    def listed(self, kind: str) -> Listed:
        """Return the tests of a kind, or the errors. Every count is made here."""
        if kind not in self._listed:
            found = merge.joined(self.records, kind) if self.several else ()
            counts, unnamed = [0], []
            for record in self.records:
                named = getattr(record.tests, kind)
                tests = named.tests if named else ()
                counts.append(_number(record, kind))
                if counts[-1] > len(tests):
                    name = record.leg.leg_id if record.leg else ""
                    unnamed.append((name, counts[-1] - len(tests)))
                if not self.several:
                    found = tuple(merge.Joined(test=test, legs=()) for test in tests)
            least = max(len(found), *counts)
            incomplete = any(r.tests.lower_bound(kind) for r in self.records)
            self._listed[kind] = Listed(found, least, tuple(unnamed), incomplete)
        return self._listed[kind]

    @cached_property
    def briefs(self) -> dict[str, Brief]:
        """Return the result of each job in the few words of its row."""
        return {entry.name: brief(entry, self.overall) for entry in self.entries}

    @cached_property
    def results(self) -> dict[str, Result]:
        """Return the result of each job, in the words it would have alone."""
        return {entry.name: among(entry, self.overall) for entry in self.entries}

    def result(self) -> Result:
        """Return the result of all jobs together."""
        return decide(self.entries, self.overall, self.options.miscount)

    @cached_property
    def _runtime(self) -> str:
        """Return the runtime whose versions the jobs are, in its own spelling."""
        keys = {record.leg.key or "" for record in self.records if record.leg}
        runtimes = {record.runtime.name for record in self.records if record.runtime}
        if self.kind != "version" or len(runtimes) != 1:
            return ""
        runtime = runtimes.pop()
        first = keys.pop().lower().replace("_", "-").partition("-")[0]
        return runtime if first == runtime.lower().removesuffix(".js") else ""

    @cached_property
    def _labels(self) -> dict[str, str]:
        """Return the name of each job as tables show it; no two are alike."""
        labels: dict[str, str] = {}
        taken: set[str] = set()
        for index, entry in enumerate(self.entries, 1):
            name = visible(self.full(entry.name)) or f"{self.kind} {index}"
            label = short = middle(name, NAME_ROOM)
            again = 1
            while label in taken:
                again += 1
                label = f"{short} ({again})"
            taken.add(label)
            labels[entry.name] = label
        return labels

    def label(self, name: str) -> str:
        """Return a job's name for a table; the details have a long one in full."""
        return self._labels.get(name) or middle(self.full(name), NAME_ROOM)

    def full(self, name: str) -> str:
        """Return a job's name; a version gets the name of its runtime.

        "3.12" of the matrix key ``python-version`` is "Python 3.12", in the
        spelling of the runtime itself. Any other key leaves the name as it is.
        """
        plain = self._runtime.lower().removesuffix(".js")
        if not plain or name.lower().startswith(plain):
            return name
        return f"{self._runtime} {name}"

    def log(self, *, first: bool = False) -> Safe:
        """Return the link to the job's log, else to the run.

        Args:
            first: The link stands at the start of a line, not in a sentence.
        """
        job = self.alone.run if self.alone else None
        if job and job.job_url:
            return link("Job log" if first else "job log", job.job_url, self.repository)
        run = self.run.url if self.run else None
        label = "Workflow run" if first else "workflow run"
        return link(label, run, self.repository)

    def job_links(self, record: Record, number: int) -> Safe:
        """Return the first links of one job among several, its log before all."""
        # An address that is not linked is long; the details show it.
        links = self._links(record)[:number]
        return joined([self._to(*one) for one in links if self._linked(*one)])

    def more_links(self, record: Record, number: int) -> Safe:
        """Return all links of a job when its row does not show them all."""
        every = self._links(record)
        if len(every) <= number and all(self._linked(*one) for one in every):
            return NOTHING
        found = [self._to(*one) for one in every[:MOST_LINKS]]
        return joined([*found, rest(MOST_LINKS, len(every), "file")])

    def _to(self, kind: str, url: str) -> Safe:
        """Return a link to a file of a job, for a table."""
        return link(kind, url, self.repository, cell=True)

    def _linked(self, kind: str, url: str) -> bool:
        """Tell whether an address is linked or only shown."""
        return str(self._to(kind, url)).startswith("[")

    def _links(self, record: Record) -> list[tuple[str, str]]:
        """Return kind and address of the log and of each file, each once."""
        if id(record) not in self._files:
            log = record.run.job_url if record.run else None
            found = {("log", log): None} if log else {}
            for item in record.artifacts:
                if item.url:
                    found[item.kind.replace("-", " "), item.url] = None
            self._files[id(record)] = list(found)
        return self._files[id(record)]


def _number(record: Record, kind: str) -> int:
    """Return how many a job counts, named or not."""
    if kind == "errors":
        return record.tests.errors.number if record.tests.errors else 0
    return getattr(record.tests.counts, kind, None) or 0


def line_up(
    records: Sequence[Record], ended: Mapping[str, Job] | None = None
) -> tuple[Entry, ...]:
    """Return one entry for each job that is known, from a record or from GitHub.

    Args:
        records: One record on its own, the merged record of shards
            (``merge.shards``), or the records of a matrix.
        ended: How each job ended, by its ``leg_id``, where that is known. Each
            name gets its place, also one that no record mentions. A single name
            may be any word when the only record has no ``leg_id``.

    Returns:
        The jobs in the order of the matrix, else in that of ``ended``.

    Raises:
        ValueError: When nothing is known, when shards were not merged, or when
            a record cannot be told from the jobs in ``ended``.
    """
    ended = dict(ended or {})
    if any(record.leg and record.leg.group is Group.SHARDS for record in records):
        raise ValueError("merge the shards first (merge.shards)")
    if len(records) == 1 and records[0].leg is None:
        if len(ended) > 1:
            raise ValueError("a record without a leg_id fits none of several jobs")
        return (Entry(record=records[0], job=next(iter(ended.values()), None)),)
    found, members = {}, []
    if records:
        jobs = merge.collect(records)
        found = {record.leg.leg_id: record for record in jobs.records if record.leg}
        members = [name for r in jobs.records if r.leg for name in r.leg.members]
    names = tuple(dict.fromkeys((*members, *ended, *found)))
    if not names:
        raise ValueError("no job to report on; pass a record or how a job ended")
    return tuple(
        Entry(record=found.get(name), job=ended.get(name), name=name) for name in names
    )

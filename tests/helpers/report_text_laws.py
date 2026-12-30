# SPDX-License-Identifier: MIT
"""The laws of the written report: every count and every job, from the text (#2123).

``report_laws`` proves the headline. Here the whole report is read as a reader
does and compared with the records and with how GitHub shows the jobs. Nothing of
the renderer is used: how many different tests there are is worked out again.
"""

from __future__ import annotations

import html
import re
from collections import Counter
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

import report_build as sample
from report_build import declare, model, tested
from report_laws import (
    AT_LEAST,
    BLUE,
    GREEN,
    PASSES,
    RED,
    STOPS,
    WHERE,
    YELLOW,
    One,
    contradicted,
    facts,
    loud,
    names_of,
    said_alone,
    wrong_alone,
    wrong_among,
)
from report_rules import ALERTS, tables

# How a kind is headed, and whether it is in full view or folded.
HEADINGS = {
    "failed": "### ❌ Failed tests",
    "errors": "### 💥 Errors outside a test",
    "flaky": "<summary>🔁 Tests that passed on a retry",
    "expected_failures": "<summary>☑️ Expected failures",
    "unexpected_passes": "<summary>❗ Tests expected to fail that passed",
    "skipped": "<summary>⏭️ Skipped tests",
}
KINDS = tuple(HEADINGS)
ALWAYS = ("failed", "errors")
CELLS = {"passed": "✅ Passed", "failed": "❌ Failed", "skipped": "⏭️ Skipped"}
# What the row of a job may say of a fact, at most two of them; the strongest leads.
BRIEF = {
    "failed": r"\d+ failed|\d+ errors? outside a test",
    "blocked": "flaky tests block",
    "limit": "coverage too low|coverage not measured",
    "outside": "failed outside the tests",
    "cancelled": "cancelled",
    "timed_out": "timed out",
    "skipped": "skipped",
    "unreadable": "report unreadable",
    "unfinished": "did not finish",
    "no report": "no report",
    "partial": "results incomplete",
    "no figures": "coverage unreadable",
    "no coverage": "no coverage report",
    "no tests": "no tests found",
    "none passed": "no test passed",
    "no code": "no code to measure",
    "retried": r"\d+ on a retry",
    "expected": r"\d+ expected failures?",
    "untold": "no single results",
    "surprising": r"\d+ passed unexpectedly",
    "other": r"\d+ with another outcome",
}
PLAIN = "passed|no test failed|coverage threshold met|coverage measured"
NUMBERED = {
    "on a retry": "flaky",
    "expected failure": "expected_failures",
    "passed unexpectedly": "unexpected_passes",
    "with another outcome": "other",
    "failed": "failed",
    "outside a test": "errors",
}
UNNAMED = re.compile(r"^\*\*Not named in the record:\*\* (.*)$", re.MULTILINE)
STRONGEST = {"❌": "failed", "⚠️": "attention", "✅": "passed", "ℹ️": "note"}


@dataclass
class Told:
    """What the caller hands over: records, the end of each job, one word for all."""

    records: Sequence[Any]
    ended: Mapping[str, str] = field(default_factory=dict)
    overall: str | None = None

    @property
    def names(self) -> list[str]:
        """Return every job anybody knows of."""
        legs = [record.leg for record in self.records if record.leg]
        members = [name for leg in legs for name in leg.members]
        own = [leg.leg_id for leg in legs]
        return list(dict.fromkeys([*members, *self.ended, *own]))

    @property
    def ones(self) -> list[One]:
        """Return the jobs in the terms of the laws of the headline."""
        if len(self.names) < 2:
            word = next(iter(self.ended.values()), self.overall)
            return [One(self.records[0] if self.records else None, word)]
        found = {record.leg.leg_id: record for record in self.records}
        return [One(found.get(name), self.ended.get(name)) for name in self.names]

    @property
    def judged(self) -> list[One]:
        """Return the jobs as GitHub's one word for all of them lets them be seen."""
        if self.overall in PASSES:
            return [One(one.record, one.job or self.overall) for one in self.ones]
        maybe = self.overall in STOPS
        return [One(one.record, one.job, maybe=maybe) for one in self.ones]


def count_of(record: Any, kind: str) -> int:
    """Return how many tests of a kind a job counts."""
    if kind == "errors":
        errors = record.tests.errors
        return len(errors.tests) + errors.omitted if errors else 0
    return getattr(record.tests.counts, kind, None) or 0


def incomplete(record: Any, kind: str) -> bool:
    """Tell which counts cannot be exact even if all known names are present."""
    if record.tests.state == "partial" and kind in ("failed", "flaky", "errors"):
        return True
    return kind == "flaky" and "flaky" in record.tests.unreported


def named_in(record: Any, kind: str) -> list[Any]:
    """Return the tests of a kind a job names."""
    found = getattr(record.tests, kind)
    return list(found.tests) if found else []


def different(records: Sequence[Any], kind: str) -> int:
    """Return how many different tests are named: equal ones of a job count twice."""
    most: Counter[Any] = Counter()
    for index, record in enumerate(records):
        own: Counter[Any] = Counter()
        for test in named_in(record, kind):
            alone = index if {"id", "message", "reason"} & set(test.cut) else None
            own[test.id, test.message, getattr(test, "reason", None), alone] += 1
        most |= own
    return sum(most.values())


def read(markdown: str) -> str:
    """Return a line of Markdown as it reads."""
    plain = markdown.replace("**", "").replace("&#8203;", "")
    return html.unescape(re.sub(r"\\([^\w\s])", r"\1", plain))


def details_of(report: str, label: str) -> str:
    """Return what the details say under a label, in a table or on a line."""
    found = re.findall(
        rf"^(?:\| )?{re.escape(label)} (?:\| )?(.*?)(?: \|)?$", report, re.MULTILINE
    )
    return read(found[0]) if found else ""


def headline(report: str) -> tuple[str, str]:
    """Return the sentence of the box, with what the details add, and its kind."""
    alert, line = re.findall(r"^> \[!(\w+)\]\n> (.*)$", report, re.MULTILINE)[0]
    icon = ALERTS[alert]
    also = details_of(report, "➕ **Also**")
    said = [read(line).removeprefix(icon).strip(), *([also] if also else [])]
    return " · ".join(said), STRONGEST[icon]


LINK = re.compile(r"\[((?:`[^`]*`|[^\[\]`|])+)\]\(([^()\s]*)\)")
# How the line of links and the row of a job name a file, by its kind.
FILES = {
    "report": "Test report",
    "coverage": "Coverage report",
    "files": "Download all files",
}


def addresses(told: Told) -> list[tuple[str, str]]:
    """Return every link a report owes its reader: the label and the address."""
    several, found = len(told.names) > 1, []
    for record in told.records:
        run = record.run
        base = f"{run.server_url}/{run.repository}"
        whole = f"{base}/actions/runs/{run.id}/attempts/{run.attempt}"
        found.append((f"`{run.head_commit[:7]}`", f"{base}/commit/{run.head_commit}"))
        if several:
            found.append(("Workflow run", whole))
        if several and run.job_url:
            found.append(("log", run.job_url))
        if not several:
            found.append(
                ("Job log", run.job_url) if run.job_url else ("Workflow run", whole)
            )
        for item in record.artifacts:
            words = item.kind.replace("-", " ")
            alone = FILES.get(item.kind, words[:1].upper() + words[1:])
            found.append((words if several else alone, item.url))
    return found


def wrong_addresses(told: Told, report: str) -> Iterator[str]:
    """Compare every address in the report with the records, letter by letter."""
    owed = addresses(told)
    # Below a list that was cut stands the same link again, in small letters.
    again = [(label[:1].lower() + label[1:], url) for label, url in owed]
    # Only brackets are written another way, so that they cannot end the link.
    seen = [
        (label, url.replace("%28", "(").replace("%29", ")"))
        for label, url in LINK.findall(report)
    ]
    for label, url in seen:
        if (label, url) not in [*owed, *again]:
            yield f"[{label}]({url}) is in no record"
    for label, url in owed:
        if (label, url) not in seen:
            yield f"[{label}]({url}) is missing"


def wrong_text(told: Told, report: str, *, whole: bool = True) -> Iterator[str]:
    """Return everything the report says wrongly; ``whole`` when nothing was cut."""
    ones, (sentence, box) = told.ones, headline(report)
    if len(ones) == 1:
        yield from wrong_alone(ones[0], sentence, box)
        yield from _wrong_gaps(ones[0], report, whole=whole)
    else:
        yield from wrong_among(ones, told.overall, sentence, box)
        if whole:
            yield from _wrong_box(told, report, sentence, box)
        yield from _wrong_rows(told, report, box, whole=whole)
    for kind in KINDS:
        yield from _wrong_kind(told, report, kind, whole=whole)


def _wrong_rows(told: Told, report: str, box: str, *, whole: bool) -> Iterator[str]:
    """Check that each job has one row with its own counts."""
    found = {record.leg.leg_id: record for record in told.records}
    rows = [
        dict(zip(head, row, strict=True))
        for head, body in tables(report)
        if head[1:2] == ["Result"]
        for row in body
    ]
    seen = [list(row.values())[0].strip("*") for row in rows]
    if sum(head[1:2] == ["Result"] for head, _ in tables(report)) > 1:
        yield "a job stands in a table of its own"
    jobs = dict(zip(told.names, told.judged, strict=True))
    for name, row in zip(seen, rows, strict=True):
        if name in jobs:
            yield from _wrong_words(jobs[name], name, row, report, whole=whole)
        counts = found[name].tests.counts if name in found else None
        for key, label in CELLS.items():
            want = getattr(counts, key, None)
            if want and incomplete(found[name], key):
                want = f"at least {want}"
            if (row.get(label) or None) != (None if want is None else str(want)):
                yield f"{name}: {label} is {row.get(label)}, not {want}"
    if seen != told.names if whole else set(seen) - set(told.names):
        yield f"rows for {seen}, the jobs are {told.names}"
    if len(seen) == len(told.names) and "GitHub shows at least one job" not in report:
        boxes = [STRONGEST[row["Result"].split(" ")[0]] for row in rows]
        if min(boxes, key=list(STRONGEST.values()).index) != box:
            yield f"the box is {box}, the rows are {boxes}"


def _wrong_box(told: Told, report: str, sentence: str, box: str) -> Iterator[str]:
    """Check that the box has four facts, the strongest first; the details have more."""
    line = re.findall(r"^> \*\*.*$", report, re.MULTILINE)[0]
    if len(line.split(" · ")) != min(4, len(sentence.split(" · "))):
        yield f"the box says {line} of {sentence}"
    first = sentence.split(" · ")[0]
    match = WHERE.match(first)
    names = names_of(match["what"].lower()) if match else []
    boxes = {
        YELLOW if found[name] == RED and one.job in PASSES else found[name]
        for one in told.judged
        for name, found in [(name, facts(one)) for name in names]
        if name in found
    }
    if names and box not in boxes:
        yield f"{first!r} is {boxes}, the box is {box}"
    if not names and box in (RED, YELLOW) and not first.startswith(AT_LEAST):
        yield f"{first!r} does not say why the box is {box}"


def _wrong_words(
    one: One, name: str, row: Mapping[str, str], report: str, *, whole: bool
) -> Iterator[str]:
    """Check the few words of a job, and that the report has the rest of its facts."""
    words = read(row["Result"]).partition(" ")[2].split(" · ")
    true, said = facts(one), set()
    if len(words) > 2:
        yield f"{name}: more than two facts in {words}"
    for word in words:
        yield from _wrong_number(one, name, word)
        word = word.removeprefix("at least ")
        fits = [k for k, form in BRIEF.items() if re.fullmatch(form, word, re.I)]
        said |= set(fits)
        github = word.startswith("GitHub: ")
        if github and word != f"GitHub: {contradicted(one)}":
            yield f"{name}: {word}, true is {contradicted(one)}"
        if not (github or re.fullmatch(PLAIN, word, re.I) or set(fits) & set(true)):
            yield f"{name}: {word!r} is none of {sorted(true)}"
    if contradicted(one) and not any(word.startswith("GitHub") for word in words):
        yield f"{name}: GitHub shows it as {contradicted(one)}, the row does not"
    order = [RED, YELLOW, GREEN, BLUE, ""]
    boxes = [box for box in true.values() if box]
    if boxes and not {true.get(k) for k in said} & {min(boxes, key=order.index)}:
        yield f"{name}: {words} leaves out the strongest of {true}"
    # In the full sentence of the details, or in the table of coverage.
    more = details_of(report, f"⚙️ **{name}**")
    said |= said_alone(f"{words[0]} · {more}") | {"met"}
    yield from _wrong_gaps(one, report, whole=whole)
    if re.search(rf"^\| \*\*{name}\*\* \| .*❌ missed", report, re.MULTILINE):
        said.add("limit")
    if whole and set(true) - said - ({"outside"} if "broke" in said else set()):
        yield f"{name}: nowhere said: {sorted(set(true) - said)}"
    step = one.record.failed_step if one.record else None
    if whole and step and f"step “{step.name}”" not in more:
        yield f"{name}: the step is not named"


def _wrong_gaps(one: One, report: str, *, whole: bool) -> Iterator[str]:
    """Check that the details name what the file leaves out and the box does not."""
    more = details_of(report, "🔍 **Not in the file**")
    kinds = set(map(str, one.record.tests.unreported)) if one.record else set()
    beside = loud(one.record) if one.record else set()
    quiet = kinds - beside
    if whole and quiet and "sample does not say" not in more:
        yield f"nowhere said that the file leaves out {sorted(quiet)}"
    if beside and not quiet and more:
        yield f"said beside the result and again in the details: {more}"


def _wrong_number(one: One, name: str, word: str) -> Iterator[str]:
    """Check a number in the row of a job against its count."""
    plain = word.removeprefix("at least ")
    match = re.fullmatch(r"(\d+) (.+?)(?:(?<=failure)s)?", plain)
    if match is None or one.record is None:
        return
    words = re.sub("^errors? ", "", match[2])
    kind = NUMBERED[words]
    if (plain != word) != incomplete(one.record, kind):
        yield f"{name}: wrong lower bound for {kind}"
    if int(match[1]) != count_of(one.record, kind):
        yield f"{name}: {word!r} is not what the job counts"


def _wrong_kind(told: Told, report: str, kind: str, *, whole: bool) -> Iterator[str]:
    """Check the number in the heading of a kind and what is said to be left out."""
    records = told.records
    counts = [count_of(record, kind) for record in records]
    names = [len(named_in(record, kind)) for record in records]
    heading = rf"^{re.escape(HEADINGS[kind])} \((at least )?(\d+)(, [^)]*)?\)"
    found = re.findall(heading, report, re.MULTILINE)
    if len(found) != any(counts):
        # A folded list may give way; the count stays in the table of results.
        if whole or found or kind in ALWAYS:
            yield f"{kind}: {len(found)} headings, {counts} counted, {names} named"
        return
    for least, number, everywhere in found:
        exact = counts == names
        want = max(different(records, kind), *counts)
        bound = any(incomplete(record, kind) for record in records)
        if int(number) != want or bool(least) != (
            bound or (len(told.names) > 1 and not exact)
        ):
            yield f"{kind}: ({least}{number}), true is {want}, all named: {exact}"
        if everywhere and (bound or not exact or len(records) != len(told.names)):
            yield f"{kind}: not known to be everywhere"
        if len(told.names) > 1:
            yield from _wrong_rest(records, report, kind)


def _wrong_rest(records: Sequence[Any], report: str, kind: str) -> Iterator[str]:
    """Check that each job with more tests than names is listed with the number."""
    left = {
        record.leg.leg_id: count_of(record, kind) - len(named_in(record, kind))
        for record in records
    }
    left = {name: number for name, number in left.items() if number}
    part = report.partition(HEADINGS[kind])[2]
    part = re.split(r"^### |^<summary>[🔁☑❗⏭🔎]", part, maxsplit=1, flags=re.M)[0]
    said = re.findall(r"([^,]+?) \((\d+) more\)(?:, )?", "".join(UNNAMED.findall(part)))
    if {name: int(number) for name, number in said} != left and len(left) <= 10:
        yield f"{kind}: not named {said}, true is {left}"


# --- lists of every shape -------------------------------------------------------------
# How many a job counts, and the tests it names; "a!" is "a" with another message.
SHAPES: tuple[tuple[int, str | None], ...] = (
    (0, None),
    (2, "a b"),
    (2, "a a"),
    (2, "a! c"),
    (4, "a"),
    (3, None),
)


def shaped(kind: str, shape: tuple[int, str | None]) -> Any:
    """Return tests of which a job counts so many and names these."""
    number, names = shape
    make = tested.Entry if kind == "errors" else tested.Test
    listed = tuple(
        make(id=name[0], message=f"m{name}") for name in (names or "").split()
    )
    tests = sample.counted(3)
    if kind == "errors":
        found = tested.Errors(tests=listed, omitted=number - len(listed), counted=0)
        return replace(tests, errors=found if number else None)
    tests = replace(tests, counts=replace(tests.counts, **{kind: number}))
    if names is None:
        return tests
    omitted = number - len(listed)
    return replace(tests, **{kind: tested.Named(tests=listed, omitted=omitted)})


def job(name: str, tests: Any, members: tuple[str, ...] = (), **more: Any) -> Any:
    """Return a job of a matrix; without members it is a merged run of shards."""
    group = declare.Group.MATRIX if members else None
    return sample.record(
        tests, leg=model.Leg(leg_id=name, group=group, members=members), **more
    )

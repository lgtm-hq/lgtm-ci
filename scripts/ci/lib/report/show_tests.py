# SPDX-License-Identifier: MIT
"""The tests in a report: the table of results and the named tests (#2123)."""

from __future__ import annotations

import re
from collections.abc import Sequence

from . import figures, merge
from .case import Case, Fact
from .declare import Clock, CoverageState, TestsState, Verdict
from .markup import (
    CENTRE,
    LEFT,
    NOTHING,
    RIGHT,
    Safe,
    block,
    bold,
    cell_code,
    code,
    fold,
    joined,
    rest,
    section,
    shows,
    summary_text,
    tables,
    text,
    unchanged,
)
from .model import Record
from .table import STRENGTH, Box
from .tested import Entry as Named
from .tested import Test
from .view import Entry, Listed, Room, View

ICONS = {Box.FAILED: "❌", Box.ATTENTION: "⚠️", Box.PASSED: "✅", Box.NOTE: "ℹ️"}
COUNTS = {
    "passed": "✅ Passed",
    "failed": "❌ Failed",
    "skipped": "⏭️ Skipped",
    "flaky": "🔁 Passed on a retry",
    "expected_failures": "☑️ Expected failures",
    "unexpected_passes": "❗ Expected to fail, passed",
    "other": "❔ Another outcome",
}
ALWAYS = ("passed", "failed", "skipped")
DURATIONS = {
    None: ("duration", "⏱️ Duration"),
    Clock.WALL_CLOCK: ("duration", "⏱️ Duration"),
    Clock.SUM_OF_TESTS: ("sum", "⏱️ Sum of test times"),
}
FOLDS = {
    "flaky": "🔁 Tests that passed on a retry",
    "expected_failures": "☑️ Expected failures",
    "unexpected_passes": "❗ Tests expected to fail that passed",
}
NAME_LIMIT = 200
REASON_LIMIT = 500
MOST_NAMES = 10
PAGE_WIDTH = 860
_GO_PLACE = re.compile(r"^\s+[^\s:]+\.go:\d+: ")


def results(view: View, room: Room) -> Safe:
    """Return the table of results: one job's counts, or one row for each job."""
    if not view.several:
        record = view.alone
        row = _counts(record, alone=True) if record and counted(record) else {}
        return section("📊 Results", tables(_columns(view, CENTRE), [row]))
    entries = _strongest(view, room.jobs)
    rows = [_row(view, entry, room.links) for entry in entries]
    table = tables(_columns(view, RIGHT), rows, one=True)
    left = rest(len(entries), len(view.entries), view.kind, view.log())
    return section("📊 Results", joined([table, left], "\n\n"))


def counted(record: Record) -> bool:
    """Tell whether there is anything to count; if not, there is no table."""
    errors = record.tests.errors
    return bool(record.tests.counts or (errors and errors.number))


def _columns(view: View, align: str) -> dict[str, tuple[str, str]]:
    """Return the columns of the table of results."""
    return {
        "name": (view.kind.capitalize(), LEFT),
        "result": ("Result", LEFT),
        **{key: (label, align) for key, label in COUNTS.items()},
        "total": ("🧮 Total", align),
        "counted": ("🧮 Counted", align),
        "outside": ("💥 Errors outside a test", align),
        **{key: (label, align) for key, label in DURATIONS.values()},
        "links": ("", LEFT),
    }


def _strongest(view: View, number: int) -> list[Entry]:
    """Return the jobs that fit; those with the strongest box stay the longest."""
    order = sorted(
        view.entries, key=lambda entry: STRENGTH.index(view.results[entry.name].box)
    )
    kept = {entry.name for entry in order[:number]}
    return [entry for entry in view.entries if entry.name in kept]


def _row(view: View, entry: Entry, links: int) -> dict[str, Safe]:
    """Return the row of one job: a few words, its counts and its log."""
    icon = ICONS[view.results[entry.name].box]
    row = {
        "name": bold(text(view.label(entry.name))),
        "result": Safe(f"{icon} {text(view.briefs[entry.name].words)}"),
    }
    if entry.record:
        row |= _counts(entry.record, alone=False)
        row["links"] = view.job_links(entry.record, links)
    return row


def stopped_at(record: Record) -> Safe:
    """Name the step that stopped the job before it had a test report."""
    if not Case(Fact(record)).unfinished:
        return NOTHING
    return Safe(f"stopped at {step_of(record)}")


def step_of(record: Record) -> Safe:
    """Return the step that failed, with its exit code when known."""
    step = record.failed_step
    if step is None:
        return NOTHING
    ending = "" if step.exit_code is None else f", exit code {step.exit_code}"
    return text(f"step “{step.name}”{ending}")


def reasons(record: Record) -> list[tuple[str, Safe]]:
    """Return why the test results or the coverage are missing or not whole.

    The step that stopped a job explains both, so they are not said again.
    """
    known = Case(Fact(record)).unfinished
    found = []
    for name, part, missing in (
        ("Test results", record.tests, TestsState.MISSING),
        ("Coverage", record.coverage, CoverageState.MISSING),
    ):
        if part.reason and not (known and part.state is missing):
            found.append((name, text(part.reason, REASON_LIMIT)))
    return found


def _counts(record: Record, *, alone: bool) -> dict[str, Safe]:
    """Return the cells with the counts and the duration of one job."""
    row: dict[str, Safe] = {}
    counts, errors = record.tests.counts, record.tests.errors
    if counts:
        strong = "failed" if counts.failed else "passed"
        for key in COUNTS:
            count = getattr(counts, key)
            if (key in ALWAYS and count is not None) or (alone and count):
                least = count and record.tests.lower_bound(key)
                cell = Safe(f"at least {count}" if least else str(count))
                row[key] = bold(cell) if alone and count and key == strong else cell
        if alone:
            partial = record.tests.state is TestsState.PARTIAL
            retries = counts.flaky and record.tests.lower_bound("flaky")
            whole = (
                "counted" if partial or retries or counts.skipped is None else "total"
            )
            row[whole] = Safe(str(counts.total))
    if alone and errors and errors.number:
        least = "at least " if record.tests.lower_bound("errors") else ""
        row["outside"] = bold(Safe(f"{least}{errors.number}"))
    timing = record.timing
    if timing and timing.duration_ms is not None:
        key = DURATIONS[timing.measures][0]
        row[key] = Safe(figures.duration(timing.duration_ms))
    return row


def failed(view: View, room: Room) -> Safe:
    """Return the failed tests and the errors outside a test, in full view."""
    parts = []
    for kind, icon, title, noun in (
        ("failed", "❌", "Failed tests", "failed test"),
        ("errors", "💥", "Errors outside a test", "error"),
    ):
        show = _failed_among if view.several else _failed_alone
        parts.append(show(view, kind, f"{icon} {title}", noun, room.failed))
    return joined(parts, "\n\n")


def _failed_alone(view: View, kind: str, title: str, noun: str, most: int) -> Safe:
    """Return each failure of one job with its id, place and message."""
    listed = view.listed(kind)
    kept = listed.found[:most]
    parts = [_failure(index, item.test) for index, item in enumerate(kept, 1)]
    parts += left_out(view, listed, len(kept), noun)
    return section(f"{title} ({how_many(view, listed)})", joined(parts, "\n\n"))


def how_many(view: View, listed: Listed) -> str:
    """Return the number of tests of a kind for a heading, as far as it is known."""
    if listed.incomplete or (view.several and not listed.exact):
        return f"at least {listed.least}"
    return str(listed.least)


def left_out(view: View, listed: Listed, shown: int, noun: str) -> list[Safe]:
    """Say what a list does not show: what was cut, and what no record names."""
    if not view.several:
        return [rest(shown, listed.least, noun, view.log())]
    parts = [rest(shown, len(listed.found), noun)]
    if listed.unnamed:
        names = [
            Safe(f"{text(view.label(name), NAME_LIMIT)} ({left} more)")
            for name, left in listed.unnamed[:MOST_NAMES]
        ]
        few = _few(names, len(listed.unnamed))
        parts.append(Safe(f"**Not named in the record:** {few}"))
    return [*parts, view.log()] if any(parts) else []


def _failure(index: int, test: Named) -> Safe:
    """Return one failure: name and place in the line, id and message below it."""
    name = (test.name if isinstance(test, Test) else None) or test.id
    title = summary_text(name, NAME_LIMIT)
    place = place_of(test)
    parts = [Safe(f"<b>{index}. {title}</b>")]
    if place:
        parts.append(Safe(f"<code>{summary_text(place)}</code>"))
    body = _evidence(test, named=title == test.id and unchanged(test.id))
    return fold(joined(parts), body)


def _evidence(test: Named, *, named: bool = False) -> Safe:
    """Return the id, ready to paste, and what the record has of the error, as written.

    A name in a line may be changed, by us so that it cannot act or by GitHub; this
    id never is. It is left out only when the line shows it exactly as it is.
    """
    parts = [] if named and test.message else [code(test.id)]
    if test.message:
        parts.append(block(test.message))
    if test.cut:
        parts.append(Safe(f"✂️ Not complete here: {text(', '.join(test.cut))}"))
    if test.hidden:
        names = text(", ".join(test.hidden))
        parts.append(Safe(f"🔒 Without the runner's folders here: {names}"))
    return joined(parts, "\n\n")


def _failed_among(view: View, kind: str, title: str, noun: str, most: int) -> Safe:
    """Return each failure once, with the jobs it happened in."""
    listed = view.listed(kind)
    same = same_everywhere(view, listed)
    kept = listed.found[:most]
    evidence = [
        Safe(f"**{index}.** {_evidence(item.test)}")
        for index, item in enumerate(kept, 1)
    ]
    ids = Safe("Test ids and what each error says")
    parts = [
        _table(view, kept, spread=not same, errors=False),
        fold(ids, joined(evidence, "\n\n")),
        *left_out(view, listed, len(kept), noun),
    ]
    where = f", {_all_of(view)}" if same else ""
    heading = f"{title} ({how_many(view, listed)}{where})"
    return section(heading, joined(parts, "\n\n"))


def _few(names: Sequence[Safe], number: int) -> Safe:
    """Return the names that are shown, and how many more there are."""
    left = number - len(names)
    more = [Safe(f"and {left} more")] if left else []
    return joined([*names, *more], ", ")


def folded(view: View, room: Room, kinds: Sequence[str]) -> list[Safe]:
    """Return the lists of tests a reader opens when needed."""
    return [_folded(view, kind, room.of(kind)) for kind in kinds]


def _folded(view: View, kind: str, most: int) -> Safe:
    """Return one folded list with its true number."""
    listed = view.listed(kind)
    if not listed.least or not most:
        return NOTHING
    kept = listed.found[:most]
    spread = view.several and not same_everywhere(view, listed)
    parts = [
        _table(view, kept, spread=spread),
        *left_out(view, listed, len(kept), "test"),
    ]
    title = Safe(f"{FOLDS[kind]} ({how_many(view, listed)})")
    return fold(title, joined(parts, "\n\n"))


def blocks(view: View, kind: str) -> bool:
    """Tell whether tests that passed on a retry fail the run here."""
    rules = [record.tests.flaky_tests for record in view.records]
    return kind == "flaky" and any(r and r.verdict is Verdict.MISSED for r in rules)


def _table(
    view: View, found: Sequence[merge.Joined], *, spread: bool, errors: bool = True
) -> Safe:
    """Return tests as a table; ``spread`` tests are not all in every job."""
    columns = {
        "test": ("Test", LEFT),
        "where": ("Where", LEFT),
        "on": (f"{view.kind.capitalize()}s", LEFT),
        "reason": ("Reason", LEFT),
        "message": ("Error", LEFT),
        "attempts": ("Attempts", RIGHT),
    }
    rows: list[dict[str, Safe]] = []
    names, places = [0], [0]
    for item in found:
        test, place = item.test, place_of(item.test)
        name = (test.name if isinstance(test, Test) and place else None) or ""
        short = bool(name) and len(name) <= NAME_LIMIT and unchanged(name)
        row = {"test": bold(text(name)) if short else cell_code(test.id)}
        names.append(len(name if short else test.id))
        places.append(len(place))
        if place:
            row["where"] = cell_code(place)
        if spread:
            row["on"] = jobs_of(view, item)
        if test.message and errors:
            row["message"] = cell_code(_in_one_line(test.message))
        if isinstance(test, Test) and shows(test.reason):
            row["reason"] = text(test.reason or "")
        if isinstance(test, Test) and test.attempts:
            row["attempts"] = Safe(str(test.attempts))
        rows.append(row)
    others = len({key for row in rows for key in row} - {"test", "where"})
    if not _fits(max(names), max(places), others):
        columns["test"] = ("Test and place", LEFT)
        for row in rows:
            row["test"] = joined([row["test"], row.pop("where", NOTHING)], "<br>")
    return tables(columns, rows)


def _in_one_line(message: str) -> str:
    """Return the line of a message that says the most, as written.

    That is the first one, unless it ends in a colon: then it only introduces the
    next, as Rust's "thread 'x' panicked at src/lib.rs:3:5:" does. Go's place goes.
    """
    lines = [line for line in message.splitlines() if line.strip()] or [message]
    line = next((one for one in lines if not one.rstrip().endswith(":")), lines[0])
    return _GO_PLACE.sub("", line).strip()


def _fits(name: int, place: int, others: int) -> bool:
    """Tell whether a name and its place fit side by side on GitHub's page.

    Neither has a space, so GitHub cannot wrap them and the table would have to be
    scrolled. The page is 860 pixels wide; a letter of a bold name takes about 9,
    one of code 7.3, the edges of two cells 62 and another column at least 110.
    """
    return 9 * name + 7.3 * place + 62 + 110 * others <= PAGE_WIDTH


def jobs_of(view: View, item: merge.Joined) -> Safe:
    """Name the jobs of a test, or say that it is all of them."""
    if everywhere(view, item):
        return Safe(_all_of(view))
    few = item.legs[:MOST_NAMES]
    return _few([text(view.label(leg), NAME_LIMIT) for leg in few], len(item.legs))


def everywhere(view: View, item: merge.Joined) -> bool:
    """Tell whether a test ended this way in every job."""
    return len(item.legs) == len(view.entries)


def same_everywhere(view: View, listed: Listed) -> bool:
    """Tell whether every counted test ended this way in every job.

    One that is cut or not named may belong to one job alone.
    """
    return listed.exact and all(everywhere(view, item) for item in listed.found)


def _all_of(view: View) -> str:
    """Say that something is so in every job."""
    return f"{'in' if view.kind == 'job' else 'on'} every {view.kind}"


def place_of(test: Named) -> str:
    """Return file and line, as an editor opens them."""
    if not test.file:
        return ""
    return f"{test.file}:{test.line}" if test.line else test.file

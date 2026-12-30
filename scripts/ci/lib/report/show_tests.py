# SPDX-License-Identifier: MIT
"""The tests in a report: the table of results and the named tests (#2123)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from . import figures, merge
from .declare import Clock, Verdict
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
    summary_text,
    tables,
    text,
)
from .model import Record
from .table import STRENGTH, Box
from .tested import Entry as Named
from .tested import Test
from .view import Entry, Room, View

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


def results(view: View, room: Room) -> Safe:
    """Return the table of results: one job's counts, or one row for each job."""
    if not view.several:
        record = view.alone
        row = _counts(record, alone=True) if record and counted(record) else {}
        return section("📊 Results", tables(_columns(view, CENTRE), [row]))
    entries = _strongest(view, room.jobs)
    table = tables(_columns(view, RIGHT), [_row(view, entry) for entry in entries])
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
        "outside": ("💥 Errors outside a test", align),
        **{key: (label, align) for key, label in DURATIONS.values()},
        "why": ("Reason", LEFT),
        "links": ("", LEFT),
    }


def _strongest(view: View, number: int) -> list[Entry]:
    """Return the jobs that fit; those with the strongest box stay the longest."""
    order = sorted(
        view.entries, key=lambda entry: STRENGTH.index(view.result_of(entry).box)
    )
    kept = {entry.name for entry in order[:number]}
    return [entry for entry in view.entries if entry.name in kept]


def _row(view: View, entry: Entry) -> dict[str, Safe]:
    """Return the row of one job; its result says what has no column of its own."""
    result = view.result_of(entry)
    row = {
        "name": bold(text(view.label(entry.name), NAME_LIMIT)),
        "result": Safe(f"{ICONS[result.box]} {text(result.headline)}"),
    }
    if entry.record:
        coverage, tests = entry.record.coverage, entry.record.tests
        reasons = [
            text(why, REASON_LIMIT) for why in (tests.reason, coverage.reason) if why
        ]
        row |= _counts(entry.record, alone=False)
        row |= {"why": joined(reasons), "links": view.job_links(entry.record)}
    return row


def _counts(record: Record, *, alone: bool) -> dict[str, Safe]:
    """Return the cells with the counts and the duration of one job."""
    row: dict[str, Safe] = {}
    counts, errors = record.tests.counts, record.tests.errors
    if counts:
        strong = "failed" if counts.failed else "passed"
        for key in COUNTS:
            count = getattr(counts, key)
            if key in ALWAYS or (alone and count):
                cell = Safe(str(count))
                row[key] = bold(cell) if alone and count and key == strong else cell
        if alone:
            row["total"] = Safe(str(counts.total))
    if alone and errors and errors.number:
        row["outside"] = bold(Safe(str(errors.number)))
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
    record = view.alone
    number = number_of(record, kind) if record else 0
    listed = getattr(record.tests, kind) if record else None
    tests: Sequence[Named] = listed.tests[:most] if listed else ()
    parts = [_failure(index, test) for index, test in enumerate(tests, 1)]
    parts.append(rest(len(tests), number, noun, view.log()))
    return section(f"{title} ({number})", joined(parts, "\n\n"))


def _failure(index: int, test: Named) -> Safe:
    """Return one failure: name and place in the line, id and message below it."""
    name = (test.name if isinstance(test, Test) else None) or test.id
    title = summary_text(name, NAME_LIMIT)
    place = place_of(test)
    parts = [Safe(f"<b>{index}. {title}</b>")]
    if place:
        parts.append(Safe(f"<code>{summary_text(place)}</code>"))
    body = _evidence(test, named=title == test.id)
    return fold(joined(parts), body, shown=True)


def _evidence(test: Named, *, named: bool = False) -> Safe:
    """Return the id, ready to paste, and the first line of the error as written.

    A name in a line may be changed so that it cannot act; this id never is. It
    is left out only when the line already has it unchanged.
    """
    parts = [] if named and test.message else [code(test.id)]
    if test.message:
        parts.append(block(test.message))
    if test.cut:
        parts.append(Safe(f"✂️ Not complete here: {text(', '.join(test.cut))}"))
    return joined(parts, "\n\n")


def _failed_among(view: View, kind: str, title: str, noun: str, most: int) -> Safe:
    """Return each failure once, with the jobs it happened in."""
    found = view.joined(kind)
    kept, short = found[:most], _unnamed(view, kind)
    evidence = [
        Safe(f"**{index}.** {_evidence(item.test)}")
        for index, item in enumerate(kept, 1)
    ]
    ids = Safe("Test ids and the first line of each error")
    parts = [
        _table(view, kept, errors=False),
        fold(ids, joined(evidence, "\n\n"), shown=True),
        rest(len(kept), len(found), noun),
        Safe(f"**Not named in the record:** {_few(short)}") if short else NOTHING,
        view.log() if short or len(found) > most else NOTHING,
    ]
    if found:
        same = all(everywhere(view, test) for test in found)
        where = f", {_all_of(view)}" if same and not short else ""
        title += f" ({'at least ' if short else ''}{len(found)}{where})"
    return section(title, joined(parts, "\n\n"))


def _unnamed(view: View, kind: str) -> list[Safe]:
    """Return the jobs whose record counts more than it names, with the number."""
    found = []
    for record in view.records:
        listed = getattr(record.tests, kind)
        left = number_of(record, kind) - (len(listed.tests) if listed else 0)
        if record.leg and left > 0:
            name = text(view.label(record.leg.leg_id), NAME_LIMIT)
            found.append(Safe(f"{name} ({left} more)"))
    return found


def _few(names: Sequence[Safe]) -> Safe:
    """Return up to ten names, and how many more there are."""
    more = [Safe(f"and {len(names) - 10} more")] if len(names) > 10 else []
    return joined([*names[:10], *more], ", ")


def folded(view: View, room: Room, kinds: Sequence[str]) -> list[Safe]:
    """Return the lists of tests a reader opens when needed."""
    return [_folded(view, kind, room.of(kind)) for kind in kinds]


def _folded(view: View, kind: str, most: int) -> Safe:
    """Return one folded list with its true number."""
    found = view.joined(kind)
    number = number_of(view.alone, kind) if view.alone else len(found)
    if not found or not most:
        return NOTHING
    body = joined(
        [
            _table(view, found[:most]),
            rest(min(most, len(found)), number, "test", view.log()),
        ],
        "\n\n",
    )
    return fold(Safe(f"{FOLDS[kind]} ({number})"), body, shown=blocks(view, kind))


def blocks(view: View, kind: str) -> bool:
    """Tell whether tests that passed on a retry fail the run here."""
    rules = [record.tests.flaky_tests for record in view.records]
    return kind == "flaky" and any(r and r.verdict is Verdict.MISSED for r in rules)


def _table(view: View, found: Sequence[merge.Joined], *, errors: bool = True) -> Safe:
    """Return tests as a table, with the jobs when they are not in all of them."""
    columns: Mapping[str, tuple[str, str]] = {
        "test": ("Test", LEFT),
        "where": ("Where", LEFT),
        "on": (f"{view.kind.capitalize()}s", LEFT),
        "reason": ("Reason", LEFT),
        "message": ("First line of the error", LEFT),
        "attempts": ("Attempts", RIGHT),
    }
    spread = view.several and not all(everywhere(view, test) for test in found)
    rows = []
    for item in found:
        test, place = item.test, place_of(item.test)
        name = test.name if isinstance(test, Test) and place else None
        row = {"test": bold(text(name, NAME_LIMIT)) if name else cell_code(test.id)}
        if place:
            row["where"] = cell_code(place)
        if spread:
            row["on"] = jobs_of(view, item)
        if test.message and errors:
            row["message"] = cell_code(test.message)
        if isinstance(test, Test) and test.reason:
            row["reason"] = text(test.reason)
        if isinstance(test, Test) and test.attempts:
            row["attempts"] = Safe(str(test.attempts))
        rows.append(row)
    return tables(columns, rows)


def jobs_of(view: View, item: merge.Joined) -> Safe:
    """Name the jobs of a test, or say that it is all of them."""
    if everywhere(view, item):
        return Safe(_all_of(view))
    return _few([text(view.label(leg), NAME_LIMIT) for leg in item.legs])


def everywhere(view: View, item: merge.Joined) -> bool:
    """Tell whether a test ended this way in every job."""
    return len(item.legs) == len(view.entries)


def _all_of(view: View) -> str:
    """Say that something is so in every job."""
    return f"{'in' if view.kind == 'job' else 'on'} every {view.kind}"


def number_of(record: Record, kind: str) -> int:
    """Return how many there are, named or not."""
    if kind == "errors":
        return record.tests.errors.number if record.tests.errors else 0
    return getattr(record.tests.counts, kind, None) or 0


def place_of(test: Named) -> str:
    """Return file and line, as an editor opens them."""
    if not test.file:
        return ""
    return f"{test.file}:{test.line}" if test.line else test.file

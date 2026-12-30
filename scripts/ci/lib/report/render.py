# SPDX-License-Identifier: MIT
"""The one renderer: records and the caller's options to Markdown (#2123).

``render`` writes the body of the pull request comment and of the job summary,
the same for both. Every value comes from the records: ``results.decide`` gives
the words of the result and ``figures`` the numbers. What a record does not have
is left out. The poster adds its marker and the history.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace

import comment_sanitize

from .markup import NOTHING, Safe, bold, joined, text, with_icon
from .results import Result
from .show_coverage import coverage
from .show_run import details, headed, links, rare
from .show_skipped import skipped
from .show_tests import ICONS, blocks, failed, folded, results
from .table import Box, Job
from .view import Entry, Options, Room, View

LIMIT = 60_000  # bytes; the budget the publishers keep under GitHub's limit
TITLE_LIMIT = 200
FOOTER_LIMIT = 500
ALERTS = {
    Box.FAILED: "CAUTION",
    Box.ATTENTION: "WARNING",
    Box.PASSED: "TIP",
    Box.NOTE: "NOTE",
}
# What gives way when a report is too long: first what is folded, last the jobs.
STEPS: tuple[tuple[str, str, int], ...] = (
    ("skipped tests", "skipped", 100),
    ("skipped tests", "skipped", 20),
    ("skipped tests", "skipped", 0),
    ("skipped tests", "reasons", 0),
    ("expected failures", "expected_failures", 0),
    ("tests expected to fail that passed", "unexpected_passes", 0),
    ("values that differ between two sources", "differences", 0),
    ("details", "details", 0),
    ("tests that passed on a retry", "flaky", 0),
    ("failed tests", "failed", 5),
    ("failed tests", "failed", 1),
    ("coverage", "coverage", 40),
    ("coverage", "coverage", 0),
    ("failed tests", "failed", 0),
    ("results of single jobs", "jobs", 50),
    ("results of single jobs", "jobs", 10),
    ("results of single jobs", "jobs", 0),
)


def render(
    entries: Sequence[Entry],
    options: Options | None = None,
    overall: Job | None = None,
    limit: int = LIMIT,
) -> str:
    """Return the report as Markdown.

    Args:
        entries: One entry for each expected job, from ``view.line_up``.
        options: What the caller chose to show.
        overall: How all jobs ended together, when only that is known.
        limit: Most bytes the report may have.

    Returns:
        The report, ending in one line break. When it would be longer than
        ``limit`` it is shortened part by part and names what was shortened.

    Raises:
        ValueError: When there is no entry.
    """
    chosen = options or Options()
    view = View(entries=tuple(entries), overall=overall, options=chosen)
    result = view.result()
    room = Room(failed=max(chosen.max_failed_tests, 0))
    parts = _compose(view, result, room)
    shortened: list[str] = []
    for name, part, most in STEPS:
        if _size(_page(parts, shortened, chosen)) <= limit:
            break
        room = _smaller(room, part, most)
        smaller = _compose(view, result, room)
        if smaller != parts and name not in shortened:
            shortened.append(name)
        parts = smaller
    return _page(parts, shortened, chosen)


def history_line(entries: Sequence[Entry], overall: Job | None = None) -> str:
    """Return the result as plain text, for the poster's ``history-summary``."""
    view = View(entries=tuple(entries), overall=overall, options=Options())
    result = view.result()
    return f"{ICONS[result.box]} {result.headline}"


def _smaller(room: Room, part: str, most: int) -> Room:
    """Return less room for one part."""
    if part in ("failed", "coverage", "jobs"):
        return replace(room, **{part: min(getattr(room, part), most)})
    return replace(room, listed={**room.listed, part: most})


def _size(body: str) -> int:
    """Return the size GitHub counts."""
    return len(body.encode("utf-8"))


def _compose(view: View, result: Result, room: Room) -> list[Safe]:
    """Return the parts of the report in their fixed order."""
    kinds = ["flaky", "expected_failures", "unexpected_passes"]
    first = ["flaky"] if blocks(view, "flaky") else []
    measured = [
        results(view, room),
        failed(view, room),
        *folded(view, room, first),
        coverage(view, room),
    ]
    return [
        _title(view),
        _box(result),
        *measured,
        headed(details(view, result), first=not any(measured)),
        links(view),
        *folded(view, room, [kind for kind in kinds if kind not in first]),
        skipped(view, room),
        *rare(view, room),
    ]


def _page(parts: Sequence[Safe], shortened: Sequence[str], options: Options) -> str:
    """Join the parts, the note about what was shortened and the footer."""
    names = ", ".join(shortened)
    note = (
        Safe(f"✂️ **Shortened to fit into a comment:** {names}") if names else NOTHING
    )
    return joined([*parts, note, _footer(options.footer)], "\n\n") + "\n"


def _title(view: View) -> Safe:
    """Return the caller's title; only an icon is added, and only if it has none."""
    title = comment_sanitize.strip_invisible(view.options.title, keep_tabs=False)
    title = " ".join(title.split()) or "Tests"
    return Safe(f"## {text(with_icon(title, '🧪'), TITLE_LIMIT)}")


def _box(result: Result) -> Safe:
    """Return the coloured box; the first part of the result is bold."""
    first, between, others = result.headline.partition(" · ")
    line = bold(Safe(f"{ICONS[result.box]} {text(first)}"))
    said = f"{line}{between}{text(others)}"
    return Safe(f"> [!{ALERTS[result.box]}]\n> {said}")


def _footer(footer: str) -> Safe:
    """Return the caller's last line."""
    line = text(footer.strip(), FOOTER_LIMIT)
    return Safe(f"<sub>{line}</sub>") if line else NOTHING

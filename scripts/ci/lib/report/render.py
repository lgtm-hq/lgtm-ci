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

from .markup import NOTHING, Safe, bold, forget, joined, text, with_icon
from .results import Result, decide
from .show_coverage import coverage
from .show_run import details, headed, links, pairs, rare
from .show_skipped import skipped
from .show_tests import ICONS, blocks, failed, folded, results
from .table import Box, Job
from .view import Entry, Options, Room, View

LIMIT = 60_000  # bytes; the budget the publishers keep under GitHub's limit
TITLE_LIMIT = 200
FOOTER_LIMIT = 500
MOST_SAID = 4  # facts in the box for several jobs
MOST_FAILED = 300  # a comment has no room for more
ALERTS = {
    Box.FAILED: "CAUTION",
    Box.ATTENTION: "WARNING",
    Box.PASSED: "TIP",
    Box.NOTE: "NOTE",
}
# What gives way when a report is too long: first what is folded, last the jobs.
STEPS: tuple[tuple[str, str, int], ...] = (
    ("skipped tests", "skipped", 300),
    ("skipped tests", "skipped", 100),
    ("skipped tests", "skipped", 20),
    ("skipped tests", "skipped", 0),
    ("skipped tests", "reasons", 0),
    ("expected failures", "expected_failures", 0),
    ("tests expected to fail that passed", "unexpected_passes", 0),
    ("values that differ between two sources", "differences", 0),
    ("details", "details", 50),
    ("links to files of single jobs", "links", 1),
    ("tests that passed on a retry", "flaky", 0),
    ("failed tests", "failed", 50),
    ("failed tests", "failed", 5),
    ("failed tests", "failed", 1),
    ("coverage", "coverage", 40),
    ("coverage", "coverage", 0),
    ("failed tests", "failed", 0),
    ("details", "details", 0),
    ("results of single jobs", "jobs", 50),
    ("results of single jobs", "jobs", 25),
    ("results of single jobs", "jobs", 10),
    ("results of single jobs", "jobs", 5),
    ("results of single jobs", "jobs", 0),
)


def render(
    entries: Sequence[Entry],
    options: Options | None = None,
    overall: Job | None = None,
    repository: str = "",
    limit: int = LIMIT,
) -> str:
    """Return the report as Markdown.

    Args:
        entries: One entry for each expected job, from ``view.line_up``.
        options: What the caller chose to show.
        overall: How all jobs ended together, when only that is known.
        repository: The address of the repository the report is posted in, such as
            https://github.com/owner/name. It comes from the environment of the job
            that posts. Addresses of a record are linked only when they lie in it.
        limit: Most bytes the report may have.

    Returns:
        The report, ending in one line break. When it would be longer than
        ``limit`` it is shortened part by part and names what was shortened.

    Raises:
        ValueError: When there is no entry.
    """
    view = View(tuple(entries), overall, options or Options(), repository)
    try:
        return _fitted(view, limit)
    finally:
        forget()


def _fitted(view: View, limit: int) -> str:
    """Return the report, shortened step by step until it fits."""
    options, result = view.options, view.result()
    room = Room(failed=min(max(options.max_failed_tests, 0), MOST_FAILED))
    parts = _compose(view, result, room)
    shortened: list[str] = []
    for name, part, most in STEPS:
        if _size(_page(parts, shortened, options)) <= limit:
            break
        room = _smaller(room, part, most)
        smaller = _compose(view, result, room)
        if smaller != parts and name not in shortened:
            shortened.append(name)
        parts = smaller
    return _page(parts, shortened, options)


def history_line(
    entries: Sequence[Entry], overall: Job | None = None, miscount: str = ""
) -> str:
    """Return the result as plain text, for the poster's ``history-summary``."""
    result = decide(entries, overall, miscount)
    return f"{ICONS[result.box]} {result.headline}"


def plain(title: str, result: str, why: str) -> str:
    """Return the headline alone, for when the report itself could not be written."""
    head = text(" ".join(title.split()) or "Tests", TITLE_LIMIT)
    return f"## {head}\n\n**{text(result)}**\n\nThere is no full report: {text(why)}.\n"


def _smaller(room: Room, part: str, most: int) -> Room:
    """Return less room for one part."""
    if part in ("failed", "coverage", "jobs", "links"):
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
    said = result.headline.split(" · ") if view.several else []
    about = details(view, result)
    single = pairs(about) if len(about) == 1 else NOTHING
    return [
        _title(view),
        _box(result, MOST_SAID if view.several else None),
        *measured,
        NOTHING if single else headed(pairs(about), first=not any(measured)),
        links(view, single),
        *folded(view, room, [kind for kind in kinds if kind not in first]),
        skipped(view, room),
        *rare(view, room, said[MOST_SAID:]),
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


def _box(result: Result, most: int | None) -> Safe:
    """Return the coloured box; the first part of the result is bold.

    For several jobs it holds the first facts; the details have the others.
    """
    first, *others = result.headline.split(" · ")[:most]
    parts = [bold(Safe(f"{ICONS[result.box]} {text(first)}")), *map(text, others)]
    return Safe(f"> [!{ALERTS[result.box]}]\n> {joined(parts)}")


def _footer(footer: str) -> Safe:
    """Return the caller's last line."""
    line = text(footer.strip(), FOOTER_LIMIT)
    return Safe(f"<sub>{line}</sub>") if line else NOTHING

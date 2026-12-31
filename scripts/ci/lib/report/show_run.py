# SPDX-License-Identifier: MIT
"""The run in a report: its details, its links and what is rarely needed (#2123)."""

from __future__ import annotations

import re
from collections.abc import Sequence
from itertools import islice

import comment_fields

from . import figures, limits
from .declare import instant
from .markup import (
    LEFT,
    NOTHING,
    Safe,
    bold,
    cell_code,
    commit_link,
    fold,
    inside,
    joined,
    link,
    outside_link,
    rest,
    section,
    tables,
    text,
    with_icon,
)
from .measured import Tool
from .model import Record
from .names import NAME_LIMIT
from .results import Result
from .show_tests import DURATIONS, counted, reasons, step_of, stopped_at
from .view import EXTRAS, MOST_LINKS, Entry, Room, View

HEADLESS = {"label": ("", LEFT), "value": ("", LEFT)}
STOPPED = ("not-finished", "cancelled", "timed-out")
RUNTIMES = {
    "python": "🐍",
    "rust": "🦀",
    "java": "☕",
    "go": "🐹",
    "ruby": "💎",
    "php": "🐘",
    "swift": "🐦",
}
ARTIFACTS = {
    "report": "🧪 Test report",
    "coverage": "📈 Coverage report",
    "files": "📦 Download all files",
}
#: How our workflows end the name of a file that is from one shard.
SHARD = re.compile(r"-shard-([\w.]+)$")


def details(view: View, result: Result) -> list[tuple[str, Safe]]:
    """Return what is known about the run, the caller's own fields first."""
    rows = [*_fields(view), *_stop(view), *_origin(view)]
    record = view.alone
    timing = record.timing if record else None
    if record and timing and timing.duration_ms is not None and not counted(record):
        # Else it is a column of the results.
        icon, _, label = DURATIONS[timing.measures][1].partition(" ")
        words = Safe(figures.duration(timing.duration_ms))
        rows.append((f"{icon} {bold(Safe(label))}", words))
    if timing and timing.finished:
        label = "Stopped" if result.state in STOPPED else "Finished"
        rows.append((f"🕒 {bold(Safe(label))}", _moment(timing.finished)))
    elif timing and timing.started:
        rows.append((f"🕒 {bold(Safe('Started'))}", _moment(timing.started)))
    return [row for row in rows if row[1]]


def pairs(rows: Sequence[tuple[str, Safe]]) -> Safe:
    """Return labels and values as a table without a heading; one stays a line."""
    if len(rows) == 1:
        return Safe(" ".join(rows[0]))
    return tables(HEADLESS, [{"label": Safe(a), "value": b} for a, b in rows])


def _fields(view: View) -> list[tuple[str, Safe]]:
    """Return the caller's own fields and the notes about lines that are wrong."""
    url = inside(view.run.url if view.run else None, view.repository)
    parsed = comment_fields.parse(view.options.comment_fields)
    rows = []
    for head, body in comment_fields.rows(parsed, url):
        icon = "🌍" if head.casefold() == "environment" else "🏷️"
        mark, _, label = with_icon(head, icon).partition(" ")
        rows.append((f"{mark} {bold(Safe(label))}" if label else head, Safe(body)))
    return rows


def _stop(view: View) -> list[tuple[str, Safe]]:
    """Return what stopped a job on its own, and why results are missing."""
    record = view.alone
    if record is None:
        return []
    rows = [("🛑 **Stopped at**", step_of(record))]
    icons = {"Test results": "🧪", "Coverage": "📈"}
    rows += [(f"{icons[name]} **{name}**", why) for name, why in reasons(record)]
    return rows


def _origin(view: View) -> list[tuple[str, Safe]]:
    """Return the tools that all jobs share, and the commit."""
    names = {name for r in view.records if r.runtime for name in [r.runtime.name]}
    icon = RUNTIMES.get(names.pop().lower(), "⚙️") if len(names) == 1 else "⚙️"
    rows = [(f"{icon} **Runner**", joined(_shared_tools(view)))]
    run = view.run
    if run and run.head_commit:
        rows.append(("🔖 **Commit**", _commit(view, run.head_commit)))
    elif run and run.tested_commit:
        rows.append(("🔖 **Tested commit**", _commit(view, run.tested_commit)))
    return rows


def _commit(view: View, commit: str) -> Safe:
    """Return a commit of the run with its link."""
    url = view.run.commit_url(commit) if view.run else None
    return commit_link(commit, url, view.repository)


def _tools(record: Record) -> list[Safe]:
    """Return the runner, the runtime and the package manager with their versions."""
    found = (record.tool, record.runtime, record.package_manager)
    return [_tool(tool) for tool in found if tool]


def _tool(tool: Tool) -> Safe:
    """Return a tool and its version."""
    return text(" ".join(filter(None, (tool.name, tool.version))))


def _moment(time: str) -> Safe:
    """Return a time in words, cut to the minute."""
    when = instant(time)
    return Safe(f"{when.day} {when:%b %Y, %H:%M} UTC")


def links(view: View, single: Safe = NOTHING) -> Safe:
    """Return the line of links: the log, the reports and the files.

    Args:
        view: The jobs of the report.
        single: The only fact about the run, which needs no table of its own.
    """
    log = view.log(first=True)
    hosted = view.options.report_url.strip()
    found = [
        single,
        Safe(f"📄 {log}") if log else NOTHING,
        Safe(f"🌐 {outside_link('Hosted report', hosted)}") if hosted else NOTHING,
    ]
    files = _files(view.alone) if view.alone else {}
    labels: dict[str, int] = {}
    for (kind, url), name in islice(files.items(), MOST_LINKS):
        icon, _, label = ARTIFACTS.get(
            kind, f"📦 {kind.replace('-', ' ').capitalize()}"
        ).partition(" ")
        again = labels[label] = labels.get(label, 0) + 1
        shard = SHARD.search(name)
        if shard and sum(kind == other for other, _ in files) > 1:
            own = f" (shard {text(shard[1])})"
        else:
            own = f" ({text(name, NAME_LIMIT)})" if name and again > 1 else ""
        found.append(Safe(f"{icon} {link(label, url, view.repository)}{own}"))
    return joined([*found, rest(MOST_LINKS, len(files), "file")])


def _files(record: Record) -> dict[tuple[str, str], str]:
    """Return the name of each file of the run by its kind and address."""
    files: dict[tuple[str, str], str] = {}
    for item in record.artifacts:
        if item.url:
            files.setdefault((item.kind, item.url), item.name or "")
    return files


def rare(view: View, room: Room, more: Sequence[str] = ()) -> list[Safe]:
    """Return what few readers need: details, and where two sources differ.

    Args:
        view: The jobs of the report.
        room: How much may be shown.
        more: What is true of several jobs and found no room in the box.
    """
    most = room.of("details")
    rows = [("➕ **Also**", text(" · ".join(more)))] if more else []
    rows += [*_technical(view), *_limit(view), *_better(view)]
    rows += _unknown_extras(view)
    if view.several and most:
        rows += _jobs(view, room)
    parts = [pairs(rows[:most]), rest(most, len(rows), "line")] if most else []
    return [fold(Safe("🔎 Details"), joined(parts, "\n\n")), _differences(view, room)]


def _jobs(view: View, room: Room) -> list[tuple[str, Safe]]:
    """Return, for each job, everything its row leaves out."""
    shared = _shared_tools(view)
    rows = []
    for entry in view.entries:
        name = text(view.label(entry.name))
        full = view.full(entry.name)
        parts = [NOTHING if full == view.label(entry.name) else cell_code(full)]
        if entry.record:
            # A job called "Python 3.12" says so already.
            tools = _tools(entry.record)
            parts += [tool for tool in tools if tool not in shared and tool != name]
        parts += _story(view, entry)
        if entry.record:
            parts.append(view.more_links(entry.record, room.links))
        rows.append((f"⚙️ {bold(name)}", joined(parts)))
    return [row for row in rows if row[1]]


def _story(view: View, entry: Entry) -> list[Safe]:
    """Return the full result of a job that its row only hints at, and the reasons."""
    parts = []
    if not view.briefs[entry.name].whole:
        parts.append(text(view.results[entry.name].headline))
    if entry.record:
        parts.append(stopped_at(entry.record))
        parts += [Safe(f"{name}: {why}") for name, why in reasons(entry.record)]
    return parts


def _shared_tools(view: View) -> list[Safe]:
    """Return the tools that every job names with the same version."""
    first, *others = [_tools(record) for record in view.records] or [[]]
    return [tool for tool in first if all(tool in one for one in others)]


def _technical(view: View) -> list[tuple[str, Safe]]:
    """Return the facts behind the report that change nothing in it."""
    rows: list[tuple[str, Safe]] = []
    run, record = view.run, view.alone
    commits = {r.run.tested_commit for r in view.records if r.run}
    tested = commits.pop() if len(commits) == 1 else None
    if run and run.head_commit and tested and tested != run.head_commit:
        rows.append(("🔀 **Tested merge commit**", _commit(view, tested)))
    if record is None:
        return rows
    if record.run and record.run.attempt > 1:
        rows.append(("🔄 **Attempt**", Safe(str(record.run.attempt))))
    if record.coverage.tool:
        rows.append(("📈 **Coverage measured with**", _tool(record.coverage.tool)))
    plan = record.tests.plan
    if plan and plan.planned != plan.reported:
        words = f"{plan.planned} announced, {plan.reported} reported"
        rows.append(("🧮 **Tests in the plan**", Safe(words)))
    return rows


def _limit(view: View) -> list[tuple[str, Safe]]:
    """Say which coverage threshold counted when the caller set two for lines."""
    replaced = {
        one.replaces for record in view.records for one in record.coverage.thresholds
    }
    return [
        (
            "📏 **Threshold that counted**",
            Safe(
                "the one for lines, in place of the general one of "
                f"{figures.limit(one)}"
            ),
        )
        for one in sorted(filter(None, replaced))
    ]


def _better(view: View) -> list[tuple[str, Safe]]:
    """Say what the tool's file leaves out, and which source has it.

    What changes how the result is read stands beside the result already.
    """
    gaps = [
        f"{record.tool.name} does not say {limits.said(quiet)}"
        for record in view.records
        if (quiet := limits.quiet(record.tests.unreported, record.exit_code))
    ]
    lines = [
        line
        for record in view.records
        for line in limits.sources(record.tool.name, record.tests.unreported)
    ]
    missing = [("🔍 **Not in the file**", text(gap)) for gap in dict.fromkeys(gaps)]
    return missing + [
        ("🔍 **Better source**", Safe(f"{line[:1].upper()}{line[1:]}"))
        for line in dict.fromkeys(lines)
    ]


def _unknown_extras(view: View) -> list[tuple[str, Safe]]:
    """Say which words of comment-extras mean nothing."""
    return [
        (
            "⚠️ **comment-extras**",
            Safe(f"{cell_code(word)} is not one of: {', '.join(EXTRAS)}"),
        )
        for word in dict.fromkeys(view.options.extras)
        if word not in EXTRAS
    ][:5]


def _differences(view: View, room: Room) -> Safe:
    """Return the values two sources of one run do not agree about."""
    columns = {
        "name": (view.kind.capitalize(), LEFT),
        "about": ("Value", LEFT),
        "source": ("Source", LEFT),
        "says": ("Says", LEFT),
    }
    differing = view.differing
    number = sum(len(item.claims) for _, item in differing)
    every = (
        (record, item, claim) for record, item in differing for claim in item.claims
    )
    most, rows = room.of("differences"), []
    for record, item, claim in islice(every, most):
        row = {
            "about": cell_code(item.about),
            "source": cell_code(claim.source),
            "says": cell_code(claim.value),
        }
        if view.several and record.leg:
            row["name"] = text(view.label(record.leg.leg_id), NAME_LIMIT)
        rows.append(row)
    if not rows:
        return NOTHING
    body = joined([tables(columns, rows), rest(most, number, "line")], "\n\n")
    return fold(
        Safe(f"⚖️ Values that differ between two sources ({len(differing)})"), body
    )


def headed(body: Safe, *, first: bool) -> Safe:
    """Put the heading over the run details unless they are all there is."""
    return body if first else section("📋 Run details", body)

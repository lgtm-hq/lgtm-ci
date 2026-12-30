# SPDX-License-Identifier: MIT
"""The run in a report: its details, its links and what is rarely needed (#2123)."""

from __future__ import annotations

from collections.abc import Sequence

import comment_fields

from . import figures
from .declare import instant
from .markup import (
    LEFT,
    NOTHING,
    Safe,
    bold,
    cell_code,
    commit_link,
    fold,
    joined,
    rest,
    section,
    tables,
    text,
    with_icon,
)
from .measured import Tool
from .model import Record
from .results import Result
from .show_tests import DURATIONS, NAME_LIMIT, REASON_LIMIT, counted
from .view import EXTRAS, Room, View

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
MOST_LINKS = 10


def details(view: View, result: Result) -> Safe:
    """Return the table about the run, the caller's own fields first."""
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
    return _pairs(rows)


def _pairs(rows: Sequence[tuple[str, Safe]]) -> Safe:
    """Return a table of labels and values without a heading row."""
    return tables(HEADLESS, [{"label": Safe(a), "value": b} for a, b in rows if b])


def _fields(view: View) -> list[tuple[str, Safe]]:
    """Return the caller's own fields and the notes about lines that are wrong."""
    url = view.run.url if view.run else None
    parsed = comment_fields.parse(view.options.comment_fields)
    rows = []
    for head, body in comment_fields.rows(parsed, url or ""):
        icon = "🌍" if head.casefold() == "environment" else "🏷️"
        mark, _, label = with_icon(head, icon).partition(" ")
        rows.append((f"{mark} {bold(Safe(label))}" if label else head, Safe(body)))
    return rows


def _stop(view: View) -> list[tuple[str, Safe]]:
    """Return what stopped a job on its own, and why results are missing."""
    record = view.alone
    if record is None:
        return []
    rows = []
    if record.failed_step:
        step = record.failed_step
        code = "" if step.exit_code is None else f", exit code {step.exit_code}"
        rows.append(("🛑 **Stopped at**", text(f"step “{step.name}”{code}")))
    for label, reason in (
        ("🧪 **Test results**", record.tests.reason),
        ("📈 **Coverage**", record.coverage.reason),
    ):
        rows.append((label, text(reason, REASON_LIMIT) if reason else NOTHING))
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
    return commit_link(commit, view.run.commit_url(commit) if view.run else None)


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


def links(view: View) -> Safe:
    """Return the line of links: the log, the reports and the files."""
    log = view.log()
    found = [
        Safe(f"📄 {log.replace('[job', '[Job').replace('[workflow', '[Workflow')}")
    ]
    found = found if log else []
    seen: dict[str, int] = {}
    for item in view.alone.artifacts if view.alone else ():
        known = ARTIFACTS.get(
            item.kind, f"📦 {item.kind.replace('-', ' ').capitalize()}"
        )
        icon, _, label = known.partition(" ")
        link = view.link(label, item.url)
        if not link or link in seen:
            continue
        seen[link] = sum(other.startswith(f"[{label}]") for other in seen)
        name = f" ({text(item.name, NAME_LIMIT)})" if item.name and seen[link] else ""
        found.append(Safe(f"{icon} {link}{name}"))
    more = rest(MOST_LINKS, len(found), "file")
    return joined([*found[:MOST_LINKS], more])


def rare(view: View, room: Room) -> list[Safe]:
    """Return what few readers need: details, and where two sources differ."""
    rows = [*_technical(view), *_unknown_extras(view)]
    if view.several:
        rows += _own_tools(view)
    most = room.of("details")
    shown = _pairs(rows[:most])
    parts = [shown, rest(most, len(rows), "line")] if most else []
    return [fold(Safe("🔎 Details"), joined(parts, "\n\n")), _differences(view, room)]


def _own_tools(view: View) -> list[tuple[str, Safe]]:
    """Return, for each job, the tools that not every job shares."""
    shared = _shared_tools(view)
    rows = []
    for record in view.records:
        name = (
            text(view.label(record.leg.leg_id), NAME_LIMIT) if record.leg else NOTHING
        )
        # A job called "Python 3.12" says so already.
        own = [tool for tool in _tools(record) if tool not in shared and tool != name]
        rows.append((f"⚙️ {bold(name)}", joined(own)))
    return [row for row in rows if row[1]]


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
    rows, number = [], 0
    for record in view.records:
        for item in record.disagreements:
            number += 1
            for claim in item.claims:
                row = {
                    "about": cell_code(item.about),
                    "source": cell_code(claim.source),
                    "says": cell_code(claim.value),
                }
                if view.several and record.leg:
                    row["name"] = text(view.label(record.leg.leg_id), NAME_LIMIT)
                rows.append(row)
    most = room.of("differences")
    body = joined([tables(columns, rows[:most]), rest(most, len(rows), "line")], "\n\n")
    return (
        fold(Safe(f"⚖️ Values that differ between two sources ({number})"), body)
        if most
        else NOTHING
    )


def headed(body: Safe, *, first: bool) -> Safe:
    """Put the heading over the run details unless they are all there is."""
    return body if first else section("📋 Run details", body)

# SPDX-License-Identifier: MIT
"""The skipped tests in a report, grouped by their reason (#2123).

A run can skip a thousand tests for one reason, so the reasons come first, each
with its number, and the tests of a reason are one click below it.
"""

from __future__ import annotations

from collections.abc import Sequence

from .figures import number
from .markup import (
    LEFT,
    NOTHING,
    RIGHT,
    Safe,
    code,
    fold,
    joined,
    rest,
    summary_text,
    tables,
    text,
)
from .merge import Joined
from .show_tests import REASON_LIMIT, everywhere, jobs_of, number_of, place_of
from .tested import Test
from .view import SKIPPED, Room, View

MOST_REASONS = 50
NO_REASON = "The tool gave no reason"
COLUMNS = {"reason": ("Reason", LEFT), "tests": ("Tests", RIGHT)}


def skipped(view: View, room: Room) -> Safe:
    """Return the skipped tests: their reasons, then the tests of each reason."""
    if SKIPPED not in view.options.extras:
        return NOTHING
    found = view.joined(SKIPPED)
    count = number_of(view.alone, SKIPPED) if view.alone else len(found)
    groups = _by_reason(found)
    kept = groups[: min(MOST_REASONS, room.of("reasons"))]
    if not kept:
        return NOTHING
    table = [
        {"reason": text(reason, REASON_LIMIT), "tests": Safe(str(len(tests)))}
        for reason, tests in kept
    ]
    others = [tests for _, tests in groups[len(kept) :]]
    parts = [
        tables(COLUMNS, table),
        _others(others),
        # With more than a record can name, the reasons of the rest are unknown.
        _unnamed(count - len(found)),
        *(
            _tests(view, reason, tests, room.of(SKIPPED), alone=len(groups) == 1)
            for reason, tests in kept
        ),
        view.log() if len(found) < count or room.of(SKIPPED) < len(found) else NOTHING,
    ]
    return fold(Safe(f"⏭️ Skipped tests ({count})"), joined(parts, "\n\n"))


def _by_reason(found: Sequence[Joined]) -> list[tuple[str, list[Joined]]]:
    """Return the tests of each reason, the most frequent reason first."""
    groups: dict[str, list[Joined]] = {}
    for item in found:
        test = item.test
        reason = (test.reason if isinstance(test, Test) else None) or NO_REASON
        if "reason" in test.cut:
            reason += "…"
        groups.setdefault(reason, []).append(item)
    return sorted(groups.items(), key=lambda group: -len(group[1]))


def _others(others: Sequence[Sequence[Joined]]) -> Safe:
    """Count the reasons that are not shown, and their tests."""
    if not others:
        return NOTHING
    tests = number(sum(map(len, others)), "test")
    return Safe(f"**and {number(len(others), 'more reason')}** for {tests}")


def _unnamed(count: int) -> Safe:
    """Count the tests that the record does not name."""
    if count <= 0:
        return NOTHING
    return Safe(f"**and {number(count, 'more test')}** that the record does not name")


def _tests(
    view: View, reason: str, tests: Sequence[Joined], most: int, *, alone: bool
) -> Safe:
    """Return the tests of one reason, to be opened when there are several."""
    lines = []
    for item in tests[:most]:
        place = place_of(item.test)
        parts = [code(item.test.id)]
        if place and (item.test.file or "") not in item.test.id:
            parts.append(code(place))
        if view.several and not everywhere(view, item):
            parts.append(jobs_of(view, item))
        lines.append(Safe(f"- {joined(parts)}"))
    if not lines:
        return NOTHING
    body = [joined(lines, "\n"), rest(len(lines), len(tests), "test")]
    if alone:  # no second click inside the closed list
        heading = Safe(f"{text(reason, REASON_LIMIT)} ({len(tests)})")
        return joined([heading, *body], "\n\n")
    title = Safe(f"{summary_text(reason, REASON_LIMIT)} ({len(tests)})")
    return fold(title, joined(body, "\n\n"))

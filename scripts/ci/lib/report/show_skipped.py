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
from .names import place_of
from .show_tests import (
    REASON_LIMIT,
    everywhere,
    how_many,
    jobs_of,
    left_out,
)
from .view import SKIPPED, Room, View

MOST_REASONS = 50


def skipped(view: View, room: Room) -> Safe:
    """Return the skipped tests: their reasons, then the tests of each reason."""
    if SKIPPED not in view.options.extras:
        return NOTHING
    listed = view.listed(SKIPPED)
    groups = listed.by_reason
    most = min(MOST_REASONS, room.of("reasons"))
    kept = groups[:most]
    if not listed.least or not most:
        return NOTHING
    # With more than the records name, a reason may have more tests than these.
    tests = "Tests" if listed.exact else "Named tests"
    table = [
        {"reason": text(reason, REASON_LIMIT), "tests": Safe(str(len(own)))}
        for reason, own in kept
    ]
    shares = _shares([len(own) for _, own in kept], room.of(SKIPPED))
    parts = [
        tables({"reason": ("Reason", LEFT), "tests": (tests, RIGHT)}, table),
        _others([len(own) for _, own in groups[len(kept) :]]),
        *(
            _tests(view, reason, own, share, alone=len(groups) == 1)
            for (reason, own), share in zip(kept, shares, strict=True)
        ),
        *left_out(view, listed, len(listed.found), "skipped test"),
        view.log() if listed.exact and sum(shares) < len(listed.found) else NOTHING,
    ]
    title = Safe(f"⏭️ Skipped tests ({how_many(view, listed)})")
    return fold(title, joined(parts, "\n\n"))


def _shares(sizes: Sequence[int], room: int) -> list[int]:
    """Share the room out: small groups stay whole, large ones get the rest."""
    shares = [0] * len(sizes)
    order = sorted(range(len(sizes)), key=lambda index: sizes[index])
    for done, index in enumerate(order):
        shares[index] = min(sizes[index], room // (len(sizes) - done))
        room -= shares[index]
    return shares


def _others(others: Sequence[int]) -> Safe:
    """Count the reasons that are not shown, and their tests."""
    if not others:
        return NOTHING
    tests = number(sum(others), "test")
    return Safe(f"**and {number(len(others), 'more reason')}** for {tests}")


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

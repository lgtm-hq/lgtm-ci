# SPDX-License-Identifier: MIT
"""What a row says that stands for one test in several jobs (#2123).

Certain is only what was compared: the id and the reason, and that the test ended the
same way in all these jobs. Any other value is one job's. When it is equal in all of
them it stands alone, else with the jobs it is from.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import TypeVar

from . import merge
from .markup import NOTHING, Safe, cell_code, joined, text
from .names import NAME_LIMIT, place_of, short_name
from .tested import Entry as Named
from .tested import Test
from .view import Listed, View

MOST_NAMES = 10
#: More values, or more jobs, are too many for a cell.
MOST_VALUES = 3
Value = TypeVar("Value")


def source(view: View, item: merge.Joined) -> Safe:
    """Name the job a message is from, when it is shown for several jobs.

    The messages were compared without what changes from run to run, so nobody can
    say that they are the same. That the test failed in all these jobs is certain.
    """
    if len(item.legs) < 2:
        return NOTHING
    return Safe(f"Message from {text(view.label(item.legs[0]), NAME_LIMIT)}")


def few(names: Sequence[Safe], number: int) -> Safe:
    """Return the names that are shown, and how many more there are."""
    left = number - len(names)
    more = [Safe(f"and {left} more")] if left else []
    return joined([*names, *more], ", ")


def jobs_of(view: View, item: merge.Joined) -> Safe:
    """Name the jobs of a test, or say that it is all of them."""
    if everywhere(view, item):
        return Safe(all_of(view))
    names = item.legs[:MOST_NAMES]
    return few([text(view.label(leg), NAME_LIMIT) for leg in names], len(item.legs))


def everywhere(view: View, item: merge.Joined) -> bool:
    """Tell whether a test ended this way in every job."""
    return len(item.legs) == len(view.entries)


def same_everywhere(view: View, listed: Listed) -> bool:
    """Tell whether every counted test ended this way in every job.

    One that is cut or not named may belong to one job alone.
    """
    return listed.exact and all(everywhere(view, item) for item in listed.found)


def all_of(view: View) -> str:
    """Say that something is so in every job."""
    return f"{'in' if view.kind == 'job' else 'on'} every {view.kind}"


def name_of(item: merge.Joined) -> str:
    """Return the short name of a test, or nothing when only its id may be shown.

    Two suites can give one id with other names; only the id is equal then.
    """
    names = {short_name(test) for test in (item.each or (item.test,))}
    return names.pop() if len(names) == 1 else ""


def places_of(view: View, item: merge.Joined) -> Safe:
    """Return where a test failed, for each job when the places differ."""
    found = _by_value(item, place_of)
    if len(found) == 1:
        return cell_code(found[0][0]) if found[0][0] else NOTHING
    parts = [
        joined([cell_code(place) if place else Safe("not known"), _on(view, legs)], " ")
        for place, legs in found[:MOST_VALUES]
    ]
    left = len(found) - len(parts)
    more = [Safe(f"and {left} more place{'s' if left > 1 else ''}")] if left else []
    return joined([*parts, *more], "<br>")


def attempts_of(view: View, item: merge.Joined) -> Safe:
    """Return how often a test ran, for each job when the numbers differ."""

    def number(test: Named) -> int:
        """Return the attempts of one job; 0 is not known."""
        return (test.attempts if isinstance(test, Test) else None) or 0

    found = _by_value(item, number)
    if len(found) == 1:
        return Safe(str(found[0][0])) if found[0][0] else NOTHING
    if len(item.legs) > MOST_VALUES:
        known = [value for value, _ in found if value]
        few_known = "" if len(known) == len(found) else ", where known"
        return Safe(f"{min(known)} to {max(known)}{few_known}")
    parts = [
        joined([Safe(str(value) if value else "not known"), _on(view, legs)], " ")
        for value, legs in found
    ]
    return joined(parts, ", ")


def _by_value(
    item: merge.Joined, value: Callable[[Named], Value]
) -> list[tuple[Value, list[str]]]:
    """Return each value of a test with its jobs, in the order of the jobs."""
    if not item.each:
        return [(value(item.test), [])]
    found: dict[Value, list[str]] = {}
    for leg, test in zip(item.legs, item.each, strict=True):
        found.setdefault(value(test), []).append(leg)
    return list(found.items())


def _on(view: View, legs: Sequence[str]) -> Safe:
    """Name the jobs of one value: "on east and 3 more"."""
    names = few([text(view.label(leg), NAME_LIMIT) for leg in legs[:2]], len(legs))
    return Safe(f"{'in' if view.kind == 'job' else 'on'} {names}")

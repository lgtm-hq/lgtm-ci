# SPDX-License-Identifier: MIT
"""What a row of the table of facts is made of (#2123)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from .case import Case
from .declare import Word


class Box(Word):
    """The kind of box around the headline, the strongest first."""

    FAILED = "failed"
    ATTENTION = "attention"
    PASSED = "passed"
    NOTE = "note"


STRENGTH = tuple(Box)


class Status(Word):
    """What the gate makes of a run, the worst first; the last two let it through."""

    ERROR = "error"
    FAILED = "failed"
    NO_TESTS = "no-tests"
    PASSED = "passed"


@dataclass(frozen=True)
class Among:
    """The words of a fact in a report about several jobs.

    ``box`` stands in the box with the number of jobs, ``brief`` in the row of a job.
    ``whole`` tells whether the row and the other tables say all of the fact; if not,
    the details have the full sentence.
    """

    box: str
    brief: str = ""
    whole: Callable[[Case], bool] = lambda _: True


@dataclass(frozen=True)
class Wording:
    """How a fact is said.

    ``headline`` are its words when it leads, ``beside`` when another one does, and
    ``among`` those for several jobs, where ``{where}`` is their number. A row
    without a state never leads and changes no box; one without words for a place
    is not said there. Rows with the same words for several jobs are one fact.
    """

    state: str
    when: str
    box: Box | None
    headline: str
    beside: str
    among: Among


@dataclass(frozen=True)
class Row(Wording):
    """One fact: how it is said, when it is true, and what the gate makes of it.

    ``gate`` is what the fact means for the gate; None leaves it to the others.
    """

    fits: Callable[[Case], bool]
    gate: Status | None = None

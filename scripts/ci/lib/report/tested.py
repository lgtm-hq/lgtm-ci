# SPDX-License-Identifier: MIT
"""The tests in a results.v2 record: a state, counts and named tests (#2123)."""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass, fields
from typing import Annotated, Any

from . import figures
from .declare import (
    LONG,
    MAX_COUNT,
    MAX_LISTED,
    MAX_SKIPPED,
    SHORT,
    FlakyTests,
    Say,
    TestsState,
    Unreported,
    Verdict,
    bounded,
    refuse,
)


@dataclass(frozen=True, kw_only=True)
class Counts:
    """How many tests ended how; each test is in exactly one count."""

    passed: Annotated[int, Say("Passed at the first attempt", max=MAX_COUNT)]
    failed: Annotated[int, Say("Failed", max=MAX_COUNT)]
    skipped: Annotated[
        int | None, Say("Skipped; absent when the file does not tell", max=MAX_COUNT)
    ] = None
    flaky: Annotated[int | None, Say("Passed on a retry", max=MAX_COUNT)] = None
    expected_failures: Annotated[
        int | None, Say("Failed as declared", max=MAX_COUNT)
    ] = None
    unexpected_passes: Annotated[
        int | None, Say("Declared to fail, passed", max=MAX_COUNT)
    ] = None
    other: Annotated[
        int | None, Say("Any other outcome of the tool", max=MAX_COUNT)
    ] = None

    @property
    def total(self) -> int:
        """Return the number of tests that were counted."""
        return sum(getattr(self, item.name) or 0 for item in fields(self))

    @classmethod
    def added(
        cls, parts: Sequence[Counts], *, whole: bool, unknown: Collection[str] = ()
    ) -> Counts:
        """Add the counts of shards.

        ``unknown`` are the kinds the file of any shard does not tell: the sum of the
        others would look like all there are. That none had an outcome is known only
        when every shard gave its ``whole`` result; how many passed, failed and were
        skipped is a sum of what has arrived.
        """
        sums: dict[str, Any] = {}
        for item in fields(cls):
            found = [getattr(counts, item.name) for counts in parts]
            total = sum(value or 0 for value in found)
            known = whole or item.name in ("passed", "failed", "skipped")
            told = total or (known and None not in found)
            sums[item.name] = total if told and item.name not in unknown else None
        passed, failed = sums.pop("passed"), sums.pop("failed")
        return cls(passed=passed, failed=failed, **sums)


@dataclass(frozen=True, kw_only=True)
class Entry:
    """An error outside a test, or what every named test has. Untrusted text."""

    id: Annotated[str, Say("Exactly as the tool wrote it, ready to paste", max=LONG)]
    file: Annotated[str | None, Say("Path in the repository", max=LONG)] = None
    line: Annotated[int | None, Say("Line, from 1", min=1, max=MAX_COUNT)] = None
    message: Annotated[
        str | None,
        Say("First line of the failure as written; of BATS all lines", max=LONG),
    ] = None
    cut: Annotated[
        tuple[str, ...],
        Say("Fields whose text was cut or could not be kept", items=10, max=SHORT),
    ] = ()
    hidden: Annotated[
        tuple[str, ...],
        Say("Fields a folder of the runner was taken out of", items=10, max=SHORT),
    ] = ()

    def __post_init__(self) -> None:
        """Check that only a text of this entry is said to be changed."""
        for about in ("cut", "hidden"):
            names = getattr(self, about)
            refuse(len(set(names)) < len(names), f"{about} names a field twice")
            for name in names:
                known = isinstance(getattr(self, name, None), str)
                refuse(not known, f"{about}: {name!r} is no text of the entry")


@dataclass(frozen=True, kw_only=True)
class Test(Entry):
    """One named test."""

    suite: Annotated[str | None, Say("File, class or suite", max=LONG)] = None
    name: Annotated[str | None, Say("Name of the test alone", max=LONG)] = None
    variant: Annotated[str | None, Say("Browser, parameter or project", max=SHORT)] = (
        None
    )
    reason: Annotated[
        str | None, Say("Why it was skipped or was expected to fail", max=LONG)
    ] = None
    attempts: Annotated[int | None, Say("How often it ran", min=1, max=MAX_COUNT)] = (
        None
    )


@dataclass(frozen=True, kw_only=True)
class Named:
    """The first tests of one kind, and how many more there were."""

    tests: Annotated[
        tuple[Test, ...],
        Say("In report order: 1,000 skipped tests, 50 others", items=MAX_SKIPPED),
    ]
    omitted: Annotated[int, Say("How many are not listed", max=MAX_COUNT)]

    @property
    def number(self) -> int:
        """Return how many there are, listed or not."""
        return len(self.tests) + self.omitted


@dataclass(frozen=True, kw_only=True)
class Errors:
    """Errors outside a test: a broken import, a crashed set-up."""

    tests: Annotated[tuple[Entry, ...], Say("In report order", items=MAX_LISTED)]
    omitted: Annotated[int, Say("How many are not listed", max=MAX_COUNT)]
    counted: Annotated[int, Say("How many the tool counts as tests", max=MAX_COUNT)]

    @property
    def number(self) -> int:
        """Return how many there are, listed or not."""
        return len(self.tests) + self.omitted

    def __post_init__(self) -> None:
        """Check that no more errors are counted than there are."""
        refuse(self.counted > self.number, "more errors counted than there are")


@dataclass(frozen=True, kw_only=True)
class FlakyRule:
    """The caller's choice for flaky tests and the verdict of the gate."""

    choice: Annotated[FlakyTests, Say("The input flaky-tests")]
    verdict: Annotated[Verdict, Say("Not measured: the tool reports no retries")]


@dataclass(frozen=True, kw_only=True)
class Plan:
    """The number of tests a TAP stream announced and the number it reported."""

    planned: Annotated[int, Say("Announced", max=MAX_COUNT)]
    reported: Annotated[int, Say("Reported", max=MAX_COUNT)]


@dataclass(frozen=True, kw_only=True)
class Counted:
    """What is known about the tests, their counts and the rule for them."""

    state: Annotated[TestsState, Say("What is known about the tests")]
    reason: Annotated[
        str | None, Say("Why there are no or not all results", max=LONG)
    ] = None
    counts: Annotated[
        Counts | None, Say("Present when counted, possible when partial")
    ] = None
    flaky_tests: Annotated[FlakyRule | None, Say("Whether flaky tests block here")] = (
        None
    )
    plan: Annotated[Plan | None, Say("TAP plan")] = None
    unreported: Annotated[
        tuple[Unreported, ...],
        Say("What the tool's file is known not to say", items=len(Unreported)),
    ] = ()


@dataclass(frozen=True, kw_only=True)
class Tests(Counted):
    """The tests: a state, and what was counted and named."""

    failed: Annotated[Named | None, Say("Failed tests")] = None
    skipped: Annotated[Named | None, Say("Skipped tests")] = None
    flaky: Annotated[Named | None, Say("Tests that passed on a retry")] = None
    expected_failures: Annotated[Named | None, Say("Tests that failed as declared")] = (
        None
    )
    unexpected_passes: Annotated[
        Named | None, Say("Tests declared to fail that passed")
    ] = None
    errors: Annotated[
        Errors | None, Say("Errors outside a test; in none of the counts")
    ] = None

    def __post_init__(self) -> None:
        """Check the state against the counts, and each list against its count."""
        state, counts = self.state, self.counts
        refuse(state is TestsState.COUNTED and counts is None, "counted, no counts")
        refuse(
            counts is not None
            and state not in (TestsState.COUNTED, TestsState.PARTIAL),
            f"counts do not go with the state {state}",
        )
        refuse(
            state is TestsState.COUNTED
            and not (counts and counts.total)
            and not (self.errors and self.errors.counted),
            "nothing was counted; the state is none-found",
        )
        explained = (TestsState.PARTIAL, TestsState.MISSING, TestsState.UNREADABLE)
        refuse(state in explained and not self.reason, f"{state} needs a reason")
        if self.plan and self.plan.planned != self.plan.reported:
            refuse(
                state is not TestsState.PARTIAL,
                "a mismatched plan needs partial results",
            )
        for kind in NAMED:
            listed, count = getattr(self, kind), getattr(counts, kind, None)
            refuse(
                listed is not None and len(listed.tests) > most(kind),
                f"{kind}: more than {most(kind)} are named",
            )
            refuse(
                listed is not None and listed.number != (count or 0),
                f"{kind}: the list and the count disagree",
            )
        refuse(
            len(set(self.unreported)) < len(self.unreported),
            "unreported names something twice",
        )
        for gap in self.unreported:
            count = getattr(counts, gap.value.replace("-", "_"), None)
            refuse(count == 0, f"{gap} is not reported, so nobody knows that it is 0")
        rule, flaky = self.flaky_tests, counts.flaky if counts else None
        refuse(
            rule is not None
            and rule.verdict is not figures.judge_flaky(rule.choice, flaky),
            "flaky_tests: the verdict contradicts the count",
        )

    def lower_bound(self, kind: str) -> bool:
        """Tell when more failures or retries could be missing from the count."""
        if self.state is TestsState.PARTIAL:
            return kind in ("failed", "flaky", "errors")
        return kind == "flaky" and Unreported.FLAKY in self.unreported

    @property
    def unknown(self) -> set[str]:
        """Return the counts the file does not tell."""
        names = {gap.value.replace("-", "_") for gap in self.unreported}
        return {name for name in names if getattr(self.counts, name, 0) is None}

    @staticmethod
    def notes(parts: Sequence[Tests]) -> str | None:
        """Keep notes from counted shards and say how many shards had no tests."""
        notes = [
            part.reason
            for part in parts
            if part.state is TestsState.COUNTED and part.reason
        ]
        empty = sum(
            part.state is TestsState.NONE_FOUND and not part.errors for part in parts
        )
        if empty:
            noun = "shard" if empty == 1 else "shards"
            notes.append(f"{empty} {noun} held no tests")
        return bounded("; ".join(notes))[0] or None

    @staticmethod
    def gaps(parts: Sequence[Tests]) -> tuple[Unreported, ...]:
        """Return what the files of any part leave out, in the order of the list."""
        found = {kind for part in parts for kind in part.unreported}
        return tuple(kind for kind in Unreported if kind in found)


NAMED = ("failed", "skipped", "flaky", "expected_failures", "unexpected_passes")


def most(kind: str) -> int:
    """Return how many tests a list of this kind may name; the rest is counted."""
    return MAX_SKIPPED if kind == "skipped" else MAX_LISTED

# SPDX-License-Identifier: MIT
"""The pins of a repository: what was found, whether it is red, and the words (#2240).

The check writes one ``Finding`` for each place it looked at. A version counts as
checked only when GitHub said which commit it names. Everything that was asked and has
no answer makes an enforced check red, for nobody knows whether that pin is right.

Two things never do. The look into composite actions (``AUDIT``) cannot say what every
one of them runs. And an action that the server of the run does not show, and whose name
is not sent to github.com, was not asked about (``OUTSIDE``). Both are counted on their
own, and the message says that the check is not complete.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass

from .message import Box, Message, Part, Step, Value, Word

EXAMPLE = "uses: actions/checkout@a5ac7e51b41094c92402da3b24376905380afc29 # v4"


class Kind(Word):
    """What was found at one place."""

    LOCAL = "local"  # the line itself breaks the rule
    WRONG = "wrong"  # the version names another commit
    MATCH = "match"
    OPEN = "open"  # asked, and no answer
    OUTSIDE = "outside"  # not asked
    AUDIT = "audit"  # the look into a composite action


@dataclass(frozen=True)
class Finding:
    """One place. ``said`` is the reason, or the commit the version names."""

    kind: Kind
    where: str
    pin: str
    version: str = ""
    said: str = ""

    def __str__(self) -> str:
        """Return the finding for the log."""
        before = f"{self.where}: {self.pin}" if self.where else self.pin
        if self.kind is Kind.AUDIT:
            return f"{before}: {self.said}"
        return f"{before} ({self.why})"

    @property
    def why(self) -> str:
        """Return what is wrong, or why nothing is known."""
        if self.kind is Kind.WRONG:
            named = f"does not match {self.version}; resolved {self.said}"
            return f"pinned SHA {named}"
        if self.kind in (Kind.OPEN, Kind.OUTSIDE):
            return f"could not resolve {self.version} via GitHub API: {self.said}"
        return self.said


@dataclass(frozen=True)
class Scan:
    """Everything one run found, and what it was asked to do.

    Attributes:
        found: The findings.
        files: How many workflow files were read.
        enforce: Whether the check may be red, or only advises.
        verify: Whether versions are compared with GitHub.
    """

    found: tuple[Finding, ...]
    files: int
    enforce: bool
    verify: bool

    def of(self, *kinds: Kind) -> list[Finding]:
        """Return the findings of these kinds, in the order of the kinds."""
        return [one for kind in kinds for one in self.found if one.kind is kind]

    @property
    def offenders(self) -> int:
        """Return how many pins are known to be wrong."""
        return len(self.of(Kind.LOCAL, Kind.WRONG))

    @property
    def warnings(self) -> int:
        """Return how many places have no answer, or a warning of the audit."""
        return len(self.of(Kind.OPEN, Kind.OUTSIDE, Kind.AUDIT))

    @property
    def red(self) -> bool:
        """Tell whether the check fails. Warnings of the audit alone never do it."""
        return self.enforce and bool(self.of(Kind.LOCAL, Kind.WRONG, Kind.OPEN))


def lines(scan: Scan) -> Iterator[str]:
    """Yield every finding for the log, the wrong pins first."""
    if scan.offenders:
        yield f"Found {scan.offenders} action pinning violation(s):"
        yield from (f"- {one}" for one in scan.of(Kind.LOCAL, Kind.WRONG))
    if scan.warnings:
        yield f"Found {scan.warnings} verification warning(s):"
        yield from (f"- {one}" for one in scan.of(Kind.OPEN, Kind.OUTSIDE, Kind.AUDIT))


def message(scan: Scan) -> Message:
    """Return the message about a scan."""
    title = "📌 Pinned actions"
    if not scan.files:
        what = "No workflow files found"
        said = "Nothing was checked. Look at the folders this check reads."
        return Message(title, Box.ATTENTION, what, said)
    results = list(_results(scan))
    unsure = scan.of(Kind.OPEN, Kind.OUTSIDE)
    box = Box.ATTENTION if scan.offenders or unsure else Box.PASSED
    return Message(
        title,
        Box.FAILED if scan.red else box,
        results[0],
        " ".join(f"{one}." for one in results[1:]),
        facts=tuple(_facts(scan)),
        steps=tuple(_steps(scan)),
        parts=tuple(_parts(scan)),
    )


def _many(number: int, one: str, more: str) -> str:
    """Return a number with the right words."""
    return f"{number} {one if number == 1 else more}"


def _results(scan: Scan) -> Iterator[str]:
    """Yield the results, the worst first, then what has to be known about them."""
    asked, unknown = len(_asked(scan)), len(scan.of(Kind.OPEN))
    outside = len(scan.of(Kind.OUTSIDE))
    if scan.offenders:
        yield _many(scan.offenders, "pin is wrong", "pins are wrong")
    if unknown:
        share = f"{unknown} of {asked} versions" if asked > 1 else "One version"
        yield f"{share} could not be checked"
    if not scan.offenders and not unknown:
        sure = asked - outside
        right = f"{_many(sure, 'version matches its', 'versions match their')} commit"
        yield right + "s" * (sure != 1) if sure else "No pin breaks the rules"
        if not scan.warnings:
            yield (
                "All action references follow SHA pinning with Renovate version"
                " comments"
            )
    if outside:
        yield _many(outside, "version was", "versions were") + " not asked about"
    if not scan.verify:
        yield "Verification is disabled: no version was compared with its commit"
    if not scan.verify or scan.of(Kind.OPEN, Kind.OUTSIDE, Kind.LOCAL):
        yield "The check is not complete"
    if not scan.enforce:
        yield "This check only advises and does not fail"


def _asked(scan: Scan) -> list[Finding]:
    """Return every place whose version should be compared."""
    return scan.of(Kind.MATCH, Kind.WRONG, Kind.OPEN, Kind.OUTSIDE)


def _facts(scan: Scan) -> Iterator[tuple[str, Value]]:
    """Yield the numbers."""
    if scan.verify:
        right, wrong = len(scan.of(Kind.MATCH)), len(scan.of(Kind.WRONG))
        yield "🔢 Versions requested", Value(str(len(_asked(scan))))
        yield "🔍 Checked", Value(f"{right + wrong} ({right} right, {wrong} wrong)")
        yield "❓ No answer", Value(str(len(scan.of(Kind.OPEN))))
        if outside := len(scan.of(Kind.OUTSIDE)):
            yield "🔒 Not asked about", Value(str(outside))
    yield "📏 Lines that break the rules", Value(str(len(scan.of(Kind.LOCAL))))
    yield "⚠️ Warnings about composite actions", Value(str(len(scan.of(Kind.AUDIT))))
    yield "📄 Workflow files", Value(str(scan.files))


def _steps(scan: Scan) -> Iterator[Step]:
    """Yield what to do next."""
    if scan.offenders:
        say = "Correct each wrong pin: the right commit, with its version beside it."
        yield Step(f"{say} For example:", Value(EXAMPLE, code=True))
    if scan.of(Kind.OPEN):
        yield Step("Follow the instructions next to each unchecked pin.")
    if scan.of(Kind.OUTSIDE):
        yield Step("Compare the versions that were not asked about yourself.")


def _parts(scan: Scan) -> Iterator[Part]:
    """Yield the places, the wrong pins first."""
    wrong = scan.of(Kind.LOCAL, Kind.WRONG)
    for title, rows, fold in (
        ("❌ Wrong pins", wrong, False),
        ("❓ No answer", scan.of(Kind.OPEN), False),
        ("🔒 Not asked about", scan.of(Kind.OUTSIDE), False),
        ("⚠️ Warnings about composite actions", scan.of(Kind.AUDIT), True),
    ):
        if rows:
            columns = ("Pin", "Warning") if fold else ("Where", "Pin", "Why")
            yield Part(title, tuple(_row(one) for one in rows), columns, fold)


def _row(one: Finding) -> tuple[Value, ...]:
    """Return one place as the cells of its row."""
    where = (Value(one.where, code=True),) if one.where else ()
    return (*where, Value(one.pin, code=True), Value(one.why))

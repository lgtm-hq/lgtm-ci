# SPDX-License-Identifier: MIT
"""What the file of a tool is known not to say: one table for all (#2123).

"All tests passed" is more than anybody knows when the file writes skipped tests as
passed ones. The record, the sentence beside the result, the line in the details and
the page docs/contract/results-v2-readers.md all come from ``LIMITS``. A tool or a
format that is not in it adds nothing: what nobody has seen is not guessed.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace

from .declare import TestsState, Unreported
from .tested import Counts, Tests

# How each is said after "XCTest does not say".
SAID = {
    Unreported.SKIPPED: "which tests were skipped",
    Unreported.SKIPPED_NAMES: "what the skipped tests are called",
    Unreported.FLAKY: "which tests needed a retry",
    Unreported.EXPECTED_FAILURES: "which tests failed as expected",
    Unreported.UNEXPECTED_PASSES: "which expected failures did not fail",
    Unreported.LOAD_ERRORS: "which files did not load",
    Unreported.UNCAUGHT_ERRORS: "whether an error was not caught",
}
# These make the tool fail, so its exit code tells whether there was one. They stand
# beside the result only when nobody knows that code.
FAILING = (Unreported.LOAD_ERRORS, Unreported.UNCAUGHT_ERRORS)
# With these "passed" means less than it says, so they stand beside the result. The
# others only leave out a name or a kind of pass, and stand in the details.
BESIDE = (Unreported.SKIPPED, Unreported.FLAKY, *FAILING)
JUNIT, JEST = "junit", "jest-json"  # words of readers.Format


@dataclass(frozen=True)
class Limit:
    """One thing the files of a tool leave out.

    ``tools`` are the names a workflow gives it, in small letters. ``missing`` and
    ``shown_by`` are for the page. ``better`` is a source that has it, for the
    details of a report; without one there is no such line.
    """

    tools: tuple[str, ...]
    forms: tuple[str, ...]
    kind: Unreported
    label: str
    missing: str
    shown_by: str
    better: str = ""


JEST_NAMES, VITEST_NAMES = ("jest", "jest-junit"), ("vitest",)
NEXTEST_NAMES = ("nextest", "cargo-nextest", "cargo nextest")
LIMITS = (
    Limit(
        ("xctest",),
        (JUNIT,),
        Unreported.SKIPPED,
        "XCTest, JUnit XML",
        "a skipped test is written as a passed one",
        "the `.xcresult` bundle of `xcodebuild -resultBundlePath`",
        "the `.xcresult` bundle of `xcodebuild -resultBundlePath`",
    ),
    Limit(
        ("bun", "bun-test", "bun test"),
        (JUNIT,),
        Unreported.LOAD_ERRORS,
        "bun, JUnit XML",
        "a file that did not load",
        "only the terminal and the exit code",
    ),
    Limit(
        JEST_NAMES,
        (JUNIT,),
        Unreported.LOAD_ERRORS,
        "jest-junit",
        "a file that did not load",
        'its option `reportTestSuiteErrors: "true"`, or Jest\'s JSON',
        "Jest's JSON report",
    ),
    Limit(
        JEST_NAMES,
        (JUNIT,),
        Unreported.FLAKY,
        "jest-junit",
        "a retry",
        "Jest's JSON report",
        "Jest's JSON report",
    ),
    Limit(
        VITEST_NAMES,
        (JUNIT,),
        Unreported.FLAKY,
        "Vitest, JUnit XML",
        "a retry",
        "Vitest's JSON report",
        "Vitest's JSON report",
    ),
    Limit(
        ("playwright",),
        (JUNIT,),
        Unreported.FLAKY,
        "Playwright, JUnit XML",
        "a retry: a flaky test is written as a passed one",
        "Playwright's JSON report",
        "Playwright's JSON report",
    ),
    Limit(
        NEXTEST_NAMES,
        (JUNIT,),
        Unreported.SKIPPED,
        "nextest",
        "skipped tests",
        "its option `report-skipped`, from 0.9.143",
        "its option `report-skipped`, from `0.9.143`,",
    ),
    Limit(
        ("mocha", "mocha-junit-reporter"),
        (JUNIT,),
        Unreported.SKIPPED_NAMES,
        "mocha-junit-reporter",
        "the names of skipped tests; their number is there",
        "Mocha's TAP or xunit reporter",
        "Mocha's TAP or xunit reporter",
    ),
    Limit(
        ("pytest",),
        (JUNIT,),
        Unreported.UNEXPECTED_PASSES,
        "pytest, JUnit XML",
        "an unexpected pass is written as a passed test",
        "the JSON report",
        "pytest's JSON report",
    ),
    Limit(
        VITEST_NAMES,
        (JEST, JUNIT),
        Unreported.EXPECTED_FAILURES,
        "Vitest, JSON and JUnit XML",
        "an expected failure is written as a passed test",
        "only the terminal",
    ),
    Limit(
        VITEST_NAMES,
        (JEST, JUNIT),
        Unreported.UNCAUGHT_ERRORS,
        "Vitest, JSON and JUnit XML",
        "an error that nobody caught; the file says success",
        "the terminal and the exit code",
    ),
)


def with_retries(tool: str, form: str, tests: Tests) -> Tests:
    """A complete file of a producer that marks retries can say zero."""
    counts = tests.counts
    known = (form == JEST and tool.casefold() in VITEST_NAMES) or (
        form == JUNIT and tool.casefold() in NEXTEST_NAMES
    )
    if known and tests.state is TestsState.COUNTED and counts and counts.flaky is None:
        return replace(tests, counts=replace(counts, flaky=0))
    return tests


def of(
    tool: str, form: str, tests: Tests, exit_code: int | None
) -> tuple[Unreported, ...]:
    """Return what the files of this run do not say.

    Args:
        tool: The tool as the workflow or its own file names it.
        form: The format of the files.
        tests: What was read from them. What they do say is not among the gaps.
        exit_code: The tool's exit code, when known.

    Returns:
        The gaps in the order of the closed list.
    """
    if tests.state not in (TestsState.COUNTED, TestsState.PARTIAL):
        return ()
    counts = tests.counts
    skipped = (counts.skipped if counts else None) or 0
    told = {
        Unreported.SKIPPED: bool(skipped),
        Unreported.SKIPPED_NAMES: not skipped,
        Unreported.FLAKY: counts is not None and counts.flaky is not None,
        Unreported.EXPECTED_FAILURES: bool(counts and counts.expected_failures),
        Unreported.UNEXPECTED_PASSES: bool(counts and counts.unexpected_passes),
        **dict.fromkeys(FAILING, exit_code == 0),
    }
    found = {
        limit.kind
        for limit in LIMITS
        if tool.casefold() in limit.tools and form in limit.forms
    }
    return tuple(kind for kind in Unreported if kind in found and not told[kind])


def without_unknown(tests: Tests, gaps: tuple[Unreported, ...]) -> Tests:
    """Return the tests with their gaps, and no 0 for what the file does not tell."""
    names = [gap.value.replace("-", "_") for gap in gaps]
    counts = tests.counts
    if counts is not None:
        zeros = [name for name in names if getattr(counts, name, None) == 0]
        counts = Counts(**{**counts.__dict__, **dict.fromkeys(zeros)})
    return replace(tests, counts=counts, unreported=gaps)


def beside(kinds: Iterable[Unreported], exit_code: int | None) -> list[Unreported]:
    """Return the gaps that change how the result is read, given the exit code."""
    told = FAILING if exit_code is not None else ()
    return [kind for kind in kinds if kind in BESIDE and kind not in told]


def quiet(kinds: Iterable[Unreported], exit_code: int | None) -> list[Unreported]:
    """Return the other gaps, for the details."""
    every = list(kinds)
    loud = beside(every, exit_code)
    return [kind for kind in every if kind not in loud]


def said(
    kinds: Iterable[Unreported], word: str = "or", *, retries: bool = False
) -> str:
    """Return the gaps in words: "a, b or c"."""
    words = (
        SAID | {Unreported.FLAKY: "which other tests needed a retry"}
        if retries
        else SAID
    )
    *first, last = [words[kind] for kind in kinds] or [""]
    return f"{', '.join(first)} {word} {last}" if first else last


def sources(tool: str, kinds: Sequence[Unreported]) -> list[str]:
    """Return a line for each better source, in Markdown of our own."""
    by_source: dict[str, list[Unreported]] = {}
    for limit in LIMITS:
        if tool.casefold() in limit.tools and limit.kind in kinds and limit.better:
            by_source.setdefault(limit.better, []).append(limit.kind)
    return [f"{one} says {said(own, 'and')}" for one, own in by_source.items()]

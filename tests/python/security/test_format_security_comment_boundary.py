# SPDX-License-Identifier: MIT
"""Nothing the suppression check's rules do costs the comment or the exit (#1803).

``format-security-comment.py`` treats ``scripts/ci/lib/suppression_rules.py``
as optional. Whatever stops it deciding expiry (any ordinary exception while
loading the module, calling it or reading its result, an exception whose
text cannot be made, a result holding values of the wrong type, an empty
``CHECK_NOW``, a clock its time zone cannot represent, a suppression file
that is not UTF-8 or not TOML or nested too deeply to parse),
``main`` prints the comment main printed plus a one-line notice with a fixed
cause, and exits as it would without the rules.

Fixtures ``formatter`` and ``workspace`` come from
``tests/python/conftest.py``.
"""

from __future__ import annotations

import importlib
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from types import ModuleType
from typing import NamedTuple

import pytest
from assertpy import assert_that
from security_comment_support import write_result

UNDATED = '[[IgnoredVulns]]\nid = "GHSA-undated"\nreason = "no fix"\n'
HEAD = (
    "### 🔍 Checks Performed:\n"
    "- **osv-scanner**: Scanned all lockfiles against the OSV database\n\n"
)
VERDICTS = {
    "clean-scan": "No security vulnerabilities found in dependencies.",
    "failed-scan": (
        "### ⚠️ Scanner Error:\n"
        "osv-scanner failed. Review the CI logs for details.\n\n"
        "```\nosv-scanner exploded\n```"
    ),
}
SCANS: dict[str, dict[str, object]] = {
    "clean-scan": {"issues_count": 0, "success": True},
    "failed-scan": {
        "issues_count": 0,
        "success": False,
        "output": "osv-scanner exploded",
    },
}
SECTION = "### 🔇 Suppressed Vulnerabilities:\n"
UNDECIDED = (
    "_Expiry not decided: the suppression check's rules could not be applied "
    "to these entries ({cause}), so each shows its `effectiveUntil` if that "
    "is a date, else its `ignoreUntil`, in ISO form (`?` if neither is)._"
)
ROWS = (
    "| ID | Expires | Status | Reason |\n"
    "|----|---------|--------|--------|\n"
    "| `GHSA-undated` | ? | Expiry unknown | no fix |"
)
UNLOADABLE = "its rules could not be loaded"
FAILED = "its rules failed"
BAD_CHECK_NOW = "`CHECK_NOW` is not one instant"


class Run(NamedTuple):
    """What ``main`` printed and how it exited."""

    status: int
    out: str
    err: str


class Bench(NamedTuple):
    """The formatter, its workspace and the means to break the rules."""

    formatter: ModuleType
    workspace: Path
    monkeypatch: pytest.MonkeyPatch
    capsys: pytest.CaptureFixture[str]

    def run(self, scan: str, toml: str | bytes = UNDATED) -> Run:
        """Write the report and suppression file, then run ``main`` on them.

        Args:
            scan: A key of ``SCANS``.
            toml: The content of ``.osv-scanner.toml``.

        Returns:
            The exit status and both streams.
        """
        json_path = write_result(self.workspace, SCANS[scan])
        raw = toml if isinstance(toml, bytes) else toml.encode("utf-8")
        (self.workspace / ".osv-scanner.toml").write_bytes(raw)
        self.monkeypatch.setattr(self.formatter.sys, "argv", ["f", str(json_path)])
        try:
            self.formatter.main()
            status = 0
        except SystemExit as stop:
            status = int(stop.code or 0)
        streams = self.capsys.readouterr()
        return Run(status, streams.out, streams.err)


@pytest.fixture(name="bench")
def _bench(
    formatter: ModuleType,
    workspace: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> Bench:
    """Bundle the fixtures every test here needs, at a fixed instant."""
    monkeypatch.setenv("CHECK_NOW", "2026-06-15T12:00:00Z")
    return Bench(formatter, workspace, monkeypatch, capsys)


def _undecided_comment(scan: str, cause: str) -> str:
    """Return the whole comment for the undated entry with expiry undecided.

    Args:
        scan: A key of ``SCANS``.
        cause: The fixed cause the notice names.

    Returns:
        What ``main`` prints, final newline included.
    """
    notice = UNDECIDED.format(cause=cause)
    return f"{HEAD}{VERDICTS[scan]}\n\n{SECTION}{notice}\n\n{ROWS}\n"


def _raise_runtime_error(*_args: object) -> object:
    """Fail the way an unforeseen defect in the rules would."""
    raise RuntimeError("unforeseen")


def _raise_undescribable(*_args: object) -> object:
    """Raise a ``KeyError`` whose text cannot be made: ``str`` of it raises."""
    raise KeyError(10**5000)


def _break_at_import(bench: Bench) -> None:
    """Make importing the rules raise the undescribable ``KeyError``."""
    (bench.workspace / "suppression_rules_boom.py").write_text(
        "raise KeyError(10**5000)\n",
        encoding="utf-8",
    )
    bench.monkeypatch.syspath_prepend(str(bench.workspace))
    bench.monkeypatch.setattr(bench.formatter, "_RULES", "suppression_rules_boom")


def _break_in_expiry_only(bench: Bench) -> None:
    """Make ``expiry_only`` raise the undescribable ``KeyError``."""
    rules = importlib.import_module("suppression_rules")
    bench.monkeypatch.setattr(rules, "expiry_only", _raise_undescribable)


def _break_at_result_access(bench: Bench) -> None:
    """Make reading the result raise the undescribable ``KeyError``."""
    rules = importlib.import_module("suppression_rules")
    types = importlib.import_module("suppression_types")
    classification = types.Classification([], [], [], {})
    warnings = (_raise_undescribable() for _ in range(1))
    result = types.Classified(classification, warnings, frozenset())
    bench.monkeypatch.setattr(rules, "expiry_only", lambda *_: result)


UNDESCRIBABLE: dict[str, tuple[Callable[[Bench], None], str]] = {
    "import": (_break_at_import, UNLOADABLE),
    "expiry_only": (_break_in_expiry_only, FAILED),
    "result": (_break_at_result_access, FAILED),
}


@pytest.mark.parametrize("scan", list(SCANS))
def test_rules_raising_at_import_keep_the_comment(bench: Bench, scan: str) -> None:
    """A ``RuntimeError`` while importing the rules only adds the notice."""
    (bench.workspace / "suppression_rules_boom.py").write_text(
        'raise RuntimeError("unforeseen")\n',
        encoding="utf-8",
    )
    bench.monkeypatch.syspath_prepend(str(bench.workspace))
    bench.monkeypatch.setattr(bench.formatter, "_RULES", "suppression_rules_boom")

    run = bench.run(scan)

    assert_that(run.status).is_zero()
    assert_that(run.out).is_equal_to(_undecided_comment(scan, UNLOADABLE))
    assert_that(run.err).contains("RuntimeError: unforeseen")


@pytest.mark.parametrize("scan", list(SCANS))
def test_rules_raising_inside_expiry_only_keep_the_comment(
    bench: Bench,
    scan: str,
) -> None:
    """A ``RuntimeError`` from ``expiry_only`` only adds the notice."""
    rules = importlib.import_module("suppression_rules")
    bench.monkeypatch.setattr(rules, "expiry_only", _raise_runtime_error)

    run = bench.run(scan)

    assert_that(run.status).is_zero()
    assert_that(run.out).is_equal_to(_undecided_comment(scan, FAILED))
    assert_that(run.err).contains("RuntimeError: unforeseen")


@pytest.mark.parametrize("site", list(UNDESCRIBABLE))
@pytest.mark.parametrize("scan", list(SCANS))
def test_an_exception_whose_text_fails_keeps_the_comment(
    bench: Bench,
    scan: str,
    site: str,
) -> None:
    """A ``KeyError`` too long to print only adds the notice, wherever raised."""
    breaker, cause = UNDESCRIBABLE[site]
    breaker(bench)

    run = bench.run(scan)

    assert_that(run.status).is_zero()
    assert_that(run.out).is_equal_to(_undecided_comment(scan, cause))
    assert_that(run.err).contains(': KeyError")')


@pytest.mark.parametrize("scan", list(SCANS))
def test_a_result_with_a_value_of_the_wrong_type_keeps_the_comment(
    bench: Bench,
    scan: str,
) -> None:
    """An expired ID whose timebox is not text is the rules failing."""
    rules = importlib.import_module("suppression_rules")
    types = importlib.import_module("suppression_types")
    untimed = {"GHSA-undated": None}
    classification = types.Classification([], [], list(untimed), untimed)
    result = types.Classified(classification, [], frozenset())
    bench.monkeypatch.setattr(rules, "expiry_only", lambda *_: result)

    run = bench.run(scan)

    assert_that(run.status).is_zero()
    assert_that(run.out).is_equal_to(_undecided_comment(scan, FAILED))
    assert_that(run.err).contains("TypeError")


@pytest.mark.parametrize("scan", list(SCANS))
def test_an_empty_check_now_is_not_the_clock(bench: Bench, scan: str) -> None:
    """``CHECK_NOW=`` is rejected, as the suppression check rejects it."""
    bench.monkeypatch.setenv("CHECK_NOW", "")

    run = bench.run(
        scan,
        '[[IgnoredVulns]]\nid = "GHSA-undated"\nreason = "no fix"\n'
        "ignoreUntil = 2000-01-01T00:00:00Z\n",
    )

    assert_that(run.status).is_zero()
    assert_that(run.out).contains(UNDECIDED.format(cause=BAD_CHECK_NOW))
    assert_that(run.out).does_not_contain("EXPIRED").does_not_contain("Expired")


MALFORMED: dict[str, str | bytes] = {
    "not-toml": "IgnoredVulns = [\n",
    "not-utf-8": b'[[IgnoredVulns]]\nid = "GHSA-\xff"\n',
    "nested-too-deeply": "x = " + "[" * 5000 + "]" * 5000 + "\n",
    "scalar-ignored-vulns": "IgnoredVulns = 1\n",
}


@pytest.mark.parametrize("toml", list(MALFORMED))
@pytest.mark.parametrize("scan", list(SCANS))
def test_a_malformed_file_keeps_the_comment_and_shows_the_notice(
    bench: Bench,
    scan: str,
    toml: str,
) -> None:
    """A file that does not parse keeps main's section with only the notice.

    Never "No suppressions configured." beside it (#1820): the file was not
    read, so the formatter cannot say there are none.
    """
    run = bench.run(scan, MALFORMED[toml])

    notice = (
        "_Expiry not decided: the suppression check's rules could not be "
        "applied (the suppression file could not be read or is malformed), so "
        "no entry of `.osv-scanner.toml` is listed here._"
    )
    assert_that(run.status).is_zero()
    section = f"{SECTION}{notice}\n"
    assert_that(run.out).is_equal_to(f"{HEAD}{VERDICTS[scan]}\n\n{section}")


@pytest.fixture(name="tokyo")
def _tokyo(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Run the test in a time zone ahead of UTC, then restore the zone."""
    monkeypatch.setenv("TZ", "Asia/Tokyo")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


@pytest.mark.usefixtures("tokyo")
def test_a_clock_at_the_end_of_time_keeps_the_comment(bench: Bench) -> None:
    """Year 9999 east of UTC overflows in the rules; the notice takes it."""
    bench.monkeypatch.setenv("CHECK_NOW", "9999-12-31T23:59:59Z")

    run = bench.run("clean-scan")

    assert_that(run.status).is_zero()
    assert_that(run.out).is_equal_to(_undecided_comment("clean-scan", FAILED))
    assert_that(run.err).contains("OverflowError")

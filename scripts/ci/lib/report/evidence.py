# SPDX-License-Identifier: MIT
"""From the files a tool left behind to the tests and coverage of a record (#2123).

Whatever is wrong with a file becomes a result with its reason. No file can make
the job fail, and an old file is never taken for one of this run.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from fractions import Fraction
from pathlib import Path
from typing import TypeVar

from .declare import CoverageState, MetricName, OnEmpty, TestsState, bounded
from .given import Given
from .measured import Coverage, Tool
from .readers import Format, coverage_read, read
from .readers.gather import Report
from .readers.values import MAX_JSON_BYTES
from .tested import Tests

Part = TypeVar("Part")
# What a reader could stumble over; a new kind of file must not stop the job.
UNFORESEEN = (
    ArithmeticError,
    AttributeError,
    LookupError,
    MemoryError,
    OSError,
    RuntimeError,
    TypeError,
    ValueError,
)
METRICS = {
    "LINES": MetricName.LINES,
    "BRANCHES": MetricName.BRANCHES,
    "FUNCTIONS": MetricName.FUNCTIONS,
    "STATEMENTS": MetricName.STATEMENTS,
}


@dataclass(frozen=True)
class Found:
    """The files of this run, those that are older, and why one cannot be read."""

    files: tuple[tuple[str, bytes], ...] = ()
    old: tuple[str, ...] = ()
    broken: str = ""
    written: float | None = None


def find(given: Given, name: str) -> Found:
    """Return the content of the files a variable names.

    ``STARTED_AT`` is when the tests began, in whole seconds since 1970. A file from
    before is left over from another run, as on a runner that keeps its workspace.
    """
    started = given.whole("STARTED_AT", 10**11) or 0
    files, old, times = [], [], []
    for path in given.files(name):
        shown = given.shown(path)
        try:
            about = path.stat()
            if about.st_mtime < started:
                old.append(shown)
                continue
            if about.st_size > MAX_JSON_BYTES:
                return Found(broken=f"{shown}: larger than {MAX_JSON_BYTES} bytes")
            files.append((shown, path.read_bytes()))
            times.append(about.st_mtime)
        except OSError as error:
            return Found(broken=f"{shown}: {error.strerror or 'cannot be read'}")
    return Found(tuple(files), tuple(old), written=max(times, default=None))


def tests(given: Given, found: Found, form: Format, exit_code: int | None) -> Report:
    """Return what the test files say."""
    root = given.text("TESTS_ROOT") or str(given.root)
    got = _read(
        found,
        lambda why: Report(tests=Tests(state=TestsState.UNREADABLE, reason=why)),
        lambda: read(form, found.files, root, exit_code),
    )
    if got.tests.state is TestsState.MISSING:
        why = "; ".join(
            [got.tests.reason or "", *_why_missing(given, found, exit_code)]
        )
        got = replace(got, tests=replace(got.tests, reason=bounded(why)[0]))
    return got


def coverage(given: Given) -> tuple[Coverage, Found]:
    """Return what the coverage files say, with the caller's thresholds judged."""
    if not given.flag("COVERAGE"):
        return Coverage(state=CoverageState.NOT_REQUESTED), Found()
    form = given.pick("COVERAGE_FORMAT", coverage_read.Format)
    found = find(given, "COVERAGE_FILES")
    root = given.text("TESTS_ROOT") or str(given.root)
    got = _read(
        found,
        lambda why: Coverage(state=CoverageState.UNREADABLE, reason=why),
        lambda: coverage_read.read(found.files, form, root),
    )
    if got.state is CoverageState.MISSING and found.old:
        got = replace(got, reason=bounded(f"{got.reason}; {_older(found)}")[0])
    measured_by = given.name("COVERAGE_TOOL")
    got = replace(
        got,
        on_empty=given.pick("COVERAGE_ON_EMPTY", OnEmpty),
        tool=Tool(name=measured_by) if measured_by else got.tool,
        # kcov writes Cobertura; results.v1 keeps its whole numbers.
        format="kcov" if got.format and measured_by == "kcov" else got.format,
    )
    return marked(given, got.judged(minimums(given, got))), found


def minimums(given: Given, found: Coverage) -> dict[MetricName, str]:
    """Return the caller's thresholds by metric.

    ``COVERAGE_THRESHOLD`` is for the figure the tool calls its coverage:
    coverage.py's combined one where the file has it, else the lines. Its 0 means
    that there is none; a threshold for one metric can be 0. One for lines takes its
    place in every language, as the workflows' inputs have always promised.
    """
    wanted = {
        metric: value
        for name, metric in METRICS.items()
        if (value := given.percent(f"COVERAGE_THRESHOLD_{name}")) is not None
    }
    single = _general(given)
    if single and MetricName.LINES not in wanted:
        combined = MetricName.LINES_AND_BRANCHES
        wanted[combined if found.figure(combined) else MetricName.LINES] = single
    return wanted


def marked(given: Given, found: Coverage) -> Coverage:
    """Return the coverage; its threshold for lines names the one it replaced."""
    general = _general(given) if given.text("COVERAGE_THRESHOLD_LINES") else None
    marks = {MetricName.LINES: general}
    return replace(
        found,
        thresholds=tuple(
            replace(one, replaces=marks.get(one.metric)) for one in found.thresholds
        ),
    )


def _general(given: Given) -> str | None:
    """Return the threshold that is for no metric in particular; 0 is none."""
    single = given.percent("COVERAGE_THRESHOLD")
    return single if single and Fraction(single) else None


def moment(seconds: float) -> str:
    """Return a time of the runner's clock as the record writes it."""
    return f"{datetime.fromtimestamp(seconds, tz=timezone.utc):%Y-%m-%dT%H:%M:%S}Z"


def relative(given: Given, paths: Sequence[Path]) -> list[str]:
    """Return the paths of files that exist, as the record names them."""
    return [given.shown(path) for path in paths if path.is_file()]


def _read(
    found: Found, broken: Callable[[str], Part], reader: Callable[[], Part]
) -> Part:
    """Return what a reader says, or that the files cannot be read and why."""
    if found.broken:
        return broken(bounded(found.broken)[0])
    try:
        return reader()
    except UNFORESEEN as error:
        names = ", ".join(name for name, _ in found.files[:3])
        why = f"{names}: the reader stopped with {type(error).__name__}"
        return broken(bounded(why)[0])


def _older(found: Found) -> str:
    """Name a file that is left over from an earlier run."""
    return f"{found.old[0]} is older than this run"


def _why_missing(given: Given, found: Found, exit_code: int | None) -> list[str]:
    """Say what is known about a test report that is not there."""
    reasons = [_older(found)] if found.old else []
    status = given.text("JOB_STATUS")
    if exit_code is None and status == "cancelled":
        reasons.append("the job was cancelled before the tests ended")
    elif exit_code is None and status == "failure":
        reasons.append("the job had failed before the tests ended")
    return reasons

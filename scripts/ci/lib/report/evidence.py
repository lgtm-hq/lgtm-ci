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

from . import fresh
from .declare import CoverageState, MetricName, OnEmpty, Phase, TestsState, bounded
from .folders import Folders
from .given import Given, Misuse
from .measured import Coverage, NotMeasured, Scope, Tool
from .readers import Format, coverage_read, pytest_json, read
from .readers.gather import Report
from .readers.values import MAX_JSON_BYTES, Unreadable
from .tested import Tests

Part = TypeVar("Part")
OUTCOMES = ("success", "failure", "cancelled", "skipped", "")
MOST_LOST = 3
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
    """The files of this run, why there are none, and why one cannot be read.

    ``old`` names stale files under unused alternatives on the same line. ``paths``
    are the places of ``files``, which only this job may see.
    """

    files: tuple[tuple[str, bytes], ...] = ()
    lost: tuple[str, ...] = ()
    old: tuple[str, ...] = ()
    broken: str = ""
    written: float | None = None
    paths: tuple[Path, ...] = ()


def steps(given: Given) -> list[tuple[Phase, str, str]]:
    """Return phase, name and outcome of the steps the workflow lists."""
    rows = given.columns("STEPS", "'before-tests | name of the step | its outcome'")
    for phase, name, outcome in rows:
        if phase not in list(Phase) or outcome not in OUTCOMES or not name:
            raise Misuse(
                f"STEPS: {phase[:20]!r} must be one of {', '.join(Phase)}, "
                f"and {outcome[:20]!r} the step's outcome"
            )
    return [(Phase(phase), name, outcome) for phase, name, outcome in rows]


def began(given: Given) -> tuple[int, str]:
    """Return when the tests began, or why no file can be theirs.

    ``STARTED_AT`` is that time in seconds since 1970. A file from before is
    left over from another run, as on a runner that keeps its workspace. Without the
    time nobody knows which run a file is from. ``job`` stands for the time the job
    began, for a caller who does not know when its own step ran the tests.
    The result is in nanoseconds, as the file system has them.
    """
    ran = [outcome for phase, _, outcome in steps(given) if phase is Phase.TESTS]
    if ran and not given.text("EXIT_CODE") and set(ran) <= {"skipped", ""}:
        return 0, "the tests did not start"
    by_job = given.text("STARTED_AT") == fresh.JOB
    started = fresh.job_began(given) if by_job else fresh.moment_of(given)
    if started is None:
        return 0, "the time the tests started is not known"
    return started, ""


def find(given: Given, name: str, since: int = 0, unknown: str = "") -> Found:
    """Return the content of the files a variable names.

    Args:
        given: The environment.
        name: The variable with paths and globs.
        since: The time before which a file is not of this run.
        unknown: Why no file can be trusted; none is opened then.

    Returns:
        The files. Every line needs one of this run: when one of several has none,
        the others alone would hide what is missing, so this is a file that cannot
        be read.
    """
    lines = given.options(name)
    if unknown:
        return _unread(given, lines, unknown)
    files: dict[Path, tuple[str, bytes, float, Path]] = {}
    lost: list[str] = []
    stale: list[str] = []
    old: list[str] = []
    try:
        for line in lines:
            own, late = _of_line(given, line, since, old)
            if not own and not late:
                lost.append(" and ".join(given.why_none(part) for part in line))
            stale.extend(late)
            for path, content in own.items():
                files.setdefault(path, content)
    except Unreadable as error:
        return Found(broken=str(error))
    if files and stale:
        return Found(broken=_mixed(stale, files))
    if files and lost:
        return Found(broken="; ".join(lost[:MOST_LOST]))
    return Found(
        tuple((shown, raw) for shown, raw, *_ in files.values()),
        tuple([*stale, *lost][:MOST_LOST]),
        tuple(old),
        written=max((written for *_, written, _ in files.values()), default=None),
        paths=tuple(path for *_, path in files.values()),
    )


def _unread(given: Given, lines: list[list[str]], why: str) -> Found:
    """Name one file without opening it when the run has no start time."""
    for line in lines:
        for part in line:
            if paths := given.regular(part):
                return Found(lost=(f"{given.shown(paths[0])} is not read: {why}",))
    return Found(lost=(why,))


def _mixed(stale: list[str], files: dict[Path, tuple[str, bytes, float, Path]]) -> str:
    """Name both sets and keep the remedy visible even for long lists."""
    current = ", ".join(shown for shown, *_ in files.values())
    advice = "Clean the folder before the run"
    return bounded(f"{advice}. {'; '.join(stale)}. Cannot report only {current}")[0]


def _of_line(
    given: Given, options: list[str], since: int, skipped: list[str]
) -> tuple[dict[Path, tuple[str, bytes, float, Path]], list[str]]:
    """Use the first option with current files, including its stale matches.

    Only stale files of other options are warnings. With no current file,
    the stale files explain why this required line supplied no result.
    """
    found: dict[Path, tuple[str, bytes, float, Path]] = {}
    stale: list[str] = []
    old: list[str] = []
    for option in options:
        late: list[str] = []
        chosen = bool(found)
        for path in given.regular(option):
            shown = given.shown(path)
            try:
                about = path.stat()
                if why := fresh.too_old(given, path, about.st_mtime_ns, since):
                    late.append(f"{shown} {why}")
                elif not chosen:
                    if about.st_size > MAX_JSON_BYTES:
                        raise Unreadable(f"{shown}: larger than {MAX_JSON_BYTES} bytes")
                    found.setdefault(
                        path.resolve(),
                        (shown, path.read_bytes(), about.st_mtime, path),
                    )
            except OSError as error:
                if not chosen:
                    raise Unreadable(
                        f"{shown}: {error.strerror or 'cannot be read'}"
                    ) from error
        if found and not chosen:
            stale = late
        else:
            old.extend(late)
    if not found:
        return {}, old
    skipped.extend(old)
    return found, stale


def tests(given: Given, found: Found, form: Format, exit_code: int | None) -> Report:
    """Return what the test files say."""
    root = Folders(given).root_in(raw for _, raw in found.files)
    got = _read(
        found,
        lambda why: Report(tests=Tests(state=TestsState.UNREADABLE, reason=why)),
        lambda: read(
            form,
            found.files,
            root,
            exit_code,
            Tool(name=given.text("TOOL"), version=given.name("TOOL_VERSION")),
        ),
    )
    if got.tests.state is TestsState.MISSING:
        why = "; ".join(
            [got.tests.reason or "", *_why_missing(given, found, exit_code)]
        )
        got = replace(got, tests=replace(got.tests, reason=bounded(why)[0]))
    if form is Format.PYTEST and got.tests.expected_failures:
        got = replace(got, tests=_reasons(given, got.tests))
    return got


def _reasons(given: Given, found: Tests) -> Tests:
    """Return the tests with the reasons of pytest's marks, from ``JUNIT_FILE``.

    Its JSON report does not have them. A JUnit file that is missing, old or broken
    changes nothing: the reason stays unknown.
    """
    since, unknown = began(given)
    beside = find(given, "JUNIT_FILE", since, unknown)
    try:
        for _, raw in beside.files:
            found = pytest_json.with_reasons(found, raw)
    except (Unreadable, *UNFORESEEN):
        print(
            "The reasons of expected failures are not known: JUNIT_FILE is unreadable"
        )
    return found


def coverage(given: Given, found: Found) -> Coverage:
    """Return what the coverage files say, with the caller's thresholds judged."""
    if not given.flag("COVERAGE"):
        return Coverage(state=CoverageState.NOT_REQUESTED)
    form = given.pick("COVERAGE_FORMAT", coverage_read.Format)
    got = _read(
        found,
        lambda why: Coverage(state=CoverageState.UNREADABLE, reason=why),
        lambda: coverage_read.read(found.files, form),
    )
    if got.state is CoverageState.MISSING and found.lost:
        why = "; ".join([got.reason or "", *found.lost])
        got = replace(got, reason=bounded(why)[0])
    if given.text("COVERAGE_NOT_MEASURED"):
        got = _scoped(given, got, found)
    named = given.name("COVERAGE_TOOL")
    same = got.tool and named and got.tool.name.casefold() == named.casefold()
    got = replace(
        got,
        on_empty=given.pick("COVERAGE_ON_EMPTY", OnEmpty),
        # The file knows the version; the workflow only the name.
        tool=Tool(name=named) if named and not same else got.tool,
    )
    return marked(given, got.judged(minimums(given, got)))


def _scoped(given: Given, got: Coverage, found: Found) -> Coverage:
    """Return the coverage with the files that the run could not measure.

    A list that is named and is lost, old or cannot be read makes the coverage
    unreadable: the percentage would stand alone, as if it were about every file.
    """
    beside = find(given, "COVERAGE_NOT_MEASURED", *began(given))
    if not beside.files:
        if got.state is not CoverageState.MEASURED:
            return got  # no percentage that could stand alone
        why = beside.broken or "; ".join(beside.lost)
        reason = bounded(f"The list of files that were not measured: {why}")[0]
        return Coverage(state=CoverageState.UNREADABLE, reason=reason)
    name, raw = beside.files[0]
    try:
        return scoped(got, found.files, coverage_read.not_measured(raw))
    except UNFORESEEN as error:
        why = bounded(f"{name}: {error}")[0]
        return Coverage(state=CoverageState.UNREADABLE, reason=why)


def scoped(
    got: Coverage,
    files: Sequence[tuple[str, bytes]],
    missing: tuple[NotMeasured, ...],
) -> Coverage:
    """Return the coverage with what its files count and what they do not."""
    if got.state not in (CoverageState.MEASURED, CoverageState.NOTHING_TO_MEASURE):
        return got
    counted = coverage_read.source_files(files)
    return replace(got, scope=Scope(files=counted, not_measured=missing))


def minimums(given: Given, found: Coverage) -> dict[MetricName, str]:
    """Return the caller's thresholds by metric.

    A threshold never moves and never disappears. ``COVERAGE_THRESHOLD`` is for the
    figure the tool calls its coverage: coverage.py's combined one where the files
    hold it, else the lines. It stays there when several files could not join that
    figure, and is then not measured. Its 0 means that there is none; a threshold
    for one metric can be 0. One for lines takes its place in every language, as
    the workflows' inputs have always promised.

    ``ONLY_MEASURED`` is for a job that gets a threshold for every metric and whose
    tool has only some. It takes one away in a single case:

    - the files were read and hold no such metric: the tool never reports it;

    and keeps it in the two others, where it is not measured and blocks:

    - the files hold the metric, and several of them could not join it;
    - nothing was read, so nobody knows what the tool would have reported.
    """
    wanted = {
        metric: value
        for name, metric in METRICS.items()
        if (value := given.percent(f"COVERAGE_THRESHOLD_{name}")) is not None
    }

    def held(name: MetricName) -> bool:
        """Tell whether the files hold a metric, joined or left out."""
        return found.figure(name) is not None or name in found.left_out

    if given.flag("ONLY_MEASURED") and found.state is CoverageState.MEASURED:
        wanted = {name: least for name, least in wanted.items() if held(name)}
    single = _general(given)
    if single and MetricName.LINES not in wanted:
        combined = MetricName.LINES_AND_BRANCHES
        wanted[combined if held(combined) else MetricName.LINES] = single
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


def _why_missing(given: Given, found: Found, exit_code: int | None) -> list[str]:
    """Say what is known about a test report that is not there."""
    reasons = list(found.lost)
    status = given.text("JOB_STATUS")
    ended = {out for phase, _, out in steps(given) if phase is Phase.TESTS}
    if ended & {"success", "failure"}:
        return reasons
    if exit_code is None and status == "cancelled":
        reasons.append("the job was cancelled before the tests ended")
    elif exit_code is None and status == "failure":
        reasons.append("the job had failed before the tests ended")
    return reasons

# SPDX-License-Identifier: MIT
"""Read the event stream of ``go test -json`` (#2123).

One line is one event. Test names are unique in a package, so a test that ran
again is an attempt of the same test:

- in one run of its package (``-count``) any failure is a failure, because Go
  fails the package with it;
- in a later run of the package (gotestsum's ``--rerun-fails``) the test was
  retried, and a pass then makes it flaky.

A test with subtests is a test too, as Go counts it. A package that failed in its
last run without a failed test did not build or broke outside its tests.

The stream does not name the version of Go. It has no total to check against.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field, replace
from typing import Any

from ..declare import Clock, instant
from ..model import Timing
from ..tested import Test
from .forms import GO, without_stack
from .gather import About, Case, Found, Outcome, entry, settle
from .places import go_broken, go_log, go_said, where
from .values import MAX_JSON_BYTES, Unreadable, load, may, need, number, timing, utc

ENDS = {"pass": Outcome.PASSED, "fail": Outcome.FAILED, "skip": Outcome.SKIPPED}


@dataclass
class _Attempt:
    """One run of one test: its output and how it ended."""

    output: list[str] = field(default_factory=list)
    #: The lines that Go marks as the failure, from 1.26 on.
    errors: list[str] = field(default_factory=list)
    end: Outcome | None = None

    def close(self, action: str) -> None:
        """Take the end of the test; a failure stays one, whatever follows it."""
        end = ENDS.get(action)
        if end and self.end is not Outcome.FAILED:
            self.end = end


@dataclass
class _Package:
    """One run of one package."""

    tests: dict[str, list[_Attempt]] = field(default_factory=dict)
    output: list[str] = field(default_factory=list)
    end: Outcome | None = None
    build: str = ""


@dataclass
class _Stream:
    """The events of a stream, sorted by package."""

    packages: dict[str, list[_Package]] = field(default_factory=dict)
    #: The output of each build, by the import path the events name.
    builds: dict[str, list[str]] = field(default_factory=dict)
    #: The builds that failed.
    failed: list[str] = field(default_factory=list)
    #: The first and the last time.
    times: list[str] = field(default_factory=list)
    gaps: list[str] = field(default_factory=list)

    def take(self, event: dict[str, Any]) -> None:
        """Take one event."""
        action = need(event, "Action", str)
        when = utc(may(event, "Time", str))
        if when:
            self.times = [
                min([when, *self.times], key=_order),
                max([when, *self.times], key=_order),
            ]
        if action.startswith("build-"):
            names = (may(event, name, str) for name in ("ImportPath", "Package"))
            path = next(filter(None, names), "(no name)")
            output = may(event, "Output", str) or ""
            self.builds.setdefault(path, []).append(output)
            if action == "build-fail":
                self.failed.append(path)
        elif may(event, "Package", str):
            runs = self.packages.setdefault(event["Package"], [])
            if _event(runs, event, action):
                self.gaps.append(f"{event['Test']} ended twice in one run")
        elif action in ("start", "run", *ENDS):
            what = may(event, "Test", str) or "a package"
            self.gaps.append(f"{what} has {action!r}, and its package has no name")
        if "fail" in action and action not in ("fail", "build-fail"):
            self.gaps.append(f"an event says {action[:80]!r}")

    def timing(self) -> Timing | None:
        """Return the time from the first event to the last."""
        if not self.times:
            return None
        first, last = self.times
        spent = (instant(last) - instant(first)).total_seconds()
        return timing(
            seconds=number(f"{spent:.6f}"),
            started=first,
            finished=last,
            measures=Clock.WALL_CLOCK,
        )


def read(raw: bytes, root: str | None = None) -> Found:
    """Read a stream.

    Args:
        raw: The content of the file.
        root: The job's workspace; paths below it become relative to it.

    Returns:
        What the file holds.
    """
    if len(raw) > MAX_JSON_BYTES:
        raise Unreadable(f"larger than {MAX_JSON_BYTES} bytes")
    stream = _Stream()
    for index, line in enumerate(raw.split(b"\n"), start=1):
        if line.strip():
            try:
                stream.take(load(line))
            except Unreadable as error:
                why = f"line {index} is no event of go test -json: {error}"
                raise Unreadable(why) from None
    if not stream.packages:
        raise Unreadable("no event of a package")
    found = Found(about=About(timing=stream.timing(), retries=True))
    for name, runs in stream.packages.items():
        _package(found, name, runs, root)
        for run in runs:
            if run.end is Outcome.FAILED and not _failures(run):
                output = stream.builds.get(run.build, []) if run.build else run.output
                _broken(found, name, output, root)
    # A build that no package names as the reason of its own failure.
    named = {run.build for runs in stream.packages.values() for run in runs}
    for build in dict.fromkeys(stream.failed):
        if build not in named:
            _broken(found, build, stream.builds[build], root)
    for why in stream.gaps:
        found.missing(why)
    return found


def _order(time: str) -> tuple[str, str]:
    """Return what sorts times of the record, which can have decimals or none."""
    return time[:19], time[19:-1]


def _broken(found: Found, name: str, output: list[str], root: str | None) -> None:
    """Add a package or a build that failed outside a test."""
    place, message = go_broken("".join(output))
    found.outside(id=name, message=without_stack(message, GO), **where(place, root))


def _event(runs: list[_Package], event: dict[str, Any], action: str) -> bool:
    """Take one event of a package; return whether a test ended a second time."""
    if action == "start" or not runs or runs[-1].end:
        runs.append(_Package())
    run, name = runs[-1], may(event, "Test", str)
    output = may(event, "Output", str) or ""
    if name is None:
        run.output.append(output)
        run.end = ENDS.get(action, run.end)
        run.build = may(event, "FailedBuild", str) or run.build
        return False
    attempts = run.tests.setdefault(name, [])
    if action == "run" or not attempts:
        attempts.append(_Attempt())
    attempt = attempts[-1]
    attempt.output.append(output)
    if (may(event, "OutputType", str) or "").startswith("error"):
        attempt.errors.append(output)
    twice = attempt.end is not None and action in ENDS
    attempt.close(action)
    return twice


def _failures(run: _Package) -> bool:
    """Tell whether a test failed in a run of a package that failed."""
    ends = [attempt.end for attempts in run.tests.values() for attempt in attempts]
    return any(end in (Outcome.FAILED, None) for end in ends)


def _package(found: Found, name: str, runs: list[_Package], root: str | None) -> None:
    """Add the tests of a package, each with all its attempts."""
    tests: dict[str, list[Case]] = {}
    number_of: Counter[str] = Counter()
    if not all(run.end for run in runs):
        found.missing(f"{name} did not finish")
    for run in runs:
        for test, attempts in run.tests.items():
            names = {"id": test, "suite": name, "name": test}
            read_ones = [_case(names, attempt, run, root) for attempt in attempts]
            cases = [case for case in read_ones if case is not None]
            if len(cases) < len(attempts) and run.end:
                found.missing(f"{test} did not end")
            if cases:
                number_of[test] += len(cases)
                failed = [case for case in cases if case.outcome is Outcome.FAILED]
                tests.setdefault(test, []).append((failed or cases)[-1])
    for test, cases in tests.items():
        settled = settle(cases)
        if number_of[test] > 1:
            again = replace(settled.test, attempts=number_of[test])
            settled = Case(settled.outcome, again)
        found.cases.append(settled)


def _case(
    names: dict[str, str], attempt: _Attempt, run: _Package, root: str | None
) -> Case | None:
    """Return one attempt of a test, or None when nothing says how it ended."""
    end = attempt.end
    if end is None:
        if run.end is not Outcome.FAILED:
            return None
        end = Outcome.FAILED  # the package ended in the middle of this test
    text = "".join(attempt.output)
    place, texts = None, dict(names)
    if end is Outcome.FAILED:
        # Newer versions of Go say which lines are the failure.
        errors = "".join(attempt.errors)
        marked = go_log(errors)
        said = (marked[0][0], errors) if marked else go_said(text)
        place, text = said or (None, "")
        texts["message"] = without_stack(text, GO)
    elif end is Outcome.SKIPPED:
        logged = go_log(text)
        place, texts["reason"] = logged[-1] if logged else (None, "")
    return Case(outcome=end, test=entry(Test, **where(place, root), **texts))

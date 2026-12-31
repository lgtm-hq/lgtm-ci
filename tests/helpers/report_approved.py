# SPDX-License-Identifier: MIT
"""The five reports the maintainer approved, as records with their real numbers.

The repository names are made up; counts, places, times and coverage are those of
the runs behind the approved examples (#2123).
"""

from __future__ import annotations

from dataclasses import replace
from importlib import import_module
from typing import Any

import report_build as sample

view: Any = import_module("report.view")
table: Any = import_module("report.table")
tested: Any = sample.tested
model: Any = sample.model
measured: Any = sample.measured
declare: Any = sample.declare

HEAD = "8c03896712e689978e81ab63954bc88cfe83d485"
MERGE = "7b05ac367b72958fa4543c6b24b6b6823b23f952"
OTHER = "db9c474a4c7d45ed99c49f3c2819afe904d192a8"
MESSAGE = (
    "assertpy.AssertionFailure: Expected "
    "<{'cb1e72832766e57d03440b666c40aba5cb6d3111'}> to be equal to "
    "<{'802555b65be01bfb9f0581e83004bd892984d78b'}>, but was not."
)
SKIPPED_FILE = "tests/media/test_audio_ffprobe.py"
SKIPPED_NAME = "test_cut_file_is_never_reported_complete[0.5-opus_frag.mp4]"
FAILURES = (
    (
        "tests/test_caller_egress_presets_workflow.py",
        "test_the_table_was_read_at_the_pinned_lgtm_ci_commit",
        176,
    ),
    (
        "tests/test_workflow_egress_allowlists.py",
        "test_preset_hosts_were_read_at_the_pinned_lgtm_ci_commit",
        360,
    ),
)
VERSIONS = {
    "3.11": (10366, 415, 256),
    "3.12": (10368, 413, 372),
    "3.13": (10368, 413, 223),
    "3.14": (10368, 413, 282),
    "3.15": (10368, 413, 376),
}


def tests(passed: int, skipped: int, *failures: tuple[str, str, int]) -> Any:
    """Return counted tests with named failures."""
    named = tuple(
        tested.Test(
            id=f"{file}::{name}", name=name, file=file, line=line, message=MESSAGE
        )
        for file, name, line in failures
    )
    return tested.Tests(
        state=declare.TestsState.COUNTED,
        counts=tested.Counts(passed=passed, failed=len(named), skipped=skipped),
        failed=tested.Named(tests=named, omitted=0) if named else None,
    )


def coverage(minimum: str | None, **figures: tuple[int, int]) -> Any:
    """Return measured coverage; the threshold is for the combined figure."""
    metrics = {
        name: measured.Metric(covered=covered, total=total)
        for name, (covered, total) in figures.items()
    }
    found = measured.Coverage(
        state=declare.CoverageState.MEASURED, metrics=measured.Metrics(**metrics)
    )
    limits = {declare.MetricName.LINES_AND_BRANCHES: minimum} if minimum else {}
    return found.judged(limits)


def run(
    number: int, commit: str = HEAD, job: int = 1, merged: str | None = None
) -> Any:
    """Return a run of a made-up repository."""
    base = "https://github.com/example/project"
    return model.Run(
        id=number,
        attempt=1,
        server_url="https://github.com",
        repository="example/project",
        job_url=f"{base}/actions/runs/{number}/job/{job}",
        head_commit=commit,
        tested_commit=merged,
    )


def python(version: str = "3.13") -> dict[str, Any]:
    """Return the tools of the Python runs."""
    return {
        "tool": measured.Tool(name="pytest"),
        "runtime": measured.Tool(name="Python", version=version),
        "package_manager": measured.Tool(name="uv"),
    }


def files(number: int) -> tuple[Any, ...]:
    """Return the files of a run with their links."""
    base = f"https://github.com/example/project/actions/runs/{number}/artifacts"
    kinds = ("report", "coverage", "files")
    return tuple(
        model.Artifact(kind=kind, url=f"{base}/{index}")
        for index, kind in enumerate(kinds, 1)
    )


def timing(minutes: int, seconds: int, finished: str) -> Any:
    """Return a duration and an end."""
    return model.Timing(
        duration_ms=(minutes * 60 + seconds) * 1000,
        measures=declare.Clock.WALL_CLOCK,
        finished=finished,
    )


def first_skipped(number: int) -> Any:
    """Return the first skipped test of the run and how many more there are."""
    test = tested.Test(
        id=f"{SKIPPED_FILE}::{SKIPPED_NAME}",
        name=SKIPPED_NAME,
        file=SKIPPED_FILE,
        line=742,
        reason="Skipped: ffprobe not installed",
    )
    return tested.Named(tests=(test,), omitted=number - 1)


def approved() -> dict[int, tuple[tuple[Any, ...], Any, Any]]:
    """Return the approved cases: jobs, options and how all jobs ended."""
    failure = table.Job.FAILURE
    failed = sample.record(
        replace(tests(10368, 413, *FAILURES), skipped=first_skipped(413)),
        **python(),
        run=run(52656218842, merged=MERGE),
        timing=timing(7, 17, "2026-12-30T01:47:04Z"),
        coverage=coverage(
            "85",
            lines=(20708, 21067),
            branches=(6117, 6352),
            lines_and_branches=(26825, 27419),
        ),
        artifacts=files(52656218842),
    )
    passed = sample.record(
        tests(3608, 135),
        **python(),
        run=run(52650120638, commit=OTHER),
        timing=timing(4, 3, "2026-12-30T01:03:06Z"),
        coverage=coverage(
            "85",
            lines=(12731, 13258),
            branches=(3033, 3584),
            lines_and_branches=(15764, 16842),
        ),
        artifacts=files(52650120638),
    )
    versions = [
        sample.record(
            tests(count, skipped, *FAILURES),
            **python(version),
            run=run(52656218842, job=index),
            leg=model.Leg(
                leg_id=version,
                key="python-version",
                group=declare.Group.MATRIX,
                members=tuple(VERSIONS),
            ),
            timing=model.Timing(duration_ms=seconds * 1000),
        )
        for index, (version, (count, skipped, seconds)) in enumerate(
            VERSIONS.items(), 1
        )
    ]
    frontend = sample.record(
        tests(237, 0),
        coverage=coverage(
            None,
            lines=(398, 418),
            branches=(217, 245),
            functions=(167, 185),
            statements=(411, 435),
        ),
        tool=measured.Tool(name="vitest"),
    )
    stopped = sample.record(
        sample.without_counts("missing", "The step before the tests failed"),
        **python(),
        run=run(52656218842),
        failed_step=model.FailedStep(
            name="Install dependencies",
            exit_code=1,
            phase=declare.Phase.BEFORE_TESTS,
        ),
        timing=model.Timing(finished="2026-12-30T01:47:04Z"),
    )
    options = view.Options
    fields = "Environment: staging\nBuild: 1648"
    return {
        1: (
            view.line_up([failed], {"": failure}),
            options(
                title="Python Tests", comment_fields=fields, comment_extras="skipped"
            ),
            None,
        ),
        2: (
            view.line_up([passed], {"": table.Job.SUCCESS}),
            options(title="Python Tests", comment_fields="Environment: staging"),
            None,
        ),
        3: (
            view.line_up(versions),
            options(title="🐍 Python Compatibility"),
            failure,
        ),
        4: (view.line_up([frontend]), options(title="🎨 Frontend Checks"), None),
        5: (
            view.line_up([stopped], {"": failure}),
            options(title="Python Tests"),
            None,
        ),
    }

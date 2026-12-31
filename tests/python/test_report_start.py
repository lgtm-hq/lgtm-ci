# SPDX-License-Identifier: MIT
"""A report from before the tests is never one of this run (#2123)."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

import pytest
import report_run as run
from assertpy import assert_that
from report import fresh

SECOND = 10**9
TAP = "1..1\nok 1 adds\n"


def _write(flow: run.Workflow, started: str) -> dict[str, str]:
    """Write the record of a job that left ``out.tap``; return the outputs."""
    given = {"TESTS_FORMAT": "tap", "TESTS_FILES": "out.tap", "EXIT_CODE": "0"}
    code = flow.run("write", RESULTS_V2_OUTPUT="r.json", STARTED_AT=started, **given)
    assert_that(code).is_equal_to(0)
    outputs: dict[str, str] = flow.outputs()
    return outputs


def _start(flow: run.Workflow) -> str:
    """Run the command ``start`` and return its output."""
    assert_that(flow.run("start")).is_equal_to(0)
    started: str = flow.outputs()["started-at"]
    return started


@pytest.mark.parametrize("before", [True, False])
def test_a_file_of_the_same_second_belongs_to_its_side(
    tmp_path: Path, before: bool
) -> None:
    """Written right before the start it is old; right after it is of this run."""
    flow = run.Workflow(tmp_path)
    report = tmp_path / "out.tap"
    if before:
        report.write_text(TAP, encoding="utf-8")
    started = _start(flow)
    if not before:
        report.write_text(TAP, encoding="utf-8")
    assert_that(_write(flow, started)["passed"]).is_equal_to(str(not before).lower())
    assert_that([one.name for one in tmp_path.glob(".lgtm-ci-*")]).is_empty()


def test_a_file_system_that_knows_only_seconds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The start waits for its clock, so a file of the second before is still old."""
    clock, real = [time.time_ns()], os.utime

    def coarse(path: Path) -> None:
        """Give a file the time as such a file system keeps it."""
        clock[0] += 300_000_000
        whole = clock[0] // SECOND * SECOND
        real(path, ns=(whole, whole))

    for name in ("old", "new"):
        (tmp_path / name).touch()
    coarse(tmp_path / "old")
    monkeypatch.setattr(fresh.os, "utime", coarse)
    monkeypatch.setattr(fresh.time, "sleep", lambda _: None)
    started = fresh.tick(tmp_path)
    assert_that(started).matches(r"^[0-9]+\.000000000$")
    coarse(tmp_path / "new")
    limit = int(started.partition(".")[0]) * SECOND
    old, new = ((tmp_path / name).stat().st_mtime_ns for name in ("old", "new"))
    assert_that(old).is_less_than(limit)
    assert_that(new).is_greater_than_or_equal_to(limit)


@pytest.mark.parametrize(
    ("written", "says"),
    [(100.4, "nobody can tell"), (99.9, "older than this run"), (101.0, "")],
)
def test_a_start_in_whole_seconds_leaves_one_second_open(
    tmp_path: Path, written: float, says: str
) -> None:
    """A caller's own ``date +%s`` cannot tell a file of that second, so it is red."""
    flow = run.Workflow(tmp_path)
    (tmp_path / "out.tap").write_text(TAP, encoding="utf-8")
    os.utime(tmp_path / "out.tap", (written, written))
    outputs = _write(flow, "100")
    assert_that(outputs["passed"]).is_equal_to(str(not says).lower())
    record = (tmp_path / "r.json").read_text("utf-8")
    assert_that(record).contains(says)


@pytest.mark.parametrize("started", ["1e5", "-1", "100.", "now", "1.0000000001"])
def test_a_start_that_is_no_time_is_a_mistake(tmp_path: Path, started: str) -> None:
    """The workflow gave it, so the command says so and stops."""
    flow = run.Workflow(tmp_path)
    given = {"TESTS_FORMAT": "tap", "TESTS_FILES": "out.tap", "STARTED_AT": started}
    assert_that(flow.run("write", RESULTS_V2_OUTPUT="r", **given)).is_equal_to(2)


@pytest.mark.parametrize(
    ("made", "written", "green"),
    [
        ("1767000000.1", 1767000000.1, False),  # both eight tenths before the job
        ("1767000000.95", 1767000000.95, True),
        ("1767000000.1", 1767000005.0, False),  # a checkout made the old file new
        ("1767000000", 1767000005.0, False),  # nobody can tell
        ("1767000001", 1767000005.0, True),
        ("1766999999", 1767000005.0, False),
    ],
)
def test_a_report_from_before_the_job_in_the_same_second(
    tmp_path: Path, made: str, written: float, green: bool
) -> None:
    """A time is compared as exactly as it is written."""
    flow = run.Workflow(tmp_path)
    os.utime(tmp_path / "_github_workflow", (1767000000.9, 1767000000.9))
    source = run.samples.RUNNERS / "pytest/passed/pytest-report.json"
    data = json.loads(source.read_text("utf-8"))
    text = json.dumps(data | {"created": 0}).replace(
        '"created": 0', f'"created": {made}', 1
    )
    (tmp_path / "r.json").write_text(text, encoding="utf-8")
    os.utime(tmp_path / "r.json", (written, written))
    given = {"TESTS_FORMAT": "pytest-json", "TESTS_FILES": "r.json", "TOOL": "pytest"}
    code = flow.run(
        "write", RESULTS_V2_OUTPUT="o", STARTED_AT="job", STRICT="true", **given
    )
    assert_that(code).is_equal_to(0)
    assert_that(flow.outputs()["passed"]).is_equal_to(str(green).lower())


@pytest.mark.parametrize(
    ("form", "made", "green"),
    [
        ("json", "2025-12-28T09:00:00.5", False),
        ("json", "2025-12-30T09:00:00.5", True),
        ("xml", "1766900000123", False),  # coverage.py: milliseconds
        ("xml", "1767100000123", True),
        ("xml", "1767000000195", True),  # in the second in which the job began
        ("xml", "946684800000", False),
        ("xml", "1766900000", True),  # seconds, which SOURCE_DATE_EPOCH can set
        ("xml", "0", True),  # says nothing
    ],
)
def test_coverage_that_came_with_the_checkout_is_not_of_this_run(
    tmp_path: Path, form: str, made: str, green: bool
) -> None:
    """The file is new on the disk; its own time says that it is from before."""
    flow = run.Workflow(tmp_path)
    os.utime(tmp_path / "_github_workflow", (1767000000, 1767000000))
    if form == "json":
        source = run.samples.RUNNERS / "pytest/passed/coverage.json"
        data = json.loads(source.read_text("utf-8"))
        data["meta"]["timestamp"] = made
        text = json.dumps(data)
    else:
        text = (
            f'<coverage version="7" timestamp="{made}" lines-valid="1" '
            'lines-covered="1" line-rate="1"><packages><package name="a"><classes>'
            '<class name="a" filename="a.py"><lines><line number="1" hits="1"/></lines>'
            "</class></classes></package></packages></coverage>"
        )
    (tmp_path / "cov").write_text(text, encoding="utf-8")
    tests = run.samples.RUNNERS / "pytest/passed/pytest-report.json"
    (tmp_path / "r.json").write_bytes(tests.read_bytes())
    given = {"TESTS_FORMAT": "pytest-json", "TESTS_FILES": "r.json", "TOOL": "pytest"}
    given |= {"COVERAGE": "true", "COVERAGE_FILES": "cov"}
    record = flow.write(**given, STARTED_AT="job")
    assert_that(str(record.coverage.state)).is_equal_to(
        "measured" if green else "missing"
    )
    if not green:
        assert_that(record.coverage.reason).contains("cov is older than this run")

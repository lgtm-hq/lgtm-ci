# SPDX-License-Identifier: MIT
"""Complete and incomplete sets of report files through both commands (#2123)."""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path
from typing import Any

import pytest
import report_run as run
from assertpy import assert_that
from report import gate, publish
from report.given import Given

RUNNERS = run.samples.RUNNERS


@pytest.mark.parametrize("code", ["", "0", "5"])
@pytest.mark.parametrize(
    "cases", [("no-tests",), ("no-tests", "passed"), ("passed", "no-tests")]
)
def test_pytest_empty_file_is_complete(
    tmp_path: Path, code: str, cases: tuple[str, ...]
) -> None:
    """A pytest file with exit 5 explains itself when it has no tests."""
    flow = run.Workflow(tmp_path, TOOL="pytest")
    for case in cases:
        shutil.copy(
            RUNNERS / "pytest" / case / "pytest-report.json", tmp_path / f"{case}.json"
        )
    record = flow.write(
        TESTS_FORMAT="pytest-json",
        TESTS_FILES="\n".join(f"{case}.json" for case in cases),
        EXIT_CODE=code,
    )
    text = flow.report()
    assert_that(text).does_not_contain("incomplete")
    if len(cases) == 1:
        assert_that(str(record.tests.state)).is_equal_to("none-found")
    else:
        assert_that(record.tests.counts.passed).is_equal_to(2)
        assert_that(text).contains("1 file held no tests")
        assert_that(gate.passes(record)).is_true()


@pytest.mark.parametrize("summary", [True, False])
def test_strict_sees_the_callers_exit_before_a_mixed_run(
    tmp_path: Path, summary: bool
) -> None:
    """Only the non-strict caller accepts exit 5 beside a file with tests."""
    flow = run.Workflow(
        tmp_path, TOOL="pytest", TESTS_FORMAT="pytest-json", EXIT_CODE="5"
    )
    for case in ("no-tests", "passed"):
        data = json.loads(
            (RUNNERS / "pytest" / case / "pytest-report.json").read_bytes()
        )
        if summary:
            del data["tests"]
        (tmp_path / f"{case}.result").write_text(json.dumps(data))
    empty = flow.write(TESTS_FILES="no-tests.result", STRICT="true")
    assert_that(str(empty.tests.state)).is_equal_to("none-found")
    assert_that(empty.exit_code).is_none()
    mixed = flow.write(TESTS_FILES="*.result", STRICT="true")
    assert_that(str(mixed.tests.state)).is_equal_to("unreadable")
    assert_that(mixed.tests.reason).contains("exit code 5", "counts 2")
    plain = flow.write(TESTS_FILES="*.result")
    assert_that(gate.passes(plain)).is_true()
    assert_that(plain.tests.reason).contains("1 file held no tests")


@pytest.mark.parametrize("form", ["tap", "junit"])
def test_a_clean_empty_file_is_named_beside_tests(tmp_path: Path, form: str) -> None:
    """A clean empty suite is not a missing or damaged file."""
    empty, full = (
        ("1..0", "1..1\nok 1 yes")
        if form == "tap"
        else (
            '<testsuite tests="0"/>',
            '<testsuite tests="1"><testcase name="yes"/></testsuite>',
        )
    )
    flow = run.Workflow(tmp_path)
    (tmp_path / "empty").write_text(empty)
    (tmp_path / "full").write_text(full)
    record = flow.write(TESTS_FORMAT=form, TESTS_FILES="empty\nfull")
    assert_that(gate.passes(record)).is_true()
    assert_that(flow.report()).contains("1 file held no tests")


@pytest.mark.parametrize("cases", [("passed", "no-tests"), ("no-tests", "passed")])
def test_an_empty_pytest_shard_does_not_fail_its_neighbour(
    tmp_path: Path, cases: tuple[str, str]
) -> None:
    """The empty shard has an exit code of 5 and the other ran two passing tests."""
    flow = run.Workflow(tmp_path, TOOL="pytest", SHARD_TOTAL="2")
    for index, case in enumerate(cases, 1):
        flow.write_case(
            RUNNERS / "pytest" / case,
            str(index),
            SHARD_INDEX=str(index),
            COVERAGE="false",
        )
    text = flow.report()
    assert_that(flow.outputs()).contains_entry(
        {"status": "passed"}, {"tests-total": "2"}, {"passed": "true"}
    )
    assert_that(text).contains("1 shard held no tests").does_not_contain("incomplete")


def _clean(flow: run.Workflow, tool: str, index: str) -> None:
    """Use only the first, passing spec when the fixture has no separate clean run."""
    if tool != "playwright":
        flow.write_case(
            RUNNERS / tool / "passed", index, SHARD_INDEX=index, COVERAGE="false"
        )
        return
    route = run.ROUTES[tool]
    data = json.loads((RUNNERS / tool / "flaky" / route.tests).read_bytes())
    data["suites"][0]["specs"] = data["suites"][0]["specs"][:1]
    data["stats"]["flaky"] = 0
    (flow.root / route.tests).write_text(json.dumps(data))
    flow.write(
        index,
        SHARD_INDEX=index,
        TESTS_FORMAT=route.form,
        TESTS_FILES=route.tests,
        EXIT_CODE="0",
    )


@pytest.mark.parametrize("tool", run.ROUTES)
@pytest.mark.parametrize("first", [True, False])
@pytest.mark.parametrize("retry", [True, False])
def test_complete_runner_shards_keep_exact_retries(
    tmp_path: Path, tool: str, first: bool, retry: bool
) -> None:
    """Every runner with a retry fixture also gets a run with no retries."""
    flow = run.Workflow(tmp_path, TOOL=tool, SHARD_TOTAL="2", FLAKY_TESTS="fail")
    flaky = RUNNERS / tool / "flaky"
    has_retry = retry and flaky.is_dir()
    index = "1" if first else "2"
    if retry and not has_retry:
        # These tools have no retry fixture. Re-running a failed job must not
        # invent a test retry, even when both attempts arrive together.
        flow.write_case(
            RUNNERS / tool / "failed", "old", SHARD_INDEX=index, COVERAGE="false"
        )
        flow.env["GITHUB_RUN_ATTEMPT"] = "2"
    _clean(flow, tool, "2" if first else "1")
    if has_retry:
        flow.write_case(flaky, index, SHARD_INDEX=index, COVERAGE="false")
    else:
        _clean(flow, tool, index)
    record: Any = publish.entries(Given(flow.env))[0][0].record
    text = flow.report()
    for phrase in ("at least", "which other tests needed a retry"):
        assert_that(text.lower()).does_not_contain(phrase)
    assert_that(gate.passes(record)).is_equal_to(not has_retry)
    if flaky.is_dir():
        assert_that(record.tests.counts.flaky).is_equal_to(int(has_retry))
        for phrase in (
            "cannot tell",
            "which tests needed a retry",
            "does not report retries",
        ):
            assert_that(text).does_not_contain(phrase)
    if has_retry:
        assert_that(text).contains("Tests that passed on a retry (1)")
    if tool == "nextest":
        assert_that(text).contains("🧮 Counted", "which tests were skipped")
    else:
        assert_that(text).contains("🧮 Total")


@pytest.mark.parametrize("tool", ["vitest", "jest"])
@pytest.mark.parametrize("first", [True, False])
def test_one_junit_shard_really_can_hide_retries(
    tmp_path: Path, tool: str, first: bool
) -> None:
    """One exact JSON count beside silent JUnit is a lower bound."""
    flow = run.Workflow(tmp_path, TOOL=tool, SHARD_TOTAL="2", FLAKY_TESTS="fail")
    index, other = ("1", "2") if first else ("2", "1")
    flow.write_case(
        RUNNERS / tool / "flaky", index, SHARD_INDEX=index, COVERAGE="false"
    )
    flow.write_case(
        RUNNERS / tool / "passed",
        other,
        SHARD_INDEX=other,
        COVERAGE="false",
        TESTS_FORMAT="junit",
        TESTS_FILES=f"files/{other}/junit.xml",
    )
    text = flow.report()
    assert_that(text).contains(
        "🧮 Counted", "on a retry (at least 1)", "which other tests needed a retry"
    )


@pytest.mark.parametrize("commits", ["ac", "ca", "a-c", "cc"])
def test_conflicting_commits_stop_before_reading_coverage(
    tmp_path: Path, commits: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each shard covers a different line. Nothing may pool the two."""
    flow = run.Workflow(
        tmp_path, TOOL="jest", SHARD_TOTAL=str(len(commits)), GITHUB_SHA="a" * 40
    )
    for index, commit in enumerate(commits, 1):
        left, right = int(commit == "a"), int(commit == "c")
        trace = f"SF:a.js\nDA:1,{left}\nDA:2,{right}\nend_of_record\n"
        (tmp_path / "lcov.info").write_text(trace)
        flow.write_case(
            RUNNERS / "jest/passed",
            str(index),
            SHARD_INDEX=str(index),
            GITHUB_SHA=commit * 40 if commit != "-" else "",
            COVERAGE_FILES="lcov.info",
        )

    def unexpected(*_: object) -> None:
        pytest.fail("the collector opened coverage before it checked the commits")

    monkeypatch.setattr(publish.evidence, "coverage", unexpected)
    options = {"COVERAGE": "true", "COVERAGE_THRESHOLD_LINES": "90"}
    record: Any = publish.entries(Given(flow.env | options))[0][0].record
    text = flow.report(**options)
    outputs = flow.outputs()
    assert_that(outputs).contains_entry({"status": "error"}, {"passed": "false"})
    assert_that(outputs["coverage-percent"]).is_empty()
    assert_that(outputs["tests-total"]).is_equal_to("0")
    assert_that(record.tests.counts).is_none()
    assert_that(record.coverage.metrics).is_none()
    assert_that(record.coverage.reason).contains("tested_commit")
    assert_that(record.run.tested_commit).is_none()
    assert_that(text).contains("tested_commit")
    for phrase in (
        "threshold met",
        "✅ met",
        "100.00%",
        "2 / 2",
        "Tested merge commit",
    ):
        assert_that(text).does_not_contain(phrase)


def test_only_the_latest_attempt_decides_which_commit_was_tested(
    tmp_path: Path,
) -> None:
    """Only the superseded attempt used the wrong commit."""
    flow = run.Workflow(tmp_path, TOOL="jest", SHARD_TOTAL="2", GITHUB_RUN_ATTEMPT="2")
    passed = RUNNERS / "jest/passed"
    flow.write_case(
        passed,
        "old",
        SHARD_INDEX="1",
        GITHUB_RUN_ATTEMPT="1",
        GITHUB_SHA="b" * 40,
        COVERAGE="false",
    )
    for name in ("1", "2"):
        flow.write_case(passed, name, SHARD_INDEX=name, COVERAGE="false")
    flow.report()
    assert_that(flow.outputs()).contains_entry(
        {"status": "passed"}, {"tests-total": "4"}
    )


@pytest.mark.parametrize("file", ["bats-report.tap", "bats-output.tap"])
@pytest.mark.parametrize("code", ["", "0", "1"])
@pytest.mark.parametrize("time", [" in 7ms", " # in 7 ms", " in 7ms # in 7 ms"])
def test_bats_shell_inputs_preserve_literal_titles(
    tmp_path: Path, file: str, code: str, time: str
) -> None:
    """Use the report and fallback of the four shell workflow steps."""
    version = "1.5.0" if time == " in 7ms # in 7 ms" else "1.14.0"
    flow = run.Workflow(
        tmp_path, TOOL="bats", TOOL_VERSION=version, RESULTS_RUNNER="run-bats-tests"
    )
    duration = " in 7ms" if time == " in 7ms" else ""
    (tmp_path / file).write_text(
        f"1..4\nnot ok 1 -  verify # TODO{time}\nok 2 title # skip literal in 7ms\n"
        f"ok 3 later{duration} # skip wait # why\nok 4 fine{time}\n"
    )
    record = flow.write(
        TESTS_FORMAT="tap",
        TESTS_FILES="bats-report.tap || bats-output.tap",
        EXIT_CODE=code,
    )
    assert_that(flow.outputs()).contains_entry(
        {"status": "failed"}, {"passed": "false"}
    )
    assert_that(record.tests.failed.tests[0].id).is_equal_to("-  verify # TODO")
    assert_that(record.tests.counts.passed).is_equal_to(2)
    assert_that(record.tests.counts.skipped).is_equal_to(1)
    assert_that(record.tests.skipped.tests[0].reason).is_equal_to("wait # why")
    assert_that(flow.report()).contains("1 test failed").does_not_contain(
        "All tests passed"
    )


def test_plain_bats_skip_cannot_be_distinguished_from_a_title(tmp_path: Path) -> None:
    """Untimed TAP gives the same bytes for a literal title and a skipped test."""
    flow = run.Workflow(tmp_path, TOOL="bats")
    (tmp_path / "bats-output.tap").write_text("1..1\nok 1 title # skip literal\n")
    record = flow.write(
        TESTS_FORMAT="tap", TESTS_FILES="bats-report.tap || bats-output.tap"
    )
    assert_that(record.tests.counts.other).is_equal_to(1)
    assert_that(flow.report()).contains("cannot distinguish", "skip", "title")


@pytest.mark.parametrize(
    "form", ["tap", "junit", "pytest-json", "jest-json", "go-json", "playwright-json"]
)
@pytest.mark.parametrize("names", ["fresh.result\nold.result", "*.result"])
def test_no_stale_match_is_silently_discarded(
    tmp_path: Path, form: str, names: str
) -> None:
    """The same rule applies to named files and globs across formats."""
    flow = run.Workflow(tmp_path)
    if form == "tap":
        (tmp_path / "fresh.result").write_text("1..1\nok 1 fine\n")
        (tmp_path / "old.result").write_text("1..1\nnot ok 1 broken\n")
    else:
        tool = {
            "junit": "pytest",
            "pytest-json": "pytest",
            "go-json": "go",
            "jest-json": "jest",
            "playwright-json": "playwright",
        }[form]
        source = "junit.xml" if form == "junit" else run.ROUTES[tool].tests
        good = "flaky" if tool == "playwright" else "passed"
        shutil.copy(RUNNERS / tool / good / source, tmp_path / "fresh.result")
        shutil.copy(RUNNERS / tool / "failed" / source, tmp_path / "old.result")
    os.utime(tmp_path / "old.result", (1000, 1000))
    record = flow.write(
        TESTS_FORMAT=form, TESTS_FILES=names, STARTED_AT="2000", EXIT_CODE="0"
    )
    assert_that(flow.outputs()).contains_entry({"status": "error"}, {"passed": "false"})
    assert_that(record.tests.counts).is_none()
    assert_that(flow.report()).contains(
        "fresh.result",
        "old.result",
        "older than this run",
        "Clean the folder before the run",
    )


def test_a_stale_coverage_match_cannot_pass_a_gate(tmp_path: Path) -> None:
    """The same freshness rule protects the raw coverage sent by shards."""
    flow = run.Workflow(
        tmp_path, COVERAGE="true", COVERAGE_FILES="*.info", STARTED_AT="2000"
    )
    for name, ran in (("fresh", 1), ("old", 0)):
        (tmp_path / f"{name}.info").write_text(
            f"SF:{name}.js\nDA:1,{ran}\nend_of_record\n"
        )
    os.utime(tmp_path / "old.info", (1000, 1000))
    record = flow.write(COVERAGE_THRESHOLD_LINES="90")
    assert_that(gate.passes(record)).is_false()
    assert_that(record.coverage.reason).contains("old.info", "older than this run")
    assert_that(record.coverage.metrics).is_none()
    flow.write("one", SHARD_TOTAL="2", SHARD_INDEX="1")
    assert_that((tmp_path / "records/one/coverage").exists()).is_false()

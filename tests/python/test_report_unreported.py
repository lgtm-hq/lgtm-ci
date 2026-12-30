# SPDX-License-Identifier: MIT
"""What a tool's file cannot say is said in the report, never guessed (#2123)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import pytest
import report_build as sample
import report_rules
import report_run as run
from assertpy import assert_that
from report import declare, limits, merge, readers
from report import render as renderer
from report.view import Entry, line_up

KINDS = declare.Unreported


def _xctest(tmp_path: Path, **env: str) -> tuple[Any, str]:
    """Return record and report of a real run of XCTest."""
    workflow = run.Workflow(tmp_path, TOOL="XCTest")
    shutil.copy(run.samples.FOLDER / "xctest.xml", tmp_path / "tests.xml")
    given = {"TESTS_FORMAT": "junit", "TESTS_FILES": "tests.xml", "EXIT_CODE": "1"}
    return workflow.write(**(given | env)), workflow.report(JOB_RESULT="failure")


def test_the_report_says_it_and_names_the_better_source(tmp_path: Path) -> None:
    """Once beside the result, once in the details, and the box stays."""
    record, report = _xctest(tmp_path)
    assert_that(record.tests.unreported).is_equal_to((KINDS.SKIPPED,))
    assert_that(report).contains(
        "[!CAUTION]", "· XCTest does not say which tests were skipped"
    )
    assert_that(report).contains("🔍 **Better source**", "`.xcresult`")
    assert_that(report.count("does not say")).is_equal_to(1)
    assert_that(report_rules.faults(report)).is_empty()


@pytest.mark.parametrize("kind", KINDS)
def test_only_what_changes_the_reading_stands_beside_the_result(kind: Any) -> None:
    """With some gaps "passed" means less than it says; the others are details."""
    tests = limits.without_unknown(sample.counted(3), (kind,))
    report = renderer.render(line_up([sample.record(tests)]))
    box, _, more = report.partition("🔎 Details")
    words = f"sample does not say {limits.SAID[kind]}"
    beside = kind in (
        KINDS.SKIPPED,
        KINDS.FLAKY,
        KINDS.LOAD_ERRORS,
        KINDS.UNCAUGHT_ERRORS,
    )
    assert_that(words in box).is_equal_to(beside)
    assert_that(words in more).is_equal_to(not beside)
    assert_that(report_rules.faults(report)).is_empty()


def test_an_unknown_tool_adds_nothing(tmp_path: Path) -> None:
    """The same file under a name nobody knows is not guessed about."""
    record, report = _xctest(tmp_path, TOOL="my-runner")
    assert_that(record.tests.unreported).is_empty()
    assert_that(report).does_not_contain("does not say")
    assert_that(report).does_not_contain("Better source")


def test_every_gap_of_the_real_files_is_in_the_table() -> None:
    """Where a real file counts less than the run, the table says so."""
    gaps = {"flaky": KINDS.FLAKY, "skipped": KINDS.SKIPPED}
    checked = 0
    for name, (counts, _) in run.samples.DIFFERENCES.items():
        for kind in (gaps[count] for count in counts if count in gaps):
            path = run.samples.RUNNERS / name
            tests = run.samples.read(path, exit_code=0).tests
            tool = name.partition("/")[0]
            found = limits.of(tool, "junit", tests, 0)
            assert_that(found).described_as(name).contains(kind)
            checked += 1
    assert_that(checked).is_greater_than(4)


def test_the_table_uses_the_names_of_the_formats() -> None:
    """Each limit can apply, and each gap has its words."""
    forms = {str(form) for form in readers.Format}
    for limit in limits.LIMITS:
        assert_that(forms).contains(*limit.forms)
        assert_that(limit.tools).is_equal_to(tuple(map(str.casefold, limit.tools)))
    assert_that(set(limits.SAID)).is_equal_to(set(KINDS))


@pytest.mark.parametrize(
    ("tests", "code", "wanted"),
    [
        (sample.counted(3), 0, (KINDS.FLAKY,)),
        (sample.counted(3), 1, (KINDS.FLAKY, KINDS.LOAD_ERRORS)),
        (sample.counted(3), None, (KINDS.FLAKY, KINDS.LOAD_ERRORS)),
        (sample.counted(3, flaky=0), 0, ()),
        (sample.without_counts("unreadable"), 1, ()),
    ],
)
def test_only_what_this_run_leaves_open(
    tests: Any, code: int | None, wanted: tuple[Any, ...]
) -> None:
    """What the file or the exit code does tell is no gap."""
    assert_that(limits.of("Jest", "junit", tests, code)).is_equal_to(wanted)


def test_blocking_flaky_tests_and_a_silent_tool_are_one_sentence(
    tmp_path: Path,
) -> None:
    """The words for ``flaky-tests: fail`` stand for the gap; it is not said twice."""
    case = run.samples.RUNNERS / "jest" / "flaky"
    workflow = run.Workflow(tmp_path)
    more = {"TESTS_FORMAT": "junit", "TESTS_FILES": "files/job/junit.xml"}
    workflow.write_case(case, FLAKY_TESTS="fail", **more)
    report = workflow.report(JOB_RESULT="success")
    assert_that(report).contains("jest does not report retries", "Jest's JSON report")
    assert_that(report).does_not_contain("does not say")


@pytest.mark.parametrize(("code", "place"), [("1", "details"), ("", "box")])
def test_an_exit_code_tells_whether_an_error_was_not_caught(
    tmp_path: Path, code: str, place: str
) -> None:
    """Known, it says so itself and the gap goes into the details."""
    workflow = run.Workflow(tmp_path)
    workflow.write_case(run.samples.RUNNERS / "vitest" / "failed", EXIT_CODE=code)
    report = workflow.report(JOB_RESULT="failure")
    box = report.split("\n\n")[1]
    said = "whether an error was not caught"
    assert_that(said in box).is_equal_to(place == "box")
    assert_that(report.count(said)).is_equal_to(1)
    assert_that(report_rules.faults(report)).is_empty()


def test_what_nobody_knows_is_not_0(tmp_path: Path) -> None:
    """No count, no column and no total for skipped tests; v1 has its 0 as today."""
    workflow = run.Workflow(tmp_path)
    case = run.samples.RUNNERS / "nextest" / "failed"
    record = workflow.write_case(case, RESULTS_OUTPUT="v1.json")
    assert_that(record.tests.counts.skipped).is_none()
    report = workflow.report(JOB_RESULT="failure")
    assert_that(report).contains("| ✅ Passed | ❌ Failed | 🧮 Counted |", "| 3 |")
    assert_that(report).does_not_contain("⏭️ Skipped")
    assert_that(report).does_not_contain("🧮 Total")
    old = json.loads((tmp_path / "v1.json").read_text("utf-8"))
    assert_that(old["counts"]).contains_entry({"skipped": 0}, {"total": 3})


def test_a_record_cannot_hold_an_untrue_0() -> None:
    """The model refuses it, whoever writes the record."""
    for gap, count in ((KINDS.SKIPPED, {}), (KINDS.FLAKY, {"flaky": 0})):
        with pytest.raises(ValueError, match="nobody knows that it is 0"):
            sample.replace(sample.counted(3, **count), unreported=(gap,))


def test_no_real_run_has_a_0_its_tool_does_not_tell(tmp_path: Path) -> None:
    """Every case of the collection, in JUnit XML and in the tool's own format."""
    checked = 0
    for path in run.samples.result_files():
        tool, state = path.parent.parent.name, path.parent.name
        workflow = run.Workflow(tmp_path, TOOL=tool)
        (tmp_path / path.name).write_bytes(path.read_bytes())
        form = str(run.samples.form(path.name))
        more = {"TESTS_FORMAT": form, "TESTS_FILES": path.name, "TESTS_ROOT": "/work"}
        code = str(run.truth(path.parent)["exit_code"])
        record = workflow.write(f"{tool}-{state}", EXIT_CODE=code, **more)
        report = render_one(record)
        assert_that(report_rules.untold_zeros(report, record)).is_empty()
        assert_that(report_rules.faults(report)).is_empty()
        checked += bool(record.tests.unreported)
    assert_that(checked).is_greater_than(10)


def render_one(record: Any) -> str:
    """Return the report of one job."""
    entry = Entry(record=record, name="job")
    return str(renderer.render([entry], repository="https://github.com/o/r"))


def test_shards_and_a_matrix_keep_it() -> None:
    """One shard that leaves something out is enough; a matrix counts its jobs."""
    tests = limits.without_unknown(sample.counted(3), (KINDS.SKIPPED,))
    names = ("1", "2")
    parts = [
        sample.leg("1", names, tests, group="shards"),
        sample.leg("2", names, sample.counted(1), group="shards"),
    ]
    assert_that(merge.shards(parts).tests.unreported).is_equal_to((KINDS.SKIPPED,))
    jobs = [sample.leg(name, names, tests) for name in names]
    report = renderer.render(line_up(jobs))
    assert_that(report).contains("the tool leaves out some results in both jobs")
    assert_that(report).contains("sample does not say which tests were skipped")

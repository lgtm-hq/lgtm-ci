# SPDX-License-Identifier: MIT
"""The gate judges the record, and says what the report says (#2123)."""

from __future__ import annotations

import signal
import subprocess
import sys
from dataclasses import replace
from itertools import product
from pathlib import Path
from typing import Any

import pytest
import report_build as sample
import report_run as run
from assertpy import assert_that
from report import codec, declare, gate, measured, merge, results, table, tested
from report_states import COVERAGE, PARTS, TESTS, part
from report_states import made as made_of

COUNT = len(sample.pythons())
COMMAND = run.ACTIONS / "results_report.py"
JOBS = (None, *table.Job)
# What the results lack; no such run is let through.
STOPS = (
    "unreadable",
    "not-finished",
    "no-report",
    "incomplete",
    "coverage-unreadable",
)


def figure(covered: int, total: int, percent: str | None = None) -> Any:
    """Return a coverage figure."""
    return measured.Metric(covered=covered, total=total, percent=percent)


def every_record() -> list[tuple[str, Any]]:
    """Return a record for every state of the tests, the coverage and the exit code."""
    found = []
    for tests, coverage, code in product(TESTS, COVERAGE, (None, 0, 3)):
        record = made_of(tests, coverage, exit_code=code)
        if record is not None:
            found.append((f"{tests}, {coverage}, {code}", record))
    return found


def test_the_gate_never_passes_what_the_record_does_not() -> None:
    """Broken results are an error, a red box is a failure, and nothing else is."""
    wrong = []
    for name, record in every_record():
        result = results.decide([table.Fact(record=record)])
        broken = str(record.tests.state) in ("partial", "missing", "unreadable")
        broken |= str(record.coverage.state) in ("unreadable", "missing")
        good = {"failed"} if result.box == "failed" else {"passed", "no-tests"}
        want = {"error"} if broken or result.state in STOPS else good
        if gate.status(record) not in want:
            wrong.append(f"{name}: {gate.status(record)}")
    assert_that(wrong[:8]).described_as(f"{len(wrong)} wrong").is_empty()


def test_the_gate_and_the_report_never_disagree() -> None:
    """A green or blue box is a pass; only a job that was skipped is blue and none."""
    wrong = []
    records = every_record()
    for (name, record), job in product(records, JOBS):
        fact = table.Fact(record=record, job=job)
        verdict, result = gate.judge([fact]), results.decide([fact])
        calm = result.box in ("passed", "note") and job is not table.Job.SKIPPED
        if verdict.result != result.headline or calm > verdict.passed:
            wrong.append(f"{name}, {job}: {verdict}, the box is {result.box}")
        if verdict.passed and result.box == "failed":
            wrong.append(f"{name}, {job}: passed with a red box")
        if verdict.passed != (verdict.status in ("passed", "no-tests")):
            wrong.append(f"{name}, {job}: {verdict}")
    assert_that(wrong[:8]).described_as(f"{len(wrong)} wrong").is_empty()


def test_one_red_or_lost_job_stops_all() -> None:
    """The worst job gives the status, and a job without a record is an error."""
    good = table.Fact(record=sample.record(sample.counted(3)))
    red = table.Fact(record=sample.record(sample.counted(3, 1)))
    lost = table.Fact(record=None)
    for facts, overall, status in (
        ([good, good], "success", "passed"),
        ([good, red], "failure", "failed"),
        ([good, red, lost], "failure", "error"),
        ([good, lost], "success", "error"),
        ([good, good], "failure", "failed"),
        ([good, good], "cancelled", "failed"),
        ([good, good], "skipped", "failed"),
    ):
        verdict = gate.judge(facts, table.Job(overall))
        assert_that(verdict.status).is_equal_to(status)
        assert_that(verdict.passed).is_equal_to(status == "passed")


@pytest.mark.parametrize("choice", ["pass", "fail"])
def test_joined_shards_are_never_better_than_their_parts(choice: str) -> None:
    """Error is worse than failed, and failed is worse than the rest."""
    rank = {"error": 2, "failed": 1, "passed": 0, "no-tests": 0}
    wrong = []
    for pair in product(PARTS, repeat=2):
        for codes in product((None, 0, 3), repeat=2):
            parts = [
                part(str(i), sample.flaky_rule(PARTS[name], choice), exit_code=code)
                for i, (name, code) in enumerate(zip(pair, codes, strict=True), 1)
            ]
            joined = gate.status(merge.shards(parts))
            worst = max(map(gate.status, parts), key=rank.__getitem__)
            if rank[joined] < rank[worst]:
                wrong.append(f"{pair}, {codes}: {joined} from {worst}")
    assert_that(wrong[:8]).described_as(f"{len(wrong)} wrong").is_empty()


@pytest.mark.parametrize(
    ("choice", "exit_code", "passes"),
    [("pass", 0, True), ("fail", 0, False), ("pass", 1, False)],
)
def test_a_flaky_test_blocks_by_choice(
    choice: str, exit_code: int, passes: bool
) -> None:
    """It counts as passed either way, and the tool's own failure still counts."""
    tests = sample.flaky_rule(sample.counted(4, flaky=1), choice)
    record = sample.record(tests, exit_code=exit_code)
    assert_that(gate.passes(record)).is_equal_to(passes)
    found = gate.outputs([record], gate.judge([table.Fact(record=record)]))
    assert_that(found).contains_entry(
        {"tests-passed": "5"}, {"tests-failed": "0"}, {"passed": str(passes).lower()}
    )


@pytest.mark.parametrize("state", ["counted", "none-found"])
def test_an_error_the_tool_does_not_count_is_red(state: str) -> None:
    """A broken import is no test, but the run is not fine."""
    error = tested.Entry(id="tests/a.py", message="no module")
    errors = tested.Errors(tests=(error,), omitted=0, counted=0)
    tests = sample.counted(3) if state == "counted" else None
    tests = tests or sample.without_counts(state, None)
    record = sample.record(replace(tests, errors=errors))
    assert_that(gate.status(record)).is_equal_to("failed")


@pytest.mark.parametrize(
    ("covered", "minimum", "passes"),
    [(896, "90", False), (900, "90", True), (89_999, "89.999", True)],
)
def test_a_threshold_is_judged_exactly(
    covered: int, minimum: str, passes: bool
) -> None:
    """89.6 % of a shell run was shown as 90 and passed 90 before."""
    total = 1000 if covered < 1000 else 100_000
    coverage = sample.coverage(minimum, lines=figure(covered, total))
    record = sample.record(sample.counted(1), coverage=coverage)
    assert_that(gate.passes(record)).is_equal_to(passes)


@pytest.mark.parametrize(
    ("metrics", "digits"),
    [
        ({"lines": figure(1, 700_000_000)}, "0"),
        ({"lines": figure(2, 3)}, "66.66"),
        ({"lines": figure(1, 1)}, "100"),
        ({"lines": figure(7, 10)}, "70"),
        ({"lines": figure(1, 2), "lines_and_branches": figure(3, 8)}, "37.5"),
        ({"lines": measured.Metric(percent="85.500")}, "85.5"),
        ({"lines": figure(0, 0, "100"), "branches": figure(1, 2)}, ""),
    ],
)
def test_the_coverage_is_the_figure_the_threshold_judges(
    metrics: dict[str, Any], digits: str
) -> None:
    """It is cut, never rounded up, and nothing measured is no 0 and no 100."""
    record = sample.record(coverage=sample.coverage(**metrics))
    assert_that(gate.coverage_percent([record])).is_equal_to(digits)


def test_several_jobs_give_the_lowest_coverage() -> None:
    """No job hides behind one that did better, and none may be missing."""
    low, high = (
        sample.record(coverage=sample.coverage(lines=figure(covered, 10)))
        for covered in (7, 9)
    )
    lost = measured.Coverage(state=declare.CoverageState.MISSING, reason="why")
    gone, unasked = sample.record(coverage=lost), sample.record()
    for records, digits in (
        ([high, low], "70"),
        ([high, unasked], "90"),
        ([high, gone], ""),
        ([unasked], ""),
        ([], ""),
    ):
        assert_that(gate.coverage_percent(records)).is_equal_to(digits)


@pytest.mark.parametrize("on_empty", ["fail", "not-applicable"])
def test_no_code_to_measure_follows_the_callers_choice(on_empty: str) -> None:
    """A threshold on nothing is red, unless the caller said that it is fine."""
    coverage = measured.Coverage(
        state=declare.CoverageState.NOTHING_TO_MEASURE,
        metrics=measured.Metrics(lines=figure(0, 0)),
        on_empty=declare.OnEmpty(on_empty),
    ).judged({declare.MetricName.LINES: "80"})
    record = sample.record(coverage=coverage)
    assert_that(gate.passes(record)).is_equal_to(on_empty == "not-applicable")


def test_the_counts_of_all_jobs_are_added() -> None:
    """An output is 0 where the tool does not tell; the report says so in words."""
    counts = sample.counted(3, 1, 2, expected_failures=4, unexpected_passes=5)
    unknown = replace(sample.counted(2), counts=tested.Counts(passed=2, failed=0))
    records = [sample.record(counts), sample.record(unknown)]
    facts = [table.Fact(record=record) for record in records]
    found = gate.outputs(records, gate.judge(facts))
    names = ("passed", "failed", "skipped", "xfailed", "xpassed", "total")
    numbers = [found[f"tests-{name}"] for name in names]
    assert_that(numbers).is_equal_to(["5", "1", "2", "4", "5", "17"])


def _gate(**env: str) -> tuple[int, str]:
    """Run the command that fails the job."""
    done = subprocess.run(
        [sys.executable, "-I", str(COMMAND), "gate"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    return done.returncode, done.stdout


def test_the_command_fails_without_a_verdict() -> None:
    """Only the word true lets a run through; no record is never a pass."""
    assert_that(_gate(PASSED="true", RESULT="All tests passed")[0]).is_equal_to(0)
    code, said = _gate(PASSED="false", RESULT="2 tests failed\n::warning::x")
    assert_that(code).is_equal_to(1)
    assert_that(said).is_equal_to(
        "::error title=tests::2 tests failed%0A::warning::x\n"
    )
    code, said = _gate()
    assert_that(code).is_equal_to(1)
    assert_that(said).contains("no usable record")
    assert_that(_gate(PASSED="yes")[0]).is_equal_to(2)


def _hangs(*_: object, **__: object) -> None:
    """Stand for a step that never ends: its time is up at once."""
    signal.raise_signal(signal.SIGALRM)


def test_a_console_that_knows_few_letters_is_no_failure() -> None:
    """As on Windows: a job can have a name that its console cannot show."""
    command = [sys.executable, "-I", "-X", "utf8=0", run.command.__file__, "gate"]
    env = {"LC_ALL": "C", "PASSED": "true", "RESULT": "Всё ✅"}
    done = subprocess.run(command, env=env, capture_output=True, check=False)
    assert_that(done.returncode).described_as(str(done.stdout)).is_equal_to(0)
    assert_that(done.stdout.decode("utf-8")).contains("Всё ✅")


def test_a_system_without_that_signal_has_no_time_limit(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Windows has no SIGALRM; the command does its work all the same."""
    monkeypatch.delattr(signal, "SIGALRM")
    monkeypatch.delattr(signal, "alarm")
    code = run.command.main(["gate"], {"PASSED": "true", "RESULT": "All passed"})
    assert_that(code).described_as(capsys.readouterr().out).is_equal_to(0)


def test_a_command_that_hangs_is_stopped(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """It ends with an error, never green, and leaves no alarm behind."""
    before = signal.getsignal(signal.SIGALRM)
    monkeypatch.setitem(run.command.COMMANDS, "gate", _hangs)
    assert_that(run.command.main(["gate"], {})).is_equal_to(2)
    assert_that(capsys.readouterr().out).contains("::error", "took longer than 240")
    assert_that(signal.getsignal(signal.SIGALRM)).is_equal_to(before)
    assert_that(signal.alarm(0)).is_equal_to(0)


def test_a_reader_that_hangs_leaves_a_red_record(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The record is still written, and it says what happened."""
    workflow = run.Workflow(tmp_path)
    monkeypatch.setattr(run.command.evidence, "read", _hangs)
    workflow.write_case(run.samples.RUNNERS / "pytest" / "passed")
    record = codec.loads(next(tmp_path.rglob("results.v2.json")).read_bytes())
    assert_that(record.tests.state).is_equal_to(declare.TestsState.UNREADABLE)
    assert_that(record.tests.reason or "").contains("stopped with TimeoutError")
    assert_that(workflow.outputs()["passed"]).is_equal_to("false")


@pytest.mark.parametrize("python", sample.pythons(), ids=["this", "3.10"][:COUNT])
def test_the_whole_package_runs_isolated(python: str, tmp_path: Path) -> None:
    """Merge and judge as a script on a runner does."""
    path = tmp_path / "record.json"
    path.write_text(codec.dumps(sample.leg("1", ("1",), group="shards")), "utf-8")
    code = (
        "from pathlib import Path; from report import codec, gate, merge, table;"
        "record = merge.shards([codec.loads(Path(sys.argv[2]).read_bytes())]);"
        "print(gate.judge([table.Fact(record=record)]).result)"
    )
    output = sample.isolated(python, code, str(path))
    assert_that(output).is_equal_to("All tests passed\n")

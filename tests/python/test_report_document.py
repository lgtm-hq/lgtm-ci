# SPDX-License-Identifier: MIT
"""The results.v2 record: strict reading, exact values, one definition (#2123)."""

from __future__ import annotations

import ast
import json
import subprocess
import sys
from collections.abc import Callable
from dataclasses import fields, replace
from pathlib import Path
from typing import Any

import pytest
import report_build as sample
from assertpy import assert_that
from report import codec, declare, generate, measured, model, tested

Change = Callable[[dict[str, Any]], object]


def full() -> Any:
    """Return a record that uses every field."""
    test = tested.Test(
        id="tests/a.py::test_x[ü-\u202e <b>]",
        suite="tests/a.py",
        name="test_x",
        variant="chromium",
        file="tests/a.py",
        line=3,
        message="  assert 1 == 2 | `x`",
        reason="  see #1\nand #2",
        attempts=2,
        cut=("message", "reason"),
        hidden=("message",),
    )
    error = tested.Entry(id="tests/b.py", message="no module")
    named = tested.Named(tests=(test,), omitted=1)
    tool = measured.Tool(name="sample", version="1.2")
    return sample.record(
        tested.Tests(
            state=declare.TestsState.PARTIAL,
            reason="one shard is missing",
            counts=tested.Counts(
                passed=1,
                failed=2,
                skipped=2,
                flaky=2,
                expected_failures=2,
                unexpected_passes=2,
                other=1,
            ),
            failed=named,
            skipped=named,
            flaky=named,
            flaky_tests=tested.FlakyRule(
                choice=declare.FlakyTests.BLOCK, verdict=declare.Verdict.MISSED
            ),
            expected_failures=named,
            unexpected_passes=named,
            errors=tested.Errors(tests=(error,), omitted=0, counted=1),
            plan=tested.Plan(planned=9, reported=8),
            unreported=(declare.Unreported.UNCAUGHT_ERRORS,),
        ),
        runtime=tool,
        package_manager=tool,
        run=model.Run(
            id=5,
            attempt=2,
            server_url="https://example.com",
            repository="o/r",
            job_url="https://example.com/job/1",
            head_commit=sample.COMMIT,
            tested_commit=sample.COMMIT,
        ),
        leg=model.Leg(
            leg_id="a",
            key="version",
            group=declare.Group.MATRIX,
            group_name="all",
            members=("a", "b"),
        ),
        timing=model.Timing(
            started="2026-12-30T01:02:03Z",
            finished="2026-12-30T01:02:04.5Z",
            duration_ms=1500,
            measures=declare.Clock.WALL_CLOCK,
            reported="1.5004",
        ),
        exit_code=1,
        failed_step=model.FailedStep(
            name="Install", exit_code=1, phase=declare.Phase.BEFORE_TESTS
        ),
        coverage=replace(
            sample.coverage(
                "50",
                lines=measured.Metric(covered=1, total=3, percent="33.33333333333333"),
            ),
            reason="why",
            tool=tool,
            on_empty=declare.OnEmpty.FAIL,
            left_out=(declare.MetricName.BRANCHES,),
            raw_files=(measured.RawFile(name="1-a.info", sha256="0" * 64),),
            scope=measured.Scope(
                files=2,
                not_measured=(
                    measured.NotMeasured(file="a.zsh", why=declare.Unmeasured.SH),
                ),
            ),
        ),
        artifacts=(
            model.Artifact(kind="report", path="a", name="b", url="https://x.y/z"),
        ),
        disagreements=(
            model.Disagreement(
                about="tests.counts.failed",
                claims=(
                    model.Claim(source="junit.xml", value="2"),
                    model.Claim(source="results.json", value="3"),
                ),
            ),
        ),
    )


def test_a_document_survives_writing_and_reading_unchanged() -> None:
    """Every field comes back exactly, awkward text and long decimals included."""
    assert_that(codec.loads(codec.dumps(full()))).is_equal_to(full())


def test_the_full_document_uses_every_field_of_the_model() -> None:
    """A new field must join the round trip above."""
    written = codec.plain(full())
    assert_that(set(written)).is_equal_to({f.name for f in fields(model.Record)})
    for part, kind in (("tests", tested.Tests), ("coverage", measured.Coverage)):
        assert_that(set(written[part])).is_equal_to({f.name for f in fields(kind)})


def test_absent_values_are_left_out() -> None:
    """A small record holds only what was reported."""
    written = codec.plain(sample.record(sample.counted(3)))
    assert_that(set(written)).is_equal_to(
        {"schema", "source", "tool", "tests", "coverage"}
    )
    assert_that(written["tests"]["counts"]).is_equal_to(
        {"passed": 3, "failed": 0, "skipped": 0}
    )


def test_unknown_fields_are_ignored() -> None:
    """A later release can add a field without breaking this reader."""
    value = codec.plain(full())
    value["later"] = {"x": 1.5}
    value["tests"]["counts"]["later"] = None
    value["coverage"]["metrics"]["later"] = "?"
    assert_that(codec.build(value)).is_equal_to(full())


def put(*path: str | int, value: Any) -> Change:
    """Return a change that sets one place in a record."""

    def change(record: Any) -> None:
        for step in path[:-1]:
            record = record[step]
        record[path[-1]] = value

    return change


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (put("schema", value="results.v1"), "$.schema: must match"),
        (put("tool", value="pytest"), "$.tool: expected an object, got text"),
        (put("tests", "counts", "failed", value=-1), "$.tests.counts.failed: must be"),
        (put("tests", "counts", "failed", value=True), "got true or false"),
        (put("tests", "counts", "failed", value=2.0), "got a decimal number"),
        (put("tests", "counts", "failed", value=10**9), "from 0 to 999999999"),
        (put("tests", "counts", "flaky", value=None), "got null"),
        (put("tests", "state", value="fine"), "$.tests.state: must be one of counted"),
        (put("tests", "state", value=[]), "$.tests.state: expected text, got a list"),
        (put("tests", "counts", "failed", value=3), "failed: the list and the count"),
        (put("tests", "state", value="missing"), "counts do not go with"),
        (put("tests", "reason", value=""), "$.tests.reason: must have 1 to 2000"),
        (put("tests", "errors", "counted", value=2), "more errors counted"),
        (
            put("tests", "failed", "tests", 0, "cut", value=["line"]),
            "'line' is no text",
        ),
        (put("tests", "failed", "tests", 0, "id", value="a\ud800"), "half a surrogate"),
        (
            put("tests", "failed", "tests", 0, "cut", value=["id", "id"]),
            "cut names a field twice",
        ),
        (
            put("timing", "finished", value="2026-12-30T01:02:02Z"),
            "$.timing: the end lies before the start",
        ),
        (
            put("tests", "flaky_tests", "verdict", value="met"),
            "$.tests: flaky_tests: the verdict contradicts the count",
        ),
        (put("tests", "counts", "failed", value=(1,)), "got tuple"),
        (put("run", "repository", value="o/r/x"), "$.run.repository: must match"),
        (put("run", "attempt", value=0), "$.run.attempt: must be from 1"),
        (put("run", "head_commit", value="abc"), "$.run.head_commit: must match"),
        (put("run", "job_url", value="javascript:x"), "$.run.job_url: must match"),
        (put("run", "job_url", value="https://x.y/\n"), "$.run.job_url: must match"),
        (put("leg", "leg_id", value="c"), "'c' is not among the expected members"),
        (put("leg", "members", value=["a", "a"]), "a member is named twice"),
        (put("leg", "members", value=[]), "a group needs its members"),
        (put("timing", "started", value="2026-13-30T01:02:03Z"), "$.timing: "),
        (put("artifacts", 0, "kind", value="A"), "$.artifacts[0].kind: must match"),
        (
            put("coverage", "metrics", "lines", "covered", value=4),
            "$.coverage.metrics.lines: more covered",
        ),
        (
            put("coverage", "metrics", "lines", value={}),
            "$.coverage.metrics.lines: the metric has no value",
        ),
        (
            put("coverage", "metrics", "lines", value={"covered": 1}),
            "covered needs total",
        ),
        (
            put("coverage", "metrics", "lines", "percent", value="100.1"),
            "$.coverage.metrics.lines.percent: must match",
        ),
        (
            put("coverage", "metrics", "lines", "percent", value="05"),
            "$.coverage.metrics.lines.percent: must match",
        ),
        (
            put("coverage", "metrics", "lines", "percent", value="34"),
            "coverage.lines: percentage and counts differ",
        ),
        (
            put("coverage", "thresholds", 0, "verdict", value="met"),
            "$.coverage: the verdict on lines contradicts its figure",
        ),
        (put("coverage", "state", value="missing"), "exactly when there is a figure"),
        (put("coverage", "metrics", value={}), "exactly when there is a figure"),
    ],
)
def test_a_wrong_value_is_refused_with_its_place(change: Change, message: str) -> None:
    """The error says where the record is wrong and why."""
    value = codec.plain(full())
    change(value)
    with pytest.raises(codec.RecordError) as caught:
        codec.build(value)
    assert_that(str(caught.value)).contains(message)


@pytest.mark.parametrize("name", ["schema", "source", "tool", "tests", "coverage"])
def test_a_missing_required_field_is_named(name: str) -> None:
    """The error names the field that is not there."""
    value = codec.plain(full())
    del value[name]
    with pytest.raises(codec.RecordError, match=f"{name} is missing"):
        codec.build(value)


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("", "not readable JSON"),
        ("[]", "expected an object, got a list"),
        (b"\xff", "not readable JSON"),
        ("{} {}", "not readable JSON"),
        ('{"a": NaN}', "NaN"),
        ('{"a": 1, "a": 2}', "repeats a key"),
        ("[" * 200_000, "not readable JSON"),
        ('{"a": ' + "9" * 5000 + "}", "not readable JSON"),
        (" " * (codec.MAX_BYTES + 1), "larger than"),
    ],
    ids=[
        "empty",
        "list",
        "encoding",
        "two",
        "nan",
        "repeated",
        "deep",
        "digits",
        "size",
    ],
)
def test_unreadable_input_is_refused(text: str | bytes, message: str) -> None:
    """Hostile or broken input ends in one clear error."""
    with pytest.raises(codec.RecordError) as caught:
        codec.loads(text)
    assert_that(str(caught.value)).contains(message)


def test_a_list_has_a_limit_and_says_what_it_leaves_out() -> None:
    """Fifty tests are named; one more is refused, not dropped silently."""
    tests = tuple(tested.Test(id=f"t{index}") for index in range(51))
    named = tested.Named(tests=tests, omitted=0)
    with pytest.raises(ValueError, match="failed: more than 50 are named"):
        replace(sample.counted(0, 51), failed=named)


def test_a_recorded_disagreement_makes_differing_values_acceptable() -> None:
    """The tool's percentage may differ from its counts when it says so."""
    differing = sample.coverage(lines=measured.Metric(covered=1, total=2, percent="51"))
    note = model.Disagreement(
        about="coverage.lines", claims=(model.Claim(source="lcov", value="51"),)
    )
    with pytest.raises(ValueError, match="record the disagreement"):
        sample.record(coverage=differing)
    kept = sample.record(coverage=differing, disagreements=(note,))
    assert_that(codec.loads(codec.dumps(kept)).coverage).is_equal_to(differing)


@pytest.mark.parametrize("state", ["partial", "missing", "unreadable"])
def test_an_open_state_needs_a_reason(state: str) -> None:
    """No report has to guess why there are no results."""
    with pytest.raises(ValueError, match="needs a reason"):
        sample.without_counts(state, None)


def test_nothing_counted_is_not_counted() -> None:
    """Zero tests are none found, never a result."""
    with pytest.raises(ValueError, match="none-found"):
        sample.counted(0)


def test_texts_are_cut_only_at_the_limit_and_never_changed() -> None:
    """A text keeps its characters, and a cut is reported."""
    assert_that(declare.bounded("a\tb ", 4)).is_equal_to(("a\tb ", False))
    assert_that(declare.bounded("abcde", 4)).is_equal_to(("abcd", True))
    assert_that(declare.bounded("a\ud800b\U0001f600")).is_equal_to(
        ("a\ufffdb\U0001f600", True)
    )
    assert_that(declare.first_line("\n  E  x \r\nmore")).is_equal_to("  E  x ")
    assert_that(declare.first_line(" \n")).is_equal_to("")


def test_the_closed_list_of_metrics_is_one_list() -> None:
    """The names of thresholds are the fields of the figures, in one order."""
    names = [item.name for item in fields(measured.Metrics)]
    assert_that([str(name) for name in declare.MetricName]).is_equal_to(names)


def test_the_generated_files_are_up_to_date() -> None:
    """The schema and the result table match the code, run as CI runs scripts."""
    run = subprocess.run(
        [sys.executable, "-I", generate.__file__, "--check"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert_that(run.returncode).described_as(run.stdout + run.stderr).is_equal_to(0)


def test_generate_writes_a_stale_schema_and_check_only_reports_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """--check changes nothing, and the layout of an equal schema is left alone."""
    files = {generate.SCHEMA: generate.FILES[generate.SCHEMA]}
    schema = tmp_path / generate.SCHEMA
    schema.parent.mkdir()
    assert_that(generate.main(["--check"], tmp_path, files)).is_equal_to(1)
    assert_that(schema.exists()).is_false()
    assert_that(capsys.readouterr().out).contains(generate.SCHEMA)
    assert_that(generate.main([], tmp_path, files)).is_equal_to(0)
    schema.write_text(json.dumps(json.loads(schema.read_text("utf-8"))), "utf-8")
    assert_that(generate.main(["--check"], tmp_path, files)).is_equal_to(0)


def validate(path: Path) -> subprocess.CompletedProcess[str]:
    """Check a file against the schema with the repository's own validator."""
    script = 'source "$1" && results_v1_validate "$2" "$3"'
    library = sample.LIB / "testing" / "results.sh"
    schema = sample.ROOT / generate.SCHEMA
    return subprocess.run(
        ["bash", "-c", script, "-", str(library), str(path), str(schema)],
        capture_output=True,
        text=True,
        check=False,
    )


def test_the_schema_accepts_the_document_and_refuses_a_wrong_one(
    tmp_path: Path,
) -> None:
    """The schema says the same as the reader, unknown fields included."""
    path = tmp_path / "results.v2.json"
    value = codec.plain(full()) | {"later": 1}
    path.write_text(json.dumps(value), "utf-8")
    good = validate(path)
    assert_that(good.returncode).described_as(good.stderr).is_equal_to(0)
    value["tests"]["counts"]["failed"] = -1
    value["run"]["head_commit"] += "\n"
    del value["tool"]
    path.write_text(json.dumps(value), "utf-8")
    assert_that(validate(path).stderr).contains(
        "$.tests.counts.failed",
        "missing required property tool",
        "$.run.head_commit: must match",
    )


def test_the_example_on_the_page_is_a_valid_document() -> None:
    """Readers of the page see what the reader accepts."""
    page = (sample.ROOT / "docs/contract/results-v2.md").read_text("utf-8")
    example = page.partition("```json\n")[2].partition("```")[0]
    record = codec.loads(example)
    assert_that(codec.plain(record)).is_equal_to(json.loads(example))


def test_links_are_made_from_the_run() -> None:
    """A record of merged shards has no job, but still a run and a commit."""
    run = full().run
    assert_that(run.url).is_equal_to(
        "https://example.com/o/r/actions/runs/5/attempts/2"
    )
    assert_that(run.commit_url("abc")).is_equal_to("https://example.com/o/r/commit/abc")
    assert_that(model.Run(id=5, attempt=2).url).is_none()


def test_a_record_that_could_not_be_read_is_not_written(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Writing and reading have one limit."""
    monkeypatch.setattr(codec, "MAX_BYTES", 100)
    with pytest.raises(codec.RecordError, match="larger than 100 bytes"):
        codec.dumps(sample.record())


def test_a_job_with_nothing_to_report_is_refused() -> None:
    """No tests and no coverage is a mistake of the caller."""
    with pytest.raises(ValueError, match="nothing to report"):
        sample.record(sample.without_counts("not-a-test-job", None))


@pytest.mark.parametrize(
    ("on_empty", "verdict"),
    [
        (None, "not-measured"),
        ("fail", "not-measured"),
        ("not-applicable", "skipped-by-choice"),
    ],
)
def test_nothing_to_measure_is_judged_by_the_callers_choice(
    on_empty: str | None, verdict: str
) -> None:
    """coverage-on-empty decides, and its choice has a verdict of its own."""
    coverage = measured.Coverage(
        state=declare.CoverageState.NOTHING_TO_MEASURE,
        on_empty=declare.OnEmpty(on_empty) if on_empty else None,
    ).judged({declare.MetricName.LINES: "80"})
    assert_that(str(coverage.thresholds[0].verdict)).is_equal_to(verdict)


NEWER_THAN_310 = {
    "StrEnum", "IntFlagBoundary", "UTC", "Self", "assert_never", "LiteralString",
    "NotRequired", "Required", "override", "tomllib", "TaskGroup", "ExceptionGroup",
}  # fmt: skip


@pytest.mark.parametrize(
    "path", sorted((sample.LIB / "report").glob("*.py")), ids=lambda path: path.name
)
def test_the_package_uses_only_python_310(path: Path) -> None:
    """The system Python of ubuntu-22.04 can read it, and no newer name is used."""
    tree = ast.parse(path.read_text("utf-8"), feature_version=(3, 10))
    names = {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)}
    names |= {node.attr for node in ast.walk(tree) if isinstance(node, ast.Attribute)}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import | ast.ImportFrom):
            names |= {alias.name for alias in node.names}
    assert_that(names & NEWER_THAN_310).is_empty()


@pytest.mark.parametrize("python", sample.pythons())
def test_the_package_runs_isolated(python: str, tmp_path: Path) -> None:
    """Read and write a full record as a script on a runner does."""
    path = tmp_path / "record.json"
    path.write_text(codec.dumps(full()), "utf-8")
    script = (
        "from pathlib import Path; from report import codec;"
        "text = Path(sys.argv[2]).read_text('utf-8');"
        "print(codec.dumps(codec.loads(text)) == text)"
    )
    output = sample.isolated(python, script, str(path))
    assert_that(output).is_equal_to("True\n")

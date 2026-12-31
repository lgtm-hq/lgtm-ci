# SPDX-License-Identifier: MIT
"""A file that is missing, late, changed or from elsewhere is never passed over (#2123).

What is left of a set of files can look complete. So whoever reads a set knows what
belongs to it: the lines of an input, or the names in the record of a shard.
"""

from __future__ import annotations

import json
import os
import shutil
from collections.abc import Callable
from itertools import product
from pathlib import Path

import pytest
import report_run as run
from assertpy import assert_that

NOW = 5000
HIT = "SF:src/{0}.js\nDA:1,1\nLF:1\nLH:1\nend_of_record\n"
MISS = "SF:src/{0}.js\nDA:1,0\nLF:1\nLH:0\nend_of_record\n"
GATE = {"COVERAGE": "true", "COVERAGE_THRESHOLD": "90"}


def _lay(path: Path, text: str, *, old: bool = False) -> None:
    """Write a file of this run, or one that was there before it began."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, "utf-8")
    written = NOW - 1000 if old else NOW + 1000
    os.utime(path, (written, written))


# --- the lines of an input ------------------------------------------------------------
#: What a line finds, how it is written, and whether that is enough.
LINES = {
    "fresh": ("{0}/new.tap", True),
    "old": ("{0}/old.tap", False),
    "gone": ("{0}/gone.tap", False),
    "a glob with both": ("{0}/*.tap", False),
    "a glob with old ones": ("{0}/old*.tap", False),
    "old, else fresh": ("{0}/old.tap || {0}/new.tap", True),
    "gone, else fresh": ("{0}/gone.tap || {0}/new.tap", True),
    "gone, else old": ("{0}/gone.tap || {0}/old.tap", False),
}


def test_every_line_needs_a_file_of_this_run(tmp_path: Path) -> None:
    """The other lines alone never pass, and the result names what is missing."""
    workflow, wrong = run.Workflow(tmp_path, STARTED_AT=str(NOW)), []
    for folder in "ab":
        _lay(tmp_path / folder / "new.tap", f"1..1\nok 1 {folder}\n")
        _lay(tmp_path / folder / "old.tap", f"1..1\nok 1 old {folder}\n", old=True)
    for first, second in product(LINES, repeat=2):
        lines = [
            LINES[kind][0].format(folder)
            for kind, folder in ((first, "a"), (second, "b"))
        ]
        given = {"TESTS_FORMAT": "tap", "TESTS_FILES": "\n".join(lines)}
        record = workflow.write(**given, EXIT_CODE="0")
        passed = workflow.outputs()["passed"] == "true"
        enough = LINES[first][1] and LINES[second][1]
        said = record.tests.reason or ""
        named = (
            "older than this run" in said
            or "does not exist" in said
            or "no file" in said
        )
        if passed != enough or (not enough and not named):
            wrong.append(f"{first} + {second}: passed={passed}, {said}")
        if enough and record.tests.counts.total != 2:
            wrong.append(f"{first} + {second}: {record.tests.counts}")
    assert_that(wrong).is_empty()


def test_an_old_coverage_file_leaves_no_figure(tmp_path: Path) -> None:
    """The file without the hit is the old one: 1 of 1 would be a lie."""
    _lay(tmp_path / "a.info", HIT.format("a"))
    _lay(tmp_path / "b.info", MISS.format("b"), old=True)
    workflow = run.Workflow(tmp_path, STARTED_AT=str(NOW))
    record = workflow.write(**GATE, COVERAGE_FILES="a.info\nb.info")
    assert_that(str(record.coverage.state)).is_equal_to("unreadable")
    assert_that(record.coverage.reason).contains("b.info is older than this run")
    assert_that(workflow.outputs()["passed"]).is_equal_to("false")


@pytest.mark.parametrize(
    "line",
    [
        "a/*.xml",
        "a/old.xml\na/new.xml",
        "a/*.xml || a/new.xml",
        "a/old.xml || a/new.xml",
        "a/new.xml || a/old.xml",
    ],
)
def test_only_an_unused_alternative_may_be_old(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], line: str
) -> None:
    """An old alternative warns. A stale match among required files stops the run."""
    _lay(
        tmp_path / "a" / "new.xml",
        "<testsuite tests='1'><testcase name='a'/></testsuite>",
    )
    _lay(
        tmp_path / "a" / "old.xml",
        "<testsuite tests='1'><testcase name='b'/></testsuite>",
        old=True,
    )
    workflow = run.Workflow(tmp_path, STARTED_AT=str(NOW))
    record = workflow.write(TESTS_FORMAT="junit", TESTS_FILES=line, EXIT_CODE="0")
    said = "a/old.xml is older than this run"
    if "||" in line and "*" not in line:
        assert_that(workflow.outputs()).contains_entry(
            {"tests-total": "1"}, {"passed": "true"}
        )
        assert_that(capsys.readouterr().out).contains("::warning", said)
    else:
        assert_that(workflow.outputs()["status"]).is_equal_to("error")
        assert_that(record.tests.reason).contains(
            said, "a/new.xml", "Clean the folder before the run"
        )


# --- the coverage files of the shards -------------------------------------------------
def _shards(root: Path) -> run.Workflow:
    """Write two shards; the first has a hit in one file and a miss in another."""
    workflow = run.Workflow(root, SHARD_TOTAL="2")
    shards = {"1": (HIT.format("a"), MISS.format("b")), "2": (HIT.format("c"),)}
    for index, texts in shards.items():
        for number, text in enumerate(texts):
            _lay(root / "files" / index / f"{number}.info", text)
        _lay(root / "files" / index / "out.tap", f"1..1\nok 1 {index}\n")
        given = {"TESTS_FORMAT": "tap", "TESTS_FILES": f"files/{index}/out.tap"}
        given |= {"COVERAGE": "true", "COVERAGE_FILES": f"files/{index}/*.info"}
        workflow.write(index, **given, SHARD_INDEX=index, EXIT_CODE="0")
    return workflow


def test_whole_shards_have_the_figure_of_all_files(tmp_path: Path) -> None:
    """Each record names its files with their checksums."""
    workflow = _shards(tmp_path)
    record = json.loads((tmp_path / "records/1/results.v2.json").read_text("utf-8"))
    names = [one["name"] for one in record["coverage"]["raw_files"]]
    assert_that(names).is_equal_to(["1-0.info", "2-1.info"])
    workflow.report(COVERAGE="true", COVERAGE_THRESHOLD="60")
    assert_that(workflow.outputs()).contains_entry(
        {"passed": "true"}, {"coverage-percent": "66.66"}
    )


def _without_names(root: Path) -> None:
    """Take the names out of a record, as a writer that forgot them would."""
    path = root / "records/1/results.v2.json"
    data = json.loads(path.read_text("utf-8"))
    del data["coverage"]["raw_files"]
    path.write_text(json.dumps(data), "utf-8")


FIRST = "records/1/coverage"


def _a_folder(root: Path) -> None:
    """Put a folder where a file was."""
    (root / FIRST / "2-1.info").unlink()
    (root / FIRST / "2-1.info").mkdir()


DAMAGE: dict[str, tuple[Callable[[Path], object], str]] = {
    "one is lost": (
        lambda root: (root / FIRST / "2-1.info").unlink(),
        "2-1.info did not arrive",
    ),
    "all are lost": (
        lambda root: shutil.rmtree(root / FIRST),
        "1-0.info did not arrive",
    ),
    "one is cut off": (
        lambda root: (root / FIRST / "2-1.info").write_text(HIT.format("b")),
        "2-1.info is not the file",
    ),
    "one is empty": (
        lambda root: (root / FIRST / "2-1.info").write_text(""),
        "2-1.info is not the file",
    ),
    "one has another name": (
        lambda root: (root / FIRST / "2-1.info").rename(root / FIRST / "x.info"),
        "2-1.info did not arrive",
    ),
    "one more is there": (
        lambda root: (root / FIRST / "3-x.info").write_text(HIT.format("x")),
        "3-x.info is not in the record",
    ),
    "one is a folder": (_a_folder, "2-1.info did not arrive"),
    "the record names none": (_without_names, "1-0.info is not in the record"),
}


@pytest.mark.parametrize("threshold", ["", "90"])
@pytest.mark.parametrize("name", DAMAGE)
def test_a_set_that_is_not_whole_is_red(
    tmp_path: Path, name: str, threshold: str
) -> None:
    """With and without a threshold, and there is no figure for the rest."""
    workflow = _shards(tmp_path)
    damage, said = DAMAGE[name]
    damage(tmp_path)
    report = workflow.report(
        COVERAGE="true", COVERAGE_THRESHOLD=threshold, JOB_RESULT="success"
    )
    assert_that(report).contains("shard 1: ", said)
    assert_that(workflow.outputs()).contains_entry(
        {"passed": "false"}, {"status": "error"}, {"coverage-percent": ""}
    )


BRANCHED = (
    "SF:src/a.js\nDA:1,1\nLF:1\nLH:1\n"
    "BRDA:1,0,0,1\nBRDA:1,0,1,{0}\nBRF:2\nBRH:{1}\nend_of_record\n"
)


@pytest.mark.parametrize("threshold", ["", "10"])
@pytest.mark.parametrize("group", ["shards", "matrix", "alone"])
def test_a_metric_that_files_cannot_join_is_said(
    tmp_path: Path, group: str, threshold: str
) -> None:
    """The lines have a figure, so only a sentence tells that the branches have none."""
    several = {"shards": {"SHARD_TOTAL": "2"}, "matrix": run.matrix(["1", "2"])}
    workflow = run.Workflow(tmp_path, **several.get(group, {}))
    place = {"shards": "SHARD_INDEX", "matrix": "MATRIX_VALUE"}.get(group, "NONE")
    _lay(tmp_path / "1.info", BRANCHED.format(0, 1))
    _lay(tmp_path / "2.info", BRANCHED.format(1, 2))
    _lay(tmp_path / "out.tap", "1..1\nok 1 a\n")
    asked = {"COVERAGE": "true", "COVERAGE_THRESHOLD_BRANCHES": threshold}
    given = {"TESTS_FORMAT": "tap", "TESTS_FILES": "out.tap", "EXIT_CODE": "0"}
    given |= {"COVERAGE": "true"} if group == "shards" else asked
    passed = str(not threshold).lower()
    for name in ("1",) if group == "alone" else ("1", "2"):
        files = f"{name}.info" if group == "shards" else "1.info\n2.info"
        workflow.write(name, **given, COVERAGE_FILES=files, **{place: name})
        if group != "shards":
            assert_that(workflow.outputs()["passed"]).is_equal_to(passed)
    report = workflow.report(
        **(asked if group == "shards" else {}), JOB_RESULT="success"
    )
    assert_that(workflow.outputs()["passed"]).is_equal_to(passed)
    assert_that(report).contains(
        "**100.00%**", "Branches of 2 lcov files are left out and not judged"
    )
    if threshold:
        assert_that(report).contains("branch coverage was not measured (threshold 10%)")


@pytest.mark.parametrize(
    ("folders", "figure"),
    [
        (("/work/packages/alpha", "/work/packages/beta"), "75"),
        (("/work/packages/alpha", "/work/packages/alpha"), "100"),
        (("/work", "/work"), "100"),
        (("/work/", "/work/"), "100"),
    ],
    ids=["two packages", "one package", "the workspace", "with a slash"],
)
def test_shards_name_their_files_from_the_workspace(
    tmp_path: Path, folders: tuple[str, str], figure: str
) -> None:
    """Cobertura names files below a source folder; the collector has another disk."""
    for name in ("one", "two"):
        (tmp_path / name).mkdir()
    first = run.Workflow(tmp_path / "one", SHARD_TOTAL="2", TESTS_ROOT="/work")
    for index, (name, folder) in enumerate(
        zip(("alpha", "beta"), folders, strict=True), 1
    ):
        sample = run.samples.RUNNERS / f"coverage-py/package-{name}/coverage.xml"
        text = sample.read_text("utf-8")
        text = text.replace(f"/work/packages/{name}<", f"{folder}<")
        _lay(first.root / f"{index}.xml", text)
        _lay(first.root / f"{index}.tap", f"1..1\nok 1 {index}\n")
        given = {"TESTS_FORMAT": "tap", "TESTS_FILES": f"{index}.tap"}
        given |= {"COVERAGE": "true", "COVERAGE_FILES": f"{index}.xml"}
        first.write(str(index), **given, SHARD_INDEX=str(index), EXIT_CODE="0")
    second = run.Workflow(tmp_path / "two", SHARD_TOTAL="2")
    shutil.copytree(first.root / "records", second.root / "records")
    report = second.report(COVERAGE="true")
    assert_that(second.outputs()["coverage-percent"]).described_as(report).is_equal_to(
        figure
    )


# --- other commits --------------------------------------------------------------------
@pytest.mark.parametrize("group", ["shards", "matrix", "alone"])
def test_a_record_of_another_tested_commit(tmp_path: Path, group: str) -> None:
    """The same run and branch, but another merge into the base: not these tests."""
    several = {"shards": {"SHARD_TOTAL": "2"}, "matrix": run.matrix(["1", "2"])}
    workflow = run.Workflow(tmp_path, **several.get(group, {}))
    case, other = run.samples.RUNNERS / "pytest" / "passed", "b" * 40
    names = ["1"] if group == "alone" else ["1", "2"]
    place = {"shards": "SHARD_INDEX", "matrix": "MATRIX_VALUE"}.get(group, "NONE")
    for name in names:
        commit = {"GITHUB_SHA": other} if name == names[-1] else {}
        workflow.write_case(case, name, COVERAGE="false", **{place: name}, **commit)
    report = workflow.report(JOB_RESULT="success")
    assert_that(report).contains("it is from another run or commit")
    assert_that(workflow.outputs()["passed"]).is_equal_to("false")


# --- the files of an artifact ---------------------------------------------------------
def _artifact(root: Path) -> Path:
    """Lay down one artifact with a JUnit file."""
    folder = root / "junit" / "reports"
    _lay(folder / "a.xml", "<testsuite tests='1'><testcase name='a'/></testsuite>")
    return folder


def test_a_link_beside_a_file_is_no_silent_gap(tmp_path: Path) -> None:
    """It is not followed, and the file alone is not the result."""
    outside = tmp_path / "outside.xml"
    _lay(outside, "<testsuite tests='1'><testcase name='b'/></testsuite>")
    (_artifact(tmp_path) / "b.xml").symlink_to(outside)
    workflow = run.Workflow(tmp_path, REPORT_CALL="", RESULTS_DIR="", JUNIT_DIR="junit")
    report = workflow.report(JOB_RESULT="success")
    assert_that(report).contains("b.xml").does_not_contain("All tests passed")
    assert_that(workflow.outputs()["passed"]).is_equal_to("false")


def test_more_files_than_are_looked_at(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first ones alone are never the result."""
    folder = _artifact(tmp_path)
    for name in "bc":
        shutil.copy(folder / "a.xml", folder / f"{name}.xml")
    monkeypatch.setattr(run.command.publish.adopt, "MOST_ENTRIES", 2)
    workflow = run.Workflow(tmp_path, REPORT_CALL="", RESULTS_DIR="", JUNIT_DIR="junit")
    assert_that(workflow.run("report", JOB_RESULT="success")).is_equal_to(2)

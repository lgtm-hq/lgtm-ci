# SPDX-License-Identifier: MIT
"""Which downloaded results count, read from its page and tried in every order (#2123).

``docs/contract/results-v2-accepted.md`` holds one table of cases. This test reads that
table and lays down the artifacts of each case with the real command ``write``, and the
list of the run beside them. So the page cannot promise what the code does not do.
"""

from __future__ import annotations

import json
import re
import shutil
from dataclasses import dataclass, field, replace
from itertools import islice, permutations
from pathlib import Path
from typing import Any

import pytest
import report_build as build
import report_run as run
from assertpy import assert_that
from report import audit

PAGE = build.ROOT / "docs" / "contract" / "results-v2-accepted.md"
FILE = "results.v2.json"
AUDIT: dict[str, Any] = {
    "tool": "osv-scanner",
    "status": "passed",
    "counts": {"passed": 0, "failed": 0, "skipped": 0, "total": 0},
    "duration_ms": 0,
    "artifacts": [],
    "source": {"runner": "run-lintro-audit", "version": "abc"},
}
FAILED = AUDIT | {
    "status": "failed",
    "counts": {"passed": 0, "failed": 1, "skipped": 0, "total": 1},
}


@dataclass(frozen=True)
class Job:
    """One job that wrote a record: how its test ended, in which attempt and call."""

    ok: bool = True
    attempt: int = 1
    env: dict[str, str] = field(default_factory=dict)


def _of(value: str, members: tuple[str, ...] = ("a", "b"), **own: Any) -> Job:
    """Return a job of a matrix."""
    return Job(env={**run.matrix(members), "MATRIX_VALUE": value}, **own)


def _shard(index: int, **env: str) -> Job:
    """Return one of two shards."""
    return Job(env={"SHARD_TOTAL": "2", "SHARD_INDEX": str(index), **env})


def _own(value: str) -> Job:
    """Return a job of a caller's own matrix."""
    return Job(env={"ACTION_KEY": "python-version", "ACTION_VALUE": value})


GREEN, RED, AGAIN = Job(), Job(ok=False), Job(attempt=2)
#: GitHub lists it, and the download has nothing: "twice" is there two times.
TWICE, LOST = "twice", "lost"
COVERED = {"COVERAGE": "true", "COVERAGE_FILES": "cov.info"}
Thing = Job | dict[str, Any] | str
#: The artifacts of each case by their names, and what is uploaded there one after the
#: other: a later upload replaces the one before. A text is a file with that name.
CASES: dict[str, dict[str, list[Thing]]] = {
    "one job": {"a": [GREEN]},
    "two calls, each with a name of its own": {
        "a": [GREEN],
        "b": [Job(env={"REPORT_CALL": "other"})],
    },
    "a job ran again and passes now": {"a": [RED, AGAIN]},
    "a job ran again and fails now": {"a": [GREEN, replace(AGAIN, ok=False)]},
    "only the failed job of a matrix ran again": {
        "a": [_of("a")],
        "b": [_of("b", ok=False), _of("b", attempt=2)],
    },
    "a re-run was cancelled before it wrote, after a green one": {"a": [GREEN]},
    "two calls with one name": {"a": [TWICE]},
    "two calls with one name beside a good result": {"a": [GREEN], "b": [TWICE]},
    "a result that could not be downloaded beside a good one": {
        "a": [GREEN],
        "b": [LOST],
    },
    "an expected job left no result": {"a": [_of("a")]},
    "records of one call that expect different jobs": {
        "a": [_of("a", ("a",))],
        "b": [_of("b", ok=False)],
    },
    "two results for one job of a call": {
        "a": [_of("a", ("a",))],
        "b": [RED, _of("a", ("a",), ok=False)],
    },
    "the same result in two artifacts": {"a": [GREEN], "b": ["copy of a"]},
    "an artifact without a result beside a good one": {"a": [GREEN], "b": ["why.txt"]},
    "a damaged record beside a good one": {"a": [GREEN], "b": [FILE]},
    "a record of another run beside a good one": {
        "a": [GREEN],
        "b": [Job(env={"GITHUB_RUN_ID": "41"})],
    },
    "a record that was written for another name": {
        "a": [GREEN],
        "b": [Job(env={"RESULT_NAME": "c"})],
    },
    "a passed audit": {"a": [AUDIT]},
    "a failed audit": {"a": [FAILED]},
    "a failed audit in one artifact with a green record": {"a": [GREEN, FAILED]},
    "two audits in one artifact, and both passed": {"a": [AUDIT, AUDIT]},
    "two audits in one artifact, and the first failed": {"a": [FAILED, AUDIT]},
    "an audit without its counts": {"a": [AUDIT | {"counts": {}}]},
    "an old results.json of a test run": {
        "a": [AUDIT | {"source": {"runner": "run-bats-tests", "version": "old"}}]
    },
    "two jobs of a caller's own matrix (`pytest-results`)": {
        "a": [_own("3.12")],
        "b": [_own("3.13")],
    },
    "all shards of one run, without coverage": {"a": [_shard(1)], "b": [_shard(2)]},
    "all shards of one run, with coverage": {
        "a": [_shard(1, **COVERED)],
        "b": [_shard(2, **COVERED)],
    },
    "nothing at all": {},
}
#: How the job itself ended, where its records cannot tell.
ENDED = {"a re-run was cancelled before it wrote, after a green one": "cancelled"}


def _rows() -> dict[str, tuple[int, bool]]:
    """Return count and result of each case, as the page has them."""
    text = PAGE.read_text("utf-8").split("## The cases")[1].split("\n## ")[0]
    lines = [line for line in text.splitlines() if line.startswith("|")][2:]
    cells = [[cell.strip() for cell in line.strip("|").split("|")] for line in lines]
    return {case: (int(count), result == "green") for case, count, result in cells}


ROWS = _rows()


@pytest.fixture(name="flow")
def _flow(tmp_path: Path) -> run.Workflow:
    """Return a workflow whose run is in its second attempt."""
    (tmp_path / "cov.info").write_text("SF:a\nDA:1,1\nLF:1\nLH:1\nend_of_record\n")
    return run.Workflow(tmp_path, GITHUB_RUN_ATTEMPT="2")


def _lay(flow: run.Workflow, thing: Thing, name: str, place: Path) -> None:
    """Upload one thing as the artifact ``name``, whose files lie in ``place``."""
    place.mkdir(parents=True, exist_ok=True)
    if isinstance(thing, dict):
        path = place / "results.json"
        if path.exists():
            path = place / "zz" / path.name
            path.parent.mkdir()
        path.write_text(json.dumps(thing), encoding="utf-8")
        return
    if isinstance(thing, str):
        (place / thing).write_text("not a record", encoding="utf-8")
        return
    mark = "" if thing.ok else "not "
    (flow.root / "out.tap").write_text(f"1..1\n{mark}ok 1 adds\n", encoding="utf-8")
    env = {
        "GITHUB_RUN_ATTEMPT": str(thing.attempt),
        "RESULT_NAME": name,
        "TESTS_FORMAT": "tap",
        "TESTS_FILES": "out.tap",
        "EXIT_CODE": str(int(not thing.ok)),
        **thing.env,
    }
    code = flow.run("write", RESULTS_V2_OUTPUT=str(place / FILE), **env)
    assert_that(code).is_equal_to(0)


def _download(flow: run.Workflow, case: str, names: dict[str, str]) -> None:
    """Lay down the artifacts of a case and the list of the run."""
    records, listed = flow.root / "records", []
    shutil.rmtree(records, ignore_errors=True)
    records.mkdir()
    for slot, things in CASES[case].items():
        place = records / names[slot]
        listed += [names[slot]] * (2 if TWICE in things else 1)
        for thing in things:
            if thing == "copy of a":
                shutil.copytree(records / names["a"], place)
                raw = (
                    (place / FILE).read_text("utf-8").replace(f'"{names["a"]}"', "null")
                )
                (place / FILE).write_text(raw, "utf-8")
                source = records / names["a"] / FILE
                source.write_text(raw, "utf-8")
            elif thing not in (TWICE, LOST):
                _lay(flow, thing, names[slot], place)
    every = [{"id": number, "name": name} for number, name in enumerate(listed)]
    (flow.root / "list.json").write_text(json.dumps(every), encoding="utf-8")


def _own_words(flow: run.Workflow) -> dict[str, str]:
    """Return where the results of a case lie."""
    return {"RESULTS_DIR": "records", "RESULTS_LIST": str(flow.root / "list.json")}


def _headline(flow: run.Workflow) -> str:
    """Return the headline of the web page."""
    html = (flow.root / "site" / "index.html").read_text("utf-8")
    found = re.search("<strong>(.*)</strong>", html)
    return found[1] if found else ""


def _verdicts(flow: run.Workflow, case: str, count: str) -> dict[str, bool]:
    """Return what the required check, the comment and the page say about a download."""
    ended = ENDED.get(case, "success")
    own = _own_words(flow) | {"EXPECTED_COUNT": count}
    green = flow.run("require", **own) == 0
    said = {"require": green and ended == "success"}
    if not any(isinstance(one, Job) for all_ in CASES[case].values() for one in all_):
        return said  # an audit has no comment
    call = {"REPORT_CALL": "", "TOOL": "", "JOB_RESULT": ended}
    if flow.run("report", **own, **call) == 0:
        said["report"] = flow.outputs()["passed"] == "true"
        flow.run("page", OUTPUT_DIR="site", **own, **call)
        # What the page says itself, whatever the comment says.
        said["page"] = (
            re.match("(All|Both|Tests).* passed", _headline(flow)) is not None
        )
        said["page"] &= "GitHub shows" not in _headline(flow)
    return said


def test_every_case_of_the_page_is_tried() -> None:
    """A row without a sample would promise something nobody checks."""
    assert_that(list(ROWS)).is_equal_to(list(CASES))


@pytest.mark.parametrize("case", CASES)
def test_the_page_is_true_in_every_order(flow: run.Workflow, case: str) -> None:
    """Which name sorts first never changes a result, and the count is exact."""
    count, green = ROWS[case]
    slots = tuple(CASES[case])
    for order in islice(permutations(("x", "y", "z"), len(slots)), 6):
        _download(flow, case, dict(zip(slots, order, strict=True)))
        for given in (str(count), ""):
            said = _verdicts(flow, case, given)
            assert_that(set(said.values())).described_as(str(said)).is_equal_to({green})
        for other in (count + 1, count - 1):
            if other >= 0:  # 0 is a number too, and not the same as none
                said = _verdicts(flow, case, str(other))
                assert_that(set(said.values())).is_equal_to({False})


def _said(flow: run.Workflow, capsys: pytest.CaptureFixture[str], case: str) -> str:
    """Return the errors of the required check for a case."""
    _download(flow, case, {"a": "unit-a", "b": "unit-b"})
    capsys.readouterr()
    code = flow.run("require", **_own_words(flow), EXPECTED_COUNT="3")
    assert_that(code).is_equal_to(1)
    return capsys.readouterr().out


@pytest.mark.parametrize(
    ("case", "words"),
    [
        ("a job ran again and fails now", ["unit-a: 1 test failed"]),
        ("an expected job left no result", ["sample, job b", "left no result"]),
        ("two results for one job of a call", ["'a'", "in unit-a and unit-b"]),
        (
            "records of one call that expect different jobs",
            ["sample", "start a new run"],
        ),
        (
            "two calls with one name beside a good result",
            ["unit-b: this run has 2 results with this name", "artifact-prefix"],
        ),
        (
            "a result that could not be downloaded beside a good one",
            ["unit-b: it could not be downloaded"],
        ),
        (
            "a failed audit in one artifact with a green record",
            ["unit-a/results.json: the audit failed"],
        ),
        (
            "two audits in one artifact, and the first failed",
            ["unit-a/results.json: the audit failed", "expected, 1 found: unit-a"],
        ),
        (
            "two calls, each with a name of its own",
            ["3 results expected, 2 found: unit-a, unit-b"],
        ),
        ("nothing at all", ["3 results expected, 0 found: none"]),
        ("all shards of one run, with coverage", ["sample-results-*"]),
    ],
)
def test_a_red_check_says_where_and_why(
    flow: run.Workflow, capsys: pytest.CaptureFixture[str], case: str, words: list[str]
) -> None:
    """Somebody who sees nothing but the check knows the call, the job and the why."""
    assert_that(_said(flow, capsys, case)).contains(*words)


def test_a_folder_that_is_not_there_is_red(flow: run.Workflow) -> None:
    """Nothing was downloaded, so nothing can have passed."""
    assert_that(flow.run("require", RESULTS_DIR="gone")).is_equal_to(1)


def test_a_red_result_of_an_earlier_attempt_says_so(
    flow: run.Workflow, capsys: pytest.CaptureFixture[str]
) -> None:
    """The re-run left nothing, so what is red is older than the reader thinks."""
    _lay(flow, RED, "unit", flow.root / "records" / "unit")
    capsys.readouterr()
    assert_that(flow.run("require", RESULTS_DIR="records")).is_equal_to(1)
    assert_that(capsys.readouterr().out).contains(
        "unit: 1 test failed", "attempt 1 of 2"
    )


@pytest.mark.parametrize("wanted", ["1", "2", "5"])
def test_a_wrong_count_is_a_message_and_no_job(flow: run.Workflow, wanted: str) -> None:
    """Two green jobs stay two, and the headline has the real numbers everywhere."""
    _download(
        flow,
        "only the failed job of a matrix ran again",
        {"a": "unit-a", "b": "unit-b"},
    )
    own = _own_words(flow) | {"EXPECTED_COUNT": wanted, "JOB_RESULT": "success"}
    own |= {"REPORT_CALL": "", "TOOL": ""}
    report = flow.report(**own)
    outputs = flow.outputs()
    flow.run("page", OUTPUT_DIR="site", **own)
    noun = "result" if wanted == "1" else "results"
    said = f"{wanted} {noun} expected, 2 found"
    for text in (
        report,
        outputs["result"],
        outputs["history-summary"],
        _headline(flow),
    ):
        assert_that(said in text).described_as(text).is_equal_to(wanted != "2")
        for wrong in ("No test report", "of 3 jobs"):
            assert_that(text).does_not_contain(wrong)
    assert_that(outputs["status"]).is_equal_to("passed" if wanted == "2" else "error")
    assert_that(outputs["tests-total"]).is_equal_to("2")
    assert_that(re.findall(r"^\| \*\*\w+\*\* \|", report, re.M)).is_length(2)


@pytest.mark.parametrize("own", [{"REPORT_CALL": "", "TOOL": ""}, {}])
@pytest.mark.parametrize("audited", ["passed", "failed"])
def test_an_audit_is_no_test_run_for_any_report(
    flow: run.Workflow, own: dict[str, str], audited: str
) -> None:
    """The report of a workflow and that of a caller say the same."""
    place = flow.root / "records" / "unit"
    _lay(flow, GREEN, "unit", place)
    _lay(flow, AUDIT if audited == "passed" else FAILED, "unit", place)
    report = flow.report(RESULTS_DIR="records", JOB_RESULT="success", **own)
    assert_that(flow.outputs()["passed"]).is_equal_to("false")
    assert_that(report).contains("unit/results.json").contains("no test run")


@pytest.mark.parametrize("damage", ["", "{", "[1]", '[{"id": 1}]', "null"])
def test_a_list_that_cannot_be_read_is_red(
    flow: run.Workflow, capsys: pytest.CaptureFixture[str], damage: str
) -> None:
    """Never "assume there is one": the good result beside it proves nothing."""
    _download(flow, "one job", {"a": "unit"})
    (flow.root / "list.json").write_text(damage, encoding="utf-8")
    if not damage:
        (flow.root / "list.json").unlink()
    assert_that(flow.run("require", **_own_words(flow))).is_equal_to(1)
    assert_that(capsys.readouterr().out).contains("could not be listed")


@pytest.mark.parametrize(
    ("change", "why"),
    [
        ({"counts": {}}, "passed is missing"),
        ({"counts": AUDIT["counts"] | {"failed": True}}, "'True' is no integer"),
        ({"counts": AUDIT["counts"] | {"failed": -1}}, "less than 0"),
        ({"status": "green"}, "none of passed"),
        ({"artifacts": [{"kind": "report"}]}, "path is missing"),
        ({"more": 1}, "more does not belong there"),
        ({"tool": ""}, "is wrong"),
    ],
)
def test_an_audit_must_fit_its_schema(
    tmp_path: Path, change: dict[str, Any], why: str
) -> None:
    """A document with a hole is no pass."""
    path = tmp_path / "results.json"
    path.write_text(json.dumps(AUDIT), encoding="utf-8")
    assert_that(audit.passed(path)).is_equal_to(True)
    path.write_text(json.dumps(AUDIT | change), encoding="utf-8")
    assert_that(audit.passed(path)).contains(why)

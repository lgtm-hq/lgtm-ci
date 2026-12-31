# SPDX-License-Identifier: MIT
"""Which downloaded results count, read from its page and tried in every order (#2123).

``docs/contract/results-v2-accepted.md`` holds one table of cases. This test reads that
table and lays down the records of each case with the real command ``write``. So the
page cannot promise what the code does not do.
"""

from __future__ import annotations

import json
import shutil
from dataclasses import dataclass, field, replace
from itertools import islice, permutations
from pathlib import Path
from typing import Any

import pytest
import report_build as build
import report_run as run
import yaml
from assertpy import assert_that
from report import identity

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
OTHER_RUN = {"GITHUB_RUN_ID": "41"}


@dataclass(frozen=True)
class Job:
    """One job that wrote a record: its call, its place and how its test ended."""

    ok: bool = True
    attempt: int = 1
    #: The id of its call.
    call: str = "1-10"
    inputs: dict[str, Any] = field(default_factory=lambda: {"test-path": "unit"})
    env: dict[str, str] = field(default_factory=dict)


def _of(job: Job, value: str, members: tuple[str, ...] = ("a", "b")) -> Job:
    """Return a job of a matrix."""
    return replace(job, env={**run.matrix(members), "MATRIX_VALUE": value})


def _shard(index: int, **env: str) -> Job:
    """Return one of two shards."""
    return Job(env={"SHARD_TOTAL": "2", "SHARD_INDEX": str(index), **env})


def _own(value: str, *, ok: bool = True, attempt: int = 1) -> Job:
    """Return a job of a caller's own matrix; each has an id of its own."""
    number = f"{attempt}-{ord(value)}{attempt}"
    env = {"ACTION_KEY": "python-version", "ACTION_VALUE": value}
    return Job(ok=ok, attempt=attempt, call=number, env=env)


RED, AGAIN = Job(ok=False), Job(attempt=2, call="2-20")
SLOW = Job(call="1-11", inputs={"test-path": "slow"})
TWIN = Job(call="1-11")
COVERED = {"COVERAGE": "true", "COVERAGE_FILES": "cov.info"}
#: What lies in the download in each case: records, or files as they are.
CASES: dict[str, list[Job | dict[str, Any] | str]] = {
    "one job": [Job()],
    "only the failed job of a matrix ran again": [
        _of(Job(), "a"),
        _of(RED, "b"),
        _of(Job(attempt=2), "b"),
    ],
    "the failed set-up job ran again": [AGAIN],
    "all jobs ran again and pass now": [RED, AGAIN],
    "all jobs ran again and fail now": [Job(), replace(AGAIN, ok=False)],
    "a variable, such as the runner, changed between attempts": [
        replace(RED, inputs={"test-path": "unit", "runner-image": "one"}),
        replace(AGAIN, inputs={"test-path": "unit", "runner-image": "two"}),
    ],
    "one of two calls with one name and other tests ran again": [RED, AGAIN, SLOW],
    "the same, and the call that did not run again is red": [
        RED,
        AGAIN,
        replace(SLOW, ok=False),
    ],
    "a re-run stopped before it wrote, after a red attempt": [RED],
    "a re-run was cancelled before it wrote, after a green one": [Job()],
    "two calls with one name and the same inputs": [Job(), TWIN],
    "the same, and only one of them ran again": [Job(), TWIN, AGAIN],
    "the same, and both ran again": [RED, TWIN, AGAIN, replace(AGAIN, call="2-21")],
    "the same record twice": [Job(), Job()],
    "two different records of one job in one attempt": [Job(), RED],
    "records of one call that expect different jobs": [
        _of(Job(), "a", ("a",)),
        _of(RED, "b"),
    ],
    "an expected job left no record": [_of(Job(), "a")],
    "an artifact without a record beside a good one": [Job(), "why.txt"],
    "a damaged record beside a good one": [Job(), FILE],
    "a record of another run beside a good one": [Job(), Job(env=OTHER_RUN)],
    "a passed audit": [AUDIT],
    "a failed audit": [
        AUDIT | {"status": "failed", "counts": AUDIT["counts"] | {"failed": 1}}
    ],
    "an old results.json of a test run": [
        AUDIT | {"source": {"runner": "run-bats-tests", "version": "old"}}
    ],
    "two jobs of a caller's own matrix (`pytest-results`)": [_own("a"), _own("b")],
    "the same, and the failed one ran again": [
        _own("a"),
        _own("b", ok=False),
        _own("b", attempt=2),
    ],
    "all shards of one run, without coverage": [_shard(1), _shard(2)],
    "all shards of one run, with coverage": [
        _shard(1, **COVERED),
        _shard(2, **COVERED),
    ],
    "nothing at all": [],
}
#: How the job itself ended, where its records cannot tell.
ENDED = {"a re-run was cancelled before it wrote, after a green one": "cancelled"}


def _rows() -> dict[str, tuple[int, bool]]:
    """Return count and result of each case, as the page has them."""
    text = PAGE.read_text("utf-8").split("## The cases")[1]
    lines = [line for line in text.splitlines() if line.startswith("|")][2:]
    cells = [[cell.strip() for cell in line.strip("|").split("|")] for line in lines]
    return {case: (int(count), result == "green") for case, count, result in cells}


ROWS = _rows()


@pytest.fixture(name="flow")
def _flow(tmp_path: Path) -> run.Workflow:
    """Return a workflow whose run is in its second or third attempt."""
    (tmp_path / "cov.info").write_text("SF:a\nDA:1,1\nLF:1\nLH:1\nend_of_record\n")
    return run.Workflow(tmp_path, GITHUB_RUN_ATTEMPT="3")


def _lay(flow: run.Workflow, thing: Job | dict[str, Any] | str, place: Path) -> None:
    """Lay down what one artifact holds."""
    if not isinstance(thing, Job):
        place.mkdir(parents=True)
        name = "results.json" if isinstance(thing, dict) else thing
        (place / name).write_text(json.dumps(thing), encoding="utf-8")
        return
    mark = "" if thing.ok else "not "
    (flow.root / "out.tap").write_text(f"1..1\n{mark}ok 1 adds\n", encoding="utf-8")
    env = {
        "REPORT_CALL_ID": thing.call,
        "GITHUB_RUN_ATTEMPT": str(thing.attempt),
        "REPORT_INPUTS": json.dumps(thing.inputs),
        "GITHUB_JOB": "test",
        "TESTS_FORMAT": "tap",
        "TESTS_FILES": "out.tap",
        "EXIT_CODE": str(int(not thing.ok)),
        **thing.env,
    }
    target = place / FILE
    code = flow.run("write", RESULTS_V2_OUTPUT=str(target), **env)
    assert_that(code).is_equal_to(0)


def _verdicts(flow: run.Workflow, case: str, count: int) -> dict[str, bool]:
    """Return what the required check and the comment say about a download."""
    ended = ENDED.get(case, "success")
    own = {"RESULTS_DIR": "records", "EXPECTED_COUNT": str(count)}
    green = flow.run("require", **own) == 0
    said = {"require": green and ended == "success"}
    if not any(isinstance(thing, Job) for thing in CASES[case]):
        return said  # an audit has no comment
    # The comment is of one call; EXPECTED_COUNT there is the number of its jobs.
    call = {"REPORT_CALL": "", "REPORT_CALL_ID": "", "TOOL": "", "JOB_RESULT": ended}
    if flow.run("report", RESULTS_DIR="records", **call) == 0:
        said["report"] = flow.outputs()["passed"] == "true"
    return said


def test_every_case_of_the_page_is_tried() -> None:
    """A row without a sample would promise something nobody checks."""
    assert_that(list(ROWS)).is_equal_to(list(CASES))


@pytest.mark.parametrize("case", CASES)
def test_the_page_is_true_in_every_order(flow: run.Workflow, case: str) -> None:
    """Neither the name of a folder nor the order of the files changes a result."""
    count, green = ROWS[case]
    things = CASES[case]
    for number, thing in enumerate(things):
        _lay(flow, thing, flow.root / "ready" / str(number))
    seen = set()
    for order in islice(permutations(range(len(things))), 6):
        shutil.rmtree(flow.root / "records", ignore_errors=True)
        (flow.root / "records").mkdir()
        for name, number in zip("abcd", order, strict=False):
            place = flow.root / "records" / name
            if len(things) == 1:  # the download action makes no folder then
                place = flow.root / "records"
            shutil.copytree(
                flow.root / "ready" / str(number), place, dirs_exist_ok=True
            )
        for who, said in _verdicts(flow, case, count).items():
            seen.add((who, said))
    assert_that({said for _, said in seen}).is_equal_to({green})
    # The number is exact: one more and one less are both red.
    for other in (count + 1, count - 1):
        if other >= 0:
            own = {"RESULTS_DIR": "records", "EXPECTED_COUNT": str(other)}
            assert_that(flow.run("require", **own)).is_equal_to(1)


def test_every_problem_says_what_to_do_or_what_is_wrong(
    flow: run.Workflow, capsys: pytest.CaptureFixture[str]
) -> None:
    """Of equal calls only one ran again: the reader learns how to get out of it."""
    for number, thing in enumerate(CASES["the same, and only one of them ran again"]):
        _lay(flow, thing, flow.root / "records" / str(number))
    assert_that(flow.run("require", RESULTS_DIR="records")).is_equal_to(1)
    assert_that(capsys.readouterr().out).contains(
        "Run all jobs again", "artifact-prefix"
    )


def test_every_input_is_in_one_of_the_two_groups() -> None:
    """A new input must say whether it tells calls apart; see ``identity.py``."""
    names: set[str] = set()
    for path in [
        *(build.ROOT / ".github/workflows").glob("reusable-*.yml"),
        *(build.ROOT / ".github/actions").glob("*/action.yml"),
    ]:
        text = path.read_text("utf-8")
        if "REPORT_INPUTS:" in text:
            data = yaml.safe_load(text)
            names |= set(data.get("inputs") or data[True]["workflow_call"]["inputs"])
    assert_that(names).is_not_empty()
    assert_that(sorted(identity.WHICH & identity.HOW)).is_empty()
    assert_that(sorted(identity.WHICH | identity.HOW)).is_equal_to(sorted(names))


def test_every_record_of_a_workflow_knows_its_call() -> None:
    """Wherever a workflow writes a record, it hands over its id and its inputs."""
    for path in (build.ROOT / ".github/workflows").glob("reusable-*.yml"):
        for job in yaml.safe_load(path.read_text("utf-8"))["jobs"].values():
            for step in job.get("steps", []):
                if str(step.get("run", "")).endswith("results_report.py write"):
                    env = step["env"]
                    assert_that(env["REPORT_INPUTS"]).is_equal_to(
                        "${{ toJSON(inputs) }}"
                    )
                    assert_that(env["REPORT_CALL_ID"]).described_as(path.name).matches(
                        r"outputs\.call-id|run_attempt"
                    )

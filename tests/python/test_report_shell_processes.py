# SPDX-License-Identifier: MIT
"""Several kcov processes, in one job or in every shard, are counted once (#2123).

``bats_coverage.py`` runs the test files beside each other and joins what the
processes leave (#1431). Here it runs for real, with a stand-in for kcov that leaves
the files of real runs; the steps after it are the workflow's own. The files are
laid out so that a sum, a second reading or a lost part gives another number.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

import publisher_run as base
import pytest
import report_scenes as scenes
from assertpy import assert_that
from workflow_run import Done, Scene, Stand

RUNNER = base.PROJECT_ROOT / "scripts/ci/actions/bats_coverage.py"
STEP = "Run BATS tests with coverage"
GIVE_UP_SECONDS = 120
#: Seven lines; each process reaches four of them, and two processes reach six.
REAL = (scenes.RUNNERS / "bats/passed/cobertura.xml").read_text("utf-8")
OTHER = (
    REAL.replace('number="6" hits="1"', 'number="6" hits="0"')
    .replace('number="10" hits="1"', 'number="10" hits="0"')
    .replace('number="11" hits="0"', 'number="11" hits="3"')
    .replace('number="12" hits="0"', 'number="12" hits="1"')
)
GREEN = (scenes.RUNNERS / "bats/passed/results.tap").read_text("utf-8")
RED = (scenes.RUNNERS / "bats/failed/results.tap").read_text("utf-8")

# Leaves what kcov and BATS left for this test file, and ends as they did.
KCOV = """#!/usr/bin/env python3
import os, pathlib, shutil, signal, sys
args = sys.argv[1:]
at = args.index("bats")
name = next(pathlib.Path(one).stem for one in args[at:] if one.endswith(".bats"))
left = pathlib.Path("parts", name)
tap = left / "report.tap"
if tap.is_file():
    print(tap.read_text(), end="", flush=True)
    if not (left / "no-report").exists():
        shutil.copy(tap, args[args.index("--output") + 1])
if (left / "cov.xml").is_file():
    shutil.copy(left / "cov.xml", args[at - 1])
if (left / "killed").exists():
    os.kill(os.getpid(), signal.SIGKILL)
sys.exit("\\nnot ok" in tap.read_text())
"""


@dataclass(frozen=True)
class Part:
    """What one process leaves."""

    tap: str = GREEN
    coverage: str = REAL
    marks: tuple[str, ...] = field(default=())


def _run(root: Path, parts: list[Part]) -> Stand:
    """Run the files of ``parts``, a process for each, and return the step."""
    (root / "bin").mkdir(parents=True)
    for folder in ("coverage-report", "report", "home", "tmp"):
        (root / folder).mkdir()
    (root / "bin/kcov").write_text(KCOV, encoding="utf-8")
    (root / "bin/kcov").chmod(0o755)
    names = []
    for index, part in enumerate(parts):
        name = f"part{index}"
        names.append(f"{name}.bats\n")
        (root / f"{name}.bats").write_text('@test "x" { true; }\n', encoding="utf-8")
        left = root / "parts" / name
        left.mkdir(parents=True)
        (left / "report.tap").write_text(part.tap, encoding="utf-8")
        if part.coverage:
            (left / "cov.xml").write_text(part.coverage, encoding="utf-8")
        for mark in part.marks:
            (left / mark).touch()
    (root / "files.txt").write_text("".join(names), encoding="utf-8")
    scope = '{"places": [], "scripts": {}, "others": []}'
    (root / "scope.json").write_text(scope, encoding="utf-8")
    paths = [str(root / "bin"), str(Path(sys.executable).parent), os.environ["PATH"]]
    done = subprocess.run(
        [
            *(sys.executable, "-I", str(RUNNER), "--files", "files.txt"),
            *("--coverage-dir", str(root / "coverage-report")),
            *("--tap-file", "bats-output.tap", "--report-dir", str(root / "report")),
            *("--processes", str(len(parts)), "--bats-arg=--tap"),
            *("--scope", "scope.json"),
        ],
        cwd=root,
        env={
            "PATH": os.pathsep.join(paths),
            "HOME": str(root / "home"),
            "TMPDIR": str(root / "tmp"),
        },
        capture_output=True,
        text=True,
        timeout=GIVE_UP_SECONDS,
        check=False,
    )
    assert_that(done.stdout).contains(f"coverage-processes {len(parts)} ")

    def lay(workspace: Path) -> None:
        """Copy what is left to where run-bats-tests.sh puts it."""
        # With the time of now: the job's own start comes after the run above.
        shutil.copytree(
            root / "coverage-report",
            workspace / "coverage-report",
            copy_function=shutil.copy,
        )
        shutil.copy(root / "bats-output.tap", workspace)
        report = root / "report/report.tap"
        if report.is_file():
            shutil.copy(report, workspace / "bats-report.tap")

    outcome = "failure" if done.returncode else "success"
    return Stand(outcome, {"exit-code": str(done.returncode)}, lay)


def _job(root: Path, *parts: Part) -> Done:
    """Run the workflow's test job, whose threshold is 80%."""
    given = {"test_path": "tests", "coverage": True, "coverage_threshold": 80.0}
    scene = Scene(root / "run", "reusable-test-shell.yml", **given)
    done = scene.job("test", {STEP: _run(root / "suite", [*parts])})
    if done is None:
        raise AssertionError("the workflow skipped its test job")
    return done


def _counts(done: Done) -> tuple[str, str]:
    """Return the outputs with the passed and failed tests."""
    return done.outputs["tests-passed"], done.outputs["tests-failed"]


def test_every_process_is_counted_once(tmp_path: Path) -> None:
    """Three processes: the tests are added up, and a line counts once."""
    done = _job(tmp_path, Part(), Part(coverage=OTHER), Part())
    assert_that(_counts(done)).is_equal_to(("6", "0"))
    assert_that(done.outputs["coverage-percent"]).is_equal_to("85.71")
    assert_that(done.result).is_equal_to("success")


def test_a_failed_test_of_one_process_is_the_failure_of_the_job(
    tmp_path: Path,
) -> None:
    """The coverage of all processes is still there."""
    alone = _job(tmp_path / "alone", Part(tap=RED))
    done = _job(tmp_path / "both", Part(coverage=OTHER), Part(tap=RED))
    passed, failed = _counts(alone)
    assert_that(int(failed)).is_positive()
    assert_that(_counts(done)).is_equal_to((str(int(passed) + 2), failed))
    assert_that(done.outputs["coverage-percent"]).is_equal_to("85.71")
    assert_that(done.result).is_equal_to("failure")


def test_shards_with_several_processes_are_counted_once(tmp_path: Path) -> None:
    """Two shards with two processes each: eight tests, six of seven lines."""
    stands = {
        0: _run(tmp_path / "first", [Part(), Part()]),
        1: _run(tmp_path / "second", [Part(coverage=OTHER), Part(coverage=OTHER)]),
    }
    play = scenes.shards(
        tmp_path / "run", "passed", "passed", stands=stands, coverage_threshold=80.0
    )
    assert_that(_counts(play.last)).is_equal_to(("8", "0"))
    assert_that(play.last.outputs["coverage-percent"]).is_equal_to("85.71")
    assert_that(play.last.result).is_equal_to("success")


def test_a_shard_that_lost_a_process_is_never_green(tmp_path: Path) -> None:
    """The coverage of the other shard does not stand for both."""
    stands = {
        0: _run(tmp_path / "first", [Part(), Part(coverage=OTHER)]),
        1: _run(tmp_path / "second", [Part(coverage=OTHER), Part(coverage="")]),
    }
    play = scenes.shards(
        tmp_path / "run", "passed", "passed", stands=stands, coverage_threshold=80.0
    )
    assert_that(_counts(play.last)).is_equal_to(("8", "0"))
    assert_that(play.last.outputs["coverage-percent"]).is_empty()
    assert_that(play.last.outputs["passed"]).is_equal_to("false")
    assert_that(play.last.result).is_equal_to("failure")


@pytest.mark.parametrize(
    "lost",
    [
        Part(coverage=""),
        Part(coverage=REAL[:400]),
        Part(marks=("killed",)),
        Part(tap="1..9\n" + GREEN.partition("\n")[2], marks=("killed",)),
    ],
    ids=["no coverage", "cut off", "killed at the end", "killed on the way"],
)
def test_a_part_that_is_lost_is_never_green(tmp_path: Path, lost: Part) -> None:
    """No threshold is met by the coverage of the other process."""
    done = _job(tmp_path, Part(coverage=OTHER), lost)
    assert_that(done.result).is_equal_to("failure")
    assert_that(done.outputs["passed"]).is_equal_to("false")


def test_the_console_of_several_processes_is_no_report(tmp_path: Path) -> None:
    """It has a plan for each process, so no count is made from it."""
    done = _job(tmp_path, Part(), Part(coverage=OTHER, marks=("no-report",)))
    assert_that(done.workspace / "bats-report.tap").does_not_exist()
    assert_that(_counts(done)).is_equal_to(("0", "0"))
    assert_that(done.outputs["passed"]).is_equal_to("false")
    assert_that(done.page).contains("two plans")

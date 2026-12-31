# SPDX-License-Identifier: MIT
"""The composite actions about results, by their own steps (#2123)."""

from __future__ import annotations

import json
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

import publisher_run as base
import pytest
import report_scenes as scenes
from assertpy import assert_that
from workflow_run import Done, Scene, Stand

PLAYWRIGHT = scenes.RUNNERS / "playwright"
Change = Callable[[dict[str, Any]], object]


@pytest.fixture(name="scene")
def _scene(tmp_path: Path) -> Scene:
    """Return a workflow run in which a caller uses an action."""
    return Scene(tmp_path, "reusable-test-e2e.yml", package_manager="npm")


# --- run-pytest, run-vitest, run-playwright, run-tests --------------------------------
RUNS = {
    "run-pytest": ("Run pytest", "python", {}),
    "run-vitest": ("Run vitest", "node", {"package_manager": "npm"}),
    "run-playwright": ("Run Playwright", "playwright", {"package_manager": "npm"}),
}


@pytest.mark.parametrize("action", RUNS)
@pytest.mark.parametrize("case", ["passed", "failed"])
def test_an_action_that_runs_tests(scene: Scene, action: str, case: str) -> None:
    """Its outputs, its report and its own result agree."""
    step, language, inputs = RUNS[action]
    stand = scenes.ran(scenes.LANGUAGES[language], case)
    if action == "run-tests":
        outputs = {**stand.outputs, "runner": "pytest"}
        stand = Stand(stand.outcome, outputs, stand.does)
    done = scene.action(action, {step: stand}, **inputs)
    green = case == "passed"
    assert_that(done.result).is_equal_to("success" if green else "failure")
    assert_that(done.outputs["passed"]).is_equal_to(str(green).lower())
    assert_that(int(done.outputs["tests-passed"])).is_greater_than(0)
    assert_that("[!CAUTION]" in done.page).is_equal_to(not green)
    silent = scene.action(action, {step: stand}, **inputs, job_summary="false")
    assert_that(silent.page).is_empty()


REPORTS = base.FIXTURES / "playwright/reports"
#: The reporter, its file, and passed, failed, skipped, expected failures and all.
REPORTERS = {
    "json": ("json-mixed.json", ("2", "1", "1", "0", "4")),
    "html": ("html-sidecar/playwright-results.json", ("1", "0", "1", "0", "2")),
    "junit": ("junit-mixed.xml", ("2", "1", "1", "0", "4")),
    "expected failures": ("json-expected-failures.json", ("1", "1", "1", "2", "5")),
    "list": ("json-passing.json", ("1", "0", "1", "0", "2")),
}


@pytest.mark.parametrize("name", REPORTERS)
def test_the_playwright_action_reads_the_file_of_its_reporter(
    scene: Scene, name: str
) -> None:
    """HTML leaves its JSON beside the pages, and JUnit leaves no JSON."""
    source, counts = REPORTERS[name]
    ending = "xml" if name == "junit" else "json"
    code = str(int(counts[1] != "0"))

    def lay(workspace: Path) -> None:
        """Leave the file of the reporter."""
        shutil.copy(REPORTS / source, workspace / f"playwright-results.{ending}")

    reporter = name if name in ("html", "junit") else "json"
    ran = Stand(outputs={"exit-code": code, "reporter": reporter}, does=lay)
    done = scene.action(
        "run-playwright", {"Run Playwright": ran}, package_manager="npm"
    )
    names = ("passed", "failed", "skipped", "xfailed", "total")
    told = tuple(done.outputs[f"tests-{key}"] for key in names)
    assert_that(told).described_as(done.log).is_equal_to(counts)
    result = "failure" if code == "1" else "success"
    assert_that(done.result).is_equal_to(result)


@pytest.mark.parametrize("text", [None, "{"], ids=["no file", "a broken file"])
def test_the_playwright_action_without_a_usable_file(
    scene: Scene, text: str | None
) -> None:
    """Exit code 0 is no proof: the action is red and shows no numbers."""

    def lay(workspace: Path) -> None:
        """Leave what a run that crashed leaves."""
        if text:
            (workspace / "playwright-results.json").write_text(text)

    ran = Stand(outputs={"exit-code": "0", "reporter": "json"}, does=lay)
    done = scene.action(
        "run-playwright", {"Run Playwright": ran}, package_manager="npm"
    )
    assert_that(done.result).is_equal_to("failure")
    assert_that(done.page).contains("playwright-results.json")
    assert_that(done.page).does_not_contain("✅ Passed")


# --- Playwright -----------------------------------------------------------------------
def test_the_playwright_comment_action(scene: Scene) -> None:
    """The body is the report; a retry is no failure, and it is named."""

    def lay(workspace: Path) -> None:
        """Leave the report where the caller names it."""
        shutil.copy(PLAYWRIGHT / "failed/playwright-report.json", workspace / "r.json")

    given = {"results_path": "r.json", "report_url": "https://example.com/r"}
    done = scene.action("generate-playwright-comment", before=lay, **given)
    body = done.outputs["comment-body"]
    assert_that(body).contains("adds wrongly", "https://example.com/r", "on a retry")
    assert_that(done.outputs).contains_entry(
        {"failed-tests": "1"}, {"success": "false"}, {"total-tests": "4"}
    )
    short = given | {"show_failed_tests": "false"}
    done = scene.action("generate-playwright-comment", before=lay, **short)
    assert_that(done.outputs["comment-body"]).does_not_contain("adds wrongly</b>")


def merged(scene: Scene, *cases: str, place: Path | None = None, **inputs: str) -> Done:
    """Merge one downloaded report for each case; ``place`` is where they lie."""

    def lay(workspace: Path) -> None:
        """Leave each report in the folder of its artifact."""
        for number, case in enumerate(cases, 1):
            whole = place or workspace / "playwright-reports"
            folder = whole / f"playwright-smoke-chromium-{number}"
            folder.mkdir(parents=True)
            source = PLAYWRIGHT / case / "playwright-report.json"
            target = folder / "playwright-results.json"
            if source.is_file():
                shutil.copy(source, target)
            else:
                target.write_text(case)

    given = {"report_format": "json"} | inputs
    if place:
        given["input_dir"] = str(place)
    return scene.action("merge-playwright-reports", before=lay, **given)


@pytest.mark.parametrize("outside", [False, True], ids=["workspace", "elsewhere"])
def test_merged_playwright_reports(scene: Scene, outside: bool) -> None:
    """The counts are those of every report; the merged file holds all tests."""
    place = scene.root / "elsewhere" if outside else None
    done = merged(scene, "failed", "flaky", place=place)
    assert_that(done.result).described_as(done.log).is_equal_to("success")
    counts = json.loads(done.outputs["shard-counts"])
    assert_that([one["report"] for one in counts]).is_equal_to(
        [f"playwright-smoke-chromium-{n}/playwright-results.json" for n in (1, 2)]
    )
    total = sum(one["passed"] for one in counts)
    assert_that(done.outputs["total-passed"]).is_equal_to(str(total))
    path = done.workspace / done.outputs["merged-path"]
    whole = json.loads(path.read_text("utf-8"))
    assert_that(whole["stats"]).contains_entry({"unexpected": 1}, {"flaky": 2})


def test_a_broken_report_is_red_without_the_matrix_too(scene: Scene) -> None:
    """The totals would lack its tests, and the page names it."""
    done = merged(scene, "flaky", "{")
    assert_that(done.result).is_equal_to("failure")
    assert_that(done.page).contains("could not be read", "playwright-smoke-chromium-2")


@pytest.mark.parametrize(
    ("cases", "words"),
    [(("flaky",), "found 0"), (("flaky", "{"), "not a Playwright JSON report")],
)
def test_a_lost_or_broken_shard_report(
    scene: Scene, cases: tuple[str, ...], words: str
) -> None:
    """With the matrix the action knows that one is missing, and is red."""
    matrix = json.dumps(
        {"suite": ["smoke"], "browser": ["chromium"], "shard": ["1", "2"]}
    )
    done = merged(scene, *cases, expected_matrix=matrix)
    assert_that(done.result).is_equal_to("failure")
    assert_that(done.log).contains(words)

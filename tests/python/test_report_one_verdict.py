# SPDX-License-Identifier: MIT
"""After a re-run, a late failure or a privacy choice: one verdict everywhere (#2123).

The jobs are those of the workflows, and the required check is the real script on what
its download would hold.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import publisher_run as base
import pytest
import report_build as build
import report_scenes as scenes
import yaml
from assertpy import assert_that
from report import details
from report.given import Given
from workflow_run import Done, Scene, Stand, matches

CHECK = base.PROJECT_ROOT / "scripts/ci/actions/assert-required-check.sh"
PLAYWRIGHT = scenes.RUNNERS / "playwright/failed/playwright-report.json"
#: Where each workflow with one test job leaves its record, and how it is played.
SINGLE = {
    "shell": "shell-results-*",
    "playwright": "playwright-results-*",
    "site": "site-tests-results-*",
}


def required(
    scene: Scene, pattern: str, count: str = ""
) -> subprocess.CompletedProcess[str]:
    """Run the required check on every artifact of the run that fits a pattern."""
    folder = scene.root / f"required-{len(list(scene.root.iterdir()))}"
    found = [name for name in scene.store if matches(pattern, name)]
    for name in found:
        shutil.copytree(scene.store[name], folder if len(found) == 1 else folder / name)
    folder.mkdir(exist_ok=True)
    env = base.github_environment(folder, scene.root / "required.txt")
    env |= {
        "PATH": os.environ["PATH"],
        "UPSTREAM_RESULT": "success",
        "RESULTS_DIR": str(folder),
        "EXPECTED_COUNT": count,
        "GITHUB_RUN_ATTEMPT": str(scene.context["github.run_attempt"]),
    }
    return subprocess.run(
        ["bash", str(CHECK)], env=env, capture_output=True, text=True, check=False
    )


@pytest.mark.parametrize("language", SINGLE)
def test_a_job_that_passes_when_it_runs_again(tmp_path: Path, language: str) -> None:
    """The red record of the first attempt stays in the run and counts no more."""
    own = scenes.LANGUAGES[language]
    scene = scenes.play(tmp_path, language, "failed").scene
    assert_that(required(scene, SINGLE[language]).returncode).is_equal_to(1)
    scene.context["github.run_attempt"] = "2"
    again = {**own.stands, own.step: scenes.ran(own, "passed")}
    done = scene.job(own.test, again)
    assert_that(done and done.result).is_equal_to("success")
    checked = required(scene, SINGLE[language], "1")
    assert_that(checked.returncode).described_as(checked.stdout).is_equal_to(0)
    fresh = scene.publish()
    assert_that(fresh and fresh.result).is_equal_to("success")
    assert_that(scene.comment).contains("passed").does_not_contain("1 test failed")


def test_every_job_that_runs_again_replaces_the_whole_matrix(tmp_path: Path) -> None:
    """ "Re-run all jobs" gives the preparing job another id too."""
    first = scenes.play(tmp_path / "1", "python", "failed", "passed")
    second = Scene(tmp_path / "2", "reusable-test-python.yml")
    second.store = first.scene.store
    second.context["github.run_attempt"] = "2"
    second.jobs = 40  # GitHub never gives an id twice
    own = scenes.LANGUAGES["python"]
    second.job("validate-inputs", {})
    second.context["needs.validate-inputs.outputs.package-manager"] = "uv"
    names = ["3.12", "3.13"]
    matrix = json.dumps({"include": [{"python-version": name} for name in names]})
    made = Stand(outputs={"matrix": matrix, "matrix-count": "2"})
    second.job("prepare", {own.matrix[1]: made})
    for name in names:
        second.job("test", {own.step: scenes.ran(own, "passed")}, python_version=name)
    checked = required(second, "python-results-*", "2")
    assert_that(checked.returncode).described_as(checked.stdout).is_equal_to(0)


def _pytest_leg(scene: Scene, version: str, case: str) -> None:
    """Run the action in one job of a caller's matrix and upload its record."""

    def lay(workspace: Path) -> None:
        """Leave the report of the caller's own run."""
        source = scenes.RUNNERS / "pytest" / case / "pytest-report.json"
        shutil.copy(source, workspace / f"report-{version}.json")

    done = scene.action(
        "pytest-results",
        before=lay,
        report=f"report-{version}.json",
        matrix_key="python-version",
        matrix_value=version,
    )
    assert_that(done.result).described_as(done.log).is_equal_to("success")
    record = done.workspace / done.outputs["results-json"]
    scene.store[f"pytest-results-{version}"] = record.parent


@pytest.mark.parametrize(("case", "green"), [("passed", True), ("failed", False)])
def test_a_matrix_of_the_caller_is_one_summary(
    tmp_path: Path, case: str, green: bool
) -> None:
    """Every job of it used ``pytest-results``; the comment has a row for each."""
    scene = Scene(tmp_path, "reusable-test-e2e.yml")
    _pytest_leg(scene, "3.12", "passed")
    _pytest_leg(scene, "3.13", case)
    given = {"results-artifact-pattern": "pytest-results-*", "job-result": "success"}
    given |= {"test-suite-name": "Unit", "comment-marker": "u"}
    given |= {"results-expected-count": "2"}
    scene.post(base.publisher_inputs({"with": given}, {}))
    assert_that(scene.comment).contains("| **3.12** |", "| **3.13** |")
    assert_that("1 test failed" in (scene.comment or "")).is_equal_to(not green)
    checked = required(scene, "pytest-results-*", "2")
    assert_that(checked.returncode == 0).described_as(checked.stdout).is_equal_to(green)


@pytest.mark.parametrize("result", ["success", "unknown", "failure"])
@pytest.mark.parametrize("damage", ["nothing", "no record", "broken"])
def test_results_that_cannot_be_used_fail_the_posting_job(
    tmp_path: Path, damage: str, result: str
) -> None:
    """Only a job that says that it failed explains them; the comment always does."""
    scene = scenes.play(tmp_path, "python", "passed").scene
    if damage == "nothing":
        scene.store.clear()
    else:
        folder = tmp_path / "damaged"
        folder.mkdir()
        name = "results.v2.json" if damage == "broken" else "why.txt"
        (folder / name).write_text("{}", encoding="utf-8")
        scene.store["python-results-damaged"] = folder
    given = {"results-artifact-pattern": "python-results-*", "job-result": result}
    given |= {"test-suite-name": "Unit", "comment-marker": "u"}
    done = scene.post(base.publisher_inputs({"with": given}, {}))
    assert_that(done.result).is_equal_to(
        "success" if result == "failure" else "failure"
    )
    assert_that(scene.comment).does_not_contain("✅ All tests passed")
    assert_that(scene.comment).matches(r"(?i)no test report|no report")


@pytest.mark.parametrize("expected", ["1", "2"])
def test_a_damaged_artifact_beside_an_expected_number(
    tmp_path: Path, expected: str
) -> None:
    """It is one row of the comment, whether it was expected or not."""
    scene = scenes.play(tmp_path, "python", "passed").scene
    folder = tmp_path / "damaged"
    folder.mkdir()
    (folder / "results.v2.json").write_text("{}", encoding="utf-8")
    scene.store["python-results-damaged"] = folder
    given = {"results-artifact-pattern": "python-results-*", "job-result": "success"}
    given |= {"test-suite-name": "Unit", "comment-marker": "u"}
    given |= {"results-expected-count": expected}
    done = scene.post(base.publisher_inputs({"with": given}, {}))
    assert_that(done.result).is_equal_to("failure")
    assert_that(done.steps["Write the report"]).is_equal_to("success")
    rows = re.findall(r"^\| \*\*.*No report.*$", scene.comment or "", re.MULTILINE)
    assert_that(rows).is_length(1)


def _records(scene: Scene, pattern: str) -> list[dict[str, Any]]:
    """Return every record that left the run."""
    return [
        json.loads((folder / "results.v2.json").read_text("utf-8"))
        for name, folder in scene.store.items()
        if matches(pattern, name)
    ]


@pytest.mark.parametrize("upload", [True, False])
def test_no_text_of_a_test_leaves_a_matrix_without_reports(
    tmp_path: Path, upload: bool
) -> None:
    """With ``upload-report: false`` the record has counts, and the page says why."""
    cases = {("chromium", "1"): "failed", ("firefox", "1"): "failed"}
    played = scenes.browsers(tmp_path, cases, upload_report=upload)
    sent = json.dumps(_records(played.scene, "playwright-results-*"))
    title = "adds wrongly"
    assert_that(sent).contains('"failed": 1')
    for text in (title, "mixed.spec", "expect(", "playwright-results.json"):
        assert_that(text in sent).described_as(text).is_equal_to(upload)
    assert_that(played.tests[0].page).contains(title)  # that page always had it
    page = played.last.page
    assert_that("upload-report is false" in page).is_equal_to(not upload)
    assert_that(page).matches(r"(?s).*\[Workflow run\]\(\S+/actions/runs/.*")
    assert_that(played.last.result).is_equal_to("failure")


def test_a_comment_keeps_its_names_without_an_uploaded_report(tmp_path: Path) -> None:
    """What the comment shows is public already; the list of skipped tests is not."""
    played = scenes.play(tmp_path, "playwright", "failed", upload_report=False)
    assert_that(played.scene.comment).contains("adds wrongly")
    (record,) = _records(played.scene, "playwright-results-*")
    assert_that(record["tests"].get("skipped", {}).get("tests", [])).is_empty()
    assert_that(
        [one for one in record.get("artifacts", []) if "path" in one]
    ).is_empty()


def test_a_comment_level_record_names_no_more_than_the_comment() -> None:
    """The comment shows ten failed tests; the eleventh stays in the job."""
    failing = build.failing(*(f"t{number}" for number in range(12)))
    whole = build.record(failing)
    sent = details.reduced(Given({"DETAILS": "comment"}), whole)
    assert_that(sent.tests.failed.tests).is_length(10)
    assert_that(sent.tests.failed.number).is_equal_to(12)
    alone = details.reduced(Given({"DETAILS": "none"}), whole)
    assert_that(alone.tests.failed.tests).is_empty()
    assert_that(alone.tests.reason).contains("upload-report is false")
    assert_that(details.reduced(Given({}), whole)).is_equal_to(whole)


def test_a_lost_shard_of_the_only_browser_is_said(tmp_path: Path) -> None:
    """One browser with two shards is one row, and half of it is not whole."""
    cases = {("chromium", "1"): "flaky", ("chromium", "2"): ""}
    played = scenes.browsers(tmp_path, cases)
    assert_that(played.last.result).is_equal_to("failure")
    assert_that(played.last.page).contains("incomplete", "did not report")


def test_the_end_of_one_shard_is_the_end_of_its_browser(tmp_path: Path) -> None:
    """Four green records, and GitHub says that one of the jobs failed."""
    names = ("chromium", "firefox")
    cases = {(name, number): "flaky" for name in names for number in ("1", "2")}
    scene = scenes.browsers(tmp_path, cases).scene
    for word in ("failure", "cancelled", "timed_out"):
        scene.context["needs.test.result"] = json.dumps({"chromium / shard 1": word})
        done = scene.job("merge")
        assert_that(done and done.result).described_as(word).is_equal_to("failure")
        assert_that(done and done.page).does_not_contain("✅ Tests passed")
        assert_that(done and done.page).contains("on 1 of 2 browsers")


def test_a_failure_after_the_report_corrects_the_page(tmp_path: Path) -> None:
    """The recheck of the runner comes last; its failure is on no page otherwise."""
    played = scenes.play(tmp_path, "python", "passed")
    scene = played.scene
    assert_that(played.last.page).is_empty()
    scene.context["needs.test.result"] = "failure"
    late = scene.job("aggregate")
    assert_that(late and late.result).is_equal_to("failure")
    assert_that(late and late.page).contains("the job failed**")


@pytest.mark.parametrize("language", ["python", "shell", "playwright"])
def test_a_record_that_could_not_be_uploaded_corrects_the_page(
    tmp_path: Path, language: str
) -> None:
    """The report was green when it was written, and the job is not."""
    lost = {"Upload test record": Stand(outcome="failure")}
    played = scenes.play(tmp_path, language, "passed", stands=lost)
    page = played.tests[0].page
    assert_that(played.tests[0].result).is_equal_to("failure")
    assert_that(page).contains("This job failed after its report was written")


def _uses(path: Path) -> list[dict[str, Any]]:
    """Return the steps of a workflow that use an action with a report of its own."""
    found = []
    for job in yaml.safe_load(path.read_text("utf-8"))["jobs"].values():
        for step in job.get("steps", []):
            name = str(step.get("uses", "")).rpartition("/")[2]
            action = base.PROJECT_ROOT / ".github/actions" / name / "action.yml"
            if "/.lgtm-ci-tooling/" in str(step.get("uses")) and action.is_file():
                inputs = yaml.safe_load(action.read_text("utf-8")).get("inputs") or {}
                if "job-summary" in inputs:
                    found.append(step["with"] | {"": sorted(inputs)})
    return found


def test_an_action_inside_a_workflow_writes_no_report_of_its_own() -> None:
    """Two reports on one page can contradict each other."""
    wrapped = [
        given
        for path in Path(base.WORKFLOWS).glob("reusable-*.yml")
        for given in _uses(path)
    ]
    assert_that(len(wrapped)).is_greater_than(3)
    for given in wrapped:
        assert_that(str(given.get("job-summary"))).is_equal_to("false")
        if "flaky-tests" in given[""]:
            assert_that(given).contains_key("flaky-tests")


@pytest.mark.parametrize(
    ("case", "choice", "green"),
    [("flaky", "pass", True), ("flaky", "fail", False), ("failed", "pass", False)],
)
def test_the_plain_e2e_workflow(
    tmp_path: Path, case: str, choice: str, green: bool
) -> None:
    """It has the record, the gate and the choice of the other Playwright workflows."""
    scene = Scene(tmp_path, "reusable-test-e2e.yml", flaky_tests=choice)

    def lay(workspace: Path) -> None:
        """Leave the report of the action."""
        source = scenes.RUNNERS / "playwright" / case / "playwright-report.json"
        shutil.copy(source, workspace / "playwright-results.json")

    code = str(int(case == "failed"))
    ran = Stand("failure" if code == "1" else "success", {"exit-code": code}, lay)
    done = scene.job("test", {"Run Playwright": ran})
    if done is None:
        raise AssertionError("the job did not run")
    assert_that(done.result == "success").is_equal_to(green)
    assert_that(done.outputs["passed"]).is_equal_to(str(green).lower())
    assert_that(int(done.outputs["tests-total"])).is_greater_than(0)
    assert_that(done.page).contains("Browsers")
    assert_that(required(scene, "e2e-results-*", "1").returncode == 0).is_equal_to(
        green
    )


@pytest.mark.parametrize("language", [*scenes.LANGUAGES])
def test_the_page_has_the_rows_of_the_comment(tmp_path: Path, language: str) -> None:
    """``comment-fields`` and what a workflow adds itself are in both."""
    fields = "Environment: staging\nTeam: blue"
    played = scenes.play(tmp_path, language, "failed", comment_fields=fields)
    rows = [
        line.split(":")[0].strip()
        for line in played.scene.posted["COMMENT_FIELDS"].splitlines()
        if line.strip()
    ]
    assert_that(rows).contains("Environment", "Team")
    for row in rows:
        assert_that(played.tests[0].page).matches(rf"(?s).*\*\*{re.escape(row)}\*\*.*")


def test_the_matrix_says_whether_it_passed(tmp_path: Path) -> None:
    """``passed`` and ``total`` as in the other workflows, beside the older names."""
    for case, green in (("flaky", True), ("failed", False)):
        cases = {("chromium", "1"): case, ("firefox", "1"): "flaky"}
        last: Done = scenes.browsers(tmp_path / case, cases).last
        assert_that(last.outputs["passed"]).is_equal_to(str(green).lower())
        total = int(last.outputs["total"])
        assert_that(total).is_greater_than(int(last.outputs["total-passed"]) - 1)

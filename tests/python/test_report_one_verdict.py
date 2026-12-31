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
    "site": "site-test-results-*",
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
    """Its result has the same name, so it takes the place of the red one."""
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


def _call(scene: Scene, *cases: str, versions: tuple[str, ...] = ("3.12",)) -> Any:
    """Run a second call of the Python workflow in the same run; return its jobs."""
    own = scenes.LANGUAGES["python"]
    other = Scene(scene.root / f"call-{len(scene.store)}", own.workflow)
    other.store, other.jobs = scene.store, 40  # GitHub never gives a number twice
    other.context["github.run_attempt"] = scene.context["github.run_attempt"]
    other.job("validate-inputs", {})
    other.context["needs.validate-inputs.outputs.package-manager"] = "uv"
    matrix = json.dumps({"include": [{"python-version": name} for name in versions]})
    made = Stand(outputs={"matrix": matrix, "matrix-count": str(len(versions))})
    other.job("prepare", {own.matrix[1]: made})
    tests = [
        other.job("test", {own.step: scenes.ran(own, case)}, python_version=version)
        for version, case in zip(versions, cases, strict=True)
    ]
    return other, tests


def test_every_job_that_runs_again_replaces_the_whole_matrix(tmp_path: Path) -> None:
    """ "Re-run all jobs" is the same case as one job: each replaces its own result."""
    scene = scenes.play(tmp_path, "python", "failed", "passed").scene
    assert_that(required(scene, "python-results-*", "2").returncode).is_equal_to(1)
    scene.context["github.run_attempt"] = "2"
    _call(scene, "passed", "passed", versions=("3.12", "3.13"))
    checked = required(scene, "python-results-*", "2")
    assert_that(checked.returncode).described_as(checked.stdout).is_equal_to(0)


def test_two_calls_with_one_name_stay_red(tmp_path: Path) -> None:
    """The second says so; running it again makes it green, and never the check."""
    scene = scenes.play(tmp_path, "python", "passed").scene
    other, (second,) = _call(scene, "passed")
    assert_that(second.result).is_equal_to("failure")
    assert_that(second.log).contains(
        *("two results with one name", "python-results-3.12", "artifact-prefix"),
        *("/job/93", "/job/133", "Running the jobs again does not help"),
    )
    assert_that(scene.store).contains_key("python-results-3.12-name-taken")
    red = required(scene, "python-results-*")
    assert_that(red.returncode).is_equal_to(1)
    assert_that(red.stdout).contains(
        "python-results-3.12-name-taken: Two calls in this"
    )
    # "Re-run failed jobs": only the second runs, and may replace the first result now.
    other.context["github.run_attempt"] = "2"
    again = {
        scenes.LANGUAGES["python"].step: scenes.ran(
            scenes.LANGUAGES["python"], "passed"
        )
    }
    done = other.job("test", again, python_version="3.12")
    assert_that(done and done.result).is_equal_to("success")
    assert_that(required(other, "python-results-*").returncode).is_equal_to(1)
    collected = other.job("aggregate")
    assert_that(collected and collected.result).is_equal_to("failure")
    assert_that(collected and collected.page).contains("Two calls in this run")


def test_two_calls_with_one_name_and_other_jobs(tmp_path: Path) -> None:
    """Their results never meet, but a check of both cannot tell whose job is whose."""
    scene = scenes.play(tmp_path, "python", "passed").scene
    other, (second,) = _call(scene, "passed", versions=("3.14",))
    assert_that(second.result).is_equal_to("success")
    collected = other.job("aggregate")
    assert_that(collected and collected.result).is_equal_to("success")
    checked = required(scene, "python-results-*")
    assert_that(checked.returncode).is_equal_to(1)
    assert_that(checked.stdout).contains("Two calls have its name")


@pytest.mark.parametrize("there", ["the same", "another", "nothing"])
def test_an_upload_that_failed_is_not_always_a_taken_name(
    tmp_path: Path, there: str
) -> None:
    """GitHub can accept a record and still answer with an error."""
    played = scenes.play(tmp_path / "one", "python", "passed")
    scene = Scene(tmp_path / "two", "reusable-test-python.yml")
    mine = played.scene.store["python-results-3.12"]
    if there != "nothing":
        case = "passed" if there == "the same" else "failed"
        other = scenes.play(tmp_path / case, "python", case).scene
        scene.store["x"] = (
            mine if there == "the same" else other.store["python-results-3.12"]
        )

    def lay(workspace: Path) -> None:
        """Leave the record where the job wrote it."""
        shutil.copytree(mine, workspace.parent / "temp/lgtm-ci-record")

    stands = (
        {"Upload the record": Stand(outcome="failure")} if there == "nothing" else {}
    )
    given = {"name": "x", "named_by": "prefix"}
    done = scene.action("upload-test-record", stands, lay, **given)
    assert_that(done.result).described_as(done.log).is_equal_to(
        "success" if there == "the same" else "failure"
    )
    assert_that("x-name-taken" in scene.store).is_equal_to(there == "another")
    if there == "nothing":
        assert_that(done.log).contains("Run the job again")


def _pytest_leg(scene: Scene, version: str, case: str) -> None:
    """Run the action in one job of a caller's matrix and upload its record."""

    def lay(workspace: Path) -> None:
        """Leave the report of the caller's own run."""
        source = scenes.RUNNERS / "pytest" / case / "pytest-report.json"
        shutil.copy(source, workspace / f"report-{version}.json")

    done = scene.action(
        "pytest-results",
        None,
        lay,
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
    comment = scene.comment or ""
    assert_that(re.findall(r"^\| \*\*python-results-d.*$", comment, re.M)).is_length(1)
    assert_that("2 expected, 1 found" in comment).is_equal_to(expected == "2")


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


@pytest.mark.parametrize(
    ("where", "value"),
    [
        ("github.event.pull_request.head.repo.fork", True),
        ("github.event.pull_request.head.repo.full_name", None),
        ("github.event_name", "push"),
        ("inputs.publish-test-summary", False),
    ],
)
def test_without_a_comment_the_record_has_counts_alone(
    tmp_path: Path, where: str, value: Any
) -> None:
    """A fork gets no comment, so its record holds no text; nor does an unknown one."""
    own = scenes.LANGUAGES["playwright"]
    scene = Scene(tmp_path, own.workflow, upload_report=False, **own.inputs)
    scene.context[where] = value
    scene.job("test", {**own.stands, own.step: scenes.ran(own, "failed")})
    (record,) = _records(scene, "playwright-results-*")
    assert_that(record["tests"]["counts"]["failed"]).is_equal_to(1)
    for word in ("adds wrongly", "mixed.spec", "expect("):
        assert_that(json.dumps(record)).does_not_contain(word)


@pytest.mark.parametrize("upload", ["true", "false"])
def test_the_playwright_action_uploads_only_what_is_wanted(
    tmp_path: Path, upload: str
) -> None:
    """The workflows around it upload under their own name, or not at all."""
    scene = Scene(tmp_path, "reusable-test-e2e.yml")

    def lay(workspace: Path) -> None:
        """Leave the pages of a run."""
        (workspace / "playwright-report").mkdir()
        (workspace / "playwright-report/index.html").write_text("a secret", "utf-8")
        source = scenes.RUNNERS / "playwright/flaky/playwright-report.json"
        shutil.copy(source, workspace / "playwright-results.json")

    ran = Stand(outputs={"exit-code": "0", "reporter": "html"}, does=lay)
    given = {"package_manager": "npm", "reporter": "html", "upload_report": upload}
    done = scene.action("run-playwright", {"Run Playwright": ran}, **given)
    assert_that(done.result).described_as(done.log).is_equal_to("success")
    assert_that("playwright-report" in scene.store).is_equal_to(upload == "true")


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
        if "upload-report" in given[""]:
            assert_that(str(given["upload-report"])).is_equal_to("false")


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

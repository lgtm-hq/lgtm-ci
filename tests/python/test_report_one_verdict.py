# SPDX-License-Identifier: MIT
"""After a re-run, a late failure or a privacy choice: one verdict everywhere (#2123).

The jobs are those of the workflows, the required check among them, and the artifacts
behave as GitHub's do (``artifact_store``).
"""

from __future__ import annotations

import json
import re
import shutil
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

#: Where each workflow with one test job leaves its record, and how it is played.
SINGLE = {
    "shell": "shell-results-*",
    "playwright": "playwright-results-*",
    "site": "site-tests-results-*",
}


def required(scene: Scene, pattern: str, count: str = "") -> Done:
    """Run the workflow of the required check on the artifacts of the run."""
    folder = scene.root / f"required-{len(list(scene.root.iterdir()))}"
    given = {"results_artifact_pattern": pattern, "results_expected_count": count}
    check = Scene(
        folder,
        "reusable-required-check.yml",
        job_name="Required",
        upstream_result="success",
        **given,
    )
    check.store = scene.store
    check.context["github.run_attempt"] = scene.context["github.run_attempt"]
    done = check.job("gate")
    if done is None:
        raise AssertionError("the required check did not run")
    assert_that(done.outputs["status"] == "passed").is_equal_to(
        done.result == "success"
    )
    return done


@pytest.mark.parametrize("language", SINGLE)
def test_a_job_that_passes_when_it_runs_again(tmp_path: Path, language: str) -> None:
    """Its result has the same name, so it takes the place of the red one."""
    own = scenes.LANGUAGES[language]
    scene = scenes.play(tmp_path, language, "failed").scene
    assert_that(required(scene, SINGLE[language]).result).is_equal_to("failure")
    scene.context["github.run_attempt"] = "2"
    again = {**own.stands, own.step: scenes.ran(own, "passed")}
    done = scene.job(own.test, again)
    assert_that(done and done.result).is_equal_to("success")
    checked = required(scene, SINGLE[language], "1")
    assert_that(checked.result).described_as(checked.log).is_equal_to("success")
    fresh = scene.publish()
    assert_that(fresh and fresh.result).is_equal_to("success")
    assert_that(scene.comment).contains("passed").does_not_contain("1 test failed")


def _call(scene: Scene, *cases: str, versions: tuple[str, ...] = ("3.12",)) -> Any:
    """Run a second call of the Python workflow in the same run; return its jobs."""
    own = scenes.LANGUAGES["python"]
    other = Scene(scene.root / f"call-{len(list(scene.root.iterdir()))}", own.workflow)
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


def _wiped(scene: Scene, attempt: str = "2") -> None:
    """Start "Re-run all jobs": GitHub removes the artifacts of the run itself."""
    scene.store.clear()
    scene.context["github.run_attempt"] = attempt


@pytest.mark.parametrize("wiped", [True, False])
def test_every_job_that_runs_again_replaces_the_whole_matrix(
    tmp_path: Path, wiped: bool
) -> None:
    """All jobs again, or only the failed ones, which here are both."""
    scene = scenes.play(tmp_path, "python", "failed", "failed").scene
    assert_that(required(scene, "python-results-*", "2").result).is_equal_to("failure")
    if wiped:
        _wiped(scene)
    scene.context["github.run_attempt"] = "2"
    _call(scene, "passed", "passed", versions=("3.12", "3.13"))
    checked = required(scene, "python-results-*", "2")
    assert_that(checked.result).described_as(checked.log).is_equal_to("success")
    assert_that([*scene.store]).is_length(2)


def _verdicts(scene: Scene, other: Scene) -> dict[str, str]:
    """Return what everybody says who collects the results of two calls.

    The posting job is green: the job that failed before it explains the comment.
    """
    done = {
        "aggregate": other.job("aggregate"),
        "check": required(scene, "python-results-*"),
        "comment": other.publish(),
    }
    for name, one in done.items():
        said = f"{one and one.log}{one and one.page}{scene.comment}{other.comment}"
        assert_that(said).described_as(name).contains("results with this name")
    return {name: one.result if one else "" for name, one in done.items()}


def test_two_calls_with_one_name_are_red_after_every_re_run(tmp_path: Path) -> None:
    """Both jobs are green, and GitHub keeps both results without a word."""
    scene = scenes.play(tmp_path, "python", "passed").scene
    other, (second,) = _call(scene, "passed")
    assert_that(second.result).is_equal_to("success")
    assert_that(scene.store.named("python-results-3.12")).is_equal_to(2)
    red = {"aggregate": "failure", "check": "failure", "comment": "success"}
    assert_that(_verdicts(scene, other)).is_equal_to(red)
    said = required(scene, "python-results-*").log
    assert_that(said).contains(
        "python-results-3.12: this run has 2 results with this name",
        "artifact-prefix",
    )
    # "Re-run failed jobs": one of the test jobs, then both.
    for attempt, cases in (("2", ("passed",)), ("3", ("passed", "passed"))):
        scene.context["github.run_attempt"] = attempt
        for case in cases:
            other, _ = _call(scene, case)
        assert_that(scene.store.named("python-results-3.12")).is_equal_to(2)
        assert_that(_verdicts(scene, other)).is_equal_to(red)
    # "Re-run all jobs": nothing is there, and the second must not replace the first.
    _wiped(scene, "4")
    _call(scene, "passed")
    other, _ = _call(scene, "passed")
    assert_that(_verdicts(scene, other)).is_equal_to(red)


def test_an_old_result_that_github_kept_goes_with_a_new_run_of_all(
    tmp_path: Path,
) -> None:
    """The uploader says nothing when it cannot delete, so one call has two results."""
    scene = scenes.play(tmp_path, "python", "failed").scene
    scene.context["github.run_attempt"] = "2"
    kept = scene.store["python-results-3.12"]
    other, _ = _call(scene, "passed")
    scene.store.hidden["python-results-3.12"] = [kept]
    red = required(scene, "python-results-*", "1")
    assert_that(red.result).is_equal_to("failure")
    assert_that(red.log).contains("if only one call has it", "re-run all jobs")
    _wiped(scene, "3")
    other, _ = _call(scene, "passed")
    assert_that(required(other, "python-results-*", "1").result).is_equal_to("success")


def test_two_calls_with_one_name_and_other_jobs(tmp_path: Path) -> None:
    """Their results never meet, but a check of both cannot tell whose job is whose."""
    scene = scenes.play(tmp_path, "python", "passed").scene
    other, (second,) = _call(scene, "passed", versions=("3.14",))
    assert_that(second.result).is_equal_to("success")
    collected = other.job("aggregate")
    assert_that(collected and collected.result).is_equal_to("success")
    checked = required(scene, "python-results-*")
    assert_that(checked.result).is_equal_to("failure")
    assert_that(checked.log).contains("Two calls have its name")


#: What has the name before a job of attempt 2 uploads its result, and whether it goes.
THERE = {
    "nothing": False,
    "its own of attempt 1": True,
    "another of attempt 2": False,
    "one that cannot be read": False,
    "one that could not be downloaded": False,
}


@pytest.mark.parametrize("name", ["x", "ui[1]", "a {b,c} (d)!", "#1 +@"])
@pytest.mark.parametrize("there", THERE)
def test_only_a_result_of_an_earlier_attempt_is_replaced(
    tmp_path: Path, there: str, name: str
) -> None:
    """Two results are red, and one that is lost is silent."""
    scene = scenes.play(tmp_path, "python", "passed").scene
    mine = scene.store.pop("python-results-3.12")
    before = tmp_path / "before"
    if there != "nothing":
        shutil.copytree(mine, before)
        path = before / "results.v2.json"
        record = json.loads(path.read_text("utf-8"))
        record["run"]["attempt"] = 2 if "attempt 2" in there else 1
        text = "{" if "read" in there else json.dumps(record)
        path.write_text(text, encoding="utf-8")
        scene.store[name] = before

    def lay(workspace: Path) -> None:
        """Leave the record where the job wrote it."""
        shutil.copytree(mine, workspace.parent / "temp/lgtm-ci-record")

    lost = {"Download what has the name": Stand(outcome="failure")}
    stands = lost if "downloaded" in there else {}
    scene.context["github.run_attempt"] = "2"
    done = scene.action("upload-test-record", stands, lay, name=name)
    assert_that(done.result).described_as(done.log).is_equal_to("success")
    assert_that(scene.store.named(name)).is_equal_to(
        1 if THERE[there] or there == "nothing" else 2
    )
    assert_that(before in scene.store.values()).is_equal_to(
        there != "nothing" and not THERE[there]
    )


def test_the_joined_record_is_of_the_attempt_that_joined_it(tmp_path: Path) -> None:
    """Only the collecting job runs again; then nobody else may replace its result."""
    scene = scenes.shards(tmp_path, "passed", "passed").scene
    for attempt in ("1", "2", "3"):
        if attempt != "1":
            scene.context["github.run_attempt"] = attempt
            done = scene.job("aggregate")
            assert_that(done and done.result).is_equal_to("success")
        own = json.loads(
            (scene.store["shell-results-tests"] / "results.v2.json").read_text("utf-8")
        )
        assert_that(own["run"]["attempt"]).is_equal_to(int(attempt))
        shard, _ = _records(scene, "shell-shard-record-*")
        assert_that(shard["run"]["attempt"]).is_equal_to(1)
    # A call without shards and with the same name writes in the same attempt.
    other = Scene(tmp_path / "other", "reusable-test-shell.yml", test_path="tests")
    other.store = scene.store
    other.context["github.run_attempt"] = "3"
    shell = scenes.LANGUAGES["shell"]
    other.job("test", {**shell.stands, shell.step: scenes.ran(shell, "passed")})
    assert_that(scene.store.named("shell-results-tests")).is_equal_to(2)
    assert_that(required(scene, "shell-results-*").result).is_equal_to("failure")


def test_results_that_cannot_be_listed_are_red_everywhere(tmp_path: Path) -> None:
    """Without the permission nobody knows how many there are; the log names it."""
    scene = scenes.play(tmp_path, "python", "passed").scene
    scene.store.listable = False
    collected = scene.job("aggregate")
    scene.context["needs.aggregate.result"] = "success"  # as if it alone could list
    for done in (collected, required(scene, "python-results-*"), scene.publish()):
        assert_that(done and done.result).is_equal_to("failure")
        assert_that(done and done.log).contains("'actions: read' under 'permissions:'")
    assert_that(scene.comment).contains("could not be listed")


def _e2e(scene: Scene, case: str, name: str) -> tuple[Scene, Done]:
    """Run a second Playwright call that names its results."""
    own = scenes.LANGUAGES["playwright"]
    given = {**own.inputs, "results_artifact_name": name}
    other = Scene(scene.root / f"call-{len(scene.store)}", own.workflow, **given)
    other.store = scene.store
    done = other.job("test", {**own.stands, own.step: scenes.ran(own, case)})
    if done is None:
        raise AssertionError("the job did not run")
    return other, done


@pytest.mark.parametrize("name", ["ui[1]", "ui{1,2}", "ui!(x)", "web tests"])
def test_a_name_is_no_pattern(tmp_path: Path, name: str) -> None:
    """Each comment is about the results with exactly the name of its call."""
    scene = Scene(tmp_path, "reusable-test-e2e-playwright.yml")
    green, _ = _e2e(scene, "passed", name)
    for close in ("ui1", "ui2", "uiy", "web"):
        _e2e(scene, "failed", close)
    done = green.publish()
    assert_that(done and done.result).described_as(done and done.log).is_equal_to(
        "success"
    )
    assert_that(green.comment).contains("passed").does_not_contain("1 test failed")


@pytest.mark.parametrize("name", ["web  tests", " web", "a/b", "a:b", "a*", "x" * 200])
def test_a_name_that_github_refuses_stops_the_job_before_its_tests(
    tmp_path: Path, name: str
) -> None:
    """After an hour of tests it would be late to hear that nobody can keep them."""
    scene = Scene(tmp_path, "reusable-test-e2e-playwright.yml")
    _, done = _e2e(scene, "passed", name)
    assert_that(done.result).is_equal_to("failure")
    assert_that(done.steps["Run Playwright"]).is_equal_to("skipped")
    assert_that(done.log).contains("cannot be called", "Change the input")
    assert_that([*scene.store]).is_empty()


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
    assert_that(checked.result == "success").described_as(checked.log).is_equal_to(
        green
    )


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
    assert_that("2 results expected, 1 found" in comment).is_equal_to(expected == "2")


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


def test_a_retried_test_leaves_only_what_the_comment_shows(tmp_path: Path) -> None:
    """The comment has one line of its error, so the record has no value of it."""
    played = scenes.play(tmp_path, "playwright", "flaky", upload_report=False)
    line = "Error: expect(received).toBeGreaterThan(expected)"
    (record,) = _records(played.scene, "playwright-results-*")
    (test,) = record["tests"]["flaky"]["tests"]
    assert_that(test["message"]).is_equal_to(line)
    assert_that(test["cut"]).is_equal_to(["message"])
    assert_that(played.scene.comment).contains(line)
    for word in ("Expected:", "Received:"):
        assert_that(played.scene.comment).does_not_contain(word)
        assert_that(json.dumps(record)).does_not_contain(word)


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


@pytest.mark.parametrize("suites", [("smoke", "results-smoke"), ("results",)])
def test_a_suite_may_be_called_anything(
    tmp_path: Path, suites: tuple[str, ...]
) -> None:
    """The report of one suite never has the name of another's record."""
    cases = {("chromium", "1"): "flaky"}
    played = scenes.browsers(tmp_path, cases, suites=suites)
    assert_that(played.last.result).described_as(played.last.log).is_equal_to("success")
    names = [f"playwright-results-{suite}-chromium-1" for suite in suites]
    names += [f"playwright-report-{suite}-chromium-1" for suite in suites]
    assert_that([*played.scene.store]).contains(*names)
    count = str(len(suites))
    checked = required(played.scene, "playwright-results-*", count)
    assert_that(checked.result).described_as(checked.log).is_equal_to("success")


def test_a_lost_shard_of_the_only_browser_is_said(tmp_path: Path) -> None:
    """One browser with two shards is one row, and half of it is not whole."""
    cases = {("chromium", "1"): "flaky", ("chromium", "2"): ""}
    played = scenes.browsers(tmp_path, cases)
    assert_that(played.last.result).is_equal_to("failure")
    assert_that(played.last.page).contains("incomplete", "did not report")
    # The job that died has the error; another one here stops the canary's retry.
    assert_that(played.last.log).contains("::warning::Expected 2 artifacts")
    assert_that(played.last.log).does_not_contain("::error::Expected")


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
    checked = required(scene, "e2e-results-*", "1")
    assert_that(checked.result == "success").is_equal_to(green)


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

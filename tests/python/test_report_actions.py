# SPDX-License-Identifier: MIT
"""The composite actions about results, by their own steps (#2123)."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import publisher_run as base
import pytest
import report_scenes as scenes
from assertpy import assert_that
from report import search
from report.given import Given
from workflow_run import STAMPED, Done, Scene, Stand

PYTEST = scenes.RUNNERS / "pytest"
PLAYWRIGHT = scenes.RUNNERS / "playwright"
COVERAGE = PYTEST / "passed" / "coverage.json"
Change = Callable[[dict[str, Any]], object]


@pytest.fixture(name="scene")
def _scene(tmp_path: Path) -> Scene:
    """Return a workflow run in which a caller uses an action."""
    return Scene(tmp_path, "reusable-test-e2e.yml", package_manager="npm")


# --- pytest-results -----------------------------------------------------------------
def report(case: str = "passed", change: Change | None = None) -> str:
    """Return the JSON report of a real pytest run, made in this job."""
    data = json.loads((PYTEST / case / "pytest-report.json").read_text("utf-8"))
    data["created"] = STAMPED + 60.5
    if change:
        change(data)
    return json.dumps(data)


def results(
    scene: Scene, content: str | None, files: Any = None, **inputs: str
) -> Done:
    """Use pytest-results on a report and on other files of the same run."""

    def lay(workspace: Path) -> None:
        """Leave what the caller's pytest left."""
        if content is not None:
            (workspace / "report.json").write_text(content, "utf-8")
        for name, source in (files or {}).items():
            data = source.read_bytes() if isinstance(source, Path) else source
            data = re.sub(
                rb'timestamp="[^"]*"', b'timestamp="2099-01-01T00:00:00"', data
            )
            (workspace / name).write_bytes(data)

    given = {"report": "report.json"} | inputs
    return scene.action("pytest-results", None, lay, **given)


def _summary(**counts: Any) -> Change:
    """Replace the summary of a report, and forget its tests."""
    return lambda data: (data.update(summary=counts), data.pop("tests"))


def _exit(code: Any) -> Change:
    """Replace the exit code of a report; None takes it away."""
    if code is None:
        return lambda data: data.pop("exitcode")
    return lambda data: data.update(exitcode=code)


def _collector(code: int | None, name: str = "tests/a.py") -> Change:
    """Let a file fail to load."""

    def change(data: dict[str, Any]) -> None:
        """Add the failed collector and set the exit code."""
        broken = {"nodeid": name, "outcome": "failed", "longrepr": "ImportError"}
        data["collectors"] = [*data.get("collectors", []), {**broken, "result": []}]
        _exit(code)(data)

    return change


def _both(*changes: Change) -> Change:
    """Make several changes."""
    return lambda data: [change(data) for change in changes]


JUNIT = PYTEST / "failed" / "junit.xml"
REFUSED: dict[str, tuple[Any, dict[str, Any], str]] = {
    "no report": (None, {}, "report.json does not exist"),
    "no JSON": ("{", {}, "report.json"),
    "an empty file": ("", {}, "report.json"),
    "a list": ("[]", {}, "not a JSON object"),
    "another JSON": ('{"tests": []}', {}, "report.json"),
    "two reports": (report() + report(), {}, "report.json"),
    "tests that are no list": (
        report(change=lambda d: d.update(tests={})),
        {},
        "tests",
    ),
    "no counts": (report(change=_summary()), {}, "report.json"),
    "a negative count": (report(change=_summary(passed=-1, total=-1)), {}, "below 0"),
    "a broken count": (
        report(change=_summary(passed=1.5, total=1.5)),
        {},
        "whole number",
    ),
    "a count in words": (
        report(change=_summary(passed="1", total=1)),
        {},
        "report.json",
    ),
    "a huge count": (
        report(change=_summary(passed=10**10, total=10**10)),
        {},
        "passed",
    ),
    "a wrong total": (report(change=_summary(passed=1, total=2, collected=2)), {}, "2"),
    "a lost test": (report(change=lambda d: d["tests"].pop()), {}, "report.json"),
    "a strange exit code": (report(change=_exit(-1)), {}, "exit"),
    "0 for a failed run": (report("failed"), {"exit_code": "0"}, "exit-code is 0"),
    "5 with tests": (report(), {"exit_code": "5"}, "exit code 5 means no tests"),
    "its own 5 with tests": (report(change=_exit(5)), {}, "exit code 5 means no tests"),
    "a broken file and 0": (report(change=_collector(0)), {}, "did not load"),
    "a broken file, no code": (report(change=_collector(None)), {}, "no exit code"),
    "a nameless broken file": (report(change=_collector(0, "")), {}, "did not load"),
    "0 hides a broken file": (
        report(change=_collector(2)),
        {"exit_code": "0"},
        "did not load",
    ),
    "no JUnit file": (report(), {"junit": "junit.xml"}, "junit.xml does not exist"),
    "a broken JUnit file": (
        report(),
        {"junit": "junit.xml", "files": {"junit.xml": b"<testsuite>"}},
        "no JUnit report",
    ),
    "no coverage file": (report(), {"coverage": "cov.json"}, "cov.json does not exist"),
    "a strange coverage file": (
        report(),
        {"coverage": "cov.json", "files": {"cov.json": b'{"a": 1}'}},
        "cov.json",
    ),
}


@pytest.mark.parametrize("name", REFUSED)
def test_pytest_results_refuses_what_it_cannot_trust(scene: Scene, name: str) -> None:
    """The action is red and its report says why; it never shows a green one."""
    content, given, words = REFUSED[name]
    done = results(scene, content, **given)
    assert_that(done.result).is_equal_to("failure")
    assert_that(done.page).contains("[!WARNING]").contains(words)
    assert_that(done.page).does_not_contain("[!TIP]")
    assert_that(done.outputs["status"]).is_equal_to("error")


@pytest.mark.parametrize(
    ("given", "words"),
    [
        ({"report": ""}, "report"),
        ({"report": "a\nb.json"}, "line break"),
        ({"junit": "a\rb.xml"}, "line break"),
        ({"coverage": "a\nb.xml"}, "line break"),
        ({"exit_code": "256"}, "EXIT_CODE"),
        ({"exit_code": "-1"}, "EXIT_CODE"),
        ({"matrix_key": "python"}, "together"),
        ({"matrix_value": "3.13"}, "together"),
        ({"matrix_key": "python", "matrix_value": "../x"}, "matrix-value"),
        ({"flaky_tests": "maybe"}, "FLAKY_TESTS"),
    ],
)
def test_pytest_results_refuses_wrong_inputs(
    scene: Scene, given: dict[str, str], words: str
) -> None:
    """The message names the input, and nothing is written."""
    done = results(scene, report(), **given)
    assert_that(done.result).is_equal_to("failure")
    assert_that(done.log).contains("::error").contains(words)
    assert_that(done.outputs["results-json"]).is_empty()


ACCEPTED: dict[str, tuple[str, dict[str, Any], str]] = {
    "passed": (report(), {}, "passed"),
    "failed": (report("failed"), {}, "failed"),
    "a summary alone": (
        report(change=_summary(passed=2, failed=1, total=3, collected=3)),
        {"exit_code": "1"},
        "failed",
    ),
    "no tests": (report("no-tests"), {}, "no-tests"),
    "no tests and 5": (report("no-tests"), {"exit_code": "5"}, "no-tests"),
    "a broken import": (report("import-error"), {}, "failed"),
    "no exit code": (report(change=_exit(None)), {}, "passed"),
    "a given exit code": (report(), {"exit_code": "3"}, "failed"),
    "a padded exit code": (report(), {"exit_code": "00"}, "passed"),
    "a retry": (report("flaky"), {}, "passed"),
    "a retry that blocks": (report("flaky"), {"flaky_tests": "fail"}, "failed"),
}


@pytest.mark.parametrize("name", ACCEPTED)
def test_pytest_results_publishes_every_real_run(scene: Scene, name: str) -> None:
    """A run with failed tests is a result, so the action itself is green."""
    content, given, status = ACCEPTED[name]
    done = results(scene, content, **given)
    assert_that(done.result).described_as(done.log).is_equal_to("success")
    assert_that(done.outputs["status"]).is_equal_to(status)
    red = "[!CAUTION]" in done.page
    assert_that(red).is_equal_to(status == "failed")


def test_pytest_results_with_everything(scene: Scene) -> None:
    """Counts, reasons, coverage and the place of the record."""
    files = {"junit.xml": JUNIT, "cov.xml": PYTEST / "failed" / "coverage.xml"}
    given = {"junit": "junit.xml", "coverage": "cov.xml"}
    leg = {"matrix_key": "python-version", "matrix_value": "3.13"}
    done = results(scene, report("failed"), files, **given, **leg)
    assert_that(done.page).contains("pytest (3.13)", "known rounding bug")
    place = "results/pytest/3.13/results.v2.json"
    assert_that(done.outputs["results-json"]).is_equal_to(place)
    assert_that((done.workspace / place).is_file()).is_true()
    assert_that(done.outputs).contains_entry(
        {"tests-xfailed": "1"}, {"coverage-percent": "75"}
    )


def test_a_report_of_an_earlier_run_is_refused(scene: Scene) -> None:
    """The checkout makes an old file new on the disk; its own date tells."""
    old = report(change=lambda data: data.update(created=STAMPED - 60.5))
    done = results(scene, old)
    assert_that(done.result).is_equal_to("failure")
    assert_that(done.page).contains("older than this run")
    error = next(line for line in done.log.splitlines() if "::error" in line)
    assert_that(error).ends_with("is older than this run")


# --- run-pytest, run-vitest, run-playwright, run-tests --------------------------------
RUNS = {
    "run-pytest": ("Run pytest", "python", {}),
    "run-vitest": ("Run vitest", "node", {"package_manager": "npm"}),
    "run-playwright": ("Run Playwright", "playwright", {"package_manager": "npm"}),
    "run-tests": ("Run tests", "python", {}),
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


#: Action, tool, format, and the output ``coverage-file`` of a run that wrote one.
COVERED = [
    ("run-pytest", "python", "json", "coverage.json"),
    ("run-vitest", "node", "json", "coverage/coverage-summary.json"),
    ("run-vitest", "node", "html", "coverage/index.html"),
    ("run-tests", "python", "json", "coverage.json"),
    ("run-tests", "node", "json", "coverage/coverage-summary.json"),
    ("run-tests", "node", "html", "coverage/index.html"),
    ("run-tests", "node", "xml", ""),
]
#: Where a run leaves its reports below ``packages/my app``, and what the page says.
FOLDERS: dict[str, tuple[list[str], str]] = {
    "its own folder": (["reports/coverage"], ""),
    "a hidden folder": ([".out"], ""),
    "the usual one of several": (["coverage", "examples/out"], ""),
    "two folders": (["a/coverage", "b/coverage"], "This run wrote 2 files called"),
    "only a dependency": (["node_modules/x/coverage"], "this run wrote no"),
    "beside the tests": (["../other/coverage"], "this run wrote no"),
}


def _covered(language: str, file: str) -> Stand:
    """Return a green run of the tests that told of a coverage file, or left none."""
    own = scenes.LANGUAGES[language]
    done = scenes.ran(own, "passed")
    (report_file,) = [name for name in own.files.values() if "cov" in name]

    def lay(workspace: Path) -> None:
        """Leave the files of the run, with its coverage or without."""
        if done.does:
            done.does(workspace)
        if file == "none":
            (workspace / report_file).unlink()

    told = "" if file == "none" else file
    outputs = {"exit-code": "0", "runner": own.tool, "coverage-file": told}
    return Stand(outputs=outputs, does=lay)


@pytest.mark.parametrize("wrote", [True, False], ids=["a file", "no file"])
@pytest.mark.parametrize("run", COVERED, ids="-".join)
def test_coverage_that_was_asked_for_is_there_or_the_run_is_red(
    scene: Scene, run: tuple[str, str, str, str], wrote: bool
) -> None:
    """Green tests and exit code 0 do not hide that the coverage is missing."""
    action, language, form, file = run
    step, _, inputs = RUNS[action]
    stand = {step: _covered(language, file if wrote else "none")}
    given = {**inputs, "coverage_format": form}
    asked = scene.action(action, stand, **given, coverage="true")
    assert_that(asked.outputs["passed"]).is_equal_to(str(wrote).lower())
    assert_that(asked.result).is_equal_to("success" if wrote else "failure")
    assert_that("no coverage report" in asked.page).is_equal_to(not wrote)
    # Nobody asked, so neither a missing file nor one that lies there counts.
    silent = scene.action(action, stand, **given)
    assert_that(silent.outputs["passed"]).is_equal_to("true")
    assert_that(silent.page.lower()).does_not_contain("coverage")


@pytest.mark.parametrize("name", FOLDERS)
@pytest.mark.parametrize("form", ["json", "html", "lcov"])
@pytest.mark.parametrize("action", ["run-vitest", "run-tests"])
def test_the_report_is_found_where_the_project_puts_it(
    scene: Scene, action: str, form: str, name: str
) -> None:
    """``reportsDirectory`` of the project stays as it is."""
    folders, words = FOLDERS[name]
    step, _, inputs = RUNS[action]
    kept = "lcov.info" if form == "lcov" else "coverage-summary.json"
    sample = scenes.RUNNERS / "vitest/passed"

    def lay(workspace: Path) -> None:
        """Leave the results of the tests and the report in each folder."""
        app = workspace / "packages/my app"
        app.mkdir(parents=True)
        shutil.copy(sample / "vitest-report.json", app / "vitest-results.json")
        for folder in folders:
            (app / folder).mkdir(parents=True)
            shutil.copy(sample / "coverage" / kept, app / folder / kept)
            (app / folder / "index.html").write_text("a page", "utf-8")

    ran = Stand(outputs={"exit-code": "0", "runner": "vitest"}, does=lay)
    given = {**inputs, "coverage_format": form, "coverage": "true"}
    given["working_directory"] = "packages/my app"
    done = scene.action(action, {step: ran}, **given)
    assert_that(done.outputs["passed"]).is_equal_to(str(not words).lower())
    kept = "index.html" if form == "html" else kept
    wanted = "" if words else f"{folders[0]}/{kept}"
    assert_that(done.outputs["coverage-file"]).is_equal_to(wanted)
    if words:
        assert_that(done.page).contains(words, "coverage.reportsDirectory=coverage")
    else:
        assert_that(done.page).contains("### 📈 Coverage")


#: An old report lies in ``coverage/``; where the new one is, and the output then.
OLD = {"nothing new": "", "a new one elsewhere": "reports/my coverage"}


@pytest.mark.parametrize("name", OLD)
@pytest.mark.parametrize("form", ["json", "html", "lcov"])
@pytest.mark.parametrize("action", ["run-vitest", "run-tests"])
def test_the_output_never_names_an_older_report(
    scene: Scene, action: str, form: str, name: str
) -> None:
    """The output is the file the figures are from, and nothing else."""
    step, _, inputs = RUNS[action]
    kept = "lcov.info" if form == "lcov" else "coverage-summary.json"
    sample = scenes.RUNNERS / "vitest/passed"

    def lay(workspace: Path) -> None:
        """Leave an old report in the usual folder and maybe a new one."""
        shutil.copy(sample / "vitest-report.json", workspace / "vitest-results.json")
        for folder in filter(None, ["coverage", OLD[name]]):
            (workspace / folder).mkdir(parents=True)
            shutil.copy(sample / "coverage" / kept, workspace / folder / kept)
            (workspace / folder / "index.html").write_text("a page", "utf-8")
        for file in (workspace / "coverage").iterdir():
            os.utime(file, (1, 1))

    # The script of the action still tells of any file in the usual folder.
    outputs = {
        "exit-code": "0",
        "runner": "vitest",
        "coverage-file": f"coverage/{kept}",
    }
    given = {**inputs, "coverage_format": form, "coverage": "true"}
    done = scene.action(action, {step: Stand(outputs=outputs, does=lay)}, **given)
    page = "index.html" if form == "html" else kept
    wanted = f"{OLD[name]}/{page}" if OLD[name] else ""
    assert_that(done.outputs["coverage-file"]).is_equal_to(wanted)
    assert_that(done.outputs["passed"]).is_equal_to(str(bool(wanted)).lower())


#: Where the tests run, the folder of the new report, and that of an older one.
PLACES = {
    "two blanks in a row": ("app", "reports/my  coverage", "app/reports/my coverage"),
    "outside the workspace": ("../sibling app", "coverage", "coverage"),
}


@pytest.mark.parametrize("name", PLACES)
@pytest.mark.parametrize("action", ["run-vitest", "run-tests"])
def test_the_output_is_the_path_as_it_is(scene: Scene, action: str, name: str) -> None:
    """A path that is changed for the display can name the report of others."""
    step, _, inputs = RUNS[action]
    where, folder, other = PLACES[name]
    sample = scenes.RUNNERS / "vitest/passed"
    kept = "coverage-summary.json"

    def lay(workspace: Path) -> None:
        """Leave the new report, and another one where a changed path would lead."""
        app = workspace / where
        for place in (app / folder, workspace / other):
            place.mkdir(parents=True)
            shutil.copy(sample / "coverage" / kept, place / kept)
        os.utime(workspace / other / kept, (1, 1))
        shutil.copy(sample / "vitest-report.json", app / "vitest-results.json")

    ran = Stand(outputs={"exit-code": "0", "runner": "vitest"}, does=lay)
    given = {**inputs, "coverage": "true", "working_directory": where}
    done = scene.action(action, {step: ran}, **given)
    assert_that(done.outputs["passed"]).described_as(done.page).is_equal_to("true")
    assert_that(done.outputs["coverage-file"]).is_equal_to(f"{folder}/{kept}")


@pytest.mark.parametrize("written", [True, False])
def test_a_format_that_was_not_written_is_never_replaced(
    scene: Scene, written: bool
) -> None:
    """Vitest writes XML only when the project asks for it."""
    step, _, inputs = RUNS["run-tests"]
    sample = scenes.RUNNERS / "vitest/passed"

    def lay(workspace: Path) -> None:
        """Leave the figures, and the XML file when the project has that reporter."""
        shutil.copytree(sample / "coverage", workspace / "coverage")
        for file in (workspace / "coverage").iterdir():
            os.utime(file)
        shutil.copy(sample / "vitest-report.json", workspace / "vitest-results.json")
        if written:
            (workspace / "coverage/cobertura-coverage.xml").write_text("<x/>", "utf-8")

    ran = Stand(outputs={"exit-code": "0", "runner": "vitest"}, does=lay)
    given = {**inputs, "coverage": "true", "coverage_format": "xml"}
    done = scene.action("run-tests", {step: ran}, **given)
    assert_that(done.outputs["passed"]).described_as(done.page).is_equal_to("true")
    wanted = "coverage/cobertura-coverage.xml" if written else ""
    assert_that(done.outputs["coverage-file"]).is_equal_to(wanted)


def test_the_file_is_chosen_once(tmp_path: Path) -> None:
    """Another process can write a report after the figures were read."""
    sample = scenes.RUNNERS / "vitest/passed/coverage/coverage-summary.json"
    own, other = tmp_path / "reports", tmp_path / "coverage"
    env = {
        "GITHUB_WORKSPACE": str(tmp_path),
        "COVERAGE": "true",
        "COVERAGE_FROM": ".",
        "COVERAGE_NAME": sample.name,
        "STARTED_AT": "1",
    }
    given = Given(env)
    own.mkdir()
    shutil.copy(sample, own)
    found = search.find(given)
    other.mkdir()
    shutil.copy(sample, other)
    assert_that(search.output(given, found)).is_equal_to(f"reports/{sample.name}")


@pytest.mark.parametrize("action", ["run-pytest", "run-tests"])
def test_the_output_of_pytest_is_of_this_run_too(scene: Scene, action: str) -> None:
    """Relative to the working directory, and empty for a file of an earlier run."""
    step, _, inputs = RUNS[action]
    ages = iter((None, 1))

    def lay(workspace: Path) -> None:
        """Leave the results in a folder with a space, the coverage new or old."""
        app = workspace / "my app"
        app.mkdir()
        shutil.copy(PYTEST / "passed/pytest-report.json", app / "pytest-results.json")
        shutil.copy(COVERAGE, app / "coverage.json")
        if age := next(ages):
            os.utime(app / "coverage.json", (age, age))

    outputs = {"exit-code": "0", "runner": "pytest", "coverage-file": "coverage.json"}
    stand = {step: Stand(outputs=outputs, does=lay)}
    given = {**inputs, "coverage": "true", "working_directory": "my app"}
    told = [scene.action(action, stand, **given).outputs for _ in range(2)]
    files = [one["coverage-file"] for one in told]
    assert_that(files).is_equal_to(["coverage.json", ""])
    assert_that([one["passed"] for one in told]).is_equal_to(["true", "false"])


@pytest.mark.parametrize("action", ["run-vitest", "run-tests"])
def test_the_usual_folder_can_be_a_link(scene: Scene, action: str) -> None:
    """The report in it is looked at itself; no other link is followed."""
    step, _, inputs = RUNS[action]
    sample = scenes.RUNNERS / "vitest/passed"

    def lay(workspace: Path) -> None:
        """Link the folder of the reports to another one of the workspace."""
        app = workspace / "packages/my app"
        app.mkdir(parents=True)
        shutil.copy(sample / "vitest-report.json", app / "vitest-results.json")
        (workspace / "output").mkdir()
        shutil.copy(sample / "coverage/coverage-summary.json", workspace / "output")
        (app / "coverage").symlink_to(workspace / "output")

    ran = Stand(outputs={"exit-code": "0", "runner": "vitest"}, does=lay)
    given = {**inputs, "coverage": "true", "working_directory": "packages/my app"}
    done = scene.action(action, {step: ran}, **given)
    assert_that(done.outputs["passed"]).described_as(done.page).is_equal_to("true")
    file = "coverage/coverage-summary.json"
    assert_that(done.outputs["coverage-file"]).is_equal_to(file)


def test_a_report_from_before_the_run_is_not_found(scene: Scene) -> None:
    """A runner that keeps its workspace still has the report of another run."""
    sample = scenes.RUNNERS / "vitest/passed"

    def lay(workspace: Path) -> None:
        """Leave an old report beside new results."""
        shutil.copy(sample / "vitest-report.json", workspace / "vitest-results.json")
        report_file = workspace / "out/coverage-summary.json"
        report_file.parent.mkdir()
        shutil.copy(sample / "coverage/coverage-summary.json", report_file)
        os.utime(report_file, (1, 1))

    ran = Stand(outputs={"exit-code": "0", "coverage-file": ""}, does=lay)
    given = {"package_manager": "npm", "coverage": "true"}
    done = scene.action("run-vitest", {"Run vitest": ran}, **given)
    assert_that(done.outputs["passed"]).is_equal_to("false")
    assert_that(done.page).contains("coverage-summary.json is older than this run")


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


# --- coverage -------------------------------------------------------------------------
def covered(
    scene: Scene, action: str, source: Path | None = COVERAGE, **more: str
) -> Done:
    """Use a coverage action on a real report."""

    def lay(workspace: Path) -> None:
        """Leave the report."""
        if source:
            shutil.copy(source, workspace / "cov.json")

    return scene.action(action, None, lay, **more)


@pytest.mark.parametrize(
    ("given", "passed", "result"),
    [
        ({"coverage_file": "cov.json", "threshold": "70"}, "true", "success"),
        ({"coverage_file": "cov.json", "threshold": "70.01"}, "false", "failure"),
        ({"coverage_file": "cov.json", "threshold_lines": "75"}, "true", "success"),
        ({"coverage_file": "cov.json", "threshold_branches": "51"}, "false", "failure"),
        ({"coverage_file": "cov.json", "threshold_functions": "0"}, "false", "failure"),
        ({"coverage_percent": "69.99", "threshold": "70"}, "false", "failure"),
        ({"coverage_percent": "70", "threshold": "70"}, "true", "success"),
        ({"threshold": "70"}, "false", "failure"),
        ({"coverage_file": "gone.json", "threshold": "1"}, "false", "failure"),
        ({"coverage_file": "gone.json"}, "true", "success"),
        ({}, "true", "success"),
        (
            {"coverage_percent": "1", "threshold": "2", "fail_on_error": "false"},
            "false",
            "success",
        ),
    ],
)
def test_the_threshold_action(
    scene: Scene, given: dict[str, Any], passed: str, result: str
) -> None:
    """It judges the exact figure, and a figure that is missing never meets it."""
    done = covered(scene, "check-coverage-threshold", **given)
    assert_that(done.outputs["passed"]).is_equal_to(passed)
    assert_that(done.outputs["message"]).is_not_empty()
    assert_that(done.result).is_equal_to(result)


def test_coverage_is_judged_outside_github_too(tmp_path: Path) -> None:
    """The scripts that merge reports work on a developer's machine."""
    shutil.copy(COVERAGE, tmp_path / "cov.json")
    script = base.PROJECT_ROOT / "scripts/ci/actions/results_report.py"
    done = subprocess.run(
        [sys.executable, "-I", str(script), "coverage"],
        cwd=tmp_path,
        env={"COVERAGE_FILES": "cov.json", "COVERAGE_THRESHOLD": "70"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert_that(done.returncode).described_as(done.stdout).is_equal_to(0)


def test_a_coverage_file_nobody_can_read_is_red(scene: Scene) -> None:
    """Also without a threshold: no number may be taken from it."""
    given = {"coverage_file": "cov.json", "fail_on_error": "false"}
    done = covered(scene, "check-coverage-threshold", JUNIT, **given)
    assert_that(done.result).is_equal_to("failure")
    wrong = covered(scene, "check-coverage-threshold", threshold="many")
    assert_that(wrong.result).is_equal_to("failure")


def test_a_report_of_coverage_py_needs_its_meta(scene: Scene, tmp_path: Path) -> None:
    """Its version says how to read the figures, so without one none is taken."""
    whole = json.loads(COVERAGE.read_text("utf-8"))
    assert_that(whole).contains_key("meta", "totals")
    del whole["meta"]
    path = tmp_path / "short-of-its-meta.json"
    path.write_text(json.dumps(whole), "utf-8")
    done = covered(scene, "check-coverage-threshold", path, coverage_file="cov.json")
    assert_that(done.outputs["passed"]).described_as(done.log).is_equal_to("false")
    assert_that(done.outputs["message"]).contains("could not be read")


def test_the_coverage_comment_action(scene: Scene) -> None:
    """The body is the report, and the outputs name each metric."""
    given: dict[str, Any] = {"coverage_file": "cov.json", "test_suite_name": "Unit"}
    done = covered(scene, "generate-coverage-comment", **given)
    body = done.outputs["comment-body"]
    assert_that(body).contains("## 🧪 Unit", "75.00%", "50.00%", "80%")
    assert_that(done.outputs).contains_entry(
        {"lines-coverage": "75"},
        {"branches-coverage": "50"},
        {"functions-coverage": "n/a"},
        {"passed": "false"},
    )
    gate: dict[str, Any] = given | {"enforced_thresholds": "true", "threshold": "60"}
    done = covered(scene, "generate-coverage-comment", **gate)
    assert_that(done.outputs["passed"]).is_equal_to("true")
    done = covered(scene, "generate-coverage-comment", JUNIT, **given)
    assert_that(done.result).is_equal_to("failure")


def test_the_badge_has_the_figure_of_the_gate(scene: Scene) -> None:
    """The combined figure of coverage.py, as its threshold judges it."""
    done = covered(scene, "generate-coverage-badge", coverage_file="cov.json")
    assert_that(done.result).described_as(done.log).is_equal_to("success")
    assert_that(done.outputs["coverage-percent"]).is_equal_to("70")
    assert_that(done.outputs["badge-color"]).is_equal_to("yellow")
    badge = done.workspace / done.outputs["badge-file"]
    assert_that(badge.read_text("utf-8")).contains("70.0%")
    given = covered(scene, "generate-coverage-badge", None, coverage_percent="95")
    assert_that(given.outputs["coverage-percent"]).is_equal_to("95")
    nothing = covered(scene, "generate-coverage-badge", None)
    assert_that(nothing.result).is_equal_to("failure")


@pytest.mark.parametrize("place", ["app", "outside"])
def test_a_coverage_file_a_caller_names_in_any_way(
    scene: Scene, tmp_path: Path, place: str
) -> None:
    """From the working directory, or as an absolute path, which stays as it is."""
    outside = tmp_path / "outside"
    outside.mkdir()

    def lay(workspace: Path) -> None:
        """Leave the report in the working directory and outside the workspace."""
        for folder in (workspace / "app", outside):
            folder.mkdir(exist_ok=True)
            shutil.copy(COVERAGE, folder / "cov.json")

    folder = "" if place == "app" else f"{outside}/"
    given = {"working_directory": "app", "coverage_file": f"{folder}cov.json"}
    badge = scene.action("generate-coverage-badge", None, lay, **given)
    assert_that(badge.result).described_as(badge.log).is_equal_to("success")
    assert_that(badge.outputs["coverage-percent"]).is_equal_to("70")
    given = {
        "working_directory": "app",
        "coverage_files": "cov.json",
        "output_file": f"{folder}merged.json",
    }
    done = scene.action("collect-coverage", None, lay, **given)
    assert_that(done.result).described_as(done.log).is_equal_to("success")
    assert_that(done.page).contains("75.00%")
    assert_that(done.page).does_not_contain(str(tmp_path))


def test_the_badge_of_a_report_that_measured_nothing(scene: Scene) -> None:
    """An empty map is no 0% and no error: the badge is grey and says unknown."""
    empty = base.FIXTURES / "vitest/coverage-summary-empty-map.json"
    done = covered(scene, "generate-coverage-badge", empty, coverage_file="cov.json")
    assert_that(done.result).described_as(done.log).is_equal_to("success")
    assert_that(done.outputs["coverage-percent"]).is_empty()
    assert_that(done.outputs["badge-color"]).is_equal_to("lightgrey")
    badge = (done.workspace / done.outputs["badge-file"]).read_text("utf-8")
    assert_that(badge).contains("coverage: unknown")
    assert_that(done.page).contains("Coverage: **unknown**").does_not_contain("0%")


#: What the reader finds in the files of ``tests/fixtures``: the main figure, then
#: lines, branches, functions and statements.
FIGURES: dict[str, tuple[str, ...]] = {
    "coverage/lcov-line-only.info": ("50", "50", "n/a", "n/a", "n/a"),
    "coverage/lcov-full.info": ("62.5", "62.5", "33.33", "66.66", "n/a"),
    "coverage/lcov-empty.info": ("", "n/a", "n/a", "n/a", "n/a"),
    "coverage/sample_cobertura.xml": ("85", "85", "80", "n/a", "n/a"),
    "coverage/coverage.json": ("85.71", "80", "100", "n/a", "n/a"),
    "coverage/coverage-py-pretty.json": ("75", "75", "n/a", "n/a", "n/a"),
    # The parts differ from one version of coverage.py to the next.
    **{
        f"coverage/coverage-py-branches-{version}.json": (
            *("71.42", "80", "50", "n/a", "n/a"),
        )
        for version in ("7.4.0", "7.10.0", "7.11.0", "7.18", "7.18.1")
    },
    **{
        f"coverage/coverage-py-no-branches-in-code-{version}.json": (
            *("100", "100", "n/a", "n/a", "n/a"),
        )
        for version in ("7.4.0", "7.18.1")
    },
    "coverage/istanbul-final-statements.json": ("50", "50", "n/a", "n/a", "50"),
    "vitest/coverage-summary-standard.json": ("85.5", "85.5", "72.3", "90", "85.5"),
    "vitest/coverage-summary-distinct-statements.json": (
        *("85.5", "85.5", "72.28", "90", "82.27"),
    ),
    "vitest/coverage-summary-0.json": ("0", "0", "0", "0", "0"),
    "vitest/coverage-summary-empty-map.json": ("", "n/a", "n/a", "n/a", "n/a"),
    "pytest/coverage-0.json": ("0", "0", "0", "n/a", "n/a"),
    "pytest/coverage-no-branches.json": ("75", "75", "n/a", "n/a", "n/a"),
}


@pytest.mark.parametrize("name", FIGURES)
def test_the_figures_of_a_coverage_file(scene: Scene, name: str) -> None:
    """A metric nobody measured has no number, and a real 0% is one."""
    path = base.FIXTURES / name
    done = covered(scene, "check-coverage-threshold", path, coverage_file="cov.json")
    assert_that(done.result).described_as(done.log).is_equal_to("success")
    names = ("lines", "branches", "functions", "statements")
    keys = ("coverage-percent", *(f"{metric}-coverage" for metric in names))
    told = tuple(done.context.get(f"steps.check.outputs.{key}", "") for key in keys)
    assert_that(told).is_equal_to(FIGURES[name])


@pytest.mark.parametrize(
    "name", ["istanbul-summary-malformed.json", "not-coverage.json", "clover", "empty"]
)
def test_a_coverage_file_with_no_figure_to_trust(scene: Scene, name: str) -> None:
    """Broken, foreign or empty: it is red and never 0%."""
    path = base.FIXTURES / "coverage" / name
    if name == "clover":
        path = base.FIXTURES / "detect/clover-php.xml"
    elif name == "empty":
        path = scene.root / "empty.json"
        path.touch()
    done = covered(scene, "generate-coverage-comment", path, coverage_file="cov.json")
    assert_that(done.result).is_equal_to("failure")
    assert_that(done.outputs["comment-body"]).contains("could not be read")
    # The thresholds are named; a figure or a table of figures is not there.
    assert_that(done.outputs["comment-body"]).does_not_contain("0.00%")
    assert_that(done.outputs["comment-body"]).does_not_contain("📈 Coverage\n")


def test_collected_coverage_has_the_figures_of_the_reader(scene: Scene) -> None:
    """The action merges files; its figures come from the merged one."""
    done = covered(scene, "collect-coverage", coverage_files="cov.json")
    assert_that(done.result).described_as(done.log).is_equal_to("success")
    assert_that(done.outputs).contains_entry(
        {"coverage-percent": "70"}, {"lines-coverage": "75"}, {"merged-format": "json"}
    )
    assert_that(done.page).contains("75.00%")
    broken = covered(scene, "collect-coverage", JUNIT, coverage_files="cov.json")
    assert_that(broken.result).is_equal_to("failure")


# --- Playwright -----------------------------------------------------------------------
def test_the_playwright_comment_action(scene: Scene) -> None:
    """The body is the report; a retry is no failure, and it is named."""

    def lay(workspace: Path) -> None:
        """Leave the report where the caller names it."""
        shutil.copy(PLAYWRIGHT / "failed/playwright-report.json", workspace / "r.json")

    given = {"results_path": "r.json", "report_url": "https://example.com/r"}
    done = scene.action("generate-playwright-comment", None, lay, **given)
    body = done.outputs["comment-body"]
    assert_that(body).contains("adds wrongly", "https://example.com/r", "on a retry")
    assert_that(done.outputs).contains_entry(
        {"failed-tests": "1"}, {"success": "false"}, {"total-tests": "4"}
    )
    short = given | {"show_failed_tests": "false"}
    done = scene.action("generate-playwright-comment", None, lay, **short)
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
    return scene.action("merge-playwright-reports", None, lay, **given)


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

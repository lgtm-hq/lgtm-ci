# SPDX-License-Identifier: MIT
"""Every test workflow from its test job to its comment, by its own steps (#2123)."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest
import report_scenes as scenes
from assertpy import assert_that
from workflow_run import Scene, Stand

ALL = tuple(scenes.LANGUAGES)
MATRICES = ("python", "node", "custom", "rust")
#: What the report of the failed run names in each language.
FAILED = {
    "python": ("test_add_wrong", "Lines and branches", "pytest · uv"),
    "node": ("adds wrongly", "Statements", "vitest · Node.js v22.21.0 · npm"),
    "custom": ("adds wrongly</b>", "Statements", "jest · Node.js v22.21.0"),
    "rust": ("adds_wrongly", "cargo-nextest · Rust 1.92.0", "were skipped"),
    "shell": ("adds wrongly", "tests/mixed.bats:15", "bats"),
    "playwright": ("adds wrongly", "which does not count as a failure here"),
    "site": ("adds wrongly", "mixed.test.js:13", "Node.js v22.21.0"),
}


def headline(report: str) -> str:
    """Return the line of the coloured box."""
    found = re.search(r"^> \[!\w+\]\n> (.*)$", report, re.MULTILINE)
    return found[1] if found else ""


def box(report: str) -> str:
    """Return the kind of the coloured box."""
    found = re.search(r"^> \[!(\w+)\]$", report, re.MULTILINE)
    return found[1] if found else ""


def agrees(played: scenes.Play, *, green: bool) -> None:
    """Check that the jobs, the outputs and the comment say the same."""
    results = [done.result for done in (*played.tests, played.last)]
    assert_that("failure" not in results).is_equal_to(green)
    assert_that(played.last.outputs["passed"]).is_equal_to(str(green).lower())
    comment = played.scene.comment or ""
    assert_that(box(comment) in ("TIP", "NOTE")).described_as(comment).is_equal_to(
        green
    )


@pytest.mark.parametrize("language", ALL)
def test_a_failed_run(tmp_path: Path, language: str) -> None:
    """Every job is red, and the comment and the page name what failed."""
    coverage = language in scenes.WITH_COVERAGE
    played = scenes.play(tmp_path, language, "failed", coverage=coverage)
    agrees(played, green=False)
    comment = played.scene.comment
    assert_that(comment).contains("1 test failed", "/job/", *FAILED[language])
    assert_that(played.tests[0].page).contains("1 test failed", *FAILED[language])
    assert_that(played.tests[0].log).contains("::error title=tests::1 test failed")
    assert_that(played.scene.posted["HISTORY_SUMMARY"]).contains("1 test failed")


@pytest.mark.parametrize("language", ALL)
def test_a_green_run(tmp_path: Path, language: str) -> None:
    """Every job is green, and the outputs hold the counts."""
    played = scenes.play(tmp_path, language, "passed")
    agrees(played, green=True)
    said = headline(played.scene.comment or "")
    assert_that(said).contains("passed")
    if language not in ("site", "custom"):  # they never had these outputs
        counted = int(played.last.outputs["tests-passed"])
        assert_that(counted).is_greater_than(0)
        assert_that(played.last.outputs["tests-failed"]).is_equal_to("0")


@pytest.mark.parametrize("language", ALL)
@pytest.mark.parametrize("choice", ["pass", "fail"])
def test_a_test_that_passed_on_a_retry(
    tmp_path: Path, language: str, choice: str
) -> None:
    """The same input decides in every workflow, where the tool tells retries."""
    if language in ("shell", "custom"):
        pytest.skip("its files do not tell a retry")
    played = scenes.play(tmp_path, language, "flaky", flaky_tests=choice)
    agrees(played, green=choice == "pass")
    assert_that(played.scene.comment).contains("passed on a retry")


@pytest.mark.parametrize("language", ALL)
def test_a_tool_that_left_no_file(tmp_path: Path, language: str) -> None:
    """That is red also when the step says success, with the path that is missing."""
    own = scenes.LANGUAGES[language]
    code = {"exit-code": "0"} if own.tells_code else {}
    silent = {own.step: Stand("success", code)}
    played = scenes.play(tmp_path, language, "passed", stands=silent)
    agrees(played, green=False)
    path = next(iter(own.files.values()))
    assert_that(played.scene.comment).contains("There is no test report", path)
    assert_that(played.scene.comment).contains("does not exist")


@pytest.mark.parametrize("language", scenes.WITH_COVERAGE)
@pytest.mark.parametrize("case", ["passed", "failed", "no results"])
def test_coverage_never_stands_alone(tmp_path: Path, language: str, case: str) -> None:
    """A run of tests shows its tests, or says that they are missing.

    A comment with coverage and not a word about 31,728 tests is what this guards
    against. The figure for lines and the one for lines and branches have their names.
    """
    own = scenes.LANGUAGES[language]
    stand = scenes.ran(own, "passed")
    results = next(iter(own.files.values()))

    def without_results(workspace: Path) -> None:
        """Leave the coverage alone."""
        if stand.does:
            stand.does(workspace)
        (workspace / results).unlink()

    lost = {own.step: Stand(stand.outcome, stand.outputs, without_results)}
    given = {"stands": lost} if case == "no results" else {}
    sample = "passed" if case == "no results" else case
    played = scenes.play(tmp_path, language, sample, coverage=True, **given)
    agrees(played, green=case == "passed")
    comment = played.scene.comment
    if case == "no results":
        assert_that(comment).contains("There is no test report", results)
    else:
        assert_that(comment).contains("### 📊 Results", "| ✅ Passed |", "%")
    assert_that(comment).does_not_contain("Coverage report generated")
    if language == "python" and case != "no results":
        assert_that(comment).contains("75.00%", "Lines and branches", "70.00%")


def test_a_python_file_that_is_skipped_as_a_whole(tmp_path: Path) -> None:
    """It is one skipped test, as in the last line that pytest prints."""
    played = scenes.play(tmp_path, "python", "skipped-file")
    agrees(played, green=True)
    outputs = played.last.outputs
    assert_that(outputs["tests-passed"]).is_equal_to("2")
    assert_that(outputs["tests-total"]).is_equal_to("3")
    assert_that(played.scene.comment).contains("| **2** | 0 | 1 | 3 |")
    record = next(iter(played.scene.store.values())) / "results.v2.json"
    skipped = json.loads(record.read_text("utf-8"))["tests"]["skipped"]["tests"]
    assert_that(skipped[0]["id"]).is_equal_to("tests/test_skipped_file.py")
    assert_that(skipped[0]["reason"]).contains("could not import 'a_module_nobody_has'")


@pytest.mark.parametrize("language", ALL)
def test_a_set_up_that_failed(tmp_path: Path, language: str) -> None:
    """The report names the step, and no old file is taken for a result."""
    own = scenes.LANGUAGES[language]
    broken = {own.setup: Stand("failure")}
    played = scenes.play(tmp_path, language, "passed", stands=broken)
    agrees(played, green=False)
    assert_that(played.scene.comment).contains("did not finish", own.setup)


@pytest.mark.parametrize("language", ALL)
def test_a_record_that_cannot_be_written(tmp_path: Path, language: str) -> None:
    """A mistake of ours is red, and says that there is no record."""
    broken = {"Write test record": Stand("failure")}
    played = scenes.play(tmp_path, language, "passed", stands=broken)
    agrees(played, green=False)
    assert_that(played.tests[0].log).contains("no usable record")


@pytest.mark.parametrize("language", ALL)
def test_a_record_that_did_not_arrive(tmp_path: Path, language: str) -> None:
    """Whoever collects or posts says so and is red."""
    lost = {"Upload test record": Stand("success")}
    played = scenes.play(tmp_path, language, "passed", stands=lost)
    done = played.collected or played.published
    assert_that(done.result if done else "").is_equal_to("failure")
    assert_that(played.scene.comment).contains("no test report")


@pytest.mark.parametrize("language", MATRICES)
def test_a_version_whose_record_never_came(tmp_path: Path, language: str) -> None:
    """The matrix names it, so it has a row; the others give no figure for it."""
    coverage = language in scenes.WITH_COVERAGE
    played = scenes.play(tmp_path, language, "passed", "passed", coverage=coverage)
    name = next(name for name in played.scene.store if name.endswith("-3.13"))
    del played.scene.store[name]
    done = played.scene.job(scenes.LANGUAGES[language].collect)
    played.scene.publish()
    for text in (played.scene.comment, done.page if done else ""):
        assert_that(text).contains("3.13** | ⚠️ No report", "1 of 2")
    assert_that(done.result if done else "").is_equal_to("failure")
    outputs = done.outputs if done else {}
    assert_that(outputs["passed"]).is_equal_to("false")
    assert_that(outputs.get("coverage-percent", "")).is_empty()


@pytest.mark.parametrize("language", MATRICES)
def test_a_matrix_with_one_red_version(tmp_path: Path, language: str) -> None:
    """Each version has its row in the comment and on the page of the collecting job."""
    played = scenes.play(tmp_path, language, "passed", "failed")
    agrees(played, green=False)
    for report in (played.scene.comment, played.last.page):
        assert_that(report).contains("Tests failed on 1 of 2 ")
        assert_that(report).contains("3.12** | ✅", "3.13** | ❌")


@pytest.mark.parametrize("language", scenes.WITH_COVERAGE)
@pytest.mark.parametrize(("least", "green"), [(10, True), (99, False)])
def test_a_coverage_threshold(
    tmp_path: Path, language: str, least: int, green: bool
) -> None:
    """The gate, the outputs and the comment judge one figure."""
    if language == "custom":
        pytest.skip("this workflow has no threshold")
    given = {"coverage": True, "coverage_threshold": float(least)}
    played = scenes.play(tmp_path, language, "passed", **given)
    agrees(played, green=green)
    assert_that(played.scene.comment).contains(f"{least}%")
    assert_that(float(played.last.outputs["coverage-percent"])).is_between(11, 98)


METRICS = ("lines", "branches", "functions", "statements")
MEASURED = {"python": METRICS[:2], "node": METRICS}


@pytest.mark.parametrize("language", MEASURED)
@pytest.mark.parametrize("metric", METRICS)
def test_every_threshold_input_reaches_the_gate(
    tmp_path: Path, language: str, metric: str
) -> None:
    """One that is not met, and one for a metric the file lacks, are both red."""
    given = {"coverage": True, f"coverage_threshold_{metric}": "99.5"}
    played = scenes.play(tmp_path, language, "passed", **given)
    agrees(played, green=False)
    measured = metric in MEASURED[language]
    words = "below the threshold of 99.5%" if measured else "was not measured"
    assert_that(played.scene.comment).contains(words)


@pytest.mark.parametrize("least", ["-1", "101", "many"])
def test_a_threshold_that_is_no_percentage(tmp_path: Path, least: str) -> None:
    """The job is red and names the input; nothing is judged by a guess."""
    given = {"coverage": True, "coverage_threshold_lines": least}
    played = scenes.play(tmp_path, "python", "passed", **given)
    assert_that(played.last.result).is_equal_to("failure")
    assert_that(played.tests[0].log).contains("COVERAGE_THRESHOLD_LINES must be")


def test_coverage_that_is_not_there_meets_no_threshold(tmp_path: Path) -> None:
    """Not even one of 0: nothing was measured."""
    given = {"coverage": True, "coverage_threshold_lines": "0"}
    bare = {"coverage-file": ""}
    stand = scenes.ran(scenes.LANGUAGES["python"], "passed")
    step = Stand(stand.outcome, {**stand.outputs, **bare}, stand.does)
    played = scenes.play(
        tmp_path, "python", "passed", stands={"Run pytest": step}, **given
    )
    agrees(played, green=False)
    assert_that(played.scene.comment).contains("was not measured (threshold 0%)")


def test_a_custom_command_without_a_report(tmp_path: Path) -> None:
    """It has no counts, which is no failure; a failed command is one."""
    for case, green in (("passed", True), ("failed", False)):
        played = scenes.play(
            tmp_path / case, "custom", case, test_report_path="", coverage=True
        )
        agrees(played, green=green)
        assert_that(played.scene.comment).contains("left no report to count")
        assert_that(played.scene.comment).contains("Statements")


def test_shell_shards_are_one_run(tmp_path: Path) -> None:
    """Counts are added, kcov's files are merged, and one record is posted."""
    played = scenes.shards(tmp_path, "passed", "failed", coverage_threshold=60.0)
    agrees(played, green=False)
    comment = played.scene.comment
    assert_that(comment).contains("line coverage 57.14% is below the threshold of 60%")
    assert_that(comment).contains("4 / 7", "adds wrongly", "| 4 | **1** | 1 | 6 |")
    assert_that(played.last.outputs).contains_entry(
        {"tests-total": "6"}, {"coverage-percent": "57.14"}
    )
    names = [name for name in played.scene.store if name.startswith("shell-results-")]
    assert_that(names).is_length(1)


def test_green_shards(tmp_path: Path) -> None:
    """A run of two green shards is green."""
    played = scenes.shards(tmp_path, "passed", "passed", coverage_threshold=50.0)
    agrees(played, green=True)


def test_shards_that_ran_no_test(tmp_path: Path) -> None:
    """Nothing ran, so nothing is proved: the check is red as it always was."""
    played = scenes.shards(tmp_path, "no-tests", "no-tests")
    assert_that(played.last.result).is_equal_to("failure")
    assert_that(played.last.outputs["passed"]).is_equal_to("false")


def test_the_shards_of_a_browser_are_one_row(tmp_path: Path) -> None:
    """A lost shard leaves the browser incomplete, and each shard has its counts."""
    cases = {
        ("chromium", "1"): "failed",
        ("chromium", "2"): "flaky",
        ("firefox", "1"): "flaky",
        ("firefox", "2"): "",
    }
    played = scenes.browsers(tmp_path, cases)
    page = played.last.page
    assert_that(played.last.result).is_equal_to("failure")
    assert_that(page).contains("| **chromium** | ❌ 1 failed", "| **firefox** | ⚠️")
    assert_that(page).contains("shard 2 did not report")
    assert_that(page).does_not_contain("| **chromium / shard 1**")
    counts = json.loads(played.last.outputs["shard-counts"])
    assert_that([one["report"] for one in counts]).is_equal_to(
        [
            f"playwright-report-smoke-{name}/playwright-results.json"
            for name in ("chromium-1", "chromium-2", "firefox-1")
        ]
    )
    total = sum(one["passed"] for one in counts)
    assert_that(played.last.outputs["total-passed"]).is_equal_to(str(total))


@pytest.mark.parametrize("upload", [True, False])
def test_a_green_playwright_matrix(tmp_path: Path, upload: bool) -> None:
    """The counts are there with and without the merged report."""
    cases = {("chromium", "1"): "flaky", ("chromium", "2"): "flaky"}
    played = scenes.browsers(tmp_path, cases, upload_report=upload)
    assert_that(played.last.result).is_equal_to("success")
    assert_that(played.last.outputs["total-failed"]).is_equal_to("0")
    assert_that(played.last.steps["Merge reports"]).is_equal_to(
        "success" if upload else "skipped"
    )


@pytest.mark.parametrize(("least", "green"), [(60, True), (80, False)])
def test_coverage_alone(tmp_path: Path, least: int, green: bool) -> None:
    """The workflow without tests: its gate, output and comment have one figure."""
    scene = Scene(tmp_path, "reusable-coverage.yml", threshold=float(least))
    source = scenes.RUNNERS / "pytest/passed/coverage.json"

    def lay(workspace: Path) -> None:
        """Leave the merged file."""
        (workspace / "merged-coverage.json").write_bytes(source.read_bytes())

    merged = {"merged-coverage-file": "merged-coverage.json", "merged-format": "json"}
    done = scene.job("coverage", {"Collect coverage": Stand(outputs=merged, does=lay)})
    posting = next(
        name
        for name in ("publish-test-summary", "publish-coverage-summary")
        if name in scene.job_names()
    )
    scene.publish(posting)
    agrees(scenes.Play(scene, [], done, None), green=green)
    assert_that(done.outputs["coverage-percent"] if done else "").is_equal_to("70")
    assert_that(scene.comment).contains("70.00%", f"{least}%")


def test_a_site_without_a_vitest_report(tmp_path: Path) -> None:
    """The result of the command is on the page, and there is no comment as before."""
    played = scenes.play(tmp_path, "site", "passed", vitest_json_path="")
    assert_that(played.last.result).is_equal_to("success")
    assert_that(played.last.page).contains("left no report to count")
    assert_that(played.published).is_none()


#: The inputs with which a caller names a file, and the file of the real run.
NAMED = {
    "node": {"coverage_summary_file": "coverage/coverage-summary.json"},
    "custom": {
        "test_report_path": "reports/junit.xml",
        "coverage_summary_file": "coverage/coverage-summary.json",
    },
    "site": {"vitest_json_path": "vitest-results.json"},
}


@pytest.mark.parametrize("language", NAMED)
def test_a_file_the_caller_names_by_an_absolute_path(
    tmp_path: Path, language: str
) -> None:
    """It is found outside the workspace too, and no report says where it lies."""
    own, outside = scenes.LANGUAGES[language], tmp_path / "outside"
    stand = scenes.ran(own, "passed")

    def lay(workspace: Path) -> None:
        """Leave the files of the run, and move the named ones away."""
        if stand.does:
            stand.does(workspace)
        for name in NAMED[language].values():
            (outside / name).parent.mkdir(parents=True, exist_ok=True)
            (workspace / name).rename(outside / name)

    given: dict[str, Any] = {
        name: str(outside / file) for name, file in NAMED[language].items()
    }
    if language in scenes.WITH_COVERAGE:
        given["coverage"] = True
    moved = {own.step: Stand(stand.outcome, stand.outputs, lay)}
    played = scenes.play(tmp_path / "run", language, "passed", stands=moved, **given)
    agrees(played, green=True)
    if "coverage" in given:
        assert_that(played.scene.comment).contains("### 📈 Coverage")
    assert_that(played.scene.comment).does_not_contain(str(tmp_path))


def test_coverage_merged_into_an_absolute_path(tmp_path: Path) -> None:
    """The record reads the file where the caller wanted it."""
    scene = Scene(tmp_path / "run", "reusable-coverage.yml")
    source = scenes.RUNNERS / "pytest/passed/coverage.json"
    merged = tmp_path / "merged.json"

    def lay(_workspace: Path) -> None:
        """Leave the merged file."""
        merged.write_bytes(source.read_bytes())

    outputs = {"merged-coverage-file": str(merged), "merged-format": "json"}
    done = scene.job("coverage", {"Collect coverage": Stand(outputs=outputs, does=lay)})
    assert_that(done.outputs["coverage-percent"] if done else "").is_equal_to("70")


@pytest.mark.parametrize("sharded", [False, True], ids=["one job", "kcov shards"])
def test_a_failed_bats_test_shows_all_that_bats_said(
    tmp_path: Path, sharded: bool
) -> None:
    """The lines below the failed assertion say what the command did."""
    if sharded:
        played = scenes.shards(tmp_path, "output", "passed")
    else:
        played = scenes.play(tmp_path, "shell", "output")
    agrees(played, green=False)
    said = (
        "```text\n  `assert_success' failed\n\n-- command failed --\nstatus : 1\n"
        "output : division by zero\n--\n```"
    )
    comment = played.scene.comment or ""
    folded = re.findall(r"<details>\n(.*?)</details>", comment, re.DOTALL)
    assert_that([part for part in folded if said in part]).is_length(1)
    assert_that(played.last.page).contains(said)


def test_only_the_merged_coverage_of_shards_is_linked(tmp_path: Path) -> None:
    """Without a merged file each shard has its link; the figures stay the same."""
    played = scenes.shards(tmp_path, "passed", "passed", upload_coverage=True)
    link = re.compile(r"\[Coverage report\]\((\S+)\)")
    apart = played.scene.comment or ""
    assert_that(link.findall(apart)).is_length(2)
    assert_that(apart).contains("(shard 0)", "(shard 1)")

    def merge(workspace: Path) -> None:
        """Leave the merged report where the script puts it."""
        source = scenes.RUNNERS / "bats/passed/cobertura.xml"
        merged = workspace.parent / "temp/merged-cobertura.xml"
        merged.write_bytes(source.read_bytes())

    stands = {"Merge shard Cobertura reports": Stand(does=merge)}
    played.scene.context["github.run_attempt"] = "2"
    played.scene.job("aggregate", stands)
    played.scene.publish()
    whole = played.scene.comment or ""
    assert_that(link.findall(whole)).is_length(1)
    assert_that(link.findall(apart)).does_not_contain(link.findall(whole)[0])
    figures = re.compile(r"^\| \*\*Lines\*\*.*$", re.MULTILINE)
    assert_that(figures.findall(whole)).is_length(1)
    assert_that(figures.findall(whole)).is_equal_to(figures.findall(apart))


def test_only_the_merged_report_of_playwright_shards_is_linked(tmp_path: Path) -> None:
    """The row of each browser links it instead of one report for each shard."""
    cases = {(name, n): "flaky" for name in ("chromium", "firefox") for n in ("1", "2")}
    played = scenes.browsers(tmp_path, cases)
    link = re.compile(r"\[report\]\((\S+)\)")
    apart = link.findall(played.last.page)
    assert_that(set(apart)).is_length(4)

    def merge(workspace: Path) -> None:
        """Leave the merged report where the action puts it."""
        folder = workspace.parent / "temp/merged-report"
        folder.mkdir()
        (folder / "index.html").write_text("merged", "utf-8")

    done = played.scene.job("merge", {"Merge reports": Stand(does=merge)})
    whole = link.findall(done.page if done else "")
    assert_that(whole).is_length(2)
    assert_that(set(whole)).is_length(1)
    assert_that(apart).does_not_contain(whole[0])


@pytest.mark.parametrize(
    ("browsers", "shards", "written"),
    [(1, 2, True), (1, 1, False), (2, 1, True), (2, 2, True)],
)
def test_the_page_of_a_playwright_matrix_has_the_joined_report(
    tmp_path: Path, browsers: int, shards: int, written: bool
) -> None:
    """Shards of one browser are joined too; a job on its own has reported itself."""
    names = ("chromium", "firefox")[:browsers]
    cases = {(name, str(n + 1)): "flaky" for name in names for n in range(shards)}
    page = scenes.browsers(tmp_path, cases).last.page
    assert_that(bool(page)).is_equal_to(written)
    if written and browsers == 1:
        alone = scenes.browsers(tmp_path / "alone", {("chromium", "1"): "flaky"})
        counts = [
            re.findall(r"^\| \*\*(\d+)\*\* \|.*", text, re.MULTILINE)[0]
            for text in (page, alone.tests[0].page)
        ]
        assert_that(int(counts[0])).is_equal_to(2 * int(counts[1]))


def test_the_page_of_other_collecting_jobs(tmp_path: Path) -> None:
    """Shell shards and several versions are written there, one version is not."""
    shell = scenes.shards(tmp_path / "shell", "passed", "passed")
    several = scenes.play(tmp_path / "several", "python", "passed", "passed")
    alone = scenes.play(tmp_path / "alone", "python", "passed")
    pages = [bool(played.last.page) for played in (shell, several, alone)]
    assert_that(pages).is_equal_to([True, True, False])


@pytest.mark.parametrize("language", ["rust", "playwright", "node", "python"])
def test_a_failure_says_why_in_the_comment_and_on_the_page(
    tmp_path: Path, language: str
) -> None:
    """The values that differ are what a reader looks for."""
    said = {
        "rust": "assertion `left == right` failed\n  left: 4\n right: 5",
        "playwright": "Expected: 5\nReceived: 4",
        "node": "AssertionError: expected 4 to be 5",
        "python": " +  where 4 = add(2, 2)",
    }[language]
    played = scenes.play(tmp_path, language, "failed")
    for report in (played.scene.comment, played.tests[0].page):
        assert_that(report).contains(said)


def test_a_failure_in_two_versions_is_named_once(tmp_path: Path) -> None:
    """Rust numbers its threads differently in each job; the first one is shown."""
    own = scenes.LANGUAGES["rust"]
    scene = Scene(tmp_path, own.workflow)
    names = ("stable", "beta")
    matrix = {"include": [{"rust-toolchain": name} for name in names]}
    given = {"matrix": json.dumps(matrix), "matrix-count": "2"}
    scene.job("prepare", {own.matrix[1]: Stand(outputs=given)})
    for name, number in zip(names, ("119", "4525"), strict=True):
        stand = scenes.ran(own, "failed")

        def lay(workspace: Path, stand: Stand = stand, number: str = number) -> None:
            """Leave the real report with the thread number of this job."""
            if stand.does:
                stand.does(workspace)
            path = workspace / own.files["junit.xml"]
            text = path.read_text("utf-8").replace("(119)", f"({number})")
            path.write_text(text, "utf-8")

        steps = {**own.stands, own.step: Stand(stand.outcome, stand.outputs, lay)}
        scene.job("test", steps, rust_toolchain=name)
    scene.job("aggregate")
    scene.publish()
    assert_that((scene.comment or "").count("panicked at tests/mixed.rs")).is_equal_to(
        1
    )
    assert_that(scene.comment).contains("(119) panicked").does_not_contain("(4525)")


def test_rust_coverage_that_failed_tests_prevented(tmp_path: Path) -> None:
    """The reason is the failed test, not only a file that is not there."""
    own = scenes.LANGUAGES["rust"]
    step = "Run Rust tests with coverage (llvm-cov nextest)"
    stands = {step: scenes.ran(own, "failed")}
    played = scenes.play(tmp_path, "rust", "failed", stands=stands, coverage=True)
    agrees(played, green=False)
    assert_that(played.scene.comment).contains(
        "Not measured, because tests failed: cargo-llvm-cov reports only when all pass"
    )
    assert_that(played.scene.comment).does_not_contain("rust-coverage.lcov")
    stands = {step: scenes.ran(own, "passed")}
    lost = scenes.play(tmp_path / "2", "rust", "passed", stands=stands, coverage=True)
    assert_that(lost.scene.comment).contains("rust-coverage.lcov does not exist")


@pytest.mark.parametrize(
    ("workflow", "step", "job"),
    [
        ("test-python", "Validate compat/coverage contract", "Prepare Python Matrix"),
        ("test-node", "Validate artifact prefix", "Prepare Node Matrix"),
        ("test-node-custom", "Validate artifact prefix", "Prepare Node Matrix"),
        ("rust-test", "Validate artifact prefix", "Prepare Rust Matrix"),
    ],
)
def test_a_set_up_that_refused_the_inputs_is_named_and_linked(
    tmp_path: Path, workflow: str, step: str, job: str
) -> None:
    """No test ran and no record exists; the log of that job has the reason."""
    scene = Scene(tmp_path, f"reusable-{workflow}.yml", test_command="x")
    if workflow == "test-python":
        scene.job("validate-inputs")
    done = scene.job("prepare", {step: Stand("failure")})
    number = int(done.context["job.check_run_id"]) if done else 0
    for name in ("test", "test-vitest"):
        scene.context[f"needs.{name}.result"] = "skipped"
    for name in ("aggregate", "aggregate-tests"):
        scene.context[f"needs.{name}.result"] = "failure"
    scene.publish()
    run = "https://github.com/octo-org/octo-repo/actions/runs/987654321"
    assert_that(scene.comment).contains(
        f"The job “{job}” failed, so no test ran", f"[Job log]({run}/job/{number})"
    )

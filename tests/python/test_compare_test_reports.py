# SPDX-License-Identifier: MIT
"""The comparison of today's report with the record names each difference (#2123)."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from importlib import import_module
from pathlib import Path
from typing import Any

import pytest
import report_build
import report_run as run
from assertpy import assert_that

sys.path.insert(0, str(report_build.ROOT / "scripts" / "ci" / "maintenance"))
tool: Any = import_module("compare_test_reports")

CASE = run.samples.RUNNERS / "pytest" / "failed"
COMMENT = f"""\
### 📊 Status: ❌ FAILED

| Outcome | Tests |
|---------|-------|
| Passed | 2 |
| Failed | 2 |
| Skipped | 1 |
| Expected failures | 1 |
| **Total** | **6** |

| Metric | Coverage | Threshold |
|--------|----------|-----------|
| **Lines** | 75.00% | - |
| **Branches** | 50.00% | - |
| **Lines and branches** | 70.00% | - |
| **Functions** | n/a | - |

- **Commit:** [x](https://github.com/o/r/commit/{run.HEAD})

tests/test_mixed.py::test_add_wrong tests/test_mixed.py::test_fixture_error

[View full build details](https://github.com/o/r/actions/runs/42)
"""


@pytest.fixture(name="folder")
def _folder(tmp_path: Path) -> Path:
    """Return the artifacts of a run whose two documents agree."""
    folder = tmp_path / "artifacts"
    folder.mkdir()
    workflow = run.Workflow(folder)
    old = "sample-results/results.json"
    workflow.write_case(CASE, RESULTS_OUTPUT=old)
    return folder


def _lines(folder: Path, comment: str | None = COMMENT, call: str = "") -> list[str]:
    """Return the differences that are listed."""
    found: list[str] = tool.compare(folder, call, comment)
    return [line[2:] for line in found if line.startswith("- ")]


def test_equal_documents_are_equal(folder: Path) -> None:
    """Nothing is made up: a right comment and a right document have no difference."""
    assert_that(_lines(folder)).is_equal_to(["equal", "equal"])


@pytest.mark.parametrize(
    ("old", "new", "said"),
    [
        ("| Passed | 2 |", "| Passed | 3 |", "Passed: today 3, new 2"),
        ("| Skipped | 1 |\n", "", "Skipped: not shown today, new 1"),
        ("❌ FAILED", "✅ PASSED", "result: today PASSED, new failed"),
        ("❌ FAILED", "⏭️ CANCELLED", "result: today CANCELLED, new failed"),
        ("❌ FAILED", "⏭️ SKIPPED", "result: today SKIPPED, new failed"),
        ("❌ FAILED", "⚠️ UNKNOWN", "result: today UNKNOWN, new failed"),
        ("❌ FAILED", "⚠️ NO COUNTS", "result: today NO COUNTS, new failed"),
        ("75.00%", "🟡 70%", "Lines: today 70%, new 75.00%"),
        ("**Lines** | 75.00%", "**Line Coverage** | 7%", "Lines: today 7%, new"),
        ("| n/a |", "| 12% |", "Functions: today 12%, new None"),
        (run.HEAD, "a" * 40, "commit: today aaaaaaa, new fedcba9"),
        (
            "::test_add_wrong",
            "",
            "not named today: tests/test_mixed.py::test_add_wrong",
        ),
    ],
)
def test_each_difference_of_the_comment(
    folder: Path, old: str, new: str, said: str
) -> None:
    """One wrong value is one line."""
    lines = _lines(folder, COMMENT.replace(old, new))
    assert_that(lines).is_length(2)
    assert_that(lines[1]).contains(said)


def test_a_percentage_without_decimals_is_the_same_figure(folder: Path) -> None:
    """75% and 75.00% are no difference."""
    lines = _lines(folder, COMMENT.replace("75.00%", "75%"))
    assert_that(lines).is_equal_to(["equal", "equal"])


def test_a_missed_threshold_is_a_failure_in_both(folder: Path) -> None:
    """Today says so in words of its own."""
    said = COMMENT.replace("❌ FAILED", "⚠️ Below target (<80%)")
    assert_that(_lines(folder, said)).is_equal_to(["equal", "equal"])


def test_a_record_that_cannot_be_used_is_a_line(folder: Path) -> None:
    """A damaged file or one without a job stops nothing."""
    good = json.loads(next(folder.rglob("results.v2.json")).read_text("utf-8"))
    del good["leg"]
    for name, text in (("damaged", "{"), ("no-leg", json.dumps(good))):
        (folder / name).mkdir()
        (folder / name / "results.v2.json").write_text(text)
    lines = _lines(folder)
    assert_that(lines[0]).starts_with("the record cannot be read")
    assert_that(lines[1]).contains("does not say which job")
    assert_that(lines[2:]).is_equal_to(["equal", "equal"])


def test_an_older_run_in_the_archive_does_not_count(folder: Path) -> None:
    """Only the report of this run is read."""
    archived = f"{COMMENT}\n<details>{tool.ARCHIVE} (1)</summary>\n| Passed | 9 |\n"
    assert_that(_lines(folder, archived)).is_equal_to(["equal", "equal"])


def test_differences_of_the_document(folder: Path) -> None:
    """Every place is named; what is explained already is marked."""
    path = folder / "sample-results" / "results.json"
    value = json.loads(path.read_text("utf-8"))
    value["duration_ms"] = 0
    value["counts"] |= {"passed": 1, "xpassed": 0}
    path.write_text(json.dumps(value), encoding="utf-8")
    assert_that(_lines(folder, None)).is_equal_to(
        [
            "results.json, counts.passed: today 1, new 2",
            "results.json, counts.xpassed: today 0, new None (known)",
            "results.json, duration_ms: today 0, new 110 (known)",
        ]
    )
    path.unlink()
    assert_that(_lines(folder, None)[0]).contains("no artifact sample-results")


def test_today_s_artifact_can_have_another_name(folder: Path) -> None:
    """Playwright and the coverage-only workflow name it in their own way."""
    (folder / "sample-results").rename(folder / "playwright-results-42")
    assert_that(tool.compare(folder, "", None)[2]).contains("there is no artifact")
    found = tool.compare(folder, "", None, results="playwright-results-42")
    assert_that(found[2]).is_equal_to("- equal")


def test_shards_are_compared_as_one(tmp_path: Path) -> None:
    """Today has one document for all shards, and so has the comparison."""
    folder = tmp_path / "artifacts"
    folder.mkdir()
    shards = run.Workflow(folder, SHARD_TOTAL="2")
    bats = run.samples.RUNNERS / "bats"
    for index, name in enumerate(("passed", "failed"), 1):
        shards.write_case(bats / name, str(index), SHARD_INDEX=str(index))
    counts = {"passed": 4, "failed": 1, "skipped": 1, "total": 6}
    today = {"status": "failed", "counts": counts, "exit_code": 1, "duration_ms": 0}
    (folder / "sample-results").mkdir()
    (folder / "sample-results" / "results.json").write_text(json.dumps(today))
    found = tool.compare(folder, "", None)
    assert_that(found[0]).is_equal_to("## sample#7, all shards")
    lines = [line for line in found if line.startswith("- ")]
    assert_that([line for line in lines if "counts" in line]).is_empty()


def test_two_calls_need_a_choice(folder: Path, tmp_path: Path) -> None:
    """A comment belongs to one call."""
    run.Workflow(folder).write_case(CASE, "other", REPORT_CALL="other")
    with pytest.raises(tool.NothingToCompare, match="--call: sample#7, other#7"):
        tool.compare(folder, "", COMMENT)
    assert_that(_lines(folder, COMMENT, "sample")).is_equal_to(["equal", "equal"])
    with pytest.raises(tool.NothingToCompare, match="LGTM_CI_REPORT_SHADOW"):
        tool.compare(tmp_path / "empty", "", None)


@pytest.mark.parametrize(("number", "code"), [("42", 0), ("41", 1)])
def test_a_run_is_fetched_with_gh(
    folder: Path, monkeypatch: pytest.MonkeyPatch, number: str, code: int
) -> None:
    """The comment must be the one of this run."""

    def gh(command: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        text = " ".join(command)
        if "run download" in text:
            target = Path(command[command.index("--dir") + 1])
            for path in folder.rglob("results*.json"):
                copy = target / path.relative_to(folder)
                copy.parent.mkdir(parents=True, exist_ok=True)
                copy.write_bytes(path.read_bytes())
            said = ""
        elif text.endswith("/comments"):
            body = f"<!-- lgtm-ci:tests -->\n{COMMENT}"
            said = json.dumps([[{"body": "hello"}], [{"body": body}]])
        else:
            said = json.dumps({"pull_requests": [{"number": 5}]})
        return subprocess.CompletedProcess(command, 0, said, "")

    monkeypatch.setattr(tool.subprocess, "run", gh)
    given = ["--repo", "o/r", "--run", number, "--marker", "tests"]
    assert_that(tool.main(given)).is_equal_to(code)


def test_the_page_names_what_ends_the_preview() -> None:
    """Whoever switches the reports finds everything that must go."""
    page = report_build.ROOT / "docs" / "contract" / "report-preview.md"
    ending = page.read_text("utf-8").partition("## When it ends")[2]
    for name in ("LGTM_CI_REPORT_SHADOW", "REPORT_PREVIEW", "compare_test_reports.py"):
        assert_that(re.search(rf"\b{re.escape(name)}\b", ending)).is_not_none()

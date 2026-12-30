# SPDX-License-Identifier: MIT
"""The real runner result files and their hand-written truth (#2123).

``tests/fixtures/runners/<tool>/<state>`` holds what a real tool wrote and
``expected.json``, the truth. These tests hold the collection together: every
case has a truth that adds up and points at the tool's own output, no result
file was edited, added or lost since the tool wrote it, nothing private is in
one, and Git ignores none of them.
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
from pathlib import Path
from typing import Any

import pytest
from assertpy import assert_that

ROOT = Path(__file__).resolve().parents[2]
RUNNERS = ROOT / "tests" / "fixtures" / "runners"
CASES = sorted(
    path for path in RUNNERS.glob("*/*") if path.is_dir() and path.name != "project"
)
IDS = [f"{case.parent.name}/{case.name}" for case in CASES]
#: The counts a truth may hold; ``total`` is their sum.
COUNTS = {
    *("passed", "failed", "errors", "skipped", "todo", "flaky"),
    *("expected_failures", "unexpected_passes", "total"),
}
#: The closed list of coverage metrics (lines_and_branches: coverage.py's own figure).
METRICS = {
    *("lines", "branches", "functions", "statements", "regions", "instructions"),
    "lines_and_branches",
}
#: Lists of named tests whose length is the count of the same name.
COUNTED = ("failed", "errors", "flaky")
PRIVATE = re.compile(
    r"/Users/|/var/folders/|/private/|[A-Z]:\\Users|/home/(?!runner\b)"
)
#: Build output and secrets of a sample project: all that Git may ignore here.
BUILD_OUTPUT = {
    *("node_modules", ".venv", "__pycache__", "target"),
    *(".lintro-cache", ".DS_Store", ".env"),
}


def _truth(case: Path) -> dict[str, Any]:
    """Return the truth of one case."""
    truth: dict[str, Any] = json.loads((case / "expected.json").read_text("utf-8"))
    return truth


def _run(case: Path) -> dict[str, Any]:
    """Return what the regeneration script recorded about one case."""
    record: dict[str, Any] = json.loads((case / "run.json").read_text("utf-8"))
    return record


def test_every_case_of_a_sample_project_is_collected() -> None:
    """Each state named in a ``runner.json`` has its folder, and no folder is spare."""
    named = []
    for manifest in sorted(RUNNERS.glob("*/project/runner.json")):
        states = json.loads(manifest.read_text(encoding="utf-8"))["cases"]
        named += [f"{manifest.parents[1].name}/{state}" for state in sorted(states)]
    assert_that(IDS).is_not_empty().is_equal_to(named)


def test_every_sample_project_runs_in_a_pinned_image() -> None:
    """An image is named by its digest: a tag alone can move to another tool."""
    for manifest in sorted(RUNNERS.glob("*/project/runner.json")):
        image = json.loads(manifest.read_text(encoding="utf-8"))["image"]
        assert_that(image).matches(r"^[^@]+@sha256:[0-9a-f]{64}$")


@pytest.mark.parametrize("case", CASES, ids=IDS)
def test_case_has_its_truth_and_its_terminal_output(case: Path) -> None:
    """A case holds the truth, the tool's terminal output and the run record."""
    present = {path.name for path in case.iterdir()}
    assert_that(present).contains("expected.json", "terminal.txt", "run.json")


@pytest.mark.parametrize("case", CASES, ids=IDS)
def test_result_files_are_the_ones_the_tool_wrote(case: Path) -> None:
    """The run record names every result file by its SHA-256, and no other file."""
    present = {
        path.relative_to(case).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in case.rglob("*")
        if path.is_file() and path.name not in ("expected.json", "run.json")
    }
    assert_that(present).is_equal_to(_run(case)["files"])


@pytest.mark.parametrize("case", CASES, ids=IDS)
def test_truth_quotes_the_terminal_output(case: Path) -> None:
    """Every line the truth cites is in the tool's own terminal output."""
    truth = _truth(case)
    terminal = (case / "terminal.txt").read_text(encoding="utf-8")
    assert_that(truth["terminal"]).is_not_empty()
    for quoted in truth["terminal"]:
        assert_that(terminal).contains(quoted)
    assert_that(truth["exit_code"]).is_equal_to(_run(case)["exit_code"])


@pytest.mark.parametrize("case", CASES, ids=IDS)
def test_truth_counts_add_up(case: Path) -> None:
    """The total is the sum of the counts; each list is as long as its count."""
    truth = _truth(case)
    tests = truth["tests"]
    if tests is None:
        # Stopped before it finished: no counts, and so no result file either.
        written = {path.name for path in case.iterdir()}
        assert_that(written).is_equal_to({"expected.json", "terminal.txt", "run.json"})
        return
    assert_that(COUNTS).contains(*tests)
    parts = sum(value for key, value in tests.items() if key != "total")
    assert_that(tests["total"]).is_equal_to(parts)
    for kind in COUNTED:
        assert_that(len(truth.get(kind, []))).is_equal_to(tests.get(kind, 0))


@pytest.mark.parametrize("case", CASES, ids=IDS)
def test_truth_names_a_real_place_for_every_test(case: Path) -> None:
    """A named test has an id, its file, and the line only when a file holds one."""
    truth = _truth(case)
    written = "\n".join(
        (case / name).read_text(encoding="utf-8") for name in _run(case)["files"]
    )
    for kind in (*COUNTED, "outside"):
        for test in truth.get(kind, []):
            source = case.parent / "project" / test["file"]
            assert_that(test["id"]).is_not_empty()
            assert_that(source.is_file()).described_as(test["file"]).is_true()
            place = re.escape(source.name) + r"(?::|, line |\" line=\")"
            if "line" not in test:
                assert_that(re.search(place + r"\d", written)).is_none()
                continue
            line = test["line"]
            # pytest-json-report counts lines from 0.
            counted = re.escape(test["id"]) + rf'", "lineno": {line - 1}\b'
            held = re.search(rf"{place}{line}\b|{counted}", written)
            assert_that(held).described_as(f"{test['file']}:{line}").is_not_none()


@pytest.mark.parametrize("case", CASES, ids=IDS)
def test_truth_coverage_is_covered_of_total(case: Path) -> None:
    """Coverage is a covered and a total count per metric of the closed list."""
    truth = _truth(case)
    assert_that(truth["duration"]).is_type_of(bool)
    for metric, (covered, total) in truth.get("coverage", {}).items():
        assert_that(METRICS).contains(metric)
        assert_that(total).is_greater_than(0)
        assert_that(covered).is_between(0, total)


def test_no_collected_file_holds_a_private_path() -> None:
    """No local path of the machine that made the files is left in them."""
    found = [
        f"{path.relative_to(RUNNERS)}: {match.group(0)}"
        for path in sorted(RUNNERS.rglob("*"))
        if path.is_file() and not BUILD_OUTPUT.intersection(path.parts)
        for match in [PRIVATE.search(path.read_text(encoding="utf-8"))]
        if match
    ]
    assert_that(found).is_empty()


def _ignored(paths: list[str]) -> list[str]:
    """Return those of the paths that Git ignores, tracked or not."""
    done = subprocess.run(
        ["git", "check-ignore", "--no-index", "--stdin"],
        cwd=ROOT,
        input="\n".join(paths),
        capture_output=True,
        text=True,
        check=False,
    )
    return done.stdout.splitlines()


def test_git_ignores_no_collected_file() -> None:
    """Every file in the collection can be committed, whatever its name."""
    files = [
        str(path.relative_to(ROOT))
        for path in RUNNERS.rglob("*")
        if path.is_file() and not BUILD_OUTPUT.intersection(path.parts)
    ]
    assert_that(_ignored(files)).is_empty()


def test_git_would_ignore_no_later_file_either() -> None:
    """A name the repository ignores elsewhere is kept under the collection."""
    names = [
        line.strip("/")
        for line in (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
        if line and line[0] not in "#!" and not set("*[?") & set(line)
    ]
    names = [name for name in names if "/" not in name and name not in BUILD_OUTPUT]
    samples = [f"tests/fixtures/runners/tool/state/{name}" for name in names]
    samples += [f"{sample}/file.xml" for sample in samples]
    samples += ["tests/fixtures/runners/tool/state/results.tap"]
    assert_that(names).contains("report.xml", "coverage.xml", "coverage", "build")
    assert_that(_ignored(samples)).is_empty()


def test_git_still_ignores_build_output_of_a_sample_project() -> None:
    """Installed packages, compiled files and secrets never get committed."""
    samples = sorted(
        f"tests/fixtures/runners/tool/project/{name}/x" for name in BUILD_OUTPUT
    )
    assert_that(sorted(_ignored(samples))).is_equal_to(samples)

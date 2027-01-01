# SPDX-License-Identifier: MIT
"""What the coverage artifacts hold, which can become a public site (#2196).

The steps are read from the workflows, so a path that is added there is seen here. The
artifacts are made by the steps that make the real ones.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml
from assertpy import assert_that

ROOT = Path(__file__).resolve().parents[2]
FLOWS = ROOT / ".github/workflows"
SECRET = "customer-name.internal"  # what an error message can hold


def steps(flow: str, job: str) -> dict[str, dict[str, Any]]:
    """Return the steps of a job by their names."""
    document = yaml.safe_load((FLOWS / flow).read_text("utf-8"))
    return {step.get("name", ""): step for step in document["jobs"][job]["steps"]}


def run(command: list[str], cwd: Path, **env: str) -> subprocess.CompletedProcess[str]:
    """Run a script of a step."""
    known = {"PATH": os.environ["PATH"], "HOME": str(cwd), "RUNNER_TEMP": str(cwd)}
    known |= {"GITHUB_OUTPUT": str(cwd / "out"), "GITHUB_REPOSITORY": "o/r"}
    return subprocess.run(
        command, cwd=cwd, env=known | env, check=False, capture_output=True, text=True
    )


def listed(site: Path) -> list[str]:
    """Return every file of a site; none has a text of the test results."""
    files = [path for path in site.rglob("*") if path.is_file()]
    for path in files:
        assert_that(path.read_text("utf-8")).does_not_contain(SECRET)
    return sorted(path.relative_to(site).as_posix() for path in files)


def test_the_python_artifact_holds_the_report_alone() -> None:
    """One path: the file, or the folder with the pages."""
    upload = steps("reusable-test-python.yml", "test")["Upload coverage report"]
    want = "${{ inputs.working-directory }}/${{ steps.run.outputs.coverage-report }}"
    assert_that(upload["with"]["path"]).is_equal_to(want)


@pytest.mark.parametrize("folder", [".", "apps/web"])
def test_the_node_artifact_holds_the_folder_of_the_tool(
    tmp_path: Path, folder: str
) -> None:
    """As the tool wrote it, and no test results beside it."""
    source = tmp_path / folder
    (source / "coverage/src").mkdir(parents=True)
    for name in ("coverage-summary.json", "index.html", "src/a.ts.html"):
        (source / "coverage" / name).write_text("a report", "utf-8")
    (source / "vitest-results.json").write_text(SECRET, "utf-8")
    found = steps("reusable-test-node.yml", "test-vitest")
    script = ROOT / found["Stage coverage report"]["run"].split(".lgtm-ci-tooling/")[1]
    env = {"NODE_VERSION": "22", "WORKING_DIRECTORY": folder}
    assert_that(run(["bash", str(script)], tmp_path, **env).returncode).is_zero()
    path = found["Upload coverage report"]["with"]["path"]
    artifact = tmp_path / path.replace("${{ matrix.node-version }}", "22")
    place = "" if folder == "." else f"{folder}/"
    wanted = ("coverage-summary.json", "index.html", "src/a.ts.html")
    want = [f"{place}coverage/{name}" for name in wanted]
    assert_that(listed(artifact)).is_equal_to(want)


def test_the_last_publisher_takes_what_its_caller_names() -> None:
    """No workflow chooses the files for a site itself."""
    action = "/.github/actions/publish-test-results"
    users = {}
    for flow in sorted(FLOWS.glob("*.yml")):
        for spec in yaml.safe_load(flow.read_text("utf-8")).get("jobs", {}).values():
            for step in spec.get("steps", []):
                if str(step.get("uses", "")).partition("@")[0].endswith(action):
                    users[flow.name] = step["with"]
    assert_that(list(users)).is_equal_to(["reusable-publish-test-results-pages.yml"])
    for key in ("results-path", "coverage-path", "badge-path"):
        text = next(iter(users.values()))[key]
        assert_that(text).is_equal_to(f"${{{{ steps.paths.outputs.{key} }}}}")


@pytest.mark.parametrize("results", ["", "reports"])
def test_the_summary_links_to_test_results_only_when_there_are_some(
    tmp_path: Path, results: str
) -> None:
    """A link to a page that is not there helps nobody."""
    script = str(ROOT / "scripts/ci/actions/publish-test-results.sh")
    page = tmp_path / "summary"
    env = {"STEP": "summary", "PAGES_URL": "https://x.example/python/"}
    env |= {"RESULTS_PATH": results, "GITHUB_STEP_SUMMARY": str(page)}
    assert_that(run(["bash", script], tmp_path, **env).returncode).is_zero()
    text = page.read_text("utf-8")
    assert_that(text).contains("/python/coverage/")
    assert_that("/python/tests/" in text).is_equal_to(bool(results))


@pytest.mark.parametrize(
    "workflow",
    ["reusable-test-node.yml", "reusable-test-node-run.yml"],
)
def test_node_coverage_upload_requires_staging_success(workflow: str) -> None:
    """Failed staging must not upload pre-existing or partial directories."""
    job_steps = steps(workflow, "test-vitest")
    assert_that(job_steps["Stage coverage report"].get("id")).is_equal_to(
        "stage-coverage"
    )
    assert_that(job_steps["Upload coverage report"]["if"]).contains(
        "steps.stage-coverage.outcome == 'success'"
    )


def test_python_coverage_upload_rejects_empty_or_unexpected_report_path() -> None:
    """Divergent older tooling without coverage-report must never upload './'."""
    upload = steps("reusable-test-python.yml", "test")["Upload coverage report"]
    condition = " ".join(str(upload["if"]).split())
    assert_that(condition).contains(
        "steps.run.outputs.coverage-report",
        '"coverage.json"',
        '"htmlcov"',
    )

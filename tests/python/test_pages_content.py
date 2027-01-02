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
    runner_temp = tmp_path / "_runner_temp"
    runner_temp.mkdir()

    def render(value: str) -> str:
        return value.replace("${{ runner.temp }}", str(runner_temp)).replace(
            "${{ matrix.node-version }}", "22"
        )

    stage_env = found["Stage coverage report"].get("env", {})
    env = {"NODE_VERSION": "22", "WORKING_DIRECTORY": folder}
    if "STAGE_DIR" in stage_env:
        env["STAGE_DIR"] = render(stage_env["STAGE_DIR"])
    assert_that(run(["bash", str(script)], tmp_path, **env).returncode).is_zero()
    artifact = Path(render(found["Upload coverage report"]["with"]["path"]))
    if not artifact.is_absolute():
        artifact = tmp_path / artifact
    place = "" if folder == "." else f"{folder}/"
    wanted = ("coverage-summary.json", "index.html", "src/a.ts.html")
    want = [f"{place}coverage/{name}" for name in wanted]
    assert_that(listed(artifact)).is_equal_to(want)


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

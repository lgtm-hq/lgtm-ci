# SPDX-License-Identifier: MIT
"""What the coverage workflows publish to GitHub Pages, file by file (#2196).

The steps are read from the workflows, so a path that is added there is seen here. The
artifacts are made by the steps that make the real ones.
"""

from __future__ import annotations

import os
import re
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


def value(text: str, folder: str) -> str:
    """Return a value of the workflow for one working-directory."""
    two = re.fullmatch(
        r"\$\{\{ inputs\.working-directory == '\.' && '([^']*)' \|\| "
        r"format\('([^']*)', inputs\.working-directory\) \}\}",
        " ".join(str(text).split()),
    )
    if two:
        return two[1] if folder == "." else two[2].replace("{0}", folder)
    known = {"inputs.working-directory": folder, "inputs.artifact-prefix": "demo"}
    out = re.sub(r"\$\{\{ ([\w.-]+) \}\}", lambda m: known[m[1]], str(text))
    assert_that(out).does_not_contain("${{")
    return out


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


def published(flow: str, workspace: Path, folder: str = ".") -> list[str]:
    """Run the steps between download and upload; return every file of the site."""
    found = steps(flow, "publish")
    names = list(found)
    between = names[
        names.index("Download coverage") + 1 : names.index("Generate badge")
    ]
    for name in between:
        script = ROOT / found[name]["run"].split(".lgtm-ci-tooling/")[1].strip()
        env = {key: value(text, folder) for key, text in found[name]["env"].items()}
        command = ["python3", "-I"] if script.suffix == ".py" else ["bash"]
        done = run([*command, str(script)], workspace, **env)
        assert_that(done.returncode).described_as(done.stderr + done.stdout).is_zero()
    badge = workspace / value(found["Generate badge"]["with"]["output-path"], folder)
    badge.write_text("<svg/>", "utf-8")
    given = found["Publish to GitHub Pages"]["with"]
    env = {
        key.replace("-", "_").upper(): value(text, folder)
        for key, text in given.items()
    }
    script = ROOT / "scripts/ci/actions/publish-test-results.sh"
    done = run(["bash", str(script)], workspace, STEP="prepare", **env)
    assert_that(done.returncode).described_as(done.stderr).is_zero()
    return listed(
        Path((workspace / "out").read_text("utf-8").split("staging-dir=")[1].strip())
    )


@pytest.mark.parametrize("report", ["coverage.json", "coverage.xml", "coverage.lcov"])
def test_python_publishes_the_coverage_report_and_the_badge(
    tmp_path: Path, report: str
) -> None:
    """The artifact holds the report alone, so nothing has to be sorted out later."""
    upload = steps("reusable-test-python.yml", "test")["Upload coverage report"]
    path = (
        upload["with"]["path"]
        .replace("${{ inputs.working-directory }}", ".")
        .replace("${{ steps.run.outputs.coverage-report }}", report)
    )
    assert_that(path).is_equal_to(f"./{report}")
    artifact = tmp_path / "coverage-report"
    artifact.mkdir()
    (artifact / report).write_text("a report", "utf-8")
    assert_that(published("reusable-test-python-publish.yml", tmp_path)).is_equal_to(
        sorted(
            f"python/coverage/{name}" for name in ("badge.svg", report, "index.html")
        )
    )


@pytest.mark.parametrize("folder", [".", "apps/web"])
def test_node_publishes_the_coverage_folders_and_the_badge(
    tmp_path: Path, folder: str
) -> None:
    """Each version of Node.js has its report, and none its test results."""
    source = tmp_path / folder
    (source / "coverage/src").mkdir(parents=True)
    for name in ("coverage-summary.json", "index.html", "src/a.ts.html"):
        (source / "coverage" / name).write_text("a report", "utf-8")
    (source / "vitest-results.json").write_text(SECRET, "utf-8")
    stage = steps("reusable-test-node.yml", "test-vitest")["Stage coverage report"]
    script = ROOT / stage["run"].split(".lgtm-ci-tooling/")[1].strip()
    for version in ("20", "22"):
        env = {"NODE_VERSION": version, "WORKING_DIRECTORY": folder}
        assert_that(run(["bash", str(script)], tmp_path, **env).returncode).is_zero()
        kept = tmp_path / "node-coverage-artifacts" / f"demo-coverage-{version}"
        kept.parent.mkdir(exist_ok=True)
        (tmp_path / f"node-coverage-{version}").rename(kept)
        assert_that((kept / folder / "vitest-results.json").exists()).is_false()
    wanted = [
        f"vitest/coverage/demo-coverage-{version}/coverage/{name}"
        for version in ("20", "22")
        for name in ("coverage-summary.json", "index.html", "src/a.ts.html")
    ]
    wanted += ["vitest/coverage/badge.svg", "vitest/coverage/index.html"]
    found = published("reusable-test-node-publish.yml", tmp_path, folder)
    assert_that(found).is_equal_to(sorted(wanted))


def test_every_other_workflow_publishes_what_its_caller_names() -> None:
    """Only the two coverage workflows choose the files for a site themselves."""
    action = "/.github/actions/publish-test-results"
    users = {}
    for flow in sorted(FLOWS.glob("*.yml")):
        for spec in yaml.safe_load(flow.read_text("utf-8")).get("jobs", {}).values():
            for step in spec.get("steps", []):
                if str(step.get("uses", "")).partition("@")[0].endswith(action):
                    users[flow.name] = step["with"]
    own = {"reusable-test-node-publish.yml", "reusable-test-python-publish.yml"}
    other = "reusable-publish-test-results-pages.yml"
    assert_that(set(users)).is_equal_to({*own, other})
    for name in own:
        assert_that(users[name]).does_not_contain_key("results-path")
    for key in ("results-path", "coverage-path", "badge-path"):
        text = users[other][key]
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

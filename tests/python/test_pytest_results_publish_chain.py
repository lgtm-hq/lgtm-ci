# SPDX-License-Identifier: MIT
"""The pytest-results producer, upload and publisher chain, end to end (#1834).

Simulates ``examples/pytest-pipenv.yml`` on one runner. Its test job's steps
run in their real order, each ``if:`` evaluated by ``gha_expr`` (the implicit
``success()`` included), with the real ``scripts/examples/pytest-pipenv.sh``
(``pipx``, ``pipenv`` and ``docker`` stubbed), the action's script steps
(``tests/helpers/pytest_results_action.sh``) and an upload that keeps the
example's constant artifact name. The example's publish job is then admitted
or skipped by its own ``needs:`` and ``if:``, and when admitted runs the
publisher's own steps through ``publisher_run`` with the inputs the example
passes.

Each run below exercises one outcome the consumer feedback on #1871 names:
setup failure before pytest, failing tests with a valid JUnit XML report, a
missing report, and a passing run. A failed producer must keep its result,
and a producer without a document must show the results as unavailable.

This is a simulation, not hosted evidence: GitHub's runner, the artifact
service and the action-path download are modelled here, not run. A step
this simulation does not know fails the test instead of passing unexamined.
"""

from __future__ import annotations

import copy
import fnmatch
import json
import os
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

import pytest
import yaml
from assertpy import assert_that
from publisher_run import (
    PULL_REQUEST,
    admitted,
    read_outputs,
    render,
    run_caller,
)
from publisher_run import Run as PublisherRun

PROJECT_ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = PROJECT_ROOT / "examples/pytest-pipenv.yml"
EXAMPLE_SCRIPT = PROJECT_ROOT / "scripts/examples/pytest-pipenv.sh"
DRIVER = PROJECT_ROOT / "tests/helpers/pytest_results_action.sh"
SCRIPTS = PROJECT_ROOT / "scripts"
PYTEST_FIXTURES = PROJECT_ROOT / "tests/fixtures/pytest"
JUNIT_FIXTURES = PROJECT_ROOT / "tests/fixtures/junit"
ACTION = "lgtm-hq/lgtm-ci/.github/actions/pytest-results@"
INERT_USES = ("step-security/harden-runner@", "actions/checkout@")
INERT_NAMES = {"Verify harden-runner agent", "Recheck harden-runner agent"}
GUARD = "${{ !cancelled() && github.event_name == 'pull_request' }}"


@dataclass(frozen=True)
class Scenario:
    """What the stubbed project commands do in one simulated run.

    Attributes:
        install_exit: exit status of ``pipenv sync -d``.
        pytest_exit: exit status of ``pipenv run pytest``.
        report: fixture copied to the JSON report path, or None for none.
        junit: fixture copied to the JUnit report path, or None for none.
    """

    install_exit: int = 0
    pytest_exit: int = 0
    report: Path | None = None
    junit: Path | None = None


@dataclass
class Run:
    """What one simulated run left behind.

    Attributes:
        outcomes: step id or name to its outcome (success, failure, skipped).
        job_result: the test job's result as ``needs.test.result`` reads it.
        artifacts: uploaded artifact name to its files (path: source).
        publisher: the publish job's run, or None when its ``if:`` skipped it.
    """

    outcomes: dict[str, str] = field(default_factory=dict)
    job_result: str = ""
    artifacts: dict[str, dict[str, Path]] = field(default_factory=dict)
    publisher: PublisherRun | None = None

    @property
    def comment(self) -> str:
        """The comment the publisher posted, empty when it did not run."""
        return self.publisher.comment if self.publisher else ""


@pytest.fixture(name="example", scope="module")
def fixture_example() -> dict[Any, Any]:
    """The shipped example workflow."""
    loaded = yaml.safe_load(EXAMPLE.read_text(encoding="utf-8"))
    if not isinstance(loaded, dict):
        raise TypeError(f"{EXAMPLE} is not a YAML mapping")
    return loaded


def _stub(bin_dir: Path, name: str, body: str) -> None:
    """Write an executable stub command into ``bin_dir``."""
    stub = bin_dir / name
    stub.write_text(f"#!/usr/bin/env bash\n{body}\n", encoding="utf-8")
    stub.chmod(0o755)


def _stubs(tmp_path: Path, scenario: Scenario) -> Path:
    """Stub pipx, pipenv and docker as the scenario's project would behave.

    ``pipenv run pytest`` copies the scenario's report fixtures to the paths
    the example script passes (``--json-report-file=`` and ``--junitxml=``)
    and exits with the scenario's pytest status.
    """
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _stub(bin_dir, "pipx", "exit 0")
    _stub(bin_dir, "docker", "exit 0")
    copy_report = (
        f'cp -- "{scenario.report}" "${{arg#--json-report-file=}}"'
        if scenario.report
        else ":"
    )
    copy_junit = (
        f'cp -- "{scenario.junit}" "${{arg#--junitxml=}}"' if scenario.junit else ":"
    )
    _stub(
        bin_dir,
        "pipenv",
        "\n".join(
            [
                f'if [[ "$1" == sync ]]; then exit {scenario.install_exit}; fi',
                'if [[ "$1 $2" != "run pytest" ]]; then exit 97; fi',
                'for arg in "$@"; do',
                '\tcase "$arg" in',
                f"\t--json-report-file=*) {copy_report} ;;",
                f"\t--junitxml=*) {copy_junit} ;;",
                "\tesac",
                "done",
                f"exit {scenario.pytest_exit}",
            ],
        ),
    )
    return bin_dir


def _command(
    step: dict[str, Any],
    context: dict[str, Any],
) -> tuple[list[str], dict[str, str]]:
    """Return the command a script or pytest-results step runs, and its env.

    Raises:
        ValueError: for a step kind this simulation does not model.
    """
    if str(step.get("uses", "")).startswith(ACTION):
        inputs = {
            f"INPUT_{name.upper().replace('-', '_')}": str(render(value, context) or "")
            for name, value in step.get("with", {}).items()
        }
        return ["bash", str(DRIVER), str(SCRIPTS)], inputs
    if "run" in step and step.get("env", {}).get("STEP"):
        env = {str(key): str(value) for key, value in step["env"].items()}
        return ["bash", "-c", str(step["run"])], env
    raise ValueError(f"unmodelled step {step.get('name') or step.get('uses')!r}")


def _upload(
    step: dict[str, Any],
    context: dict[str, Any],
    workspace: Path,
    run: Run,
) -> bool:
    """Record a single-file upload under its artifact name; return success."""
    options = step["with"]
    source = workspace / str(render(options["path"], context) or "")
    if not source.is_file():
        return bool(options.get("if-no-files-found") != "error")
    # One file uploads at the artifact's root under its own name.
    run.artifacts[str(options["name"])] = {source.name: source}
    return True


def _run_step(
    step: dict[str, Any],
    context: dict[str, Any],
    workspace: Path,
    run: Run,
    bin_dir: Path,
) -> tuple[bool, dict[str, str]]:
    """Run one admitted step of the example's test job; return success and outputs."""
    uses = str(step.get("uses", ""))
    if uses.startswith(INERT_USES) or step.get("name") in INERT_NAMES:
        return True, {}
    if uses.startswith("actions/upload-artifact@"):
        return _upload(step, context, workspace, run), {}
    command, env = _command(step, context)
    output = workspace.parent / "step-output"
    output.write_text("", encoding="utf-8")
    process = subprocess.run(
        args=command,
        cwd=workspace,
        env=env
        | {
            "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            "HOME": str(workspace.parent),
            "GITHUB_WORKSPACE": str(workspace),
            "GITHUB_OUTPUT": str(output),
        },
        text=True,
        capture_output=True,
        check=False,
    )
    return process.returncode == 0, read_outputs(output)


def _simulate(
    tmp_path: Path,
    example: dict[Any, Any],
    scenario: Scenario,
) -> Run:
    """Run the example's test job, then its publish job, for one scenario."""
    workspace = tmp_path / "workspace"
    (workspace / "scripts/examples").mkdir(parents=True)
    shutil.copy(EXAMPLE_SCRIPT, workspace / "scripts/examples/pytest-pipenv.sh")
    bin_dir = _stubs(tmp_path, scenario)
    run = Run()
    context: dict[str, Any] = dict(PULL_REQUEST) | {"job.status": "success"}
    test_job = example["jobs"]["test"]
    assert_that(test_job).does_not_contain_key("continue-on-error")
    for index, step in enumerate(test_job["steps"]):
        assert_that(step).does_not_contain_key("continue-on-error")
        key = str(step.get("id") or step.get("name") or index)
        if not admitted(step.get("if"), context):
            run.outcomes[key] = "skipped"
            context[f"steps.{key}.outcome"] = "skipped"
            continue
        passed, outputs = _run_step(step, context, workspace, run, bin_dir)
        run.outcomes[key] = "success" if passed else "failure"
        context[f"steps.{key}.outcome"] = run.outcomes[key]
        for name, value in outputs.items():
            context[f"steps.{key}.outputs.{name}"] = value
        if not passed:
            context["job.status"] = "failure"
    run.job_result = str(context["job.status"])
    _publish(tmp_path, example, run)
    return run


def _publish(tmp_path: Path, example: dict[Any, Any], run: Run) -> None:
    """Run the example's publish job as GitHub would after the test job.

    The job needs the test job, so its status functions read that job's
    result: a condition without one implies ``success()`` and skips the job
    after a failed test job.
    """
    job = example["jobs"]["test-summary"]
    assert_that(job["needs"]).is_equal_to("test")
    assert_that(job["uses"]).starts_with(
        "lgtm-hq/lgtm-ci/.github/workflows/reusable-publish-test-summary.yml@",
    )
    context = dict(PULL_REQUEST) | {
        "needs.test.result": run.job_result,
        "job.status": run.job_result,
    }
    if admitted(job.get("if"), context):
        run.publisher = run_caller(tmp_path / "publisher", job, context, run.artifacts)


def _artifact_name(example: dict[Any, Any]) -> str:
    """Return the constant artifact name the example uploads under."""
    for step in example["jobs"]["test"]["steps"]:
        if str(step.get("uses", "")).startswith("actions/upload-artifact@"):
            return str(step["with"]["name"])
    raise AssertionError("the example uploads no artifact")


def _published(run: Run) -> PublisherRun:
    """Return the publisher's run, failing when the publish job was skipped."""
    assert_that(run.publisher).described_as("publish job admitted").is_not_none()
    publisher = cast(PublisherRun, run.publisher)
    assert_that(publisher.failed).described_as(publisher.stderr).is_false()
    return publisher


def test_artifact_name_is_constant_and_the_pattern_matches_it(
    example: dict[Any, Any],
) -> None:
    """The upload name is a literal that the publisher's pattern matches."""
    name = _artifact_name(example)
    assert_that(name).does_not_contain("${{")
    job = example["jobs"]["test-summary"]
    assert_that(
        fnmatch.fnmatchcase(name, job["with"]["results-artifact-pattern"]),
    ).is_true()
    assert_that(job["with"]["job-result"]).is_equal_to("${{ needs.test.result }}")
    assert_that(job["if"]).is_equal_to(GUARD)


def test_passing_run_publishes_its_counts(
    tmp_path: Path,
    example: dict[Any, Any],
) -> None:
    """A passing run uploads its document and the comment shows PASSED with counts."""
    run = _simulate(
        tmp_path,
        example,
        Scenario(
            report=PYTEST_FIXTURES / "json-report-passing-pair.json",
            junit=JUNIT_FIXTURES / "pytest-passing-pair.xml",
        ),
    )
    assert_that(run.outcomes).contains_entry(
        {"pytest": "success"},
        {"results": "success"},
    )
    assert_that(run.job_result).is_equal_to("success")
    assert_that(list(run.artifacts)).is_equal_to([_artifact_name(example)])
    _published(run)
    assert_that(run.comment).contains(
        "PASSED",
        "| **Total** | **3** |",
        "| Passed | 3 |",
    )
    assert_that(run.comment).does_not_contain("unavailable")


def test_setup_failure_before_pytest_shows_results_unavailable(
    tmp_path: Path,
    example: dict[Any, Any],
) -> None:
    """An install failure skips pytest and the action: FAILED, results unavailable."""
    run = _simulate(tmp_path, example, Scenario(install_exit=1))
    assert_that(run.outcomes).contains_entry(
        {"Install pipenv and the project": "failure"},
        {"pytest": "skipped"},
        {"results": "skipped"},
        {"Upload test results": "skipped"},
    )
    assert_that(run.job_result).is_equal_to("failure")
    assert_that(run.artifacts).is_empty()
    publisher = _published(run)
    assert_that(publisher.stderr).contains(
        "::warning title=test results unavailable::the test job failed and ",
        f"has no artifact matching {_artifact_name(example)}",
    )
    assert_that(run.comment).contains(
        "Status: ❌ FAILED",
        "**Build:** ⚠️ Test results unavailable",
    )
    assert_that(run.comment).does_not_contain("| **Total** |")
    assert_that(run.comment).does_not_contain("PASSED")


def test_failing_tests_with_valid_junit_publish_their_counts(
    tmp_path: Path,
    example: dict[Any, Any],
) -> None:
    """Failing tests with valid JUnit: the document publishes, FAILED with counts."""
    run = _simulate(
        tmp_path,
        example,
        Scenario(
            pytest_exit=1,
            report=PYTEST_FIXTURES / "junit-pair.json",
            junit=JUNIT_FIXTURES / "pytest-mixed.xml",
        ),
    )
    assert_that(run.outcomes).contains_entry(
        {"pytest": "failure"},
        {"results": "success"},
        {"Upload test results": "success"},
    )
    assert_that(run.job_result).is_equal_to("failure")
    assert_that(list(run.artifacts)).is_equal_to([_artifact_name(example)])
    _published(run)
    assert_that(run.comment).contains(
        "Status: ❌ FAILED",
        "| **Total** | **9** |",
        "| Failed | 3 |",
    )
    assert_that(run.comment).does_not_contain("unavailable")
    # The JUnit report's marker reasons, not the JSON report's tracebacks:
    # proves the example passes its JUnit file to the action.
    uploaded = run.artifacts[_artifact_name(example)]["results.json"]
    document = json.loads(uploaded.read_text(encoding="utf-8"))
    reasons = {
        test["id"]: test["reason"] for test in document["expected_failures"]["tests"]
    }
    assert_that(reasons).contains_entry(
        {"pkg/test_x.py::TestC::test_p[1]": "param reason"},
        {"pkg/test_x.py::TestC::test_p[2]": "param reason"},
    )
    assert_that(reasons["pkg/test_x.py::test_xfail_raises"]).starts_with("TICKET-12 ")


@pytest.mark.parametrize("pytest_exit", [4, 0])
def test_missing_report_fails_the_action_and_shows_results_unavailable(
    tmp_path: Path,
    example: dict[Any, Any],
    pytest_exit: int,
) -> None:
    """No JSON report fails the action, so nothing uploads and the comment says FAILED.

    With pytest exit 0 the job still fails on the action: a run that wrote no
    report never shows as passed.
    """
    run = _simulate(
        tmp_path,
        example,
        Scenario(pytest_exit=pytest_exit, junit=JUNIT_FIXTURES / "pytest-mixed.xml"),
    )
    assert_that(run.outcomes).contains_entry(
        {"results": "failure"},
        {"Upload test results": "skipped"},
    )
    assert_that(run.job_result).is_equal_to("failure")
    assert_that(run.artifacts).is_empty()
    publisher = _published(run)
    assert_that(publisher.stderr).contains(
        "::warning title=test results unavailable::",
    )
    assert_that(run.comment).contains(
        "Status: ❌ FAILED",
        "**Build:** ⚠️ Test results unavailable",
    )
    assert_that(run.comment).does_not_contain("| **Total** |")
    assert_that(run.comment).does_not_contain("PASSED")


def test_event_only_job_condition_skips_publication_after_a_failure(
    tmp_path: Path,
    example: dict[Any, Any],
) -> None:
    """Without !cancelled(), a failed test job skips the publisher: no comment."""
    event_only = "${{ github.event_name == 'pull_request' }}"
    failed = dict(PULL_REQUEST) | {"job.status": "failure"}
    assert_that(admitted(event_only, failed)).is_false()
    assert_that(admitted(GUARD, failed)).is_true()
    assert_that(admitted(event_only, dict(PULL_REQUEST))).is_true()
    unguarded = copy.deepcopy(example)
    unguarded["jobs"]["test-summary"]["if"] = event_only
    run = _simulate(tmp_path, unguarded, Scenario(install_exit=1))
    assert_that(run.job_result).is_equal_to("failure")
    assert_that(run.publisher).is_none()
    assert_that(run.comment).is_empty()


def test_step_condition_without_a_status_function_implies_success() -> None:
    """A step condition with no status function is skipped after a failure."""
    failed = {"steps.pytest.outcome": "failure", "job.status": "failure"}
    condition = "${{ steps.pytest.outcome != 'skipped' }}"
    assert_that(admitted(condition, failed)).is_false()
    guarded = "${{ !cancelled() && steps.pytest.outcome != 'skipped' }}"
    assert_that(admitted(guarded, failed)).is_true()


def test_unknown_step_kind_stops_the_simulation() -> None:
    """A step this simulation does not model fails instead of passing unexamined."""
    assert_that(_command).raises(ValueError).when_called_with(
        {"name": "Deploy", "uses": "octo-org/deploy@v1"},
        {},
    )

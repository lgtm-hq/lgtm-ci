# SPDX-License-Identifier: MIT
"""The pytest-results producer, upload and publisher chain, end to end (#1834).

Simulates ``examples/pytest-pipenv.yml`` on one runner: its test job's steps
run in their real order under their real ``if:`` conditions, with the real
``scripts/examples/pytest-pipenv.sh`` (``pipx``, ``pipenv`` and ``docker``
stubbed), the action's script steps (``tests/helpers/pytest_results_action.sh``)
and an upload that keeps the example's constant artifact name. The publish
job then runs the publisher's own scripts with the inputs the example passes:
``make-results-download-dir.sh``, a download of every artifact the pattern
matches, and ``render-test-summary.sh``.

Each run below exercises one outcome the consumer feedback on #1871 names:
setup failure before pytest, failing tests with a valid JUnit XML report, a
missing report, and a passing run. A failed producer must keep its result,
and a producer without a document must show the results as unavailable.

This is a simulation, not hosted evidence: GitHub's expression engine, the
artifact service and the action-path download are modelled here, not run.
The step-condition evaluator accepts only the expression forms the example
uses today and fails on any other, so a change to the example's wiring
breaks this test instead of passing unexamined.
"""

from __future__ import annotations

import fnmatch
import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
import yaml
from assertpy import assert_that

PROJECT_ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = PROJECT_ROOT / "examples/pytest-pipenv.yml"
EXAMPLE_SCRIPT = PROJECT_ROOT / "scripts/examples/pytest-pipenv.sh"
DRIVER = PROJECT_ROOT / "tests/helpers/pytest_results_action.sh"
SCRIPTS = PROJECT_ROOT / "scripts"
MAKE_DIR = SCRIPTS / "ci/actions/make-results-download-dir.sh"
RENDER = SCRIPTS / "ci/actions/render-test-summary.sh"
PUBLISHER = PROJECT_ROOT / ".github/workflows/reusable-publish-test-summary.yml"
PYTEST_FIXTURES = PROJECT_ROOT / "tests/fixtures/pytest"
JUNIT_FIXTURES = PROJECT_ROOT / "tests/fixtures/junit"
RUN_ID = "4242424242"
SHA = "89abcdef0123456789abcdef0123456789abcdef"
EXPRESSION = re.compile(r"^\$\{\{\s*(?P<body>.*?)\s*\}\}$", re.DOTALL)
STEP_OUTCOME = re.compile(
    r"^steps\.(?P<step>[\w-]+)\.outcome\s*(?P<op>==|!=)\s*'(?P<value>\w+)'$",
)
STEP_OUTPUT = re.compile(r"^steps\.(?P<step>[\w-]+)\.outputs\.(?P<name>[\w-]+)$")
NEEDS_RESULT = re.compile(r"^needs\.(?P<job>[\w-]+)\.result$")
EVENT_NAME = re.compile(r"^github\.event_name\s*==\s*'(?P<value>\w+)'$")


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
        artifacts: uploaded artifact names.
        render_returncode: exit status of the publisher's renderer.
        render_log: the renderer's standard error.
        comment: the comment the renderer wrote.
    """

    outcomes: dict[str, str] = field(default_factory=dict)
    job_result: str = ""
    artifacts: list[str] = field(default_factory=list)
    render_returncode: int = -1
    render_log: str = ""
    comment: str = ""


def _load_yaml(path: Path) -> dict[Any, Any]:
    """Return one workflow file as a mapping."""
    loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(loaded, dict):
        raise TypeError(f"{path} is not a YAML mapping")
    return loaded


@pytest.fixture(name="example", scope="module")
def fixture_example() -> dict[Any, Any]:
    """The shipped example workflow."""
    return _load_yaml(EXAMPLE)


def _expression(value: str) -> str:
    """Return the body of a ``${{ }}`` expression, or the bare condition."""
    match = EXPRESSION.match(value.strip())
    return match.group("body") if match else value.strip()


def _condition(
    value: str | None,
    outcomes: dict[str, str],
    event: str,
    failed: bool,
) -> bool:
    """Evaluate a step or job ``if:`` the way the example's forms behave.

    Args:
        value: the ``if:`` text, or None for the implicit ``success()``.
        outcomes: outcomes of the steps run so far, by id.
        event: the triggering event name.
        failed: whether an earlier step of the job failed.

    Returns:
        Whether the step or job runs.

    Raises:
        ValueError: for any form this simulation does not model.
    """
    if value is None:
        return not failed
    body = _expression(value)
    if "||" in body or "(" in body.replace("cancelled()", ""):
        raise ValueError(f"unmodelled condition {value!r}: extend the simulation")
    # Without a status function GitHub prepends success(): the step is
    # skipped after any earlier failure.
    if "cancelled()" not in body and failed:
        return False
    for term in (part.strip() for part in body.split("&&")):
        if term == "!cancelled()":
            continue
        if match := STEP_OUTCOME.match(term):
            actual = outcomes.get(match.group("step"), "skipped")
            equal = actual == match.group("value")
            if equal != (match.group("op") == "=="):
                return False
            continue
        if match := EVENT_NAME.match(term):
            if event != match.group("value"):
                return False
            continue
        raise ValueError(f"unmodelled condition term {term!r} in {value!r}")
    return True


def _resolve(value: Any, outputs: dict[str, dict[str, str]], needs: str) -> str:
    """Resolve a ``with:`` value: a literal, a step output or a job result.

    Args:
        value: the ``with:`` value.
        outputs: step outputs by step id.
        needs: the test job's result.

    Returns:
        The value as the runner would pass it.

    Raises:
        ValueError: for any expression this simulation does not model.
    """
    text = str(value)
    match = EXPRESSION.match(text.strip())
    if not match:
        return text
    body = match.group("body")
    if step := STEP_OUTPUT.match(body):
        return outputs.get(step.group("step"), {}).get(step.group("name"), "")
    if NEEDS_RESULT.match(body):
        return needs
    raise ValueError(f"unmodelled expression {text!r}: extend the simulation")


def _read_outputs(path: Path) -> dict[str, str]:
    """Parse a ``GITHUB_OUTPUT`` file of single-line ``name=value`` entries."""
    if not path.is_file():
        return {}
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        name, separator, value = line.partition("=")
        if separator:
            values[name] = value
    return values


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
                'if [[ "$1" == sync ]]; then exit '
                + str(scenario.install_exit)
                + "; fi",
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


def _base_env(tmp_path: Path, bin_dir: Path) -> dict[str, str]:
    """Return the runner environment every simulated step shares."""
    return {
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "HOME": str(tmp_path),
        "RUNNER_TEMP": str(tmp_path / "runner-temp"),
        "GITHUB_WORKSPACE": str(tmp_path / "workspace"),
    }


def _run_step(
    step: dict[str, Any],
    workspace: Path,
    environment: dict[str, str],
    outputs: dict[str, dict[str, str]],
    artifacts: Path,
) -> tuple[str, dict[str, str]]:
    """Run one step of the example's test job and return its outcome and outputs.

    Raises:
        ValueError: for a step kind this simulation does not model.
    """
    uses = str(step.get("uses", ""))
    output_file = workspace.parent / f"output-{len(outputs)}"
    output_file.write_text("", encoding="utf-8")
    step_env = environment | {"GITHUB_OUTPUT": str(output_file)}
    if uses.startswith(("step-security/harden-runner@", "actions/checkout@")):
        return "success", {}
    if step.get("name") in {
        "Verify harden-runner agent",
        "Recheck harden-runner agent",
    }:
        return "success", {}
    if uses.startswith("lgtm-hq/lgtm-ci/.github/actions/pytest-results@"):
        with_ = step.get("with", {})
        inputs = {
            f"INPUT_{name.upper().replace('-', '_')}": _resolve(value, outputs, "")
            for name, value in with_.items()
        }
        command = ["bash", str(DRIVER), str(SCRIPTS)]
        step_env |= inputs
    elif uses.startswith("actions/upload-artifact@"):
        with_ = step["with"]
        source = workspace / _resolve(with_["path"], outputs, "")
        if not source.is_file():
            outcome = (
                "failure" if with_.get("if-no-files-found") == "error" else "success"
            )
            return outcome, {}
        target = artifacts / str(with_["name"])
        target.mkdir(parents=True)
        shutil.copy(source, target / source.name)
        return "success", {}
    elif "run" in step and step.get("env", {}).get("STEP"):
        step_env |= {str(k): str(v) for k, v in step["env"].items()}
        command = ["bash", "-c", str(step["run"])]
    else:
        raise ValueError(f"unmodelled step {step.get('name') or uses!r}")
    process = subprocess.run(
        command,
        check=False,
        capture_output=True,
        text=True,
        cwd=workspace,
        env=step_env,
    )
    outcome = "success" if process.returncode == 0 else "failure"
    return outcome, _read_outputs(output_file)


def _simulate(
    tmp_path: Path,
    example: dict[Any, Any],
    scenario: Scenario,
) -> Run:
    """Run the example's test and publish jobs for one scenario."""
    workspace = tmp_path / "workspace"
    (workspace / "scripts/examples").mkdir(parents=True)
    shutil.copy(EXAMPLE_SCRIPT, workspace / "scripts/examples/pytest-pipenv.sh")
    (tmp_path / "runner-temp").mkdir()
    artifacts = tmp_path / "artifacts"
    artifacts.mkdir()
    environment = _base_env(tmp_path, _stubs(tmp_path, scenario))
    run = Run()
    outputs: dict[str, dict[str, str]] = {}
    failed = False
    test_job = example["jobs"]["test"]
    assert_that(test_job).does_not_contain_key("continue-on-error")
    for index, step in enumerate(test_job["steps"]):
        assert_that(step).does_not_contain_key("continue-on-error")
        key = str(step.get("id") or step.get("name") or index)
        if not _condition(step.get("if"), run.outcomes, "pull_request", failed):
            run.outcomes[key] = "skipped"
            continue
        outcome, step_outputs = _run_step(
            step,
            workspace,
            environment,
            outputs,
            artifacts,
        )
        run.outcomes[key] = outcome
        outputs[key] = step_outputs
        failed = failed or outcome == "failure"
    run.job_result = "failure" if failed else "success"
    run.artifacts = sorted(path.name for path in artifacts.iterdir())
    _publish(tmp_path, example, run, artifacts, environment)
    return run


def _render_env(
    tmp_path: Path,
    with_: dict[str, str],
    output: Path,
    download: Path,
) -> dict[str, str]:
    """Return the render step's environment as the publisher sets it."""
    publisher = _load_yaml(PUBLISHER)
    triggers = publisher["on"] if "on" in publisher else publisher[True]
    default = triggers["workflow_call"]["inputs"]["coverage-enabled"]["default"]
    return {
        "GITHUB_OUTPUT": str(output),
        "RESULTS_DIR": str(download),
        "EXPECTED_COUNT": with_.get("results-expected-count", ""),
        "RESULTS_ARTIFACT_PATTERN": with_["results-artifact-pattern"],
        "TEST_SUITE_NAME": with_["test-suite-name"],
        # The rich coverage step does not run, so this is the input as given.
        "COVERAGE_ENABLED": str(with_.get("coverage-enabled", default)).lower(),
        "JOB_RESULT": with_["job-result"],
        "RESULTS_STATE_FILE": str(tmp_path / "runner-temp/test-summary-results-state"),
        "GITHUB_RUN_ID": RUN_ID,
        "GITHUB_RUN_ATTEMPT": "1",
        "GITHUB_SHA": SHA,
        "GITHUB_REPOSITORY": "octo-org/octo-repo",
        "GITHUB_SERVER_URL": "https://github.com",
        "COMMENT_OUTPUT": "test-summary.md",
    }


def _publish(
    tmp_path: Path,
    example: dict[Any, Any],
    run: Run,
    artifacts: Path,
    environment: dict[str, str],
) -> None:
    """Run the publisher's download and render steps with the example's inputs."""
    job = example["jobs"]["test-summary"]
    assert_that(_condition(job["if"], {}, "pull_request", failed=False)).is_true()
    assert_that(job["uses"]).starts_with(
        "lgtm-hq/lgtm-ci/.github/workflows/reusable-publish-test-summary.yml@",
    )
    with_ = {
        name: _resolve(value, {}, run.job_result) for name, value in job["with"].items()
    }
    output = tmp_path / "publisher-output"
    output.touch()
    subprocess.run(
        ["bash", str(MAKE_DIR)],
        check=True,
        capture_output=True,
        env=environment | {"GITHUB_OUTPUT": str(output)},
    )
    download = Path(_read_outputs(output)["path"])
    # download-artifact with a pattern and merge-multiple: false puts each
    # matching artifact in a directory of its own name.
    for artifact in artifacts.iterdir():
        if fnmatch.fnmatchcase(artifact.name, with_["results-artifact-pattern"]):
            shutil.copytree(artifact, download / artifact.name)
    process = subprocess.run(
        ["bash", str(RENDER)],
        check=False,
        capture_output=True,
        text=True,
        cwd=tmp_path,
        env=environment | _render_env(tmp_path, with_, output, download),
    )
    run.render_returncode = process.returncode
    run.render_log = process.stderr
    comment = tmp_path / "test-summary.md"
    run.comment = comment.read_text(encoding="utf-8") if comment.is_file() else ""


def _artifact_name(example: dict[Any, Any]) -> str:
    """Return the constant artifact name the example uploads under."""
    for step in example["jobs"]["test"]["steps"]:
        if str(step.get("uses", "")).startswith("actions/upload-artifact@"):
            return str(step["with"]["name"])
    raise AssertionError("the example uploads no artifact")


def test_artifact_name_is_constant_and_the_pattern_matches_it(
    example: dict[Any, Any],
) -> None:
    """The upload name is a literal that the publisher's pattern matches."""
    name = _artifact_name(example)
    assert_that(name).does_not_contain("${{")
    pattern = example["jobs"]["test-summary"]["with"]["results-artifact-pattern"]
    assert_that(fnmatch.fnmatchcase(name, pattern)).is_true()
    assert_that(example["jobs"]["test-summary"]["with"]["job-result"]).is_equal_to(
        "${{ needs.test.result }}",
    )


def test_passing_run_publishes_its_counts(
    tmp_path: Path, example: dict[Any, Any]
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
        {"pytest": "success"}, {"results": "success"}
    )
    assert_that(run.job_result).is_equal_to("success")
    assert_that(run.artifacts).is_equal_to([_artifact_name(example)])
    assert_that(run.render_returncode).described_as(run.render_log).is_equal_to(0)
    assert_that(run.comment).contains(
        "PASSED", "| **Total** | **3** |", "| Passed | 3 |"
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
    assert_that(run.render_returncode).described_as(run.render_log).is_equal_to(0)
    assert_that(run.render_log).contains(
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
    assert_that(run.artifacts).is_equal_to([_artifact_name(example)])
    assert_that(run.render_returncode).described_as(run.render_log).is_equal_to(0)
    assert_that(run.comment).contains(
        "Status: ❌ FAILED",
        "| **Total** | **9** |",
        "| Failed | 3 |",
    )
    assert_that(run.comment).does_not_contain("unavailable")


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
    assert_that(run.render_returncode).described_as(run.render_log).is_equal_to(0)
    assert_that(run.render_log).contains("::warning title=test results unavailable::")
    assert_that(run.comment).contains(
        "Status: ❌ FAILED",
        "**Build:** ⚠️ Test results unavailable",
    )
    assert_that(run.comment).does_not_contain("| **Total** |")
    assert_that(run.comment).does_not_contain("PASSED")


def test_condition_without_a_status_function_implies_success() -> None:
    """A condition with no status function is skipped after a failure, as on GitHub."""
    outcomes = {"pytest": "failure"}
    condition = "${{ steps.pytest.outcome != 'skipped' }}"
    assert_that(_condition(condition, outcomes, "pull_request", True)).is_false()
    assert_that(
        _condition(
            "${{ !cancelled() && " + condition[4:], outcomes, "pull_request", True
        ),
    ).is_true()


def test_condition_evaluator_refuses_forms_it_does_not_model() -> None:
    """An unmodelled condition stops the simulation instead of guessing."""
    assert_that(_condition).raises(ValueError).when_called_with(
        "${{ always() }}",
        {},
        "pull_request",
        False,
    )
    assert_that(_condition).raises(ValueError).when_called_with(
        "${{ success() || failure() }}",
        {},
        "pull_request",
        False,
    )

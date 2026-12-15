# SPDX-License-Identifier: MIT
"""The test facades hand the publisher their producer's own result (#1787).

Each facade's comment job passes ``reusable-publish-test-summary.yml`` the
exact results artifact name or matrix glob it uploaded and a ``job-result``.
These tests evaluate each comment job's ``if:`` and ``job-result`` for every
producer state with the expression evaluator, then run the publisher's own
steps (the download directory, a download that matches the facade's pattern
against the names the producer uploaded, and the render step's environment as
the workflow writes it) through ``render-test-summary.sh``: a valid exact-run
document keeps its counts, a failed, cancelled or never-started producer keeps
its status with no counts, and a producer that did not fail without its
document fails the publisher by artifact, run and commit.
"""

from __future__ import annotations

import fnmatch
import os
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any, NamedTuple

import pytest
import yaml
from assertpy import assert_that

PROJECT_ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = PROJECT_ROOT / ".github" / "workflows"
PUBLISHER = "reusable-publish-test-summary.yml"
RENDER = PROJECT_ROOT / "scripts/ci/actions/render-test-summary.sh"
MAKE_DIR = PROJECT_ROOT / "scripts/ci/actions/make-results-download-dir.sh"
RESULTS = PROJECT_ROOT / "tests/fixtures/results"
RUN_ID = "987654321"
SHA = "89abcdef0123456789abcdef0123456789abcdef"
RESULTS_DIR_STEP = "Create results download directory"
RESULTS_DOWNLOAD = "Download results documents"
GENERATE = "Generate test run summary"
# A same-repository, ready pull request with the comment requested.
BASE: dict[str, Any] = {
    "github.event_name": "pull_request",
    "github.event.pull_request.head.repo.fork": False,
    "github.event.pull_request.draft": False,
    "github.run_id": RUN_ID,
    "inputs.publish-test-summary": True,
    "inputs.draft-pr-skip": True,
    "inputs.vitest-json-path": "site/vitest.json",
    "needs.prepare.outputs.pipeline-skip": "false",
}
RESULTS_OF = ("success", "failure", "cancelled", "skipped")


def _load(name: str) -> dict[Any, Any]:
    """Return the parsed workflow ``name``."""
    document: dict[Any, Any] = yaml.safe_load((WORKFLOWS / name).read_text())
    return document


def _publisher_job(name: str) -> dict[str, Any]:
    """Return the job of workflow ``name`` that calls the publisher."""
    jobs = _load(name)["jobs"]
    found = [
        job for job in jobs.values() if str(job.get("uses", "")).endswith(PUBLISHER)
    ]
    assert_that(found).described_as(name).is_length(1)
    job: dict[str, Any] = found[0]
    return job


def _string(value: Any) -> str:
    """Stringify an evaluated value as the runner does for inputs and env."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return "" if value is None else str(value)


def _needs(**results: str) -> dict[str, str]:
    """Bind ``needs.<job>.result`` for each keyword (underscores read as -)."""
    return {
        f"needs.{job.replace('_', '-')}.result": result
        for job, result in results.items()
    }


AGGREGATE_PASSED = {"needs.aggregate.outputs.passed": "true"}
NODE_PASSED = {"needs.aggregate-tests.outputs.passed": "true"}
# (facade, scenario, needs, expected job-result or None when not admitted)
SCENARIOS: list[tuple[str, str, dict[str, str], str | None]] = []
for _facade in ("reusable-test-python.yml", "reusable-rust-test.yml"):
    SCENARIOS += [
        (
            _facade,
            "passed",
            _needs(prepare="success", test="success", aggregate="success")
            | AGGREGATE_PASSED,
            "success",
        ),
        (
            _facade,
            "tests-failed",
            _needs(prepare="success", test="failure", aggregate="failure"),
            "failure",
        ),
        (
            _facade,
            "red-after-passed",
            _needs(prepare="success", test="success", aggregate="failure")
            | AGGREGATE_PASSED,
            "failure",
        ),
        (
            _facade,
            "prepare-failed",
            _needs(prepare="failure", test="skipped", aggregate="failure"),
            None,
        ),
        (
            _facade,
            "test-cancelled",
            _needs(prepare="success", test="cancelled", aggregate="failure"),
            None,
        ),
    ]
for _facade in ("reusable-test-node.yml", "reusable-test-node-custom.yml"):
    SCENARIOS += [
        (
            _facade,
            "passed",
            _needs(prepare="success", aggregate_tests="success")
            | NODE_PASSED
            | {"needs.aggregate-tests.outputs.test-result": "success"},
            "success",
        ),
        (
            _facade,
            "tests-failed",
            _needs(prepare="success", aggregate_tests="failure")
            | {"needs.aggregate-tests.outputs.test-result": "failure"},
            "failure",
        ),
        (
            _facade,
            "red-after-passed",
            _needs(prepare="success", aggregate_tests="failure")
            | NODE_PASSED
            | {"needs.aggregate-tests.outputs.test-result": "success"},
            "failure",
        ),
        (
            _facade,
            "prepare-failed",
            _needs(prepare="failure", aggregate_tests="failure")
            | {"needs.aggregate-tests.outputs.test-result": "skipped"},
            "failure",
        ),
        (
            _facade,
            "prepare-cancelled",
            _needs(prepare="cancelled", aggregate_tests="failure")
            | {"needs.aggregate-tests.outputs.test-result": "skipped"},
            "cancelled",
        ),
        (
            _facade,
            "test-cancelled",
            _needs(prepare="success", aggregate_tests="failure")
            | {"needs.aggregate-tests.outputs.test-result": "cancelled"},
            "cancelled",
        ),
        (
            _facade,
            "aggregate-cancelled",
            _needs(prepare="success", aggregate_tests="cancelled"),
            "cancelled",
        ),
        (
            _facade,
            "draft-skip",
            _needs(prepare="success", aggregate_tests="skipped"),
            None,
        ),
    ]
_UNSHARDED = {
    "shard_setup": "skipped",
    "test_sharded": "skipped",
    "aggregate": "skipped",
}
SCENARIOS += [
    (
        "reusable-test-shell.yml",
        f"single-{result}",
        _needs(test=result, **_UNSHARDED),
        result,
    )
    for result in RESULTS_OF
]
SCENARIOS += [
    (
        "reusable-test-shell.yml",
        "sharded-passed",
        _needs(
            test="skipped",
            shard_setup="success",
            test_sharded="success",
            aggregate="success",
        ),
        "success",
    ),
    (
        "reusable-test-shell.yml",
        "sharded-failed",
        _needs(
            test="skipped",
            shard_setup="success",
            test_sharded="failure",
            aggregate="failure",
        ),
        "failure",
    ),
    (
        "reusable-test-shell.yml",
        "shard-cancelled",
        _needs(
            test="skipped",
            shard_setup="success",
            test_sharded="cancelled",
            aggregate="failure",
        ),
        "cancelled",
    ),
    (
        "reusable-test-shell.yml",
        "shard-setup-failed",
        _needs(
            test="skipped",
            shard_setup="failure",
            test_sharded="skipped",
            aggregate="skipped",
        ),
        "failure",
    ),
    (
        "reusable-test-shell.yml",
        "shard-setup-cancelled",
        _needs(
            test="skipped",
            shard_setup="cancelled",
            test_sharded="skipped",
            aggregate="skipped",
        ),
        "cancelled",
    ),
]
for _facade, _job in (
    ("reusable-test-e2e-playwright.yml", "test"),
    ("reusable-coverage.yml", "coverage"),
):
    _passed = {f"needs.{_job}.outputs.passed": "true"}
    SCENARIOS += [
        (_facade, "passed", _needs(**{_job: "success"}) | _passed, "success"),
        (_facade, "red-after-passed", _needs(**{_job: "failure"}) | _passed, "failure"),
        (_facade, "not-passed", _needs(**{_job: "success"}), "failure"),
        (_facade, "cancelled", _needs(**{_job: "cancelled"}), "cancelled"),
        (_facade, "skipped", _needs(**{_job: "skipped"}), "skipped"),
    ]
SCENARIOS += [
    ("reusable-site-quality.yml", result, _needs(site_test=result), result)
    for result in RESULTS_OF
]


@pytest.mark.parametrize(
    ("facade", "needs", "expected"),
    [
        pytest.param(facade, needs, expected, id=f"{facade}:{scenario}")
        for facade, scenario, needs, expected in SCENARIOS
    ],
)
def test_comment_job_passes_the_producer_result(
    load_script: Callable[[str], ModuleType],
    facade: str,
    needs: dict[str, str],
    expected: str | None,
) -> None:
    """Admitted states carry the producer's result; the rest post no comment."""
    evaluator = load_script("tests/helpers/gha_expr.py")
    job = _publisher_job(facade)
    context = BASE | needs
    admitted = evaluator.evaluate(str(job["if"]), context)
    assert_that(admitted).described_as("admitted").is_equal_to(expected is not None)
    if expected is None:
        return
    job_result = _string(evaluator.render(str(job["with"]["job-result"]), context))
    assert_that(job_result).is_equal_to(expected)


def test_every_test_facade_is_covered() -> None:
    """A new facade that calls the publisher needs its own scenarios here."""
    callers = {
        path.name
        for path in WORKFLOWS.glob("reusable-*.yml")
        if path.name != PUBLISHER
        and any(
            str(job.get("uses", "")).endswith(PUBLISHER)
            for job in (_load(path.name).get("jobs") or {}).values()
        )
    }
    assert_that({facade for facade, *_ in SCENARIOS}).is_equal_to(callers)


class Published(NamedTuple):
    """What the publisher's render step left: exit code, log and comment."""

    returncode: int
    stderr: str
    comment: str


def _publisher_inputs(
    evaluator: ModuleType,
    job: dict[str, Any],
    context: dict[str, Any],
) -> dict[str, Any]:
    """Bind ``inputs.*`` inside the publisher: the facade's ``with`` over defaults."""
    declared = _load(PUBLISHER)[True]["workflow_call"]["inputs"]
    bound: dict[str, Any] = {}
    for name, spec in declared.items():
        value = spec.get("default")
        if name in job["with"]:
            rendered = evaluator.render(str(job["with"][name]), context)
            if rendered is not None:
                value = rendered
        if spec["type"] == "boolean":
            value = value is True or value == "true"
        elif spec["type"] == "string":
            value = _string(value)
        bound[f"inputs.{name}"] = value
    return bound


def _step(name: str) -> dict[str, Any]:
    """Return the publisher step called ``name``."""
    steps = _load(PUBLISHER)["jobs"]["publish-test-summary"]["steps"]
    step: dict[str, Any] = next(step for step in steps if step.get("name") == name)
    return step


def _bash(
    script: Path, cwd: Path, env: dict[str, str]
) -> subprocess.CompletedProcess[str]:
    """Run ``script`` with only ``env`` (and PATH), as a workflow step would."""
    return subprocess.run(
        args=["bash", str(script)],
        cwd=cwd,
        env={"PATH": os.environ["PATH"], **env},
        text=True,
        capture_output=True,
        check=False,
    )


def _download(
    evaluator: ModuleType,
    tmp_path: Path,
    inputs: dict[str, Any],
    uploads: dict[str, str],
) -> str | None:
    """Run the directory and download steps; return the directory, if any.

    The download matches the publisher's pattern against the names this run
    uploaded, as download-artifact does without a run-id.
    """
    if not evaluator.evaluate(str(_step(RESULTS_DIR_STEP)["if"]), inputs):
        return None
    runner_temp = tmp_path / "runner-temp"
    runner_temp.mkdir()
    made = _bash(
        MAKE_DIR,
        tmp_path,
        {
            "RUNNER_TEMP": str(runner_temp),
            "GITHUB_OUTPUT": str(tmp_path / "dir-output"),
        },
    )
    assert_that(made.returncode).described_as(made.stderr).is_equal_to(0)
    line = (tmp_path / "dir-output").read_text(encoding="utf-8").strip()
    directory = Path(line.removeprefix("path="))
    assert_that(
        evaluator.evaluate(str(_step(RESULTS_DOWNLOAD)["if"]), inputs)
    ).is_true()
    for name, fixture in uploads.items():
        if fnmatch.fnmatchcase(name, inputs["inputs.results-artifact-pattern"]):
            (directory / name).mkdir()
            shutil.copy(RESULTS / fixture, directory / name / "results.json")
    return str(directory)


RUN_CONTEXT = {
    "github.run_id": RUN_ID,
    "github.run_attempt": "1",
    "github.sha": SHA,
    "github.repository": "octo-org/octo-repo",
    "github.server_url": "https://github.com",
}


def _publish(
    evaluator: ModuleType,
    tmp_path: Path,
    facade: str,
    context: dict[str, Any],
    uploads: dict[str, str],
) -> Published | None:
    """Run the facade's comment job over ``uploads`` (artifact name: fixture).

    Returns None when the comment job's ``if:`` does not admit ``context``.
    """
    job = _publisher_job(facade)
    if not evaluator.evaluate(str(job["if"]), context):
        return None
    inputs = _publisher_inputs(evaluator, job, context)
    run_context = (
        inputs
        | RUN_CONTEXT
        | {
            "steps.results-dir.outputs.path": _download(
                evaluator, tmp_path, inputs, uploads
            )
        }
    )
    generate = _step(GENERATE)
    assert_that(evaluator.evaluate(str(generate["if"]), run_context)).is_true()
    env = {
        key: _string(evaluator.render(str(value), run_context))
        for key, value in generate["env"].items()
    }
    workdir = tmp_path / "checkout"
    workdir.mkdir()
    process = _bash(
        RENDER,
        workdir,
        env | {"HOME": str(tmp_path), "GITHUB_OUTPUT": str(tmp_path / "out")},
    )
    comment = workdir / env["COMMENT_OUTPUT"]
    body = comment.read_text(encoding="utf-8") if comment.is_file() else ""
    return Published(process.returncode, process.stderr, body)


def _ran(published: Published | None) -> Published:
    """Return ``published``, failing the test when the comment job did not run."""
    if published is None:
        pytest.fail("the comment job's if: did not admit this state")
    return published


def _upload_name(
    evaluator: ModuleType,
    facade: str,
    job_name: str,
    step_name: str,
    context: dict[str, Any],
) -> str:
    """Render the artifact name the producer's upload step gives its document."""
    steps = _load(facade)["jobs"][job_name]["steps"]
    step = next(step for step in steps if step.get("name") == step_name)
    return _string(evaluator.render(str(step["with"]["name"]), context))


E2E = "reusable-test-e2e-playwright.yml"
E2E_INPUTS = {"inputs.results-artifact-name": "", "inputs.report-artifact-name": "ui"}


@pytest.mark.parametrize(
    ("needs", "fixture", "expected"),
    [
        pytest.param(
            {"needs.test.result": "success", "needs.test.outputs.passed": "true"},
            "valid-minimal.json",
            ("Status: ✅ PASSED", "| **Total** | **3** |", "| Passed | 3 |"),
            id="passed",
        ),
        pytest.param(
            {"needs.test.result": "failure", "needs.test.outputs.passed": "false"},
            "valid-full.json",
            ("Status: ❌ FAILED", "| **Total** | **13** |", "| Failed | 2 |"),
            id="tests-failed",
        ),
        pytest.param(
            {"needs.test.result": "failure", "needs.test.outputs.passed": "false"},
            "valid-error-no-tests.json",
            ("Status: ❌ FAILED", "Test counts unavailable"),
            id="failed-before-tests",
        ),
        pytest.param(
            {"needs.test.result": "failure"},
            None,
            ("Status: ❌ FAILED", "Test results unavailable", "the test job failed"),
            id="failed-before-upload",
        ),
        pytest.param(
            {"needs.test.result": "cancelled"},
            None,
            ("Status: ⏭️ CANCELLED", "Test results unavailable", "was cancelled"),
            id="cancelled",
        ),
        pytest.param(
            {"needs.test.result": "skipped"},
            None,
            ("Status: ⏭️ SKIPPED", "Test results unavailable", "did not run"),
            id="not-started",
        ),
    ],
)
def test_e2e_wiring_publishes_the_exact_artifact_or_the_producer_status(
    load_script: Callable[[str], ModuleType],
    tmp_path: Path,
    needs: dict[str, str],
    fixture: str | None,
    expected: tuple[str, ...],
) -> None:
    """The producer's upload name reaches the publisher's download and render."""
    evaluator = load_script("tests/helpers/gha_expr.py")
    context = BASE | E2E_INPUTS | needs
    name = _upload_name(evaluator, E2E, "test", "Upload results", context)
    assert_that(name).is_equal_to("ui-results")
    # A sibling call's document in the same run is never read.
    uploads = {"other-results": "valid-full.json"}
    if fixture is not None:
        uploads[name] = fixture
    published = _publish(evaluator, tmp_path, E2E, context, uploads)
    published = _ran(published)
    assert_that(published.returncode).described_as(published.stderr).is_equal_to(0)
    assert_that(published.comment).contains(*expected)
    if fixture != "valid-minimal.json":
        assert_that(published.comment).does_not_contain("PASSED")
    if fixture is None:
        assert_that(published.comment).does_not_contain("| **Total** |")
        assert_that(published.stderr).contains(
            f"run {RUN_ID} (attempt 1) at commit {SHA}"
        )


def test_e2e_success_without_its_artifact_fails_by_identity(
    load_script: Callable[[str], ModuleType],
    tmp_path: Path,
) -> None:
    """A producer that passed but uploaded under another name fails the publisher."""
    evaluator = load_script("tests/helpers/gha_expr.py")
    context = (
        BASE
        | E2E_INPUTS
        | {"needs.test.result": "success", "needs.test.outputs.passed": "true"}
    )
    published = _publish(
        evaluator, tmp_path, E2E, context, {"ui-results-old": "valid-minimal.json"}
    )
    published = _ran(published)
    assert_that(published.returncode).is_equal_to(1)
    assert_that(published.stderr).contains(
        "::error title=test results missing::",
        f"run {RUN_ID} (attempt 1) at commit {SHA} has no artifact matching ui-results",
    )
    assert_that(published.comment).is_empty()


PYTHON = "reusable-test-python.yml"
PYTHON_INPUTS = {
    "inputs.artifact-prefix": "py",
    "inputs.python-versions": "3.12,3.13",
    "needs.prepare.outputs.matrix-count": "2",
}


@pytest.mark.parametrize(
    ("needs", "legs", "outcome"),
    [
        pytest.param(
            _needs(prepare="success", test="success", aggregate="success")
            | AGGREGATE_PASSED,
            {"3.12": "valid-minimal.json", "3.13": "valid-minimal.json"},
            "| **Total** | **6** |",
            id="both-legs",
        ),
        pytest.param(
            _needs(prepare="success", test="failure", aggregate="failure"),
            {"3.12": "valid-minimal.json"},
            "expected 2 results.json legs",
            id="partial-after-failure",
        ),
        pytest.param(
            _needs(prepare="success", test="success", aggregate="success")
            | AGGREGATE_PASSED,
            {"3.12": "valid-minimal.json", "3.13": "invalid-missing-required.json"},
            "$.counts: missing required property total",
            id="malformed-leg",
        ),
        pytest.param(
            _needs(prepare="success", test="cancelled", aggregate="failure"),
            {},
            None,
            id="cancelled-not-admitted",
        ),
    ],
)
def test_python_matrix_wiring_keeps_exact_legs(
    load_script: Callable[[str], ModuleType],
    tmp_path: Path,
    needs: dict[str, str],
    legs: dict[str, str],
    outcome: str | None,
) -> None:
    """Every matrix leg's upload name matches the publisher's glob and count."""
    evaluator = load_script("tests/helpers/gha_expr.py")
    context = BASE | PYTHON_INPUTS | needs
    uploads = {
        _upload_name(
            evaluator,
            PYTHON,
            "test",
            "Upload matrix test summary",
            context | {"matrix.python-version": version},
        ): fixture
        for version, fixture in legs.items()
    }
    published = _publish(evaluator, tmp_path, PYTHON, context, uploads)
    if outcome is None:
        assert_that(published).is_none()
        return
    published = _ran(published)
    if outcome.startswith("| "):
        assert_that(published.returncode).described_as(published.stderr).is_equal_to(0)
        assert_that(published.comment).contains("Status: ✅ PASSED", outcome)
    else:
        assert_that(published.returncode).is_not_equal_to(0)
        assert_that(published.stderr).contains(outcome)
        assert_that(published.comment).is_empty()


def test_node_cancelled_matrix_keeps_cancelled_without_counts(
    load_script: Callable[[str], ModuleType],
    tmp_path: Path,
) -> None:
    """A cancelled Node test job with no legs uploaded posts CANCELLED, no counts."""
    evaluator = load_script("tests/helpers/gha_expr.py")
    context = (
        BASE
        | {"inputs.artifact-prefix": "web", "needs.prepare.outputs.matrix-count": "2"}
        | _needs(prepare="success", aggregate_tests="failure")
        | {"needs.aggregate-tests.outputs.test-result": "cancelled"}
    )
    published = _publish(evaluator, tmp_path, "reusable-test-node.yml", context, {})
    published = _ran(published)
    assert_that(published.returncode).described_as(published.stderr).is_equal_to(0)
    assert_that(published.comment).contains(
        "Status: ⏭️ CANCELLED",
        "**Build:** ⚠️ Test results unavailable",
    )
    assert_that(published.comment).does_not_contain("| **Total** |", "FAILED", "PASSED")
    assert_that(published.stderr).contains("has no artifact matching web-results-*")

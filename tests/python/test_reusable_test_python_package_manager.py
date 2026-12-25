# SPDX-License-Identifier: MIT
"""reusable-test-python package managers: uv golden parity, Pipenv (#1982).

The golden file was captured from the reusable's test job before the
package-manager input existed. Each scenario evaluates every step's ``if:``
the way the runner does and records which steps run; the steps themselves
are stored verbatim. Any change to the default uv path (a reworded uv-v3
cache key, a dropped or reordered step, a new step that runs under uv, a
new env key on a uv step) fails here. Only ``if:`` is left out of the
comparison, since the Pipenv steps gate the shared ones on the selector.
"""

from __future__ import annotations

import itertools
import json
import os
import subprocess
from pathlib import Path
from typing import Any, cast

import action_eval  # pylint: disable=import-error
import gha_expr  # pylint: disable=import-error
import pytest
from assertpy import assert_that

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github/workflows/reusable-test-python.yml"
GOLDEN = ROOT / "tests/fixtures/python-pm/uv-reusable-golden.json"
SELECTOR = "${{ needs.prepare.outputs.package-manager }}"
# The test job's Python window: everything after the harden-runner checks
# up to the last test step, without the generated tooling App block.
FIRST, LAST = "Pipeline skip", "Fail on pytest errors"
GENERATED_IDS = frozenset({"tooling-app-target", "tooling-app-token"})
PLATFORM = "Linux-X64-ubuntu26"
STEP_OUTPUTS: dict[str, gha_expr.Value] = {
    "steps.uv-version.outputs.version": "0.14.0",
    "steps.run.outputs.exit-code": "1",
    "steps.run.outputs.coverage-file": "coverage.json",
    "steps.parse.outputs.coverage-percent": "91.5",
    "steps.parse.outputs.results-json": "results/pytest/3.12/results.json",
}
SCENARIOS = [
    {"pipeline-skip": s, "platform": p, "git-deps": g, "coverage": c}
    for s, p, g, c in itertools.product(
        ("false", "true"), (PLATFORM, ""), ("false", "true"), (False, True)
    )
]


def load_workflow() -> dict[str, Any]:
    """Read the reusable as strings only, as the runner sees its scalars."""
    workflow: dict[str, Any] = action_eval.load_action(WORKFLOW)
    return workflow


def window(workflow: dict[str, Any]) -> list[dict[str, Any]]:
    """Return the test job's Python steps, FIRST through LAST."""
    steps: list[dict[str, Any]] = workflow["jobs"]["test"]["steps"]
    names = [step.get("name") for step in steps]
    chosen = steps[names.index(FIRST) : names.index(LAST) + 1]
    return [step for step in chosen if step.get("id") not in GENERATED_IDS]


def context_for(
    workflow: dict[str, Any],
    scenario: dict[str, Any],
    manager: str = "uv",
    inputs: dict[str, gha_expr.Value] | None = None,
) -> dict[str, gha_expr.Value]:
    """Bind typed inputs, the prepare job's outputs and sentinel step outputs."""
    given: dict[str, gha_expr.Value] = dict(inputs or {})
    if scenario.get("coverage"):
        given.update(
            {"coverage": True, "upload-coverage": True, "coverage-threshold": 80.0}
        )
    context: dict[str, gha_expr.Value] = action_eval.bind_workflow_inputs(
        workflow, given
    )
    context.update(STEP_OUTPUTS)
    context.update(
        {
            "runner.os": "Linux",
            "env.GIT_DEPS_TOKEN_PRESENT": scenario.get("git-deps", "false"),
            "needs.prepare.outputs.pipeline-skip": scenario.get(
                "pipeline-skip", "false"
            ),
            # validate-inputs writes the selector back through prepare, an
            # omitted one as uv.
            "needs.prepare.outputs.package-manager": manager,
            "steps.py.outputs.platform": scenario.get("platform", PLATFORM),
        }
    )
    return context


def running(
    workflow: dict[str, Any],
    context: dict[str, gha_expr.Value],
) -> list[dict[str, Any]]:
    """Return the window's steps that run in CONTEXT, in order."""
    job = {"runs": {"steps": window(workflow)}}
    return [step for step, _ in action_eval.running_steps(job, context)]


def uv_view(step: dict[str, Any]) -> dict[str, Any]:
    """Drop ``if:`` from one step; every other key, env included, stays."""
    return {k: v for k, v in step.items() if k != "if"}


def key_of(scenario: dict[str, Any]) -> str:
    """Return the golden key of one scenario."""
    return json.dumps(scenario, sort_keys=True)


@pytest.mark.parametrize("scenario", SCENARIOS, ids=key_of)
@pytest.mark.parametrize("manager", ["uv", None], ids=["uv", "default"])
def test_default_uv_path_matches_golden(
    scenario: dict[str, Any],
    manager: str | None,
) -> None:
    """With uv, named or by default, every step that runs is unchanged."""
    golden = json.loads(GOLDEN.read_text(encoding="utf-8"))
    workflow = load_workflow()
    inputs = {} if manager is None else {"package-manager": manager}
    ran = running(workflow, context_for(workflow, scenario, "uv", inputs))
    assert_that([step["name"] for step in ran]).is_equal_to(
        golden["scenarios"][key_of(scenario)]
    )
    for step in ran:
        assert_that(uv_view(step)).described_as(step["name"]).is_equal_to(
            golden["steps"][step["name"]]
        )


def capture() -> dict[str, Any]:
    """Build the golden document from the reusable as it is (maintenance aid)."""
    workflow = load_workflow()
    steps: dict[str, Any] = {}
    scenarios: dict[str, list[str]] = {}
    for scenario in SCENARIOS:
        ran = running(workflow, context_for(workflow, scenario))
        scenarios[key_of(scenario)] = [step["name"] for step in ran]
        steps.update({step["name"]: uv_view(step) for step in ran})
    return {"steps": steps, "scenarios": scenarios}


VALIDATE_JOB = "validate-inputs"
GATE_JOB = "aggregate-gate"
# Every job but the two shell-only ones reads a credential: App secret
# flags, a secret passed on, or harden-runner's github.token agent download.
CREDENTIALED_JOBS = ("prepare", "test", "aggregate", "publish-test-summary")
VALIDATED = f"needs.{VALIDATE_JOB}.result == 'success'"
# Draft skip only: no status function, nothing but inputs and the event.
DRAFT_SKIP = (
    "(\n  !inputs.draft-pr-skip ||\n  github.event_name != 'pull_request' ||\n"
    "  github.event.pull_request.draft == false\n)"
)
NON_DRAFT_PR: dict[str, gha_expr.Value] = {
    "github.event_name": "pull_request",
    "github.event.pull_request.draft": False,
    "github.event.pull_request.head.repo.fork": False,
}
PUSH_EVENT: dict[str, gha_expr.Value] = {"github.event_name": "push"}


def needs_of(job: dict[str, Any]) -> list[str]:
    """Return a job's direct needs as a list."""
    needs = job.get("needs", [])
    return [needs] if isinstance(needs, str) else list(needs)


def job_status(results: list[str]) -> str:
    """Return the job.status the runner gives a job with these needs results.

    The implicit ``success()`` holds only when every need succeeded; a
    failed or cancelled need makes ``failure()`` or ``cancelled()`` true, and
    a skipped one leaves every status function but ``always()`` false.
    """
    for status in ("cancelled", "failure"):
        if status in results:
            return status
    return "success" if all(r == "success" for r in results) else "skipped"


def simulate_jobs(
    workflow: dict[str, Any],
    validate_result: str,
    event: dict[str, gha_expr.Value],
) -> tuple[dict[str, str], dict[str, gha_expr.Value]]:
    """Evaluate every job's ``if:`` in order, validate-inputs given.

    A job that runs succeeds, except the results gate, whose own result the
    caller computes from its step. Returns each job's result and the context
    the gate's step sees.
    """
    results: dict[str, str] = {}
    gate_context: dict[str, gha_expr.Value] = {}
    for name, job in workflow["jobs"].items():
        context = action_eval.bind_workflow_inputs(workflow, {})
        context.update(event)
        context.update({"inputs.publish-test-summary": True})
        needs = needs_of(job)
        context.update({f"needs.{need}.result": results[need] for need in needs})
        context["job.status"] = job_status([results[need] for need in needs])
        runs = gha_expr.evaluate(job.get("if", "success()"), context)
        if not runs:
            results[name] = "skipped"
        elif name == VALIDATE_JOB:
            results[name] = validate_result
        else:
            results[name] = "success"
        if name == GATE_JOB:
            gate_context = context
    return results, gate_context


def test_validation_job_holds_no_credential() -> None:
    """A shell-only job with no token validates before any credentialed job.

    harden-runner's pre hook downloads its agent with ``github.token`` before
    any step of its job runs, so the check cannot be a step of ``prepare``.
    """
    workflow = load_workflow()
    job = workflow["jobs"][VALIDATE_JOB]
    assert_that(job["permissions"]).is_equal_to({})
    assert_that(job).does_not_contain_key("needs", "uses", "secrets", "env")
    assert_that(job["if"]).is_equal_to(workflow["jobs"]["prepare"]["if"])
    assert_that(job["if"].strip()).is_equal_to(DRAFT_SKIP)
    steps = job["steps"]
    assert_that([step["id"] for step in steps]).is_equal_to(["package-manager"])
    assert_that([key for step in steps for key in step if key == "uses"]).is_empty()
    text = json.dumps(job)
    (
        assert_that(text)
        .does_not_contain("secrets.")
        .does_not_contain("github.token")
        .does_not_contain("GITHUB_TOKEN")
    )
    assert_that(job["outputs"]).is_equal_to(
        {"package-manager": "${{ steps.package-manager.outputs.package-manager }}"}
    )
    # prepare waits for it and passes the selector on to every later job.
    prepare = workflow["jobs"]["prepare"]
    assert_that(prepare["needs"]).is_equal_to(VALIDATE_JOB)
    assert_that(prepare["outputs"]["package-manager"]).is_equal_to(
        f"${{{{ needs.{VALIDATE_JOB}.outputs.package-manager }}}}"
    )
    # Every credentialed job waits for it. One whose condition calls a status
    # function (always(), failure(), cancelled()) overrides the implicit
    # success() of its needs, so it must name the job directly and require
    # its success (#1982).
    for name in CREDENTIALED_JOBS:
        other = workflow["jobs"][name]
        needs = needs_of(other)
        assert_that(set(needs) & {VALIDATE_JOB, "prepare"}).described_as(
            name
        ).is_not_empty()
        if any(f"{fn}(" in other["if"] for fn in ("always", "failure", "cancelled")):
            assert_that(needs).described_as(name).contains(VALIDATE_JOB)
            assert_that(other["if"]).described_as(name).contains(VALIDATED)


def test_validation_runs_before_any_checkout_or_credential() -> None:
    """The one step reads three inputs through env and nothing else."""
    workflow = load_workflow()
    validate = workflow["jobs"][VALIDATE_JOB]["steps"][0]
    assert_that(validate).does_not_contain_key("if", "uses", "continue-on-error")
    assert_that(validate["env"]).is_equal_to(
        {
            "PYTHON_PACKAGE_MANAGER": "${{ inputs.package-manager }}",
            "EXTRAS": "${{ inputs.extras }}",
            "CACHE_MODE": "${{ inputs.cache-mode }}",
        }
    )
    # A generated copy: nothing from a checkout, no expression in the shell.
    assert_that(validate["run"]).starts_with(
        "# lgtm-ci-inline:begin validate-python-pm-inputs"
    )
    (
        assert_that(validate["run"])
        .does_not_contain("${{")
        .does_not_contain(".lgtm-ci-tooling")
    )
    # prepare keeps no copy: its harden-runner pre hook would precede it.
    prepare_ids = [step.get("id") for step in workflow["jobs"]["prepare"]["steps"]]
    assert_that(prepare_ids).does_not_contain("package-manager")
    # A rejected input skips prepare, which never overrides its implicit
    # success(), and so never reaches a checkout or the App token.
    (
        assert_that(str(workflow["jobs"]["prepare"]["if"]))
        .does_not_contain("always()")
        .does_not_contain("failure()")
        .does_not_contain("cancelled()")
    )
    spec = workflow["on"]["workflow_call"]["inputs"]
    assert_that(spec["package-manager"]).contains_entry(
        {"type": "string"}, {"default": "uv"}
    )
    assert_that(spec["cache-mode"]).contains_entry(
        {"type": "string"}, {"default": "read-write"}
    )


def test_selector_reaches_only_the_pipenv_and_poetry_steps() -> None:
    """Pipenv and Poetry steps read the validated selector; uv steps keep their env."""
    workflow = load_workflow()
    text = WORKFLOW.read_text(encoding="utf-8")
    assert_that(text.count("${{ inputs.package-manager }}")).is_equal_to(1)
    for job in workflow["jobs"].values():
        for step in job.get("steps", []):
            assert_that(step.get("env", {})).does_not_contain_key("PACKAGE_MANAGER")
    by_name = {step["name"]: step for step in workflow["jobs"]["test"]["steps"]}
    for name in (
        "Get Python version",
        "Resolve Pipenv or Poetry cache key",
        "Install Pipenv or Poetry dependencies",
    ):
        assert_that(by_name[name]["env"]).contains_entry(
            {"PYTHON_PACKAGE_MANAGER": SELECTOR}
        )
        assert_that(by_name[name]["if"]).contains("package-manager != 'uv'")
        assert_that(by_name[name]["working-directory"]).is_equal_to(
            "${{ inputs.working-directory }}"
        )
    for name in ("Get Python version", "Install Pipenv or Poetry dependencies"):
        assert_that(by_name[name]["env"]).contains_entry(
            {"PYTHON_VERSION": "${{ matrix.python-version }}"}
        )
    for name in ("Install dependencies", "Setup pytest", "Run pytest"):
        assert_that(by_name[name]["env"]).does_not_contain_key(
            "PYTHON_PACKAGE_MANAGER", "PYTHON_VERSION"
        )
    # The extras input reaches the cache key and both installs (#2004), and
    # no other step of the job.
    reads_extras = {
        step["name"]: step["env"]["EXTRAS"]
        for step in workflow["jobs"]["test"]["steps"]
        if "EXTRAS" in step.get("env", {})
    }
    assert_that(reads_extras).is_equal_to(
        dict.fromkeys(
            (
                "Resolve Pipenv or Poetry cache key",
                "Install dependencies",
                "Install Pipenv or Poetry dependencies",
            ),
            "${{ inputs.extras }}",
        )
    )


@pytest.mark.parametrize("skip", ["true", "false"])
def test_pipeline_skip_runs_no_pipenv_step(skip: str) -> None:
    """A skipped pipeline installs nothing under any manager."""
    workflow = load_workflow()
    pm_install = "Install Pipenv or Poetry dependencies"
    installs = {
        "uv": "Install dependencies",
        "pipenv": pm_install,
        "poetry": pm_install,
    }
    for manager, install in installs.items():
        context = context_for(workflow, {"pipeline-skip": skip}, manager)
        names = [step["name"] for step in running(workflow, context)]
        if skip == "true":
            assert_that(names).is_equal_to(["Pipeline skip"])
        else:
            assert_that(names).contains(install, "Run pytest")
            others = set(installs.values()) - {install}
            assert_that(others & set(names)).is_empty()


@pytest.mark.parametrize(
    ("inputs", "status", "message"),
    [
        ({"package-manager": "auto"}, 2, "auto is not supported"),
        ({"package-manager": " "}, 2, "Unsupported Python package manager"),
        ({"package-manager": "POETRY"}, 2, "Unsupported Python package manager"),
        ({"package-manager": "PIPENV"}, 2, "Unsupported Python package manager"),
        ({"package-manager": "pipenv", "extras": "test"}, 2, "entry in the Pipfile"),
        ({"package-manager": "pipenv", "cache-mode": "rw"}, 2, "cache-mode must be"),
        ({"package-manager": "uv", "cache-mode": "off"}, 2, "omit cache-mode for uv"),
        ({"cache-mode": ""}, 2, "cache-mode must be"),
        ({"package-manager": ""}, 2, "package-manager is empty"),
        ({"package-manager": "pipenv", "extras": " , "}, 2, "pipenv takes no extras"),
        ({"package-manager": "pipenv", "extras": " "}, 2, "pipenv takes no extras"),
        ({}, 0, "package-manager=uv"),
        ({"extras": "test"}, 0, "package-manager=uv"),
        ({"extras": " , "}, 0, "package-manager=uv"),
        ({"extras": "dev, full,,"}, 0, "package-manager=uv"),
        ({"extras": "--index-url=https://x.invalid"}, 2, "is not an extra name"),
        ({"extras": "dev,-x"}, 2, "-x is not an extra name"),
        ({"package-manager": "poetry", "extras": "test"}, 0, "=poetry"),
        ({"package-manager": "poetry", "extras": " a , b_c.d-e "}, 0, "=poetry"),
        ({"package-manager": "poetry", "extras": " , "}, 2, "an empty element"),
        ({"package-manager": "poetry", "extras": "test,"}, 2, "an empty element"),
        ({"package-manager": "poetry", "extras": "-E"}, 2, "is not an extra name"),
        ({"package-manager": "poetry", "extras": "--all-extras"}, 2, "Invalid extras"),
        ({"package-manager": "poetry", "extras": "a b"}, 2, "is not an extra name"),
        ({"package-manager": "poetry", "extras": "a;id"}, 2, "is not an extra name"),
        ({"package-manager": "pipenv"}, 0, "package-manager=pipenv"),
        ({"package-manager": "pipenv", "cache-mode": "off"}, 0, "=pipenv"),
        ({"package-manager": "pipenv", "cache-mode": "restore-only"}, 0, "=pipenv"),
    ],
    ids=lambda v: json.dumps(v) if isinstance(v, dict) else str(v),
)
def test_validation_fails_closed(
    tmp_path: Path,
    inputs: dict[str, str],
    status: int,
    message: str,
) -> None:
    """The validation step, run as rendered, exits 2 on every input it rejects."""
    workflow = load_workflow()
    (step,) = workflow["jobs"][VALIDATE_JOB]["steps"]
    context = action_eval.bind_workflow_inputs(workflow, inputs)
    runner = StepRunner(tmp_path, {})
    result = runner.script(step, context, runner.workspace)
    written = runner.read(runner.output)
    assert_that(result.returncode).described_as(result.stderr).is_equal_to(status)
    assert_that(result.stderr + written).contains(message)
    # The reusable has no cache input, so never advise one (#1982).
    assert_that(result.stderr).does_not_contain("cache: false")
    if status:
        assert_that(written).is_empty()
    assert_that(runner.calls("uv")).is_empty()
    # setup-python's validate step agrees, except that it reads an empty
    # selector as uv: the composite actions have no omitted-input default.
    env = {
        name: as_text(gha_expr.render(value, context))
        for name, value in step["env"].items()
    }
    if env["PYTHON_PACKAGE_MANAGER"]:
        same = runner.shell(
            f'STEP=validate bash "{ROOT}/scripts/ci/actions/setup-python.sh"',
            runner.workspace,
            env,
        )
        assert_that(same.returncode).described_as(same.stderr).is_equal_to(status)


def run_gate(
    runner: StepRunner,
    context: dict[str, gha_expr.Value],
) -> subprocess.CompletedProcess[str]:
    """Run the results gate's one step, as rendered, in CONTEXT."""
    (step,) = load_workflow()["jobs"][GATE_JOB]["steps"]
    return runner.script(step, context, runner.workspace)


def test_results_gate_holds_no_credential() -> None:
    """The required check is a shell-only job that waits for both jobs."""
    workflow = load_workflow()
    gate = workflow["jobs"][GATE_JOB]
    assert_that(gate["name"]).is_equal_to("Aggregate Python Results")
    assert_that(workflow["jobs"]["aggregate"]["name"]).is_equal_to(
        "Collect Python Results"
    )
    assert_that(gate["permissions"]).is_equal_to({})
    assert_that(gate).does_not_contain_key("uses", "secrets", "env")
    assert_that(list(gate["outputs"])).is_equal_to(["passed"])
    assert_that(gate["needs"]).is_equal_to([VALIDATE_JOB, "aggregate"])
    assert_that(gate["if"].strip()).is_equal_to(f"always() && {DRAFT_SKIP}")
    (step,) = gate["steps"]
    assert_that(step).does_not_contain_key("if", "uses", "continue-on-error")
    assert_that(step["env"]).is_equal_to(
        {
            "VALIDATE_RESULT": f"${{{{ needs.{VALIDATE_JOB}.result }}}}",
            "COLLECT_RESULT": "${{ needs.aggregate.result }}",
        }
    )
    assert_that(step["run"]).starts_with("# lgtm-ci-inline:begin python-results-gate")
    (
        assert_that(step["run"])
        .does_not_contain("${{")
        .does_not_contain(".lgtm-ci-tooling")
    )
    (
        assert_that(json.dumps(gate))
        .does_not_contain("secrets.")
        .does_not_contain("github.token")
        .does_not_contain("GITHUB_TOKEN")
    )


@pytest.mark.parametrize("event", [NON_DRAFT_PR, PUSH_EVENT], ids=["pr", "push"])
@pytest.mark.parametrize("validate_result", ["failure", "cancelled"])
def test_rejected_inputs_run_no_credentialed_job_and_fail_the_check(
    tmp_path: Path,
    event: dict[str, gha_expr.Value],
    validate_result: str,
) -> None:
    """A failed validate-inputs skips every credentialed job, fails the gate.

    Every job's ``if:`` is evaluated the way the runner does, status
    functions included: none of the four credentialed jobs runs, and the
    required check runs and fails instead of skipping, which a ruleset
    would count as passing (#1982).
    """
    workflow = load_workflow()
    results, context = simulate_jobs(workflow, validate_result, event)
    assert_that(set(results)).is_equal_to({VALIDATE_JOB, GATE_JOB, *CREDENTIALED_JOBS})
    for name in CREDENTIALED_JOBS:
        assert_that(results[name]).described_as(name).is_equal_to("skipped")
    assert_that(results[GATE_JOB]).is_equal_to("success")  # it runs
    gate = run_gate(StepRunner(tmp_path, {}), context)
    assert_that(gate.returncode).is_equal_to(1)
    assert_that(gate.stdout).is_equal_to(
        f"::error::Python input validation concluded '{validate_result}';"
        " failing the check.\n"
    )


@pytest.mark.parametrize("event", [NON_DRAFT_PR, PUSH_EVENT], ids=["pr", "push"])
def test_accepted_inputs_run_every_job_and_pass_the_check(
    tmp_path: Path,
    event: dict[str, gha_expr.Value],
) -> None:
    """With validation green every job runs; a failed collection fails the gate."""
    workflow = load_workflow()
    results, context = simulate_jobs(workflow, "success", event)
    expected = "success" if event is NON_DRAFT_PR else "skipped"
    assert_that(results.pop("publish-test-summary")).is_equal_to(expected)
    assert_that(set(results.values())).is_equal_to({"success"})
    runner = StepRunner(tmp_path, {})
    gate = run_gate(runner, context)
    assert_that(gate.returncode).described_as(gate.stdout).is_equal_to(0)
    for collect in ("failure", "cancelled", "skipped"):
        failed = run_gate(runner, context | {"needs.aggregate.result": collect})
        assert_that(failed.returncode).is_equal_to(1)
        assert_that(failed.stdout).contains(
            f"Python result collection concluded '{collect}'"
        )


def test_draft_pull_requests_skip_the_gate_too() -> None:
    """Draft skips apply to the shell-only jobs as to every other job."""
    workflow = load_workflow()
    draft = NON_DRAFT_PR | {"github.event.pull_request.draft": True}
    results, _ = simulate_jobs(workflow, "success", draft)
    assert_that(set(results.values())).is_equal_to({"skipped"})


OUTPUT_CASES = {
    # validate, collect, the collect job's passed, gate result: workflow passed
    ("success", "success", "true", "success"): "true",
    ("success", "success", "false", "failure"): "false",
    ("success", "success", "", "failure"): "false",
    ("success", "failure", "true", "failure"): "false",
    ("success", "success", "true", "failure"): "false",
    ("failure", "skipped", "", "failure"): "false",
    ("cancelled", "skipped", "", "cancelled"): "false",
    ("skipped", "skipped", "", "skipped"): "",
}


@pytest.mark.parametrize(("case", "expected"), OUTPUT_CASES.items(), ids=str)
def test_workflow_outputs_follow_the_split_jobs(
    case: tuple[str, str, str, str],
    expected: str,
) -> None:
    """``passed`` is false whenever the required check did not pass.

    The gate exports it from both results and the collect job's verdict;
    a skipped gate (draft) exports nothing. The count outputs still read
    the credentialed aggregate job, which still declares each of them.
    """
    validate, collect, passed, gate = case
    workflow = load_workflow()
    spec = workflow["on"]["workflow_call"]["outputs"]
    exported = ""
    if gate != "skipped":
        needs: dict[str, gha_expr.Value] = {
            f"needs.{VALIDATE_JOB}.result": validate,
            "needs.aggregate.result": collect,
            "needs.aggregate.outputs.passed": passed,
        }
        rendered = gha_expr.render(
            workflow["jobs"][GATE_JOB]["outputs"]["passed"], needs
        )
        exported = str(rendered).lower()
    context: dict[str, gha_expr.Value] = {
        f"jobs.{GATE_JOB}.result": gate,
        f"jobs.{GATE_JOB}.outputs.passed": exported,
    }
    assert_that(gha_expr.render(spec["passed"]["value"], context)).is_equal_to(expected)
    declared = workflow["jobs"]["aggregate"]["outputs"]
    for name, output in spec.items():
        if name == "passed":
            continue
        assert_that(output["value"]).contains(f"jobs.aggregate.outputs.{name} ")
        assert_that(declared).contains_key(name)


PIPENV_LAYOUTS = {
    "pipfile-only": ("Pipfile", "Pipfile.lock"),
    "dual-lock": ("Pipfile", "Pipfile.lock", "pyproject.toml", "uv.lock"),
    "competing-pyproject": ("Pipfile", "Pipfile.lock", "pyproject.toml"),
}
UV_CACHE_STEPS = ("Cache uv dependencies", "Prune uv cache")
APP = "consumer/app"


def as_text(value: gha_expr.Value) -> str:
    """Render a value the way the runner writes it into a step's env."""
    if isinstance(value, bool):
        return str(value).lower()
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return "" if value is None else str(value)


class StepRunner:
    """Run the reusable's script steps the way the runner does, with stubs.

    uv, the interpreter and Pipenv are the recording stubs of
    tests/helpers/python_pm_stubs.bash, so nothing reaches the network. The
    tooling checkout is a link to this repository.
    """

    def __init__(self, tmp_path: Path, env: dict[str, str]) -> None:
        self.workspace = tmp_path / "workspace"
        self.workspace.mkdir()
        (self.workspace / ".lgtm-ci-tooling").symlink_to(ROOT)
        temp = tmp_path / "runner-temp"
        temp.mkdir()
        stubs = tmp_path / "stubs"
        stubs.mkdir()
        self.output, self.github_env = tmp_path / "output", tmp_path / "env"
        self.github_path = tmp_path / "path"
        self.calls_prefix = str(stubs / "mock_calls")
        self.env = {
            "PATH": f"{stubs / 'bin'}:{os.environ['PATH']}",
            "HOME": str(tmp_path),
            "BATS_TEST_TMPDIR": str(stubs),
            "PYTHON_PM_FAKEPY": str(stubs / "bin/fakepython"),
            "PYTHON_PM_CALLS": self.calls_prefix,
            "RUNNER_TEMP": str(temp.resolve()),
            "GITHUB_WORKSPACE": str(self.workspace),
            "GITHUB_OUTPUT": str(self.output),
            "GITHUB_ENV": str(self.github_env),
            "GITHUB_PATH": str(self.github_path),
            "GITHUB_STEP_SUMMARY": str(tmp_path / "summary"),
            **env,
        }
        stub_lib = ROOT / "tests/helpers/python_pm_stubs.bash"
        self.shell(f'source "{stub_lib}" && python_pm_stubs', tmp_path)
        self.caches: list[str] = []

    @staticmethod
    def read(path: Path) -> str:
        """Return a runner file's text, empty when it does not exist."""
        return path.read_text(encoding="utf-8") if path.exists() else ""

    def calls(self, stub: str) -> list[str]:
        """Return the calls one stub recorded."""
        return self.read(Path(f"{self.calls_prefix}_{stub}")).splitlines()

    def shell(
        self,
        run: str,
        cwd: Path,
        env: dict[str, str] | None = None,
    ) -> subprocess.CompletedProcess[str]:
        """Run one ``run:`` body under the runner's default bash options."""
        return subprocess.run(
            ["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", run],
            cwd=cwd,
            env={**self.env, **(env or {})},
            text=True,
            capture_output=True,
            check=False,
        )

    def script(
        self,
        step: dict[str, Any],
        context: dict[str, gha_expr.Value],
        cwd: Path,
    ) -> subprocess.CompletedProcess[str]:
        """Render a step's env and run it, as the runner would."""
        for path in (self.output, self.github_env, self.github_path):
            path.write_text("", encoding="utf-8")
        env = {
            name: as_text(gha_expr.render(value, context))
            for name, value in step.get("env", {}).items()
        }
        return self.shell(step["run"], cwd, env)

    def absorb(self) -> dict[str, str]:
        """Apply GITHUB_ENV and GITHUB_PATH, and return GITHUB_OUTPUT."""
        for line in self.read(self.github_env).splitlines():
            name, _, value = line.partition("=")
            self.env[name] = value
        for line in self.read(self.github_path).splitlines():
            self.env["PATH"] = f"{line}:{self.env['PATH']}"
        lines = self.read(self.output).splitlines()
        return dict(line.split("=", 1) for line in lines if "=" in line)


class Job:
    """One run of the test job's Python window for a consumer in a subdirectory.

    ``uses:`` steps do nothing, except that every cache action is recorded
    and a cache restore reports ``cache-hit`` as WARM says.
    """

    def __init__(
        self,
        tmp_path: Path,
        layout: tuple[str, ...],
        *,
        env: dict[str, str] | None = None,
        warm: bool = False,
    ) -> None:
        self.runner = StepRunner(tmp_path, env or {})
        self.project = self.runner.workspace / APP
        (self.project / "tests").mkdir(parents=True)
        for name in layout:
            (self.project / name).write_text(f"{name}\n", encoding="utf-8")
        self.warm = warm
        self.ran: list[str] = []
        self.failed: subprocess.CompletedProcess[str] | None = None

    def run(
        self,
        manager: str,
        inputs: dict[str, gha_expr.Value] | None = None,
        github: dict[str, str] | None = None,
    ) -> dict[str, gha_expr.Value]:
        """Run the window up to the report steps, stopping at a failing step.

        GITHUB may set ``event`` and ``ref`` (a pull request by default) and
        ``python``, the matrix leg's version (3.12 by default).
        """
        github = github or {}
        workflow = load_workflow()
        given: dict[str, gha_expr.Value] = {"working-directory": APP, "coverage": True}
        context = context_for(workflow, {}, manager, {**given, **(inputs or {})})
        context = {k: v for k, v in context.items() if not k.startswith("steps.")}
        context.update(
            {
                "matrix.python-version": github.get("python", "3.12"),
                "github.event.repository.default_branch": "main",
            }
        )
        self.runner.env.update(
            {
                "GITHUB_EVENT_NAME": github.get("event", "pull_request"),
                "GITHUB_REF": github.get("ref", "refs/pull/7/merge"),
            }
        )
        for step in window(workflow):
            if step["name"] == "Parse results":
                break
            outcome = f"steps.{step.get('id')}.outcome"
            if not gha_expr.evaluate(step.get("if", "true"), context):
                context[outcome] = "skipped"
                continue
            self.ran.append(step["name"])
            outputs = self.execute(step, context)
            if self.failed is not None:
                break
            context[outcome] = "success"
            prefix = f"steps.{step.get('id')}.outputs."
            context.update({prefix + k: v for k, v in outputs.items()})
        return context

    def execute(
        self,
        step: dict[str, Any],
        context: dict[str, gha_expr.Value],
    ) -> dict[str, str]:
        """Run one script step; a ``uses:`` step only records what it would do."""
        uses = step.get("uses", "").split("@", 1)[0]
        run = step.get("run", "").strip().rstrip('"')
        if uses.startswith("actions/cache"):
            self.runner.caches.append(f"{step['name']}: {uses}")
            return {"cache-hit": "true" if self.warm else "false"}
        if step.get("env", {}).get("STEP") == "python-install":
            return {"platform": PLATFORM}
        if not run.endswith(("setup-python.sh", "run-pytest.sh", "branch-push.sh")):
            return {}
        cwd = as_text(gha_expr.render(step.get("working-directory", "."), context))
        result = self.runner.script(step, context, self.runner.workspace / cwd)
        outputs = self.runner.absorb()
        if result.returncode and step.get("continue-on-error") != "true":
            self.failed = result
        return outputs


ALL_PLUGINS = {"FAKE_MODULES": "pytest pytest_jsonreport pytest_cov"}


def failure(job: Job) -> subprocess.CompletedProcess[str]:
    """Return the step result that stopped JOB, failing the test when none did."""
    assert_that(job.failed).is_not_none()
    return cast(subprocess.CompletedProcess[str], job.failed)


def uv_verbs(job: Job) -> list[str]:
    """Return the first word of every uv call."""
    return [call.split()[0] for call in job.runner.calls("uv")]


@pytest.mark.parametrize("layout", sorted(PIPENV_LAYOUTS))
def test_pipenv_consumer_in_a_subdirectory_runs_pytest_from_its_venv(
    tmp_path: Path,
    layout: str,
) -> None:
    """Pipenv installs from Pipfile.lock and pytest runs from its venv, never uv."""
    job = Job(tmp_path, PIPENV_LAYOUTS[layout], env=ALL_PLUGINS)
    context = job.run("pipenv")
    assert_that(job.failed).is_none()
    assert_that(context["steps.run.outputs.exit-code"]).is_equal_to("0")
    assert_that(set(job.ran) & set(UV_CACHE_STEPS)).is_empty()
    assert_that(set(uv_verbs(job)) & {"sync", "run", "cache", "lock"}).is_empty()
    pip = [c for c in job.runner.calls("uv") if c.startswith("pip install")]
    assert_that(pip).is_length(1)
    assert_that(pip[0]).contains("--require-hashes", "--only-binary :all:")
    pipenv = job.runner.calls("pipenv")
    assert_that(pipenv).contains("verify")
    assert_that([c for c in pipenv if c.startswith("sync --dev")]).is_length(1)
    project = job.project.resolve()
    assert_that("\n".join(pipenv)).contains(f"env PIPFILE={project}/Pipfile ")
    pytest_args = job.runner.read(Path(f"{job.runner.calls_prefix}_venv_pytest"))
    assert_that(pytest_args).contains("tests", "--json-report", "--cov")
    assert_that(job.runner.caches).is_equal_to(
        ["Restore Pipenv or Poetry cache: actions/cache/restore"]
    )


def test_pipenv_python_version_reaches_the_interpreter_lookup(tmp_path: Path) -> None:
    """A matrix leg's version picks the uv-managed interpreter Pipenv uses."""
    job = Job(tmp_path, PIPENV_LAYOUTS["pipfile-only"], env=ALL_PLUGINS)
    job.run("pipenv", github={"python": "3.13"})
    assert_that(job.failed).is_none()
    finds = {c for c in job.runner.calls("uv") if c.startswith("python find")}
    assert_that(finds).is_equal_to(
        {"python find --system --managed-python --no-config 3.13"}
    )


@pytest.mark.parametrize(
    ("modules", "coverage", "missing"),
    [
        ("pytest", True, "pytest-json-report pytest-cov"),
        ("pytest pytest_jsonreport", True, "pytest-cov"),
        ("pytest_jsonreport", False, "pytest"),
    ],
)
def test_pipenv_missing_locked_plugin_fails_naming_it(
    tmp_path: Path,
    modules: str,
    coverage: bool,
    missing: str,
) -> None:
    """A plugin missing from Pipfile.lock fails Setup pytest; nothing installs it."""
    job = Job(tmp_path, PIPENV_LAYOUTS["dual-lock"], env={"FAKE_MODULES": modules})
    job.run("pipenv", {"coverage": coverage})
    failed = failure(job)
    assert_that(job.ran[-1]).is_equal_to("Setup pytest")
    assert_that(failed.stderr).contains(
        f"Missing from the pipenv environment: {missing}."
    )
    assert_that(uv_verbs(job)).does_not_contain("run")
    (
        assert_that(job.runner.calls("uv"))
        .does_not_contain("pip install pytest pytest-json-report")
        .does_not_contain("pip install pytest-cov")
    )


def test_pipenv_test_failure_reaches_the_exit_code_output(tmp_path: Path) -> None:
    """A failing suite keeps going to the report steps with its exit code."""
    env = {**ALL_PLUGINS, "MOCK_PYTEST_EXIT": "1"}
    job = Job(tmp_path, PIPENV_LAYOUTS["pipfile-only"], env=env)
    context = job.run("pipenv")
    assert_that(job.failed).is_none()
    assert_that(context["steps.run.outputs.exit-code"]).is_equal_to("1")


SAVE = "Save Pipenv or Poetry cache: actions/cache/save"
RESTORE = "Restore Pipenv or Poetry cache: actions/cache/restore"
PUSH = {"event": "push", "ref": "refs/heads/main"}


# cache-mode, the event, whether the restore hits, and the cache actions run.
CACHE_CASES = {
    "cold-push": ("read-write", PUSH, False, [RESTORE, SAVE]),
    "warm-push": ("read-write", PUSH, True, [RESTORE]),
    "pull-request": ("read-write", {}, False, [RESTORE]),
    "other-branch": (
        "read-write",
        {"event": "push", "ref": "refs/heads/topic"},
        False,
        [RESTORE],
    ),
    "restore-only": ("restore-only", PUSH, False, [RESTORE]),
    "off": ("off", PUSH, False, []),
}


@pytest.mark.parametrize("case", sorted(CACHE_CASES))
@pytest.mark.parametrize("layout", ["pipfile-only", "dual-lock"])
def test_pipenv_cache_saves_only_new_default_branch_entries(
    tmp_path: Path,
    layout: str,
    case: str,
) -> None:
    """Only a cold push to the default branch saves; no mode touches the uv cache."""
    cache_mode, github, warm, expected = CACHE_CASES[case]
    job = Job(tmp_path, PIPENV_LAYOUTS[layout], env=ALL_PLUGINS, warm=warm)
    context = job.run("pipenv", {"cache-mode": cache_mode}, github)
    assert_that(job.failed).is_none()
    assert_that(job.runner.caches).is_equal_to(expected)
    assert_that(set(job.ran) & set(UV_CACHE_STEPS)).is_empty()
    assert_that(uv_verbs(job)).does_not_contain("cache")
    if cache_mode == "off":
        assert_that(context).does_not_contain_key("steps.pm-cache.outputs.key")
        return
    key = str(context["steps.pm-cache.outputs.key"])
    assert_that(key).starts_with(f"pipenv-v1-{PLATFORM}-")
    assert_that(key).contains("-3.12.9-")
    cache = Path(job.runner.env["RUNNER_TEMP"]) / "lgtm-ci-pipenv-cache"
    assert_that(context["steps.pm-cache.outputs.path"]).is_equal_to(str(cache))


def test_pipenv_without_a_lockfile_skips_the_cache_and_fails_the_install(
    tmp_path: Path,
) -> None:
    """A Pipfile without Pipfile.lock writes no cache key and fails closed."""
    job = Job(tmp_path, ("Pipfile", "pyproject.toml", "uv.lock"), env=ALL_PLUGINS)
    job.run("pipenv", github=PUSH)
    failed = failure(job)
    assert_that(job.runner.caches).is_empty()
    assert_that(job.ran[-1]).is_equal_to("Install Pipenv or Poetry dependencies")
    assert_that(failed.stderr).contains("missing Pipfile.lock", "pyproject.toml")


@pytest.mark.parametrize("target", ["", "pip", "pipenv"])
def test_pipenv_cache_symlink_fails_before_the_restore(
    tmp_path: Path,
    target: str,
) -> None:
    """A planted link at the cache directory or inside it fails before any restore."""
    job = Job(tmp_path, PIPENV_LAYOUTS["pipfile-only"], env=ALL_PLUGINS)
    cache = Path(job.runner.env["RUNNER_TEMP"]) / "lgtm-ci-pipenv-cache"
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    link = cache / target if target else cache
    link.parent.mkdir(parents=True, exist_ok=True)
    link.symlink_to(elsewhere)
    job.run("pipenv", github=PUSH)
    failed = failure(job)
    assert_that(job.ran[-1]).is_equal_to("Resolve Pipenv or Poetry cache key")
    assert_that(failed.stderr).contains("Untrusted Pipenv cache")
    assert_that(job.runner.caches).is_empty()
    assert_that(job.runner.calls("pipenv")).is_empty()
    assert_that(list(elsewhere.iterdir())).is_empty()


def test_uv_consumer_still_syncs_caches_and_prunes(tmp_path: Path) -> None:
    """The default manager keeps uv sync, uv run, the uv cache and its prune."""
    job = Job(tmp_path, PIPENV_LAYOUTS["dual-lock"])
    context = job.run("uv", {"coverage": False})
    assert_that(job.failed).is_none()
    assert_that(context["steps.run.outputs.exit-code"]).is_equal_to("0")
    assert_that(job.ran).contains(*UV_CACHE_STEPS)
    assert_that(job.ran).does_not_contain("Resolve Pipenv or Poetry cache key")
    assert_that(job.runner.calls("uv")).contains("sync --frozen", "cache prune --ci")
    assert_that(job.runner.calls("pipenv")).is_empty()
    assert_that(job.runner.caches).is_equal_to(["Cache uv dependencies: actions/cache"])


UV_SPY = """#!/usr/bin/env bash
echo "$1 ${PYTHON_VERSION-unset} ${PYTHON_PACKAGE_MANAGER-unset}" >>"$UV_SPY_LOG"
exec "$UV_SPY_REAL" "$@"
"""


def test_uv_steps_keep_the_inherited_environment(tmp_path: Path) -> None:
    """uv deps and pytest see the job's PYTHON_VERSION and no selector.

    A uv caller whose requirements read ``${PYTHON_VERSION}`` keeps its
    patch-level value, and consumer pytest code never sees the selector.
    """
    log = tmp_path / "uv-env"
    job = Job(tmp_path, PIPENV_LAYOUTS["dual-lock"], env={"PYTHON_VERSION": "3.12.16"})
    spy = tmp_path / "spy"
    spy.mkdir()
    (spy / "uv").write_text(UV_SPY, encoding="utf-8")
    (spy / "uv").chmod(0o755)
    stubs = Path(job.runner.env["PYTHON_PM_FAKEPY"]).parent
    job.runner.env.update(
        {
            "PATH": f"{spy}:{job.runner.env['PATH']}",
            "UV_SPY_LOG": str(log),
            "UV_SPY_REAL": str(stubs / "uv"),
        }
    )
    job.run("uv", {"coverage": False})
    assert_that(job.failed).is_none()
    seen = {
        line
        for line in log.read_text(encoding="utf-8").splitlines()
        if line.split()[0] in {"sync", "run"}
    }
    assert_that(seen).is_equal_to({"sync 3.12.16 unset", "run 3.12.16 unset"})

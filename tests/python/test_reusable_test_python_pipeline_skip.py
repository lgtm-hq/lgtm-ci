# SPDX-License-Identifier: MIT
"""``pipeline-skip`` guarantees of the current ``reusable-test-python.yml`` (#2088).

``proof-python-skip.yml`` runs an old, pinned copy of the workflow. These tests
hold the same guarantees against the workflow in this checkout: its jobs run step
by step in ``workflow_run``, from the matrix to the required check. What the report
says is tested in ``test_report_workflows.py``. None of this shows how GitHub itself
names a check or handles an event.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

import publisher_run as base
import pytest
import report_scenes as scenes
from assertpy import assert_that
from workflow_run import Done, Scene, Stand

WORKFLOW = "reusable-test-python.yml"
JOB_NAME = "Required Python Tests"
# Every job that must conclude for the required checks to be reported.
CHECK_JOBS = ("validate-inputs", "prepare", "test", "aggregate", "aggregate-gate")
MATRIX = "Generate Python matrix"
VERIFY = "Verify harden-runner agent"
RECHECK = "Recheck harden-runner agent"
HARDENING = {"Harden runner", VERIFY, RECHECK}
PRESET = "Fail on unknown egress-preset"
SKIP = "Pipeline skip"
RUN = "Run pytest"
JUDGE = "Fail on a red test run"
RECORD, REPORT = "Write test record", "Report on all test jobs"
GATE = "Fail if validation or collection did not succeed"
FULL_ROUTE = ("Checkout repository", "Install dependencies", RUN, RECORD, JUDGE)
COUNTS = ("tests-passed", "tests-failed", "tests-total", "coverage-percent")
# Steps whose failure must fail their job.
VERDICT_STEP = re.compile(rf"(Fail|Validate|Stop|{MATRIX})\b")
OUTPUT_READ = re.compile(r"\b(steps|needs|jobs)\.([\w-]+)\.(?:outputs\.([\w-]+))?")
REAL = Stand(real=True)
#: A step that claims a green run, whatever happened.
CLAIM = Stand(outputs={"passed": "true", "result": "all green"})
GREEN, RED = ("success", "true"), ("failure", "false")
each_version_shape = pytest.mark.parametrize(
    ("inputs", "versions"),
    [
        ({}, ["3.12"]),
        ({"python_versions": "3.12,3.13"}, ["3.12", "3.13"]),
        ({"python_versions": ""}, ["3.12"]),
        ({"python_versions": " , , "}, ["3.12"]),
    ],
    ids=["single", "matrix", "empty", "commas"],
)


def begin(
    root: Path,
    *,
    event: str = "pull_request",
    draft: bool = False,
    **inputs: Any,
) -> Scene:
    """Start a call with ``pipeline-skip`` on and run the jobs before the tests.

    Args:
        root: A folder for this run.
        event: Event that started the caller.
        draft: Whether the pull request is a draft.
        **inputs: Caller inputs, with ``_`` for ``-``; None leaves one out.

    Returns:
        The run, with its matrix made by the workflow's own step.
    """
    given = {"pipeline_skip": True, "job_name": JOB_NAME} | inputs
    given = {name: item for name, item in given.items() if item is not None}
    known = {name.replace("-", "_") for name in base.call_inputs(WORKFLOW)}
    assert_that(set(given) - known).is_empty()
    scene = Scene(root, WORKFLOW, **given)
    is_draft = draft if event == "pull_request" else None
    scene.context |= {
        "github.event_name": event,
        "github.event.pull_request.draft": is_draft,
    }
    if scene.job("validate-inputs"):
        scene.context["needs.validate-inputs.outputs.package-manager"] = "uv"
    scene.job("prepare", {MATRIX: REAL})
    return scene


def versions_of(scene: Scene) -> list[str]:
    """Return the version of each test leg."""
    matrix = json.loads(scene.context["needs.prepare.outputs.matrix"])
    return [leg["python-version"] for leg in matrix["include"]]


def run_job(scene: Scene, name: str, stands: dict[str, Stand] | None = None) -> Done:
    """Run a job that must not be skipped; pytest passes unless ``stands`` says so."""
    if name == "test":
        passed = scenes.ran(scenes.LANGUAGES["python"], "passed")
        stands = {RUN: passed} | (stands or {})
    done = scene.job(name, stands, python_version=versions_of(scene)[0])
    if done is None:
        raise AssertionError(f"{name} was skipped")
    return done


def conclude(scene: Scene, report: Stand | None = None) -> tuple[str, str]:
    """Run the jobs after the tests and return what the caller sees.

    Args:
        scene: The run so far.
        report: What the report step does; None runs the workflow's own.

    Returns:
        The result of the required check and the workflow's ``passed`` output.
    """
    run_job(scene, "aggregate", {REPORT: report} if report else None)
    gate = run_job(scene, "aggregate-gate", {GATE: REAL})
    context = {
        "jobs.aggregate-gate.result": gate.result,
        "jobs.aggregate-gate.outputs.passed": gate.outputs["passed"],
    }
    return gate.result, base.string(base.render(exports()["passed"], context))


def exports() -> dict[str, str]:
    """Return the expression of each output of the workflow."""
    outputs = base.load(WORKFLOW)[True]["workflow_call"]["outputs"]
    return {name: spec["value"] for name, spec in outputs.items()}


def ran(done: Done) -> set[str]:
    """Return the steps that were not skipped."""
    return {name for name, outcome in done.steps.items() if outcome != "skipped"}


@each_version_shape
def test_skip_keeps_every_required_check(
    tmp_path: Path,
    inputs: dict[str, Any],
    versions: list[str],
) -> None:
    """A skipped call still runs each named check, one test leg per version."""
    scene = begin(tmp_path, python_version="3.12", **inputs)
    assert_that(versions_of(scene)).is_equal_to(versions)
    job = base.load(WORKFLOW)["jobs"]["test"]
    assert_that(job["strategy"]["matrix"]).is_equal_to(
        "${{ fromJson(needs.prepare.outputs.matrix) }}",
    )
    assert_that(base.render(job["name"], scene.context)).is_equal_to(JOB_NAME)
    gate = base.load(WORKFLOW)["jobs"]["aggregate-gate"]
    assert_that(gate["name"]).is_equal_to("Aggregate Python Results")

    leg = run_job(scene, "test")
    assert_that((leg.result, leg.outputs["passed"])).is_equal_to(GREEN)
    assert_that(conclude(scene)).is_equal_to(GREEN)


@pytest.mark.parametrize("hardening", ["success", "failure", "cancelled"])
@pytest.mark.parametrize("job", ["test", "aggregate"])
def test_skip_runs_only_the_lightweight_step(
    tmp_path: Path,
    job: str,
    hardening: str,
) -> None:
    """No other step runs on a skip, not even an ``always()`` step after a failure."""
    scene = begin(tmp_path)
    for name in ("GIT_DEPS_TOKEN", "LGTM_CI_TOOLING_APP_CLIENT_ID"):
        scene.context[f"secrets.{name}"] = "given"
    scene.context["needs.test.result"] = "success"
    done = run_job(scene, job, {VERIFY: Stand(hardening)})
    green = hardening == "success"
    expected = {SKIP} if job == "test" and green else set()
    assert_that(ran(done) - HARDENING).is_equal_to(expected)
    assert_that(done.result).is_equal_to(hardening)
    assert_that(done.outputs["passed"]).is_equal_to(str(green).lower())


@each_version_shape
@pytest.mark.parametrize(
    ("event", "skip"),
    [("push", True), ("merge_group", True), ("pull_request", None)],
    ids=["push", "merge_group", "not-asked"],
)
def test_everything_else_runs_in_full(
    tmp_path: Path,
    event: str,
    skip: bool | None,
    inputs: dict[str, Any],
    versions: list[str],
) -> None:
    """Only a pull request whose caller asks for it may skip."""
    given: dict[str, Any] = inputs | {"python_version": "3.12", "pipeline_skip": skip}
    scene = begin(tmp_path, event=event, **given)
    assert_that(versions_of(scene)).is_equal_to(versions)
    for version in versions:
        passed = scenes.ran(scenes.LANGUAGES["python"], "passed")
        leg = scene.job("test", {RUN: passed}, python_version=version)
        steps = ran(leg) if leg else set()
        assert_that(steps).contains(*FULL_ROUTE)
        assert_that(SKIP in steps).is_false()
    # The collecting job reads the records these legs left, one per version.
    assert_that(conclude(scene)).is_equal_to(GREEN)


@pytest.mark.parametrize("result", ["failure", "cancelled", "skipped"])
@pytest.mark.parametrize("upstream", ["prepare", "test"])
@pytest.mark.parametrize("event", ["pull_request", "push", "merge_group"])
def test_unsuccessful_job_fails_the_required_check(
    tmp_path: Path,
    event: str,
    upstream: str,
    result: str,
) -> None:
    """A failed or cancelled job fails the gate, even if the report claims green."""
    scene = begin(tmp_path, event=event)
    scene.context[f"needs.{upstream}.result"] = result
    # Without a finished prepare job the skip decision may be missing.
    if upstream == "prepare":
        scene.context["needs.test.result"] = "skipped"
        scene.context["needs.prepare.outputs.pipeline-skip"] = None
    assert_that(conclude(scene, CLAIM)).is_equal_to(RED)


@pytest.mark.parametrize("ending", ["failure", "cancelled"])
@pytest.mark.parametrize("event", ["pull_request", "push"])
def test_unsuccessful_leg_never_reports_passed(
    tmp_path: Path,
    event: str,
    ending: str,
) -> None:
    """A leg that ends red reports no pass, even after pytest succeeded."""
    leg = run_job(begin(tmp_path, event=event), "test", {RECHECK: Stand(ending)})
    assert_that((leg.result, leg.outputs["passed"])).is_equal_to((ending, "false"))


@pytest.mark.parametrize(
    "verdict",
    [
        Stand("failure"),
        Stand("failure", CLAIM.outputs),
        Stand(outputs={"passed": "false"}),
        Stand(outputs={"passed": ""}),
        Stand(),
    ],
    ids=["failed", "failed-with-a-claim", "red", "empty", "missing"],
)
@pytest.mark.parametrize("job", ["test", "aggregate"])
def test_only_a_green_verdict_passes(tmp_path: Path, job: str, verdict: Stand) -> None:
    """A record or report step that fails or says nothing cannot end green."""
    scene = begin(tmp_path, event="push")
    leg = run_job(scene, "test", {RECORD: verdict} if job == "test" else None)
    if job == "test":
        assert_that((leg.result, leg.outputs["passed"])).is_equal_to(RED)
    else:
        assert_that(leg.result).is_equal_to("success")
        assert_that(conclude(scene, verdict)).is_equal_to(RED)


@pytest.mark.parametrize(
    ("body", "seen"),
    [("assert True", GREEN), ("assert False", RED)],
    ids=["passing", "failing"],
)
def test_real_pytest_decides_the_required_check(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    body: str,
    seen: tuple[str, str],
) -> None:
    """The exit code of a real pytest run reaches the leg, the report and the gate.

    The stand-in for uv starts the installed pytest. In place of the JSON plugin,
    which is not installed here, it leaves the report of a green run: a failing
    test is red by its exit code alone.
    """
    report = scenes.RUNNERS / "pytest/passed/pytest-report.json"
    uv = tmp_path / "bin/uv"
    uv.parent.mkdir()
    uv.write_text(
        f"#!{sys.executable}\n"
        "import shutil, subprocess, sys\n"
        "assert sys.argv[1:4] == ['run', '--frozen', 'pytest']\n"
        f"shutil.copy({str(report)!r}, 'pytest-results.json')\n"
        "args = [a for a in sys.argv[4:] if not a.startswith('--json-report')]\n"
        "sys.exit(subprocess.call([sys.executable, '-m', 'pytest', *args]))\n",
        encoding="utf-8",
    )
    uv.chmod(0o755)
    # The engine puts the folder of the interpreter first, which may hold a uv.
    uv.with_name("python3").symlink_to(sys.executable)
    monkeypatch.setattr(sys, "executable", str(uv.with_name("python3")))
    monkeypatch.setenv("PYTEST_DISABLE_PLUGIN_AUTOLOAD", "1")

    def lay(workspace: Path) -> None:
        """Check out a project with one test."""
        (workspace / "test_one.py").write_text(f"def test_one():\n    {body}\n")

    scene = begin(tmp_path / "run", event="push", test_path="test_one.py")
    leg = run_job(scene, "test", {"Checkout repository": Stand(does=lay), RUN: REAL})
    assert_that(leg.log).contains("1 passed" if seen == GREEN else "1 failed")
    assert_that(leg.steps[RUN]).is_equal_to(seen[0])
    assert_that(leg.steps[JUDGE]).is_equal_to(seen[0])
    assert_that((leg.result, leg.outputs["passed"])).is_equal_to(seen)
    assert_that(conclude(scene)).is_equal_to(seen)


def test_a_tolerated_test_run_is_always_judged() -> None:
    """``Run pytest`` may fail without ending the job only because of the judge.

    That step comes later, runs ``always()``, and its condition reads no outcome of
    a step whose failure is tolerated, so nothing pytest does can switch it off.
    """
    steps = base.load(WORKFLOW)["jobs"]["test"]["steps"]
    names = [step.get("name") for step in steps]
    judge = steps[names.index(JUDGE)]
    assert_that(names.index(JUDGE)).is_greater_than(names.index(RUN))
    assert_that(judge["if"]).starts_with("always() && ")
    strict = {step.get("id") for step in steps if not step.get("continue-on-error")}
    read = {
        name for scope, name, _ in OUTPUT_READ.findall(judge["if"]) if scope == "steps"
    }
    assert_that(read - strict).is_empty()


def test_no_verdict_failure_is_tolerated() -> None:
    """``continue-on-error`` would turn a failed verdict into a green check."""
    verdicts: list[dict[str, Any]] = []
    for name in CHECK_JOBS:
        job = base.load(WORKFLOW)["jobs"][name]
        steps = [
            step
            for step in job["steps"]
            if name == "aggregate-gate"
            or step.get("name") in HARDENING
            or VERDICT_STEP.match(str(step.get("name")))
        ]
        assert_that(steps).described_as(name).is_not_empty()
        judges = [step for step in steps if step.get("name") == JUDGE]
        assert_that(judges).is_length(int(name in ("test", "aggregate")))
        verdicts += [job, *steps]
    tolerated = [item["name"] for item in verdicts if item.get("continue-on-error")]
    assert_that(tolerated).is_empty()


def test_verdicts_read_existing_outputs() -> None:
    """A renamed step, job or output must not leave a verdict reading nothing."""
    jobs = base.load(WORKFLOW)["jobs"]
    readers: dict[str, dict[str, Any]] = {name: jobs[name] for name in CHECK_JOBS}
    readers["workflow"] = exports()
    missing = []
    for reader, body in readers.items():
        ids = {step.get("id") for step in body.get("steps", [])}
        needs = body.get("needs", [])
        needed = {needs} if isinstance(needs, str) else set(needs)
        for scope, name, output in OUTPUT_READ.findall(json.dumps(body)):
            known = {"steps": ids, "needs": needed, "jobs": set(jobs)}[scope]
            outputs = jobs.get(name, {}).get("outputs", {})
            if name not in known or (
                scope != "steps" and output and output not in outputs
            ):
                missing.append(f"{reader}: {scope}.{name}.{output}")
    assert_that(missing).is_empty()


def test_draft_runs_nothing_and_exports_nothing(tmp_path: Path) -> None:
    """A draft skips every job, so no output may claim a pass or a count."""
    scene = begin(tmp_path, draft=True)
    for name in CHECK_JOBS:
        assert_that(scene.job(name)).described_as(name).is_none()
    context = {f"jobs.{name}.result": "skipped" for name in CHECK_JOBS}
    for name in ("passed", *COUNTS):
        exported = base.string(base.render(exports()[name], context))
        assert_that(exported).described_as(name).is_equal_to("")


@pytest.mark.parametrize("skip", [True, False], ids=["skip", "full"])
def test_draft_override_starts_every_check(tmp_path: Path, skip: bool) -> None:
    """``draft-pr-skip: false`` starts the checks and leaves the skip decision."""
    scene = begin(tmp_path, draft=True, draft_pr_skip=False, pipeline_skip=skip)
    steps = ran(run_job(scene, "test"))
    assert_that(SKIP in steps).is_equal_to(skip)
    assert_that(RUN in steps).is_equal_to(not skip)
    assert_that(conclude(scene)).is_equal_to(GREEN)


@pytest.mark.parametrize("job", ["prepare", "test", "aggregate"])
def test_skip_still_rejects_an_unknown_egress_preset(tmp_path: Path, job: str) -> None:
    """The preset check runs on a skip, names the preset and ends the job red."""
    known = run_job(begin(tmp_path / "known"), job)
    assert_that(known.steps[PRESET]).is_equal_to("skipped")
    scene = begin(tmp_path / "unknown", egress_preset="no-such-preset")
    done = run_job(scene, job, {PRESET: REAL})
    assert_that(done.result).is_equal_to("failure")
    assert_that(done.log).contains("no-such-preset")
    assert_that(done.outputs.get("passed", "false")).is_equal_to("false")

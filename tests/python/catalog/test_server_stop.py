# SPDX-License-Identifier: MIT
"""Tests for the step that stops a run on GitHub Enterprise Server (#2102).

The generated steps are run as the runner would run them, with made-up server
addresses, and each workflow marked ``no`` is walked as a server would start
it: nothing but the stop and the gates behind required checks may run.
"""

# pytest injects fixtures by parameter name; the shadowing is the mechanism.
# pylint: disable=redefined-outer-name
from __future__ import annotations

import os
import re
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import yaml
from assertpy import assert_that
from gha_expr import Value, evaluate
from governance_helpers import PROJECT_ROOT  # pylint: disable=import-error

SERVER = "https://github.example.test"
ENTRIES = yaml.safe_load(
    (PROJECT_ROOT / "catalog/catalog.yml").read_text(encoding="utf-8"),
)["entries"]
STOPPED = {e["id"] for e in ENTRIES if e["platforms"]["enterprise-server"] == "no"}
WORKFLOWS = sorted(name for name in STOPPED if name.startswith("reusable-"))
ACTIONS = sorted(STOPPED - set(WORKFLOWS))
# Without one of these an `if:` implies success() and never follows a failure.
STATUS = re.compile(r"\b(always|cancelled|failure)\(\)")
STEP = ["# lgtm-ci-server-stop:begin", "- run: stop", "# lgtm-ci-server-stop:end"]
JOBS = "jobs:\n  a:\n    steps:\n      # why\n      - run: work\n  b:\n    needs: a\n"
MADE_UP = f"{JOBS}    steps:\n      - run: more\n"


@pytest.fixture(scope="session")
def server_stop(load_script: Callable[[str], ModuleType]) -> ModuleType:
    """Load ``server_stop.py`` once per session."""
    return load_script("scripts/ci/catalog/server_stop.py")


def source(name: str) -> Path:
    """Return the file of a catalog entry."""
    is_workflow = name.startswith("reusable-")
    file = f"workflows/{name}.yml" if is_workflow else f"actions/{name}/action.yml"
    path: Path = PROJECT_ROOT / ".github" / file
    return path


def document(name: str) -> dict[str, Any]:
    """Return the parsed file of a catalog entry, with a plain ``on`` key."""
    parsed: dict[Any, Any] = yaml.safe_load(source(name).read_text(encoding="utf-8"))
    return {"on" if key is True else key: value for key, value in parsed.items()}


def run_step(name: str, address: str | None) -> subprocess.CompletedProcess[str]:
    """Run the first step of an entry as the runner does, on one address."""
    parsed = document(name)
    owner = parsed["runs"] if "runs" in parsed else next(iter(parsed["jobs"].values()))
    step = owner["steps"][0]
    env = {"PATH": os.environ["PATH"], **step["env"]}
    env["GITHUB_ACTION_PATH"] = str(source(name).parent)
    if address is not None:
        env["GITHUB_SERVER_URL"] = address
    return subprocess.run(
        ["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", step["run"]],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.parametrize("name", ["reusable-build-python-dist", "attest-build"])
@pytest.mark.parametrize(
    "address",
    [
        "https://github.com",
        "https://github.com/",
        "https://octo-example.ghe.com",
        "",
        None,
    ],
)
def test_github_com_and_enterprise_cloud_pass(name: str, address: str | None) -> None:
    """The step is silent and green, also when the address is empty or unset."""
    result = run_step(name=name, address=address)
    assert_that(result.stdout + result.stderr).is_empty()
    assert_that(result.returncode).is_equal_to(0)


@pytest.mark.parametrize("name", ["reusable-build-python-dist", "attest-build"])
@pytest.mark.parametrize(
    "address",
    [
        SERVER,
        "http://github.example.test:8443",
        "https://github.com.example.test",
        "https://notghe.com",
        "https://octo-example.ghe.com.example.test",
        "made up",
    ],
)
def test_a_server_gets_one_message_and_a_red_result(name: str, address: str) -> None:
    """The message names the gap, the versions and the source, not the address."""
    result = run_step(name=name, address=address)
    assert_that(result.returncode).is_equal_to(1)
    assert_that(result.stderr).is_empty()
    assert_that(result.stdout.splitlines()).is_length(1)
    assert_that(result.stdout).starts_with(
        "::error title=Not available on GitHub Enterprise Server::This ",
    ).contains(
        "artifact attestations, which no server version up to 3.23 has",
        "https://github.com/actions/attest#readme",
        "docs/catalog.md",
    ).does_not_contain(
        address
    )


def test_the_message_names_the_first_server_version(
    server_stop: ModuleType,
    tmp_path: Path,
) -> None:
    """A gap that a newer server closed says from which version on."""
    for path in ("catalog/enterprise-server-gaps.yml", ".github/actions/attest-build"):
        target = tmp_path / path
        target.parent.mkdir(parents=True, exist_ok=True)
        copy = shutil.copytree if (PROJECT_ROOT / path).is_dir() else shutil.copy
        copy(PROJECT_ROOT / path, target)
    gaps = tmp_path / "catalog/enterprise-server-gaps.yml"
    text = gaps.read_text(encoding="utf-8")
    gaps.write_text(text.replace("since: none", 'since: "3.99"'), encoding="utf-8")
    entry = next(e for e in ENTRIES if e["id"] == "attest-build")
    message = server_stop.messages(repo_root=tmp_path, entries=[entry])["attest-build"]
    assert_that(message).contains(
        "artifact attestations, which exists from server version 3.99 on",
    )


def test_only_entries_marked_no_have_the_step() -> None:
    """Every ``no`` entry has it and nothing else in the tree does."""
    paths = [
        *(PROJECT_ROOT / ".github/workflows").glob("*.y*ml"),
        *(PROJECT_ROOT / ".github/actions").rglob("action.y*ml"),
        *(PROJECT_ROOT / "examples").rglob("*.y*ml"),
    ]
    having = {
        path
        for path in paths
        if "Stop on GitHub Enterprise Server" in path.read_text(encoding="utf-8")
    }
    assert_that(having).is_equal_to({source(name) for name in STOPPED})
    assert_that(WORKFLOWS).is_not_empty()
    assert_that(ACTIONS).is_not_empty()


def leftovers(steps: list[dict[str, Any]], context: dict[str, Value]) -> list[str]:
    """Return the steps that run although the first one stopped the job."""
    ids = [step["id"] for step in steps if "id" in step]
    outcomes = {f"steps.{name}.outcome": "skipped" for name in ids}
    after = {**context, **outcomes, "job.status": "failure"}
    after["steps.server-stop.outcome"] = "failure"
    return [
        str(step.get("name", step.get("uses")))
        for step in steps[1:]
        if STATUS.search(str(step.get("if"))) and evaluate(str(step["if"]), after)
    ]


def fails_by_itself(steps: list[dict[str, Any]], context: dict[str, Value]) -> bool:
    """Return whether a gate behind a required check fails: a job before it did."""
    gates = [step for step in steps if str(step.get("name")).startswith("Fail if ")]
    return any(evaluate(str(step.get("if", "success()")), context) for step in gates)


def inputs_of(workflow: dict[str, Any], everything: bool) -> dict[str, Value]:
    """Return the inputs at their defaults, or with every switch turned on."""
    context: dict[str, Value] = {}
    for name, spec in workflow["on"]["workflow_call"]["inputs"].items():
        value = spec.get("default", "")
        if spec["type"] == "boolean":
            value = value or everything
        elif spec["type"] == "number":
            value = float(value or 0)
        context[f"inputs.{name}"] = value
    context["inputs.health-check-cmd"] = context["inputs.smoke-test"] = "made-up"
    return context


def walk(name: str, event: str, everything: bool) -> tuple[set[str], list[str]]:
    """Start a workflow on a server; return its red jobs and what else ran."""
    workflow = document(name)
    context: dict[str, Value] = {
        "github.server_url": SERVER,
        "github.event_name": event,
        "github.event.pull_request.head.repo.fork": False,
        "github.event.pull_request.draft": False,
        "runner.os": "Linux",
    }
    context.update(inputs_of(workflow, everything))
    red: set[str] = set()
    problems = []
    for job_id, job in workflow["jobs"].items():
        needs = job.get("needs") or []
        needs = [needs] if isinstance(needs, str) else needs
        status = "failure" if needs else "success"
        condition = str(job.get("if", "success()"))
        if not evaluate(condition, {**context, "job.status": status}):
            context[f"needs.{job_id}.result"] = "skipped"
            continue
        context[f"needs.{job_id}.result"] = "failure"
        red.add(job_id)
        steps = job.get("steps") or []
        if needs and not fails_by_itself(steps, context):
            problems.append(f"{job_id} starts after the stop and does not fail")
        elif not needs and steps[0].get("id") != "server-stop":
            problems.append(f"{job_id} starts without the stop")
        elif not needs:
            problems += [f"{job_id}: {step}" for step in leftovers(steps, context)]
    return red, problems


@pytest.mark.parametrize("everything", [False, True], ids=["defaults", "all-on"])
@pytest.mark.parametrize("event", ["pull_request", "push"])
@pytest.mark.parametrize("name", WORKFLOWS)
def test_nothing_but_the_stop_runs(name: str, event: str, everything: bool) -> None:
    """The first jobs stop, required checks are red, no report job starts."""
    red, problems = walk(name=name, event=event, everything=everything)
    assert_that(red).is_not_empty()
    assert_that(problems).is_empty()


@pytest.mark.parametrize("name", ACTIONS)
def test_nothing_in_an_action_runs_after_the_stop(name: str) -> None:
    """The first step of the action stops it, ``always()`` steps included."""
    steps = document(name)["runs"]["steps"]
    assert_that(steps[0]["id"]).is_equal_to("server-stop")
    assert_that(leftovers(steps=steps, context={})).is_empty()


@pytest.mark.parametrize(
    ("job", "expected"),
    [
        ({"steps": [{"run": "work"}]}, True),
        ({"steps": [{"run": "work"}], "needs": "a"}, False),
        ({"steps": [{"run": "work"}], "needs": ["a"], "if": "always()"}, False),
        ({"uses": "./made-up.yml"}, False),
    ],
)
def test_which_jobs_stop(
    server_stop: ModuleType,
    job: dict[str, Any],
    expected: bool,
) -> None:
    """A job with steps that waits for no other stops."""
    assert_that(server_stop.starts_first(job)).is_equal_to(expected)


def test_the_step_is_written_replaced_and_removed(server_stop: ModuleType) -> None:
    """Only the job that starts gets it; a second run changes nothing."""
    written = server_stop.rewrite(text=MADE_UP, step=STEP)
    first, second = yaml.safe_load(written)["jobs"].values()
    assert_that(first["steps"]).is_equal_to([{"run": "stop"}, {"run": "work"}])
    assert_that(second["steps"]).is_equal_to([{"run": "more"}])
    assert_that(server_stop.rewrite(text=written, step=STEP)).is_equal_to(written)
    assert_that(server_stop.rewrite(text=written, step=[])).is_equal_to(MADE_UP)


def test_a_marker_in_another_place_is_an_error(server_stop: ModuleType) -> None:
    """A stop that is not the first step would come too late."""
    moved = MADE_UP + "".join(f"      {line}\n" for line in STEP)
    with pytest.raises(ValueError, match="outside a job's first step"):
        server_stop.rewrite(text=moved, step=STEP)


def test_check_names_a_changed_step_and_a_new_run_repairs_it(
    server_stop: ModuleType,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """``check`` leaves the file alone; writing restores it byte for byte."""
    name = "reusable-build-python-dist"
    committed = source(name).read_text(encoding="utf-8")
    begin = committed.index("# lgtm-ci-inline:begin stop-on")
    end = committed.index("          # lgtm-ci-inline:end stop-on")
    body = [line[10:] for line in committed[begin:end].splitlines()[1:]]
    changed = committed.replace("artifact attestations", "nothing", 1)
    changed = changed.replace("attestations, which no", "nothing, which no", 1)
    copy = tmp_path / f"{name}.yml"
    copy.write_text(changed, encoding="utf-8")
    assert_that(changed).is_not_equal_to(committed)

    checked = server_stop.sync(PROJECT_ROOT, tmp_path, body, check=True)
    assert_that(checked).is_equal_to(1)
    assert_that(capsys.readouterr().err).contains(name)
    assert_that(copy.read_text(encoding="utf-8")).is_equal_to(changed)
    written = server_stop.sync(PROJECT_ROOT, tmp_path, body, check=False)
    assert_that(written).is_equal_to(0)
    assert_that(copy.read_text(encoding="utf-8")).is_equal_to(committed)

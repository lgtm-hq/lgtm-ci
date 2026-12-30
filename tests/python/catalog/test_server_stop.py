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
from gha_expr import Value, evaluate, render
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
    return run_shell(step=step, env=env)


def run_shell(
    step: dict[str, Any], env: dict[str, str]
) -> subprocess.CompletedProcess[str]:
    """Run an inline stop or failure guard with only the simulated environment."""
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
        "https://GitHub.com:443/",
        "https://octo-example.ghe.com",
        "https://Octo-Example.GHE.com:443/",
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
        "https://github.example.test/.ghe.com",
        "https://github.example.test?.ghe.com",
        "https://github.com:8443",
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


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("50%\r\nmore", "::50%25%0D%0Amore\n"),
        (None, "::This does not run on GitHub Enterprise Server.\n"),
    ],
)
def test_any_message_stays_one_annotation(
    tmp_path: Path,
    message: str | None,
    expected: str,
) -> None:
    """Line breaks are escaped, an unset text has a fallback, later jobs are told."""
    output = tmp_path / "output"
    env = {"PATH": os.environ["PATH"], "GITHUB_SERVER_URL": SERVER}
    env["GITHUB_OUTPUT"] = str(output)
    if message is not None:
        env["SERVER_LACKS"] = message
    script = PROJECT_ROOT / "scripts/ci/bootstrap/stop-on-enterprise-server.sh"
    result = subprocess.run(
        ["bash", str(script)],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert_that(result.returncode).is_equal_to(1)
    assert_that(result.stdout).ends_with(expected)
    assert_that(result.stdout.splitlines()).is_length(1)
    assert_that(output.read_text(encoding="utf-8")).is_equal_to("stopped=true\n")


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


def guard_fails(step: dict[str, Any], context: dict[str, Value]) -> bool:
    """Run the actual Bash guard with the upstream results visible to this job."""
    if step.get("continue-on-error") or step.get("shell") != "bash":
        return False
    if not evaluate(str(step.get("if", "success()")), context):
        return False
    # A leading text makes the helper write each value as the runner does.
    env = {
        key: str(render(f"={value}", context))[1:]
        for key, value in step.get("env", {}).items()
    }
    env |= {"PATH": os.environ["PATH"], "GITHUB_SERVER_URL": SERVER}
    result = run_shell(step=step, env=env)
    return result.returncode == 1 and "::error" in result.stdout + result.stderr


def fails_by_itself(steps: list[dict[str, Any]], context: dict[str, Value]) -> bool:
    """Check that the gate fails when a job before it did."""
    return any(
        guard_fails(step=step, context=context)
        for step in steps
        if str(step.get("name")).startswith("Fail if ")
    )


def stop_outputs(job_id: str, job: dict[str, Any], stopped: bool) -> dict[str, Value]:
    """Return what a job hands on from its stop step: `true`, or an empty output."""
    return {
        f"needs.{job_id}.outputs.{name}": "true" if stopped else ""
        for name, value in (job.get("outputs") or {}).items()
        if "steps.server-stop.outputs.stopped" in str(value)
    }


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


def walk(
    name: str,
    event: str,
    everything: bool,
    shards: float = 1.0,
) -> tuple[set[str], list[str]]:
    """Start a workflow on a server; return its red jobs and what else ran."""
    workflow = document(name)
    context: dict[str, Value] = {
        "github.event_name": event,
        "github.event.pull_request.head.repo.fork": False,
        "github.event.pull_request.draft": False,
        "runner.os": "Linux",
    }
    context.update(inputs_of(workflow, everything))
    context["inputs.coverage-shards"] = shards
    red: set[str] = set()
    problems = []
    for job_id, job in workflow["jobs"].items():
        needs = job.get("needs") or []
        status = "failure" if needs else "success"
        condition = str(job.get("if", "success()"))
        if not evaluate(condition, {**context, "job.status": status}):
            context[f"needs.{job_id}.result"] = "skipped"
            continue
        steps = job.get("steps") or [{}]
        if steps[0].get("id") == "server-stop":
            failed = guard_fails(step=steps[0], context=context)
            context.update(stop_outputs(job_id, job, stopped=failed))
            problems += [f"{job_id}: {step}" for step in leftovers(steps, context)]
        else:
            failed = bool(needs) and fails_by_itself(steps, context)
        if failed and not job.get("continue-on-error"):
            context[f"needs.{job_id}.result"] = "failure"
            red.add(job_id)
        else:
            context[f"needs.{job_id}.result"] = "success"
            problems.append(f"{job_id} starts and neither stops nor fails")
    return red, problems


@pytest.mark.parametrize("everything", [False, True], ids=["defaults", "all-on"])
@pytest.mark.parametrize("event", ["pull_request", "push"])
@pytest.mark.parametrize("name", WORKFLOWS)
def test_nothing_but_the_stop_runs(name: str, event: str, everything: bool) -> None:
    """The first jobs stop, required checks are red, no report job starts."""
    red, problems = walk(name=name, event=event, everything=everything)
    assert_that(red).is_not_empty()
    assert_that(problems).is_empty()


# The job behind each documented required check (docs/contract/rulesets.md) that
# waits for another job: a ruleset counts it as passed when it is skipped.
REQUIRED = {
    "reusable-rust-test": "aggregate",
    "reusable-rust-test-run": "aggregate",
    "reusable-test-node": "aggregate-tests",
    "reusable-test-node-run": "aggregate-tests",
    "reusable-test-python": "aggregate-gate",
    "reusable-test-shell": "aggregate",
    "reusable-test-shell-run": "aggregate",
}


@pytest.mark.parametrize(("name", "job_id"), REQUIRED.items())
def test_a_required_check_is_red_and_not_skipped(name: str, job_id: str) -> None:
    """The fan-in job runs and fails, with four coverage shards too."""
    red, problems = walk(name=name, event="push", everything=True, shards=4.0)
    assert_that(red).contains(job_id)
    assert_that(problems).is_empty()


def test_every_fan_in_job_is_known() -> None:
    """A new always() job that others may require is added to REQUIRED."""
    fan_in = {
        name: job_id
        for name in WORKFLOWS
        for job_id, job in document(name)["jobs"].items()
        if job_id.startswith("aggregate") and "always()" in str(job.get("if"))
        if job_id != "aggregate" or name != "reusable-test-python"
    }
    assert_that(fan_in).is_equal_to(REQUIRED)


@pytest.mark.parametrize("name", WORKFLOWS)
def test_only_the_stop_itself_holds_a_later_job_back(name: str) -> None:
    """No job compares the address again, so none can disagree with the script."""
    jobs = document(name)["jobs"]
    conditions = [str(job.get("if")) for job in jobs.values()]
    assert_that([text for text in conditions if "server_url" in text]).is_empty()


@pytest.mark.parametrize("shards", [1.0, 4.0])
@pytest.mark.parametrize("result", ["success", "failure", "cancelled", "skipped"])
def test_the_sharded_check_is_unchanged_without_a_stop(
    result: str,
    shards: float,
) -> None:
    """On github.com it still waits for a green shard-setup and nothing else."""
    context: dict[str, Value] = {
        "github.event_name": "push",
        "inputs.coverage": True,
        "inputs.coverage-shards": shards,
        "needs.shard-setup.result": result,
        "job.status": "success" if result == "success" else "failure",
    }
    jobs = document("reusable-test-shell")["jobs"]
    context.update(stop_outputs("shard-setup", jobs["shard-setup"], stopped=False))
    runs = evaluate(jobs["aggregate"]["if"], context)
    assert_that(runs).is_equal_to(shards > 1 and result == "success")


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
        (
            {
                "steps": [{"run": "work"}],
                "needs": "a",
                "if": "always() && (x || needs.a.outputs.server-stop == 'true')",
            },
            True,
        ),
        ({"uses": "./made-up.yml"}, False),
    ],
)
def test_which_jobs_stop(
    server_stop: ModuleType,
    job: dict[str, Any],
    expected: bool,
) -> None:
    """A job that waits for no other stops, and one that a stop starts."""
    assert_that(server_stop.stops(job)).is_equal_to(expected)


def test_the_step_is_written_replaced_and_removed(server_stop: ModuleType) -> None:
    """Only the job that starts gets it; a second run changes nothing."""
    written = server_stop.rewrite(text=MADE_UP, step=STEP)
    first, second = yaml.safe_load(written)["jobs"].values()
    assert_that(first["steps"]).is_equal_to([{"run": "stop"}, {"run": "work"}])
    assert_that(second["steps"]).is_equal_to([{"run": "more"}])
    assert_that(server_stop.rewrite(text=written, step=STEP)).is_equal_to(written)
    assert_that(server_stop.rewrite(text=written, step=[])).is_equal_to(MADE_UP)


CALL_FIRST = "jobs:\n  a:\n    uses: ./x.yml\n  b:\n    needs: a\n    steps:\n"
BROKEN = {
    "another-place": (
        MADE_UP + "".join(f"      {line}\n" for line in STEP),
        "outside a job's first step",
    ),
    "no-end": (
        MADE_UP.replace("      # why\n", f"      {STEP[0]}\n"),
        "without `# lgtm-ci-server-stop:end`",
    ),
    "end-of-the-next-step-only": (
        "jobs:\n  a:\n    steps:\n"
        + "".join(f"      {line}\n" for line in [STEP[0], "- run: a"])
        + "  b:\n    steps:\n"
        + "".join(f"      {line}\n" for line in STEP),
        "without `# lgtm-ci-server-stop:end`",
    ),
    "only-calls-start": (
        f"{CALL_FIRST}      - run: work\n",
        "give one of its first jobs steps",
    ),
    "steps-in-brackets": (
        "jobs:\n  a:\n    steps: [{run: work}]\n",
        "write each step of `a` on its own line",
    ),
}


@pytest.mark.parametrize(("text", "message"), BROKEN.values(), ids=BROKEN)
def test_what_cannot_be_written_is_an_error(
    server_stop: ModuleType,
    text: str,
    message: str,
) -> None:
    """The generator says what to do instead of passing a missing stop."""
    with pytest.raises(ValueError, match=re.escape(message)):
        server_stop.rewrite(text=text, step=STEP)


@pytest.mark.parametrize(
    "leftover",
    [
        "    if: needs.a.outputs.server-stop != 'true'\n",
        "    outputs:\n      server-stop: ${{ steps.server-stop.outputs.stopped }}\n",
        "    if: always() && steps.server-stop.outcome != 'failure'\n",
    ],
)
def test_an_entry_that_no_longer_stops_keeps_no_condition(
    server_stop: ModuleType,
    leftover: str,
) -> None:
    """Hand-written conditions on the stop are reported when the value changes."""
    text = MADE_UP.replace("    needs: a\n", f"    needs: a\n{leftover}")
    with pytest.raises(ValueError, match="remove what still names `server-stop`"):
        server_stop.rewrite(text=text, step=[])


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
    assert_that(capsys.readouterr().err).contains(
        name,
        "uv run python scripts/ci/bootstrap/sync_inline_blocks.py",
    )
    assert_that(copy.read_text(encoding="utf-8")).is_equal_to(changed)
    written = server_stop.sync(PROJECT_ROOT, tmp_path, body, check=False)
    assert_that(written).is_equal_to(0)
    assert_that(copy.read_text(encoding="utf-8")).is_equal_to(committed)


def test_a_scratch_directory_leaves_the_repository_alone(
    server_stop: ModuleType,
    tmp_path: Path,
) -> None:
    """The actions belong to the workflows' directory, not to the repository's."""
    action = tmp_path / ".github/actions/attest-build/action.yml"
    action.parent.mkdir(parents=True)
    workflows = tmp_path / ".github/workflows"
    workflows.mkdir()
    committed = source("attest-build").read_text(encoding="utf-8")
    action.write_text(committed.replace("does not run", "never runs"), encoding="utf-8")
    body = ["made up"]
    assert_that(
        server_stop.sync(PROJECT_ROOT, workflows, body, check=True)
    ).is_equal_to(1)
    assert_that(
        server_stop.sync(PROJECT_ROOT, workflows, body, check=False)
    ).is_equal_to(0)
    assert_that(action.read_text(encoding="utf-8")).is_equal_to(committed)


@pytest.mark.parametrize(
    "name", ["reusable-test-node-publish", "reusable-test-python-publish"]
)
def test_a_publisher_with_nothing_to_upload_runs_on_a_server(name: str) -> None:
    """`upload-coverage: false` reaches nothing a server lacks, so no stop."""
    steps = document(name)["jobs"]["publish"]["steps"]
    context: dict[str, Value] = {"inputs.upload-coverage": False}
    lacking = [
        step
        for step in steps
        if re.search("artifact@|publish-test-results", str(step.get("uses")))
    ]
    assert_that(lacking).is_not_empty()
    assert_that([s["name"] for s in lacking if evaluate(s["if"], context)]).is_empty()
    assert_that(STOPPED).does_not_contain(name)


@pytest.mark.parametrize("change", [{"run": "true"}, {"continue-on-error": True}])
def test_a_failure_step_name_alone_does_not_prove_a_red_check(
    change: dict[str, Any],
) -> None:
    """A broken required gate on Server must fail the simulation (#2148)."""
    job = document("reusable-test-python")["jobs"]["aggregate-gate"]
    step = job["steps"][0] | change
    context: dict[str, Value] = {
        "needs.validate-inputs.result": "failure",
        "needs.aggregate.result": "skipped",
        "job.status": "success",
    }

    assert_that(fails_by_itself([step], context)).is_false()

# SPDX-License-Identifier: MIT
"""The per-platform health job has the caller's repository checked out (#1572).

``health-check-cmd`` runs on the runner. On the single-platform path and in
the smoke test job the caller's repository is checked out, so a command such
as ``bash scripts/health.sh`` works there; the per-platform health job of the
multi-platform publish path had only the lgtm-ci tooling and failed on
release.

The job tests walk a job's steps in workflow order over a temporary workspace
and run the real gate step (``build-docker.sh``) with stub ``docker``,
``timeout`` and ``nc``. A checkout is modelled as actions/checkout v7 behaves
with its default ``clean: true``: afterwards its directory holds the checked
out repository and nothing else, whether it deleted the old contents or ran
``git clean -ffdx`` in a repository it could reuse. Step ``if:`` conditions
are not evaluated, so the readiness checkout always happens.
"""

from __future__ import annotations

import functools
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml
from assertpy import assert_that

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / ".github" / "workflows"
PUBLISH = "reusable-docker-multiplatform-publish.yml"
FACADE = "reusable-docker-multiplatform.yml"
VERIFY = "verify-per-platform"
HEALTH = "health-check-per-platform"
TOOLING = ".lgtm-ci-tooling"
READINESS = ".lgtm-ci-readiness"
CALLER_REF = "${{ inputs.source-ref != '' && inputs.source-ref || github.sha }}"
REGISTRY = "registry.example:5000"
IMAGE_NAME = "octo-org/api"
PLATFORM = "linux/arm64"
IMAGE = f"{REGISTRY}/{IMAGE_NAME}@sha256:{'0' * 63}1"
SCRIPT = "scripts/health.sh"
# The caller's script: it proves which copy ran and what it was given.
FRESH = '#!/usr/bin/env bash\necho "fresh $IMAGE $PLATFORM" >> "$CHECKED"\n'
STALE = '#!/usr/bin/env bash\necho "stale" >> "$CHECKED"\n'
FAILING = '#!/usr/bin/env bash\necho "not healthy"\nexit 3\n'
IMPOSTOR = '#!/usr/bin/env bash\necho "impostor tooling" >> "$CHECKED"\n'
GATE = f"{TOOLING}/scripts/ci/actions/build-docker.sh"
STUBS = {
    "docker": '#!/usr/bin/env bash\n[[ "$1" == run ]] && echo container\nexit 0\n',
    "timeout": '#!/usr/bin/env bash\nshift\nexec "$@"\n',
    "nc": "#!/usr/bin/env bash\nexit 0\n",
}
# What each gate's caller passes: the same script from the caller's repository.
GATES = {
    VERIFY: {"SMOKE_TEST": "", "SMOKE_TEST_SCRIPT": SCRIPT},
    HEALTH: {
        "HEALTH_CHECK_CMD": f"bash {SCRIPT}",
        "HEALTH_CHECK_PORT": "8080",
        "HEALTH_CHECK_TIMEOUT": "30s",
    },
}


@functools.cache
def _workflow(name: str) -> dict[Any, Any]:
    """Parse a workflow file once per test process."""
    document: dict[Any, Any] = yaml.safe_load(
        (WORKFLOWS / name).read_text(encoding="utf-8")
    )
    return document


def _description(name: str) -> str:
    """Return a workflow's health-check-cmd description on one line."""
    # PyYAML resolves the unquoted YAML 1.1 key 'on' as True.
    inputs = _workflow(name)[True]["workflow_call"]["inputs"]
    return " ".join(str(inputs["health-check-cmd"]["description"]).split())


def _job(job: str) -> dict[str, Any]:
    """Return one job of the publish workflow."""
    found: dict[str, Any] = _workflow(PUBLISH)["jobs"][job]
    return found


def _is_checkout(step: dict[str, Any]) -> bool:
    """Tell whether a step is an actions/checkout step."""
    return str(step.get("uses", "")).startswith("actions/checkout@")


def _caller_checkout(job: str) -> int:
    """Return the index of the job's only checkout of the caller's repository."""
    found = [
        index
        for index, step in enumerate(_job(job)["steps"])
        if _is_checkout(step) and "repository" not in step.get("with", {})
    ]
    assert_that(found).described_as(f"caller checkouts in {job}").is_length(1)
    return found[0]


def _gate(job: str) -> int:
    """Return the index of the step that runs the caller's command."""
    return next(
        index
        for index, step in enumerate(_job(job)["steps"])
        if set(GATES[job]) <= set(step.get("env", {}))
    )


def _write(directory: Path, files: dict[str, str]) -> None:
    """Write executable files below a directory."""
    for name, content in files.items():
        target = directory / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        target.chmod(0o755)


def _checkout(directory: Path, files: dict[str, str], links: tuple[str, ...]) -> None:
    """Leave only the checked-out repository in a directory.

    Args:
        directory: The checkout path.
        files: Files of the repository, written as given.
        links: Top-level entries taken from this repository as the tooling.
    """
    directory.mkdir(parents=True, exist_ok=True)
    for entry in directory.iterdir():
        if entry.is_dir() and not entry.is_symlink():
            shutil.rmtree(entry)
        else:
            entry.unlink()
    _write(directory, files)
    for link in links:
        (directory / link).symlink_to(ROOT / link)


def _walk(job: str, workspace: Path, caller: dict[str, str]) -> None:
    """Apply every step before the gate step to the workspace.

    Args:
        job: Job of the publish workflow.
        workspace: The job's workspace directory.
        caller: Files of the caller's repository at the checked-out commit.
    """
    for step in _job(job)["steps"][: _gate(job)]:
        uses = str(step.get("uses", ""))
        inputs = step.get("with", {})
        if _is_checkout(step) and "repository" not in inputs:
            _checkout(workspace / inputs.get("path", "."), caller, ())
        elif _is_checkout(step):
            _checkout(workspace / inputs["path"], {}, ("scripts", ".github"))
        elif uses.startswith("./"):
            # A local action is read from the workspace when its step starts.
            action = (workspace / uses / "action.yml").resolve()
            assert_that(str(action)).is_equal_to(
                str(ROOT / Path(uses).relative_to(TOOLING) / "action.yml")
            )
            if uses.endswith("/checkout-and-harden"):
                _checkout(workspace / TOOLING, {}, ("scripts", ".github"))


def _run_job(
    job: str,
    tmp_path: Path,
    caller: dict[str, str],
    used: dict[str, str],
) -> tuple[subprocess.CompletedProcess[str], str]:
    """Walk a job's steps over a workspace and run its gate step.

    Args:
        job: Job of the publish workflow.
        tmp_path: The test's temporary directory.
        caller: Files of the caller's repository at the checked-out commit.
        used: Files an earlier job left in the workspace (self-hosted runner).

    Returns:
        The gate step's result and what the caller's script recorded.
    """
    workspace = tmp_path / "workspace"
    _write(workspace, used)
    _write(tmp_path / "bin", STUBS)
    _write(tmp_path / "staging-digest", {"digest.txt": f"{IMAGE}\n"})
    checked = tmp_path / "checked"
    values = {
        "REGISTRY": REGISTRY,
        "IMAGE_NAME": IMAGE_NAME,
        "DIGEST_FILE": str(tmp_path / "staging-digest" / "digest.txt"),
        "PLATFORM": PLATFORM,
        **GATES[job],
    }
    _walk(job, workspace, caller)
    gate = _job(job)["steps"][_gate(job)]
    env = {
        **os.environ,
        **{
            name: values[name] if "${{" in str(value) else str(value)
            for name, value in gate["env"].items()
        },
        "PATH": f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}",
        "CHECKED": str(checked),
        "GITHUB_OUTPUT": str(tmp_path / "output"),
        "GITHUB_STEP_SUMMARY": str(tmp_path / "summary"),
    }
    result = subprocess.run(
        ["bash", "-c", gate["run"]],
        cwd=workspace,
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    recorded = checked.read_text(encoding="utf-8") if checked.exists() else ""
    return result, recorded


USED_WORKSPACE = {SCRIPT: STALE, GATE: IMPOSTOR, f"{READINESS}/stale": "stale\n"}
WORKSPACES = {
    "fresh workspace": ({SCRIPT: FRESH}, {}),
    "used self-hosted workspace": ({SCRIPT: FRESH}, USED_WORKSPACE),
    "caller tracks a tooling path": ({SCRIPT: FRESH, GATE: IMPOSTOR}, {}),
}


@pytest.mark.parametrize("job", [VERIFY, HEALTH])
@pytest.mark.parametrize("workspace", sorted(WORKSPACES))
def test_gate_runs_the_script_from_the_callers_repository(
    job: str, workspace: str, tmp_path: Path
) -> None:
    """Both gates run the caller's own script, with the real tooling.

    The smoke test job is the control: it always had the caller's checkout.
    Neither a file left behind in a used workspace nor a file the caller
    tracks under a tooling folder may stand in for the script or the tooling.
    """
    caller, used = WORKSPACES[workspace]
    result, recorded = _run_job(job, tmp_path, caller, used)
    assert_that(result.returncode).described_as(
        result.stdout + result.stderr
    ).is_equal_to(0)
    assert_that(recorded).is_equal_to(f"fresh {IMAGE} {PLATFORM}\n")


def test_failing_health_script_fails_the_health_job(tmp_path: Path) -> None:
    """A script that exits non-zero fails the step, which blocks the merge job."""
    result, _ = _run_job(HEALTH, tmp_path, {SCRIPT: FAILING}, {})
    assert_that(result.returncode).is_not_equal_to(0)
    assert_that(result.stdout + result.stderr).contains(
        "not healthy", "Health check command failed"
    )
    merge = " ".join(str(_job("merge")["if"]).split())
    assert_that(_job("merge")["needs"]).contains(HEALTH)
    assert_that(merge).contains(
        f"(needs.{HEALTH}.result == 'success' || needs.{HEALTH}.result == 'skipped')"
    )


def test_health_job_checks_out_the_caller_as_the_smoke_test_job_does() -> None:
    """Same pinned action and ref, no stored credential, nothing redirected."""
    health = _job(HEALTH)["steps"][_caller_checkout(HEALTH)]
    verify = _job(VERIFY)["steps"][_caller_checkout(VERIFY)]
    assert_that(health["uses"]).is_equal_to(verify["uses"])
    assert_that(health["with"]).is_equal_to(verify["with"])
    assert_that(health["with"]).is_equal_to(
        {"ref": CALLER_REF, "persist-credentials": False}
    )
    assert_that(health).does_not_contain_key("if")


def test_caller_checkout_comes_before_every_use_of_the_tooling() -> None:
    """A checkout into the workspace root would remove the tooling folders."""
    steps = _job(HEALTH)["steps"]
    first = next(
        index
        for index, step in enumerate(steps)
        if TOOLING in str(step) or READINESS in str(step)
    )
    assert_that(_caller_checkout(HEALTH)).is_less_than(first)


def test_health_job_runs_nothing_the_smoke_test_job_does_not() -> None:
    """Between the caller's checkout and the command the two jobs are one.

    No step of the health job's own may read the caller's files before the
    command runs, and the job holds the same permissions and secrets.
    """
    health, verify = _job(HEALTH), _job(VERIFY)
    assert_that(
        health["steps"][_caller_checkout(HEALTH) + 1 : _gate(HEALTH)]
    ).is_equal_to(verify["steps"][_caller_checkout(VERIFY) + 1 : _gate(VERIFY)])
    assert_that(health["permissions"]).is_equal_to(
        {"contents": "read", "packages": "read"}
    )
    assert_that(health["permissions"]).is_equal_to(verify["permissions"])
    secrets = re.compile(r"secrets\.([A-Za-z0-9_]+)")
    assert_that(sorted(set(secrets.findall(str(health))))).is_equal_to(
        sorted(set(secrets.findall(str(verify))))
    )


@pytest.mark.parametrize("name", [PUBLISH, FACADE])
def test_health_check_cmd_description_says_where_the_command_runs(name: str) -> None:
    """Both multi-platform workflows say the caller's repository is checked out."""
    assert_that(_description(name)).contains(
        "on the runner", "caller's repository checked out", "source-ref"
    )
    assert_that(_description(name)).is_equal_to(_description(PUBLISH))

# SPDX-License-Identifier: MIT
"""The release channel workflow stays read-only and opens only named hosts (#1937)."""

from __future__ import annotations

import itertools
import re
from pathlib import Path
from typing import Any

import pytest
import release_channels as stubs
import yaml
from assertpy import assert_that
from release_channel_config import load_config
from test_egress_preset_equivalence import _text, evaluate

ROOT = Path(__file__).resolve().parents[2]
NAME = "reusable-release-channel-check.yml"
WORKFLOW = ROOT / ".github/workflows" / NAME
GUIDE = ROOT / "docs/guides/release-channels.md"
PERMISSIONS = {"actions": "read", "contents": "read"}
HOSTS = {
    "pypi-packages": "pypi.org:443",
    "npm-packages": "registry.npmjs.org:443",
    "ghcr-images": "ghcr.io:443",
}
OUTPUTS = ["status", "exit-code", "expected-version", "summary"]
SCRIPT = "bash .lgtm-ci-tooling/scripts/ci/release/check-release-channels.sh"


def _workflow() -> dict[Any, Any]:
    """Load the workflow."""
    document: dict[Any, Any] = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    return document


def _call() -> dict[str, Any]:
    """Return the ``workflow_call`` trigger."""
    call: dict[str, Any] = _workflow()["on"]["workflow_call"]
    return call


def _step(prefix: str, key: str = "name") -> dict[str, Any]:
    """Return the job's step whose ``key`` starts with ``prefix``."""
    steps: list[dict[str, Any]] = _workflow()["jobs"]["check"]["steps"]
    return next(step for step in steps if str(step.get(key, "")).startswith(prefix))


def test_the_job_can_only_read() -> None:
    """The check holds no write permission."""
    assert_that(_workflow()["jobs"]["check"]["permissions"]).is_equal_to(PERMISSIONS)


@pytest.mark.parametrize(
    "named",
    [
        combination
        for size in range(len(HOSTS) + 1)
        for combination in itertools.combinations(HOSTS, size)
    ],
    ids=lambda named: "+".join(named) or "none",
)
def test_egress_opens_exactly_the_registries_named(named: tuple[str, ...]) -> None:
    """A registry no input names stays blocked."""
    document = _workflow()
    value = _step("step-security/harden-runner@", "uses")["with"]["allowed-endpoints"]
    context: dict[str, Any] = {
        f"inputs.{name}": "x" if name in named else "" for name in _call()["inputs"]
    }
    context["env.LGTM_CI_EGRESS_PRESETS"] = document["env"]["LGTM_CI_EGRESS_PRESETS"]

    reached = set(_text(evaluate(value, context)).split())

    extra = {host for host in reached if "github" not in host}
    assert_that(extra).is_equal_to({HOSTS[name] for name in named})
    assert_that(reached).contains("api.github.com:443")


def _reached(named: tuple[str, ...], endpoints: str, mode: str) -> set[str]:
    """Return the hosts the harden-runner step allows for these inputs."""
    document = _workflow()
    value = _step("step-security/harden-runner@", "uses")["with"]["allowed-endpoints"]
    context: dict[str, Any] = {
        f"inputs.{name}": "x" if name in named else "" for name in _call()["inputs"]
    }
    context["inputs.allowed-endpoints"] = endpoints
    context["inputs.allowed-endpoints-mode"] = mode
    context["env.LGTM_CI_EGRESS_PRESETS"] = document["env"]["LGTM_CI_EGRESS_PRESETS"]
    return set(_text(evaluate(value, context)).split())


def test_the_caller_can_set_the_allowlist() -> None:
    """The check declares the standard egress inputs with their defaults (#2287)."""
    inputs = _call()["inputs"]

    assert_that(inputs["allowed-endpoints"]["default"]).is_equal_to("")
    assert_that(inputs["allowed-endpoints-mode"]["default"]).is_equal_to("replace")


@pytest.mark.parametrize("mode", ["append", "replace"])
def test_an_empty_list_keeps_the_registry_hosts(mode: str) -> None:
    """No caller list leaves the named registries open in either mode."""
    reached = _reached(tuple(HOSTS), "", mode)

    assert_that(reached).contains(*HOSTS.values())
    assert_that(reached).contains("api.github.com:443")


def test_append_mode_adds_to_the_registry_hosts() -> None:
    """Append keeps github-minimal and the registries, then adds the caller's hosts."""
    reached = _reached(("pypi-packages",), "example.ghe.com:443", "append")

    assert_that(reached).contains(
        "api.github.com:443",
        "pypi.org:443",
        "example.ghe.com:443",
    )
    assert_that(reached).does_not_contain("registry.npmjs.org:443")
    assert_that(reached).does_not_contain("ghcr.io:443")


def test_replace_mode_uses_the_list_alone() -> None:
    """A non-empty list in replace mode is the whole allowlist."""
    reached = _reached(tuple(HOSTS), "example.ghe.com:443 pypi.org:443", "replace")

    assert_that(reached).is_equal_to({"example.ghe.com:443", "pypi.org:443"})


def test_inputs_reach_the_script_only_through_the_environment() -> None:
    """No input is interpolated into the command line, and none is forgotten."""
    step = _step("Check release channels")
    shared = {
        "tooling-ref",
        "tooling-ref-allow-divergence",
        "egress-policy",
        "allowed-endpoints",
        "allowed-endpoints-mode",
        "runner-image",
    }

    assert_that(step["run"]).is_equal_to(SCRIPT)
    passed = set(re.findall(r"inputs\.([a-z-]+)", " ".join(step["env"].values())))
    assert_that(passed).is_equal_to(set(_call()["inputs"]) - shared)


def test_the_documented_defaults_are_accepted_by_the_script() -> None:
    """The defaults pass validation, and leave the script nothing to assume."""
    inputs = _call()["inputs"]
    env = {"GITHUB_REPOSITORY": stubs.REPO}
    for name, value in _step("Check release channels")["env"].items():
        match = re.fullmatch(r"\$\{\{ inputs\.([a-z-]+) \}\}", value)
        if match:
            default = inputs[match[1]].get("default", "release-gate")
            env[name] = str(default).lower() if default is False else str(default)

    config = load_config({**env, "PYPI_PACKAGES": "tool", "EXPECTED_VERSION": "1.2.3"})

    assert_that(config.npm_dist_tag).is_equal_to("latest")
    assert_that(config.settle_minutes).is_equal_to(120)
    assert_that(config.prerelease_channels).is_equal_to(
        {"pypi", "release-assets", "ghcr"},
    )


def test_every_output_comes_from_the_check_step() -> None:
    """A caller's notifier can read the verdict of a failed run."""
    job = _workflow()["jobs"]["check"]

    assert_that(list(_call()["outputs"])).is_equal_to(OUTPUTS)
    for name in OUTPUTS:
        assert_that(_call()["outputs"][name]["value"]).contains(
            f"jobs.check.outputs.{name} }}}}",
        )
        assert_that(job["outputs"][name]).is_equal_to(
            f"${{{{ steps.channels.outputs.{name} }}}}",
        )
    assert_that(_step("Check release channels")["id"]).is_equal_to("channels")


@pytest.mark.parametrize("status", ["passed", "settling", "in-flight"])
def test_a_job_that_failed_around_the_check_is_not_green(status: str) -> None:
    """A failed agent recheck after a green check is no verdict, not success."""
    context = {
        "jobs.check.result": "failure",
        "jobs.check.outputs.status": status,
        "jobs.check.outputs.exit-code": "0",
    }
    outputs = _call()["outputs"]

    assert_that(evaluate(outputs["status"]["value"], context)).is_equal_to("failed")
    assert_that(evaluate(outputs["exit-code"]["value"], context)).is_equal_to("2")
    for result in ("success", "failure"):
        skew = {
            "jobs.check.result": result,
            "jobs.check.outputs.status": "skew",
            "jobs.check.outputs.exit-code": "1",
        }
        assert_that(evaluate(outputs["exit-code"]["value"], skew)).is_equal_to("1")


def test_documented_callers_are_complete() -> None:
    """Both examples grant the job's permissions and wire their notifier."""
    fences = re.findall(
        r"```yaml\n(.*?)```",
        GUIDE.read_text(encoding="utf-8"),
        flags=re.DOTALL,
    )
    jobs = [yaml.safe_load(fence) for fence in fences]
    callers = [document.get("jobs", document) for document in jobs]
    modes = {}
    for caller in callers:
        check = next(job for job in caller.values() if f"/{NAME}@" in job["uses"])
        notifier = next(job for job in caller.values() if job is not check)
        assert_that(check["permissions"]).is_equal_to(PERMISSIONS)
        assert_that(set(check["with"])).is_subset_of(set(_call()["inputs"]))
        modes[check["with"]["mode"]] = notifier["uses"].split("/")[-1].split("@")[0]

    assert_that(modes).is_equal_to(
        {
            "release-gate": "reusable-release-failure-notifier.yml",
            "audit": "reusable-main-failure-notifier.yml",
        },
    )

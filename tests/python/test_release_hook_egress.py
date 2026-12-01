# SPDX-License-Identifier: MIT
"""Contract tests for the version-update-hook inputs of the version-PR reusable (#1753).

``reusable-release-version-pr.yml`` lets a caller add approved egress hosts,
a Bun or Node toolchain, a path list and diff caps to its tokenless
``version-update-hook`` job. These tests evaluate the real expressions of the
workflow (with the evaluator of ``test_egress_preset_equivalence.py`` for the
harden-runner allow-lists and ``gha_expr`` for ``if:``) and pin the wiring:

- every job's base list is today's replace/append expression; the hook job
  gets that base plus the hook hosts, every other job exactly the base, in
  both ``allowed-endpoints-mode`` values and for every preset name;
- the hook hosts never select or revive a preset;
- validation runs in ``prepare`` before the App token and any caller-dependent
  step, in the hook job before its checkout, and the token-bearing
  ``version-pr`` refuses the inputs without a hook before its token;
- the toolchain steps are the pinned setup actions of
  ``reusable-test-node.yml``, in the hook job only, without cache or token;
- ``version-pr`` hands the path list and caps to the trusted apply step;
- with every new input at its default, no new step can run.
"""

from __future__ import annotations

import itertools
import re
from functools import cache
from pathlib import Path
from typing import Any

import gha_expr
import pytest
import yaml
from assertpy import assert_that
from test_egress_preset_equivalence import _text, evaluate

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github" / "workflows" / "reusable-release-version-pr.yml"
TEST_NODE = ROOT / ".github" / "workflows" / "reusable-test-node.yml"
HARDEN = "step-security/harden-runner@"
SETUP_ACTIONS = ("oven-sh/setup-bun@", "actions/setup-node@")
HOOK_JOB = "version-update-hook"
OTHER_JOBS = ("prepare", "version-pr", "report-release-failure")
VALIDATE = "Validate version update hook inputs"
REFUSE = "Refuse version update hook inputs without a hook"
CHECK_FILE = "Check hook Bun version file"
SETUP_BUN = "Setup Bun for the version update hook"
SETUP_NODE = "Setup Node.js for the version update hook"
GUARD = "Fail on unknown egress-preset"
MINT = "actions/create-github-app-token@"
WITH_HOOK = {"version-update-script": "bump.sh"}
NPM = "registry.npmjs.org:443"
ASSETS = "release-assets.githubusercontent.com:443"
HOOK_INPUTS: dict[str, Any] = {
    "hook-allowed-endpoints": NPM,
    "hook-allowed-paths": "package.json",
    "hook-bun-version": "1.3.5",
    "hook-bun-version-file": "package.json",
    "hook-node-version": "24.11.1",
    "hook-max-diff-bytes": "1048576",
    "hook-max-diff-files": "10",
}
MODES = ("replace", "append")
LISTS = ("", "github.com:443 api.github.com:443")
PRESETS = ("release-version-pr", "github-minimal", "no-such-preset")
HOOK_VALUES = ("", NPM, f"{NPM} {ASSETS}", f"{ASSETS}\n{NPM}\n")


@cache
def _workflow() -> dict[str, Any]:
    document: dict[Any, Any] = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    if True in document:  # an unquoted `on:` key
        document["on"] = document.pop(True)
    return document


def _steps(job: str) -> list[dict[str, Any]]:
    return list(_workflow()["jobs"][job]["steps"])


def _index(job: str, name: str) -> int:
    names = [str(step.get("name")) for step in _steps(job)]
    assert_that(names).described_as(str((job, name))).contains(name)
    return names.index(name)


def _step(job: str, name: str) -> dict[str, Any]:
    return _steps(job)[_index(job, name)]


def _uses_index(job: str, prefix: str) -> int:
    for position, step in enumerate(_steps(job)):
        if str(step.get("uses", "")).startswith(prefix):
            return position
    raise AssertionError(f"{job}: no step uses {prefix}")


def _defaults() -> dict[str, Any]:
    inputs = _workflow()["on"]["workflow_call"]["inputs"]
    return {f"inputs.{name}": spec.get("default") for name, spec in inputs.items()}


def _egress_context(**inputs: Any) -> dict[str, Any]:
    context = _defaults()
    context.update({f"env.{k}": v for k, v in _workflow()["env"].items()})
    context.update({f"inputs.{k}": v for k, v in inputs.items()})
    return context


def _reached(job: str, context: dict[str, Any]) -> frozenset[str]:
    step = _steps(job)[_uses_index(job, HARDEN)]
    value = str(step["with"]["allowed-endpoints"])
    return frozenset(_text(evaluate(value, context)).split())


def _if(step: dict[str, Any], **inputs: Any) -> bool:
    context = _defaults() | {f"inputs.{k}": v for k, v in inputs.items()}
    return bool(gha_expr.evaluate(str(step["if"]), context))


# --- egress composition -------------------------------------------------------


@pytest.mark.parametrize(
    ("mode", "caller_list", "preset", "hook"),
    list(itertools.product(MODES, LISTS, PRESETS, HOOK_VALUES)),
)
def test_hook_hosts_reach_the_hook_job_only(
    mode: str,
    caller_list: str,
    preset: str,
    hook: str,
) -> None:
    """Hook job: base plus hook hosts. Every other job: exactly the base."""
    base_inputs = {
        "allowed-endpoints-mode": mode,
        "allowed-endpoints": caller_list,
        "egress-preset": preset,
    }
    base_context = _egress_context(**base_inputs)
    hook_context = _egress_context(**base_inputs, **{"hook-allowed-endpoints": hook})
    hook_hosts = frozenset(hook.split())
    for job in OTHER_JOBS:
        base = _reached(job, base_context)
        reached = _reached(job, hook_context)
        assert_that(reached).described_as(job).is_equal_to(base)
        assert_that(reached).described_as(job).does_not_contain(NPM)
    hook_base = _reached(HOOK_JOB, base_context)
    assert_that(_reached(HOOK_JOB, hook_context)).is_equal_to(hook_base | hook_hosts)
    # The hook job's base is the list every other job gets.
    assert_that(hook_base).is_equal_to(_reached("version-pr", base_context))


def test_hook_hosts_never_revive_a_preset_in_replace_mode() -> None:
    """replace + a caller list: the hook job reaches that list and the hook hosts."""
    context = _egress_context(
        **{
            "allowed-endpoints-mode": "replace",
            "allowed-endpoints": "github.com:443",
            "hook-allowed-endpoints": NPM,
        },
    )
    assert_that(_reached(HOOK_JOB, context)).is_equal_to({"github.com:443", NPM})


def test_hook_hosts_never_select_a_preset_for_an_unknown_name() -> None:
    """An unknown preset gives no base; the hook hosts do not stand in for one."""
    context = _egress_context(
        **{"egress-preset": "no-such-preset", "hook-allowed-endpoints": NPM},
    )
    assert_that(_reached(HOOK_JOB, context)).is_equal_to({NPM})
    assert_that(_reached("prepare", context)).is_equal_to(frozenset())


def test_only_the_hook_job_allow_list_reads_the_hook_hosts() -> None:
    """The input appears in exactly one harden-runner step: the hook job's."""
    readers = []
    for name, job in _workflow()["jobs"].items():
        for step in job.get("steps") or []:
            uses = str(step.get("uses", ""))
            value = str((step.get("with") or {}).get("allowed-endpoints", ""))
            if uses.startswith(HARDEN) and "hook-allowed-endpoints" in value:
                readers.append(name)
    assert_that(readers).is_equal_to([HOOK_JOB])


def test_approved_hosts_are_the_rendered_workflow_literal() -> None:
    """The validator compares with the literal list in env, nothing computed."""
    approved = str(_workflow()["env"]["LGTM_CI_EGRESS_HOOK_APPROVED"]).split()
    assert_that(approved).is_equal_to([NPM, ASSETS])
    for job in ("prepare", HOOK_JOB):
        env = _step(job, VALIDATE)["env"]
        assert_that(env["APPROVED_HOOK_ENDPOINTS"]).is_equal_to(
            "${{ env.LGTM_CI_EGRESS_HOOK_APPROVED }}"
        )


# --- validation placement -----------------------------------------------------


def test_prepare_validates_before_the_token_and_caller_dependent_steps() -> None:
    """prepare: harden-runner, verify, preset guard, the validator, then the rest."""
    validate = _index("prepare", VALIDATE)
    assert_that(_index("prepare", GUARD)).is_equal_to(validate - 1)
    credential = _index("prepare", "Select GitHub App credential")
    assert_that(validate).is_less_than(credential)
    assert_that(validate).is_less_than(_uses_index("prepare", MINT))
    assert_that(validate).is_less_than(_uses_index("prepare", "actions/checkout@"))


def test_hook_job_validates_again_before_its_checkout() -> None:
    """The hook job checks its own runner and inputs before anything else runs."""
    validate = _index(HOOK_JOB, VALIDATE)
    assert_that(_index(HOOK_JOB, GUARD)).is_equal_to(validate - 1)
    assert_that(validate).is_less_than(_uses_index(HOOK_JOB, "actions/checkout@"))
    for key in ("if", "shell", "env", "run"):
        assert_that(_step(HOOK_JOB, VALIDATE)[key]).described_as(str(key)).is_equal_to(
            _step("prepare", VALIDATE)[key]
        )


def test_version_pr_refuses_the_inputs_without_a_hook_before_its_token() -> None:
    """Without a hook neither prepare nor the hook job runs: version-pr refuses."""
    refuse = _index("version-pr", REFUSE)
    assert_that(_index("version-pr", GUARD)).is_equal_to(refuse - 1)
    assert_that(refuse).is_less_than(_uses_index("version-pr", MINT))
    assert_that(refuse).is_less_than(_uses_index("version-pr", "actions/checkout@"))
    step = _step("version-pr", REFUSE)
    assert_that(step["run"].rstrip().endswith("exit 1")).is_true()
    for name, value in HOOK_INPUTS.items():
        assert_that(_if(step, **{name: value})).described_as(str(name)).is_true()
        with_hook = _if(step, **{name: value}, **WITH_HOOK)
        assert_that(with_hook).described_as(name).is_false()


@pytest.mark.parametrize("job", ["prepare", HOOK_JOB])
def test_validator_runs_only_when_a_hook_input_is_not_default(job: str) -> None:
    """Defaults: skipped. Any one input set: it runs."""
    step = _step(job, VALIDATE)
    assert_that(_if(step)).is_false()
    for name, value in HOOK_INPUTS.items():
        assert_that(_if(step, **{name: value})).described_as(str(name)).is_true()


def test_new_steps_are_skipped_under_the_defaults() -> None:
    """A caller that sets none of the new inputs runs the steps it ran before."""
    new_steps = {
        "prepare": [VALIDATE],
        HOOK_JOB: [VALIDATE, CHECK_FILE, SETUP_BUN, SETUP_NODE],
        "version-pr": [REFUSE],
    }
    for job, names in new_steps.items():
        for name in names:
            assert_that(_if(_step(job, name))).described_as(str((job, name))).is_false()
            assert_that(_if(_step(job, name), **WITH_HOOK)).is_false()


def test_validator_env_carries_every_input_and_no_expression_in_run() -> None:
    """Values reach the generated body through env:, never through ${{ }} in run:."""
    names = (
        "version-update-script",
        "hook-allowed-endpoints",
        "hook-allowed-paths",
        "hook-max-diff-bytes",
        "hook-max-diff-files",
        "hook-bun-version",
        "hook-bun-version-file",
        "hook-node-version",
    )
    for job in ("prepare", HOOK_JOB):
        step = _step(job, VALIDATE)
        for name in names:
            env_name = name.upper().replace("-", "_")
            assert_that(step["env"][env_name]).described_as(str(env_name)).is_equal_to(
                f"${{{{ inputs.{name} }}}}"
            )
        assert_that(step["run"]).does_not_contain("${{")
        assert_that(step["run"]).contains("lgtm-ci-inline:begin validate-hook-inputs")


def test_cap_inputs_are_optional_strings_that_default_to_empty() -> None:
    """Empty means "not given": a caller that sets nothing gets no cap (round 1)."""
    inputs = _workflow()["on"]["workflow_call"]["inputs"]
    for name in ("hook-max-diff-bytes", "hook-max-diff-files"):
        assert_that(inputs[name]["type"]).is_equal_to("string")
        assert_that(inputs[name]["default"]).is_equal_to("")
        assert_that(inputs[name]["required"]).is_false()


# --- toolchain ----------------------------------------------------------------


def _pinned(prefix: str) -> str:
    pattern = rf"uses: ({re.escape(prefix)}[0-9a-f]{{40}}) #"
    match = re.search(pattern, TEST_NODE.read_text())
    if match is None:
        raise AssertionError(prefix)
    return match[1]


@pytest.mark.parametrize(
    ("name", "prefix", "expected_with"),
    [
        (
            SETUP_BUN,
            "oven-sh/setup-bun@",
            {
                "bun-version": (
                    "${{ inputs.hook-bun-version"
                    " || steps.bun-version-file.outputs.version"
                    " || 'unresolved-version' }}"
                ),
                "no-cache": True,
                "token": "",
            },
        ),
        (
            SETUP_NODE,
            "actions/setup-node@",
            {
                "node-version": "${{ inputs.hook-node-version }}",
                "package-manager-cache": False,
                "token": "",
            },
        ),
    ],
)
def test_toolchain_uses_the_pinned_action_without_cache_or_token(
    name: str,
    prefix: str,
    expected_with: dict[str, Any],
) -> None:
    """Same SHA as reusable-test-node.yml, cache off, token explicitly empty."""
    step = _step(HOOK_JOB, name)
    assert_that(step["uses"]).is_equal_to(_pinned(prefix))
    assert_that(step["with"]).is_equal_to(expected_with)
    assert_that(step).does_not_contain("env")


def test_toolchain_runs_in_the_hook_job_only_before_the_hook() -> None:
    """Never in a token-bearing job; after the tooling, before the caller's script."""
    for job in OTHER_JOBS:
        for step in _steps(job):
            uses = str(step.get("uses", ""))
            assert_that(uses.startswith(SETUP_ACTIONS)).described_as(job).is_false()
    order = [
        _index(HOOK_JOB, "Verify and extract lgtm-ci tooling"),
        _index(HOOK_JOB, CHECK_FILE),
        _index(HOOK_JOB, SETUP_BUN),
        _index(HOOK_JOB, SETUP_NODE),
        _index(HOOK_JOB, "Run repo-specific version update script"),
    ]
    assert_that(order).is_equal_to(sorted(order))
    assert_that(_step(HOOK_JOB, CHECK_FILE)["run"]).is_equal_to(
        ".lgtm-ci-tooling/scripts/ci/actions/check-bun-version-file.sh"
    )
    assert_that(_step(HOOK_JOB, CHECK_FILE)["env"]).is_equal_to(
        {
            "VERSION_FILE": "${{ inputs.hook-bun-version-file }}",
            "INPUT_NAME": "hook-bun-version-file",
        }
    )


def test_only_the_setup_actions_carry_an_empty_token_input() -> None:
    """The hook job passes no token; the setup steps override their default with ''."""
    for step in _steps(HOOK_JOB):
        token = (step.get("with") or {}).get("token")
        if token is not None:
            assert_that(token).described_as(str(step["name"])).is_equal_to("")
            uses = str(step["uses"])
            assert_that(uses.startswith(SETUP_ACTIONS)).described_as(uses).is_true()


# --- path list and caps in the token-bearing job ------------------------------


APPLY = "Apply version update changes"
RUN_HOOK = "Run repo-specific version update script"
CAP_SITES = (("version-pr", APPLY), (HOOK_JOB, RUN_HOOK))


def _cap_env(job: str, name: str, **inputs: Any) -> dict[str, str]:
    env = _step(job, name)["env"]
    context = _egress_context(**inputs)
    keys = ("HOOK_ALLOWED_PATHS", "HOOK_MAX_DIFF_BYTES", "HOOK_MAX_DIFF_FILES")
    return {key: _text(evaluate(str(env[key]), context)) for key in keys}


@pytest.mark.parametrize(("job", "name"), CAP_SITES)
def test_no_cap_for_a_caller_that_sets_nothing(job: str, name: str) -> None:
    """Default caller: all three empty, the uncapped check (Sol 3 / Opus M2)."""
    empty = dict.fromkeys(("HOOK_ALLOWED_PATHS", "HOOK_MAX_DIFF_BYTES"), "")
    empty["HOOK_MAX_DIFF_FILES"] = ""
    assert_that(_cap_env(job, name)).is_equal_to(empty)
    assert_that(_cap_env(job, name, **WITH_HOOK)["HOOK_MAX_DIFF_BYTES"]).is_empty()


@pytest.mark.parametrize(("job", "name"), CAP_SITES)
@pytest.mark.parametrize(
    ("inputs", "expected_bytes", "expected_files"),
    [
        ({"hook-allowed-endpoints": NPM, "hook-allowed-paths": "a"}, "4194304", "50"),
        ({"hook-allowed-paths": "a"}, "4194304", "50"),
        ({"hook-max-diff-bytes": "1000"}, "1000", "50"),
        ({"hook-max-diff-files": "7"}, "4194304", "7"),
        ({"hook-max-diff-bytes": "9", "hook-max-diff-files": "3"}, "9", "3"),
    ],
)
def test_caps_are_enforced_when_hosts_a_list_or_a_cap_is_set(
    job: str,
    name: str,
    inputs: dict[str, str],
    expected_bytes: str,
    expected_files: str,
) -> None:
    """Hosts or a list: both caps, defaults for the unset one; a cap given: enforced."""
    env = _cap_env(job, name, **inputs)
    assert_that(env["HOOK_MAX_DIFF_BYTES"]).is_equal_to(expected_bytes)
    assert_that(env["HOOK_MAX_DIFF_FILES"]).is_equal_to(expected_files)


def test_hook_job_scope_check_gets_what_version_pr_gets() -> None:
    """The early check in the hook job reads the same values (Opus S2)."""
    apply_env = _step("version-pr", APPLY)["env"]
    hook_env = _step(HOOK_JOB, RUN_HOOK)["env"]
    for key in ("HOOK_ALLOWED_PATHS", "HOOK_MAX_DIFF_BYTES", "HOOK_MAX_DIFF_FILES"):
        assert_that(hook_env[key]).is_equal_to(apply_env[key])


def test_apply_step_gets_the_path_list_and_caps() -> None:
    """version-pr hands both to the trusted apply script (checked before git apply)."""
    step = _step("version-pr", APPLY)
    env = step["env"]
    paths = "${{ inputs.hook-allowed-paths }}"
    assert_that(env["HOOK_ALLOWED_PATHS"]).is_equal_to(paths)
    assert_that(step["run"]).is_equal_to(
        ".lgtm-ci-tooling/scripts/ci/release/apply-version-update-changes.sh"
    )
    # #910: applied only when the hook job succeeded in this attempt.
    hook_result = "${{ needs.version-update-hook.result }}"
    assert_that(env["HOOK_RESULT"]).is_equal_to(hook_result)


def test_cap_inputs_have_safe_defaults_below_their_hard_maximum() -> None:
    """Defaults fit a minified-bundle hook diff (about 1.5 MB in 18 files)."""
    env = _cap_env("version-pr", APPLY, **{"hook-allowed-paths": "a"})
    assert_that(env["HOOK_MAX_DIFF_BYTES"]).is_equal_to("4194304")
    assert_that(env["HOOK_MAX_DIFF_FILES"]).is_equal_to("50")
    scope = (ROOT / "scripts/ci/release/check-version-update-diff-scope.sh").read_text()
    validator = (ROOT / "scripts/ci/bootstrap/validate-hook-inputs.sh").read_text()
    assert_that(scope).contains("16777216")
    assert_that(validator).contains("16777216")
    assert_that(scope).contains('hook-max-diff-files "$max_files" 500')
    assert_that(validator).contains("max_files > 500")

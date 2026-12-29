# SPDX-License-Identifier: MIT
"""Contract tests for the multi-ecosystem inputs folded into version-pr (#1356).

``reusable-release-version-pr.yml`` took over the inputs of
``reusable-release-multi-ecosystem.yml`` (``manifests``, ``bump``,
``version``, ``prerelease-tag``, ``changelog``; not ``job-name``) as optional
ones. A caller that passes none of them must get the run it got before.

The proof compares an effective projection of the workflow, rendered with the
input defaults, against the same projection of the workflow before the fold
(``fixtures/release_version_pr_fold/*.pre-1356.yml.txt``, verbatim from
``7c9bf5ab`` except that the dead ``inputs.egress-policy != 'audit'``
clause is gone from its egress-preset guards, as #1203 removed it from
every workflow once audit is rejected, and that its version-pr job moves the
tooling out before PR creation and restores it from a digest-checked tarball
afterwards instead of removing and checking it out again, refuses a
tooling-ref without the stash script, and runs later tooling steps only after
a successful restore, as #1622 changed it, and that its inline steps are
script calls or generated copies with their headers, as #1624 changed every
workflow, and that both computing jobs resolve the live base first, check the
existing PR after the version, revalidate before publishing and verify the
PR before review and auto-merge, as #910 changed it, and that prepare,
version-update-hook and version-pr refuse files under the reserved tooling
path right after their first checkout, as #1830 changed it). Per job it holds
the rendered job fields and the steps that can run. Each step ``if:`` becomes
the truth table
the ``gha_expr`` evaluator gives over every step/needs output it reads and
``job.status``; a step whose
table is empty can never run under the defaults and is left out. ``with``,
``env`` and ``run`` are rendered with the defaults, and every other context
path renders as a ``<path>`` placeholder.
"""

from __future__ import annotations

import copy
import itertools
import re
import shlex
from collections.abc import Callable, Mapping
from functools import lru_cache
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import yaml
from assertpy import assert_that

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github" / "workflows" / "reusable-release-version-pr.yml"
BASELINE = (
    Path(__file__).resolve().parent
    / "fixtures"
    / "release_version_pr_fold"
    / "reusable-release-version-pr.pre-1356.yml.txt"
)
RELEASE = ROOT / "scripts" / "ci" / "release"

NEW_INPUTS = {
    "manifests": ("string", ""),
    "bump": ("string", "auto-from-commits"),
    "version": ("string", ""),
    "prerelease-tag": ("string", ""),
    "changelog": ("boolean", True),
}
# Optional inputs #1753 added for the version-update-hook job. Each default
# leaves a caller's run as it was: no hook host, no path list, no toolchain,
# no cap (empty caps are not enforced), and steps that read any of them are
# skipped under the defaults.
HOOK_INPUTS = {
    "hook-allowed-endpoints": ("string", ""),
    "hook-allowed-paths": ("string", ""),
    "hook-max-diff-bytes": ("string", ""),
    "hook-max-diff-files": ("string", ""),
    "hook-bun-version": ("string", ""),
    "hook-bun-version-file": ("string", ""),
    "hook-node-version": ("string", ""),
}
# Optional inputs #1870 added for the release window and bump changes. Each
# default leaves a caller's run as it was: no window, no urgent override,
# nobody authorized for one, and a version PR for another version refused.
WINDOW_INPUTS = {
    "release-window": ("string", ""),
    "urgent-release": ("boolean", False),
    "urgent-release-actors": ("string", ""),
    "bump-change": ("string", "refuse"),
}
# Env the version step gained: the selector (resolved into ``run``) and the
# resolver's inputs, which calculate-version.sh never reads (checked below).
VERSION_STEP = "Calculate next version"
VERSION_STEP_ENV = ("BUMP_MODE", "EXPLICIT_VERSION", "PRERELEASE_TAG", "VERSION_SCRIPT")
MANIFEST_STEP = "Run manifest version updaters"
GROUP = "reusable-release-version-pr-<github.repository>"
TOOLING = ".lgtm-ci-tooling/scripts/ci/release"
RESOLVER = "resolve-multi-ecosystem-version.sh"

_PATH = re.compile(
    r"\b(?:steps\.[\w-]+\.outputs\.[\w-]+|needs\.[\w-]+\.result|runner\.(?:os|environment))\b",
)
_UNSUPPORTED = re.compile(r"\b(?:contains|format|hashFiles|fromJSON|toJSON)\s*\(")
_ENV_REF = re.compile(r"\$\{([A-Z_][A-Z0-9_]*)\}")
_STATUSES = ("success", "failure", "cancelled")
_RESULTS = ("success", "failure", "skipped", "cancelled")


class _Placeholders(dict[str, Any]):
    """Context that renders every unbound path as ``<path>``."""

    def get(self, key: str, default: Any = None) -> Any:
        """Return the bound value, else ``default`` or a ``<path>`` placeholder."""
        return dict.get(self, key, f"<{key}>" if default is None else default)


def _load(path: Path) -> dict[str, Any]:
    data: dict[Any, Any] = yaml.safe_load(path.read_text(encoding="utf-8"))
    if True in data:
        data["on"] = data.pop(True)
    return data


def _inputs(workflow: Mapping[str, Any]) -> dict[str, Any]:
    inputs: dict[str, Any] = workflow["on"]["workflow_call"]["inputs"]
    return inputs


def _context(workflow: Mapping[str, Any], **overrides: Any) -> dict[str, Any]:
    """Bind every input to its default, then apply ``overrides``."""
    inputs = _inputs(workflow)
    context = {f"inputs.{name}": spec.get("default") for name, spec in inputs.items()}
    context |= {f"inputs.{name}": value for name, value in overrides.items()}
    return context


def _domain(path: str) -> tuple[str, ...]:
    if path == "runner.os":
        return ("Linux", "macOS")
    if path == "runner.environment":
        return ("github-hosted", "self-hosted")
    if path.endswith(".result"):
        return _RESULTS
    if path.endswith("number"):
        return ("", "7")
    return ("true", "false", "")


def _truth_table(
    evaluator: ModuleType,
    condition: Any,
    context: dict[str, Any],
) -> Any:
    """Return the rows where ``condition`` holds, or its text if unsupported."""
    text = " ".join(str(condition).split())
    if _UNSUPPORTED.search(text):
        return f"raw: {text}"
    # The evaluator looks up literal dotted names, so an input the text does not
    # name cannot change a row. The type keeps True and 1 apart in the cache.
    inputs = tuple((k, type(v).__name__, v) for k, v in context.items() if k in text)
    return list(_matching_rows(evaluator, text, inputs))


@lru_cache(maxsize=256)
def _matching_rows(
    evaluator: ModuleType,
    text: str,
    inputs: tuple[tuple[str, str, Any], ...],
) -> tuple[str, ...]:
    """Evaluate every binding once for each condition and its input values."""
    context = {name: value for name, _, value in inputs}
    paths = sorted(set(_PATH.findall(text))) + ["job.status"]
    domains = [_STATUSES if p == "job.status" else _domain(p) for p in paths]
    rows = []
    for values in itertools.product(*domains):
        bound = dict(zip(paths, values, strict=True))
        if evaluator.evaluate(text, context | bound):
            rows.append(",".join(f"{p}={v}" for p, v in bound.items()))
    return tuple(rows)


def _render(evaluator: ModuleType, value: Any, context: dict[str, Any]) -> Any:
    if not isinstance(value, str) or "${{" not in value:
        return value
    try:
        return evaluator.render(value, _Placeholders(context))
    except evaluator.ExpressionError:
        return f"raw: {' '.join(value.split())}"


def _render_all(
    evaluator: ModuleType,
    values: Mapping[str, Any] | None,
    context: dict[str, Any],
) -> dict[str, Any]:
    return {k: _render(evaluator, v, context) for k, v in (values or {}).items()}


def _resolve_run(run: str, env: Mapping[str, Any]) -> str:
    """Substitute rendered env values into ``run``; normalise one-liners."""
    resolved = _ENV_REF.sub(lambda m: str(env.get(m[1], m[0])), run)
    if "\n" not in resolved.strip():
        resolved = " ".join(shlex.split(resolved))
    return resolved


def _project_step(
    evaluator: ModuleType,
    step: Mapping[str, Any],
    context: dict[str, Any],
) -> dict[str, Any] | None:
    table = _truth_table(evaluator, step.get("if", "success()"), context)
    if table == []:
        return None
    env = _render_all(evaluator, step.get("env"), context)
    # Pin validators cover action versions; this projection covers fold behavior.
    uses = step.get("uses")
    if isinstance(uses, str):
        uses = re.sub(r"@[0-9a-f]{40}$", "@<sha>", uses)
    projected = {
        "name": step.get("name") or step.get("id"),
        "id": step.get("id"),
        "uses": uses,
        "shell": step.get("shell"),
        "if": table,
        "with": _render_all(evaluator, step.get("with"), context),
        "env": env,
    }
    if "run" in step:
        projected["run"] = _resolve_run(str(step["run"]), env)
    return projected


def project(
    evaluator: ModuleType,
    workflow: Mapping[str, Any],
    **overrides: Any,
) -> dict[str, Any]:
    """Return the effective projection of a workflow for one set of inputs.

    Args:
        evaluator: The ``gha_expr`` module.
        workflow: The parsed workflow.
        **overrides: Input values that replace the defaults.

    Returns:
        Workflow-level fields and, per job, its rendered fields and the steps
        that can run.
    """
    context = _context(workflow, **overrides)
    jobs = {}
    for job_id, job in workflow["jobs"].items():
        steps = [_project_step(evaluator, step, context) for step in job["steps"]]
        fields = {k: v for k, v in job.items() if k not in ("steps", "concurrency")}
        jobs[job_id] = {
            **_render_all(evaluator, fields, context),
            "concurrency": _render_all(evaluator, job.get("concurrency"), context),
            "steps": [step for step in steps if step is not None],
        }
    call = workflow["on"]["workflow_call"]
    # The egress preset map is generated from scripts/ci/lib/egress/presets.sh
    # and checked by sync-workflow-presets.sh --check; a preset change is not
    # a fold regression, so the frozen baseline does not pin it.
    env = dict(workflow.get("env") or {})
    env.pop("LGTM_CI_EGRESS_PRESETS", None)
    # Same for the approved hook hosts rendered beside it (#1753).
    env.pop("LGTM_CI_EGRESS_HOOK_APPROVED", None)
    return {
        "name": workflow["name"],
        "env": env,
        "permissions": workflow.get("permissions"),
        "secrets": call.get("secrets"),
        "outputs": call.get("outputs"),
        "jobs": jobs,
    }


HARDEN_VERIFY_STEP = "Verify harden-runner agent"
HOOK_JOB = "version-update-hook"
# The hook job appends the caller's hook-allowed-endpoints to its base list
# (#1753). The allow-list renders raw here (this evaluator has no format()),
# so the appended expression is dropped; test_release_hook_egress.py
# evaluates the real expressions and proves every job's host set is the
# base set when the input keeps its empty default.
HOOK_ENDPOINTS_SUFFIX = " ${{ inputs.hook-allowed-endpoints }}"


# The hook step also hands the path list and caps to the hook job's own scope
# check (#1753, fix round 1). Under the defaults all three render empty, which
# the check reads as unset; test_release_hook_egress.py evaluates them.
HOOK_STEP = "Run repo-specific version update script"
HOOK_STEP_ENV = ("HOOK_ALLOWED_PATHS", "HOOK_MAX_DIFF_BYTES", "HOOK_MAX_DIFF_FILES")


def _strip_hook_endpoints(projection: dict[str, Any]) -> dict[str, Any]:
    for step in projection["jobs"][HOOK_JOB]["steps"]:
        if step["name"] == HOOK_STEP:
            for name in HOOK_STEP_ENV:
                assert_that(step["env"].pop(name)).is_equal_to("")
        endpoints = (step.get("with") or {}).get("allowed-endpoints")
        if isinstance(endpoints, str) and endpoints.endswith(HOOK_ENDPOINTS_SUFFIX):
            step["with"]["allowed-endpoints"] = endpoints.removesuffix(
                HOOK_ENDPOINTS_SUFFIX,
            )
    return projection


def _strip_version_step_env(projection: dict[str, Any]) -> dict[str, Any]:
    for job in projection["jobs"].values():
        for step in job["steps"]:
            if step["name"] == VERSION_STEP:
                for name in VERSION_STEP_ENV:
                    step["env"].pop(name)
    return projection


def _strip_harden_verify(projection: dict[str, Any]) -> dict[str, Any]:
    # The generated "Verify harden-runner agent" step (#1203) follows every
    # harden-runner step; its placement and body are pinned by
    # test_harden_runner_verify_contract.py and sync_inline_blocks.py --check,
    # so it is not a fold regression and the frozen baseline does not carry it.
    for job in projection["jobs"].values():
        job["steps"] = [s for s in job["steps"] if s["name"] != HARDEN_VERIFY_STEP]
    return projection


# The optional tooling App credential (#1622): the two secrets, the presence
# flags of each minting job, the generated check and mint steps, and the
# fail-closed token expressions of the tooling consumers.
# validate-tooling-token.sh and sync_inline_blocks.py --check pin them, and a
# caller that passes neither secret falls back to the expressions below, so
# they are not a fold regression and the frozen baseline does not carry them.
TOOLING_APP_PREFIX = "LGTM_CI_TOOLING_APP_"
APP_PREFIX = TOOLING_APP_PREFIX
TOOLING_APP_SECRETS = (f"{APP_PREFIX}CLIENT_ID", f"{APP_PREFIX}PRIVATE_KEY")
TOOLING_APP_STEPS = ("tooling-app-target", "tooling-app-token")
_APP_REQUESTED = (
    "(secrets.LGTM_CI_TOOLING_APP_CLIENT_ID != '' "
    "|| secrets.LGTM_CI_TOOLING_APP_PRIVATE_KEY != '') "
    "&& (steps.tooling-app-token.outputs.token || 'no-tooling-app-token')"
)
_STORED = "secrets.LGTM_CI_TOOLING_TOKEN"
TOOLING_APP_TOKENS = {
    (
        "token",
        "${{ " + _APP_REQUESTED + f" || {_STORED} || github.token }}}}",
    ): "${{ secrets.LGTM_CI_TOOLING_TOKEN || github.token }}",
    (
        "tooling-token",
        "${{ " + _APP_REQUESTED + f" || {_STORED} }}}}",
    ): "${{ secrets.LGTM_CI_TOOLING_TOKEN }}",
}


def _without_tooling_app(workflow: Mapping[str, Any]) -> dict[str, Any]:
    """Return a copy of the workflow as a caller passing no App secret sees it."""
    result: dict[str, Any] = copy.deepcopy(dict(workflow))
    secrets = result["on"]["workflow_call"].get("secrets") or {}
    for name in TOOLING_APP_SECRETS:
        secrets.pop(name)
    replaced = 0
    for job in result["jobs"].values():
        env = job.get("env") or {}
        for name in [key for key in env if key.startswith(TOOLING_APP_PREFIX)]:
            env.pop(name)
        if "env" in job and not env:
            del job["env"]
        job["steps"] = [s for s in job["steps"] if s.get("id") not in TOOLING_APP_STEPS]
        for step in job["steps"]:
            given = step.get("with") or {}
            for (key, value), fallback in TOOLING_APP_TOKENS.items():
                if given.get(key) == value:
                    given[key] = fallback
                    replaced += 1
    assert replaced, "no tooling App token expression found"
    return result


# The hold-auto-merge job (#910) runs only for callers with auto-merge, after
# a red or cancelled run, and the failure report waits for it so a failed or
# cancelled hold is reported. Under the default inputs (auto-merge false) the
# job never starts, so the frozen baseline carries neither; the job's own
# contract is tests/python/test_release_hold_auto_merge_job.py.
HOLD_JOB = "hold-auto-merge"
REPORT_JOB = "report-release-failure"
HOLD_REPORTED = (
    " || needs.hold-auto-merge.result == 'failure'"
    " || needs.hold-auto-merge.result == 'cancelled'"
)


def _strip_hold_job(
    evaluator: ModuleType,
    projection: dict[str, Any],
) -> dict[str, Any]:
    hold = projection["jobs"].pop(HOLD_JOB)
    red = {
        "inputs.auto-merge": False,
        "needs.version-pr.result": "failure",
        "job.status": "failure",
    }
    assert_that(evaluator.evaluate(str(hold["if"]), red)).is_false()
    report = projection["jobs"][REPORT_JOB]
    assert_that(report["needs"].pop()).is_equal_to(HOLD_JOB)
    assert_that(report["if"]).contains(HOLD_REPORTED)
    report["if"] = report["if"].replace(HOLD_REPORTED, "")
    return projection


# The release window and bump-change handling (#1870) are opt-in. Under the
# default inputs the two steps they add cannot run, so their outputs are
# always empty; what the existing steps gained is neutral there: the version
# step's extra clause is true for an empty output, the PR check and the
# revalidation get the default "refuse" and a guard that is off, the summary
# gets empty values and prepare one more output. The frozen baseline carries
# none of it; tests/python/test_release_window_wiring.py and the bats suites
# hold the opt-in behaviour.
WINDOW_STEP = "Decide release window"
LINK_STEP = "Link superseded version PR"
WINDOW_PROCEED = "steps.window.outputs.proceed"
COMPUTING_JOBS = ("prepare", "version-pr")
PR_CHECK_STEP = "Check existing version PR"
REVALIDATE_STEP = "Revalidate before publishing"
SUMMARY_STEP = "Write summary"
SUMMARY_WINDOW_ENV = {
    "WINDOW_STEP": "<steps.window.outcome>",
    "WINDOW_PROCEED": "<steps.window.outputs.proceed>",
    "WINDOW_REASON": "<steps.window.outputs.reason>",
    "WINDOW_FAILURE_REASON": "<steps.window.outputs.failure-reason>",
    "SUPERSEDED_PR": "<steps.revalidate.outputs.superseded-pr>",
    "SUPERSEDED_VERSION": "<steps.revalidate.outputs.superseded-version>",
    "PUBLISH_STEP": "<steps.publish-pr.outcome>",
}


# The review round of #1870 added three more opt-in steps, none of which can
# run under the defaults: "Record release baseline" in both computing jobs,
# and for a supersede caller the publication script with its agent recheck,
# in place of the create-pull-request action. What they hand on is empty
# there: the baseline and the window's candidates reach the PR check and the
# revalidation as empty values, prepare gains one more output, and the steps
# that read the publication's pull request number read the action's first
# and the script's second, which is always empty.
BASELINE_STEP = "Record release baseline"
PUBLISH_STEP = "Publish version PR from the validated head"
PUBLISH_RECHECK = f"Recheck harden-runner agent before {PUBLISH_STEP}"
PUBLISH_NUMBER = "steps.publish-pr.outputs.pull-request-number"
PUBLISH_READERS = ("Verify published version PR", "Hold auto-merge off after a failure")
CANDIDATE_ENV = {
    "WINDOW_REASON": "<steps.window.outputs.reason>",
    "WINDOW_CANDIDATES": "<steps.window.outputs.candidates>",
}
BASELINE_OUTPUT = "steps.baseline.outputs.baseline"
STASH_GUARD_STEP = "Refuse a tooling-ref without the tooling stash script"
# The second review round of #1870 bound a run outside its release window to
# the version PR it saw. Such a run publishes through the script as well, so
# the action and the steps around it carry one more clause; prepare hands its
# window reason and candidates on; the revalidation learns the caller's bump
# mode; and the post-publication check is told whether a verified signature
# is required. Under the defaults the window step never runs, so its reason
# is always empty: the clause is true, the two outputs are empty, the bump
# mode is the input's unchanged default and the signature is not required.
WINDOW_REASON_OUTPUT = "steps.window.outputs.reason"
WINDOW_CANDIDATES_OUTPUT = "steps.window.outputs.candidates"
NOT_OUTSIDE_WINDOW = (
    f"(inputs.release-window == '' || {WINDOW_REASON_OUTPUT} != 'open-candidate')"
)
NOT_SUPERSEDE = f"inputs.bump-change != 'supersede' && {NOT_OUTSIDE_WINDOW} && "
# The agent recheck in front of the action carries the clause too; this
# projection does not hold the generated recheck steps
# (test_harden_runner_verify_contract.py pins each to its publish step).
ACTION_STEPS = (
    "Move tooling checkout out of the workspace before PR creation",
    "Create or update version PR",
)
VERIFY_STEP = "Verify published version PR"


def _without_empty_column(table: list[str], path: str) -> list[str]:
    """Return the rows of an ``if:`` table where ``path`` is empty, without it.

    The step that sets ``path`` never runs under the defaults, so only the
    rows with an empty value can occur; that column is then dropped.

    Args:
        table: The truth table of one step.
        path: The output of an opt-in step.

    Returns:
        The rows that can occur under the defaults, without that column.
    """
    empty = f"{path}="
    assert_that(",".join(table)).contains(empty)
    rows = [row.split(",") for row in table]
    return [
        ",".join(cell for cell in row if cell != empty) for row in rows if empty in row
    ]


def _strip_release_window(projection: dict[str, Any]) -> dict[str, Any]:
    for job in COMPUTING_JOBS:
        steps = _steps(projection, job)
        assert_that(steps).does_not_contain_key(WINDOW_STEP, LINK_STEP, BASELINE_STEP)
        version = steps[VERSION_STEP]
        version["if"] = _without_empty_column(version["if"], WINDOW_PROCEED)
        check = steps[PR_CHECK_STEP]["env"]
        assert_that(check.pop("BUMP_CHANGE")).is_equal_to("refuse")
        for name, placeholder in CANDIDATE_ENV.items():
            assert_that(check.pop(name)).is_equal_to(placeholder)
    outputs = projection["jobs"]["prepare"]["outputs"]
    assert_that(outputs.pop("window-proceed")).is_equal_to(
        "${{ " + WINDOW_PROCEED + " }}",
    )
    assert_that(outputs.pop("release-baseline")).is_equal_to(
        "${{ " + BASELINE_OUTPUT + " }}",
    )
    assert_that(outputs.pop("window-reason")).is_equal_to(
        "${{ " + WINDOW_REASON_OUTPUT + " }}",
    )
    assert_that(outputs.pop("window-candidates")).is_equal_to(
        "${{ " + WINDOW_CANDIDATES_OUTPUT + " }}",
    )
    steps = _steps(projection, "version-pr")
    assert_that(steps).does_not_contain_key(PUBLISH_STEP, PUBLISH_RECHECK)
    # The job token reads successor runs only. Pin the additions before
    # comparing all other env values and permissions with the frozen job.
    permissions = projection["jobs"]["version-pr"]["permissions"]
    assert_that(permissions.pop("actions")).is_equal_to("read")
    for step in (REVALIDATE_STEP, VERIFY_STEP):
        env = steps[step]["env"]
        assert_that(env.pop("RUN_LOOKUP_TOKEN")).is_equal_to("<github.token>")
        assert_that(env.pop("SKIP_PATTERNS")).is_equal_to(r"^chore\(release\):")
        assert_that(env["GH_TOKEN"]).is_equal_to("<steps.app-token.outputs.token>")
    verify = steps[VERIFY_STEP]["env"]
    assert_that(verify.pop("WINDOW_REASON")).is_equal_to(f"<{WINDOW_REASON_OUTPUT}>")
    assert_that(verify.pop("PREVIOUS_HEAD")).is_empty()
    assert_that(steps[SUMMARY_STEP]["env"].pop("HANDOVER_RUN")).is_equal_to(
        "<steps.verify-pr.outputs.handover-run>",
    )
    # A cancelled run and release commits without a tag (#2064).
    assert_that(steps[SUMMARY_STEP]["env"].pop("JOB_STATUS")).is_equal_to(
        "<job.status>",
    )
    assert_that(steps[SUMMARY_STEP]["env"].pop("RELEASE_REASON")).is_equal_to(
        "<steps.guard.outputs.release-reason>",
    )
    assert_that(steps[SUMMARY_STEP]["env"].pop("UNTAGGED_RELEASES")).is_equal_to(
        "<steps.revalidate.outputs.untagged-releases>",
    )
    revalidate = steps[REVALIDATE_STEP]["env"]
    assert_that(revalidate.pop("KNOWN_PR")).is_equal_to(
        "<steps.check-pr.outputs.pr-number>"
    )
    assert_that(revalidate.pop("BUMP_CHANGE")).is_equal_to("refuse")
    assert_that(revalidate.pop("PUBLISH_GUARD")).is_equal_to("false")
    assert_that(revalidate.pop("RELEASE_BASELINE")).is_equal_to(
        f"<{BASELINE_OUTPUT}>",
    )
    for name, placeholder in CANDIDATE_ENV.items():
        assert_that(revalidate.pop(name)).is_equal_to(placeholder)
    assert_that(revalidate.pop("BUMP_MODE")).is_equal_to("auto-from-commits")
    assert_that(steps[VERIFY_STEP]["env"].pop("REQUIRE_SIGNED")).is_equal_to("false")
    # The action and the steps around it run for every run that is not
    # outside a release window; the reason is empty under the defaults.
    for name in ACTION_STEPS:
        steps[name]["if"] = _without_empty_column(
            steps[name]["if"],
            WINDOW_REASON_OUTPUT,
        )
    for name in PUBLISH_READERS:
        steps[name]["if"] = _without_empty_column(steps[name]["if"], PUBLISH_NUMBER)
    # The stash-script guard renders raw (it calls hashFiles): its leading
    # clause, true for every caller but a supersede one, is dropped as text.
    guard = steps[STASH_GUARD_STEP]
    assert_that(guard["if"]).starts_with(f"raw: {NOT_SUPERSEDE}")
    guard["if"] = guard["if"].replace(NOT_SUPERSEDE, "", 1)
    summary = steps[SUMMARY_STEP]["env"]
    for name, placeholder in SUMMARY_WINDOW_ENV.items():
        assert_that(summary.pop(name)).is_equal_to(placeholder)
    return projection


def _steps(projection: Mapping[str, Any], job: str) -> dict[str, dict[str, Any]]:
    return {step["name"]: step for step in projection["jobs"][job]["steps"]}


@pytest.fixture(name="evaluator", scope="module")
def _evaluator(load_script: Callable[[str], ModuleType]) -> ModuleType:
    """Load the ``gha_expr`` evaluator."""
    return load_script("tests/helpers/gha_expr.py")


@pytest.fixture(name="current", scope="module")
def _current() -> dict[str, Any]:
    """Parse the current version-pr workflow."""
    return _load(WORKFLOW)


@pytest.fixture(name="baseline", scope="module")
def _baseline() -> dict[str, Any]:
    """Parse version-pr as it was before the fold."""
    return _load(BASELINE)


# --- default behaviour is unchanged ------------------------------------------


def test_new_inputs_are_optional_with_neutral_defaults(current: dict[str, Any]) -> None:
    """Each folded input is optional, typed, and defaults to today's path."""
    inputs = _inputs(current)
    for name, (kind, default) in (NEW_INPUTS | HOOK_INPUTS | WINDOW_INPUTS).items():
        assert inputs[name]["required"] is False, name
        assert inputs[name]["type"] == kind, name
        assert inputs[name]["default"] == default, name


def test_existing_inputs_keep_type_default_and_required(
    current: dict[str, Any],
    baseline: dict[str, Any],
) -> None:
    """No pre-fold input changed or disappeared (descriptions may)."""
    before, after = _inputs(baseline), _inputs(current)
    assert set(before) <= set(after)
    added = set(NEW_INPUTS) | set(HOOK_INPUTS) | set(WINDOW_INPUTS)
    assert_that(set(after) - set(before)).is_equal_to(added)
    for name, spec in before.items():
        for field in ("type", "default", "required"):
            assert after[name].get(field) == spec.get(field), (name, field)


def test_default_projection_matches_the_pre_fold_workflow(
    evaluator: ModuleType,
    current: dict[str, Any],
    baseline: dict[str, Any],
) -> None:
    """Same runnable steps, if: tables, names, PR title/body and versioning."""
    expected = project(evaluator, baseline)
    actual = _strip_hold_job(
        evaluator,
        _strip_hook_endpoints(
            _strip_harden_verify(
                _strip_version_step_env(
                    _strip_release_window(
                        project(evaluator, _without_tooling_app(current)),
                    ),
                ),
            ),
        ),
    )
    for job in expected["jobs"]:
        assert actual["jobs"][job] == expected["jobs"][job], job
    assert actual == expected


def test_job_name_and_concurrency_stay_static(
    evaluator: ModuleType,
    current: dict[str, Any],
) -> None:
    """A literal job name keeps a skipped job's required context stable."""
    assert "job-name" not in _inputs(current)
    job = current["jobs"]["version-pr"]
    assert job["name"] == "Create Version PR"
    assert "${{" not in job["name"]
    rendered = project(evaluator, current)["jobs"]["version-pr"]
    assert rendered["concurrency"]["group"] == GROUP


@pytest.mark.parametrize("job", ["prepare", "version-pr"])
def test_default_version_step_runs_calculate_version(
    evaluator: ModuleType,
    current: dict[str, Any],
    job: str,
) -> None:
    """Without bump/prerelease-tag the step still runs calculate-version.sh."""
    step = _steps(project(evaluator, current), job)[VERSION_STEP]
    assert step["run"] == f"{TOOLING}/calculate-version.sh"
    assert step["env"]["MAX_BUMP"] == "minor"


def test_calculate_version_ignores_the_added_env() -> None:
    """The env added to the version step cannot steer calculate-version.sh."""
    sources = [RELEASE / "calculate-version.sh"]
    libs = ("log.sh", "github.sh", "release.sh")
    sources += [RELEASE.parent / "lib" / name for name in libs]
    for source in sources:
        text = source.read_text(encoding="utf-8")
        for name in VERSION_STEP_ENV:
            assert name not in text, (source.name, name)


def test_default_pr_body_keeps_an_empty_changelog_empty(
    evaluator: ModuleType,
    current: dict[str, Any],
    baseline: dict[str, Any],
) -> None:
    """An empty generated changelog renders as before, with no placeholder."""

    def body(workflow: Mapping[str, Any]) -> str:
        step = next(
            s
            for s in workflow["jobs"]["version-pr"]["steps"]
            if s.get("name") == "Create or update version PR"
        )
        context = _context(workflow) | {"steps.changelog.outputs.changelog": ""}
        return str(evaluator.render(step["with"]["body"], _Placeholders(context)))

    assert body(current) == body(baseline)
    assert "_No changelog entries._" not in body(current)


# --- new behaviour ------------------------------------------------------------


@pytest.mark.parametrize(
    ("overrides", "script"),
    [
        ({"bump": "explicit", "version": "v2.0.0"}, RESOLVER),
        ({"prerelease-tag": "rc.1"}, RESOLVER),
        ({"bump": "auto-from-commits"}, "calculate-version.sh"),
    ],
)
@pytest.mark.parametrize("job", ["prepare", "version-pr"])
def test_version_step_selects_the_resolver_for_bump_or_prerelease(
    evaluator: ModuleType,
    current: dict[str, Any],
    job: str,
    overrides: dict[str, Any],
    script: str,
) -> None:
    """bump/prerelease-tag route through the multi-ecosystem resolver."""
    step = _steps(project(evaluator, current, **overrides), job)[VERSION_STEP]
    assert step["run"] == f"{TOOLING}/{script}"
    assert (RELEASE / script).is_file()
    assert step["env"]["BUMP_MODE"] == overrides.get("bump", "auto-from-commits")
    assert step["env"]["EXPLICIT_VERSION"] == overrides.get("version", "")
    assert step["env"]["PRERELEASE_TAG"] == overrides.get("prerelease-tag", "")
    assert step["env"]["MAX_BUMP"] == "minor"


@pytest.mark.parametrize("job", ["version-update-hook", "version-pr"])
def test_changelog_false_skips_both_changelog_steps(
    evaluator: ModuleType,
    current: dict[str, Any],
    job: str,
) -> None:
    """changelog: false leaves neither changelog step runnable."""
    enabled = _steps(project(evaluator, current), job)
    disabled = _steps(project(evaluator, current, changelog=False), job)
    for name in ("Generate changelog", "Update CHANGELOG.md"):
        assert name in enabled
        assert name not in disabled
    assert set(enabled) - set(disabled) == {"Generate changelog", "Update CHANGELOG.md"}


def test_changelog_false_marks_the_pr_body(
    evaluator: ModuleType,
    current: dict[str, Any],
) -> None:
    """The PR body says there is no changelog instead of leaving a gap."""
    step = _steps(project(evaluator, current, changelog=False), "version-pr")[
        "Create or update version PR"
    ]
    template = next(
        s
        for s in current["jobs"]["version-pr"]["steps"]
        if s.get("name") == "Create or update version PR"
    )["with"]["body"]
    empty = {"steps.changelog.outputs.changelog": ""}
    context = _Placeholders(_context(current, changelog=False) | empty)
    assert "_No changelog entries._" in evaluator.render(template, context)
    assert "<steps.changelog.outputs.changelog>" in step["with"]["body"]


MANIFESTS = '{"package.json":"npm","VERSION":"raw"}'


@pytest.mark.parametrize(
    "case",
    [
        (
            "version-update-hook",
            "Run ecosystem version updaters",
            "Validate version update script",
            "<needs.prepare.outputs.next-version>",
        ),
        (
            "version-pr",
            "Run ecosystem version updaters",
            "Download version update changes",
            "<steps.version.outputs.next-version>",
        ),
    ],
)
def test_manifests_runs_the_manifest_updaters_after_ecosystems(
    evaluator: ModuleType,
    current: dict[str, Any],
    case: tuple[str, str, str, str],
) -> None:
    """manifests adds the manifests runner right after the ecosystem updaters."""
    job, previous, following, next_version = case
    assert MANIFEST_STEP not in _steps(project(evaluator, current), job)
    projected = project(
        evaluator,
        current,
        manifests=MANIFESTS,
        ecosystems="node",
        **{"version-update-script": "scripts/bump.sh"},
    )
    names = [step["name"] for step in projected["jobs"][job]["steps"]]
    index = names.index(MANIFEST_STEP)
    assert names[index - 1] == previous
    assert names[index + 1] == following
    step = _steps(projected, job)[MANIFEST_STEP]
    assert step["run"] == f"{TOOLING}/ecosystems/_manifests_runner.sh"
    assert step["env"] == {"NEXT_VERSION": next_version, "MANIFESTS": MANIFESTS}


def test_manifest_updater_in_the_hook_job_holds_no_credential(
    current: dict[str, Any],
) -> None:
    """The tokenless hook job stays tokenless with manifests (#849)."""
    hook = current["jobs"]["version-update-hook"]
    step = next(s for s in hook["steps"] if s.get("name") == MANIFEST_STEP)
    text = yaml.safe_dump(step)
    for marker in ("secrets.", "token", "GH_TOKEN", "github.token"):
        assert marker not in text, marker
    assert hook["permissions"] == {"contents": "read"}


@pytest.mark.parametrize(
    ("overrides", "expected"),
    [
        ({}, "false"),
        ({"manifests": MANIFESTS}, "true"),
        ({"ecosystems": "node"}, "true"),
        ({"version-update-script": "scripts/bump.sh"}, "true"),
    ],
)
def test_manifests_count_as_expected_version_files(
    evaluator: ModuleType,
    current: dict[str, Any],
    overrides: dict[str, Any],
    expected: str,
) -> None:
    """A manifests-only caller expects version files, like ecosystems."""
    step = _steps(project(evaluator, current, **overrides), "version-pr")[
        "Check for version file changes"
    ]
    assert step["env"]["EXPECT_VERSION_FILES"] == expected


def test_summary_reports_manifests_without_ecosystems(
    evaluator: ModuleType,
    current: dict[str, Any],
) -> None:
    """The summary lists the manifests when no ecosystems are set."""
    summary = _steps(project(evaluator, current, manifests=MANIFESTS), "version-pr")[
        "Write summary"
    ]
    assert summary["env"]["ECOSYSTEMS"] == MANIFESTS
    projected = project(evaluator, current, manifests=MANIFESTS, ecosystems="node")
    both = _steps(projected, "version-pr")
    assert both["Write summary"]["env"]["ECOSYSTEMS"] == "node"

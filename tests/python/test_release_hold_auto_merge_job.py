# SPDX-License-Identifier: MIT
"""The hold-auto-merge job of reusable-release-version-pr.yml (#910).

A red or cancelled version-PR run must not leave a release pull request that
merges on its own. version-pr's own hold runs before its final harden-runner
recheck, which must stay its last step (#1203), and does not run when the job
is cancelled, killed or never starts. This separate job holds every own
version PR after such a run. These tests evaluate its real ``if:`` with the
repository's expression evaluator and pin its token, isolation and placement.
"""

from __future__ import annotations

import hashlib
import itertools
import json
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
HOLD = "hold-auto-merge"
REPORT = "report-release-failure"
UPSTREAM = ("prepare", "version-update-hook", "version-pr")
MINT = "actions/create-github-app-token@"
TOOLING_MINT = "tooling-app-token"
RELEASE_TOKEN = "steps.app-token.outputs.token"
HARDEN = "step-security/harden-runner@"
CHECKOUT = "actions/checkout@"
HOLD_STEP = "Hold auto-merge off on every own version PR"
HOLD_SCRIPT = ".lgtm-ci-tooling/scripts/ci/release/hold-version-pr-auto-merge.sh"
RECHECK = "Recheck harden-runner agent"
GHE = "example.ghe.com:443"
VERSION_PR_GROUP = "reusable-release-version-pr-${{ github.repository }}"
RESULTS = ("success", "failure", "cancelled", "skipped")
# version-pr's step list (id|name, in order) as #910's hold job found it: the
# job adds nothing to version-pr. A deliberate change to version-pr's steps
# updates this pin in the same pull request: #1830 added "Refuse files under
# the reserved tooling path" after the first checkout; #1870 added "Decide
# release window" before the release base and "Link superseded version PR"
# after the post-publication check, "Record release baseline" before the
# version and the recheck and "Publish version PR from the validated head";
# #2219 made that the one step that publishes and removed the action, its recheck
# and the three steps that moved the tooling out of its way, and added "Refuse tooling
# older than this workflow" before the first step that can write.
_DIGEST_HEAD = "ab9d16838697c0465003c2b224c95d67"
_DIGEST_TAIL = "0ea544fd7bbba3c2db86494e9c311de0"
VERSION_PR_STEPS_SHA256 = _DIGEST_HEAD + _DIGEST_TAIL


@cache
def _workflow() -> dict[str, Any]:
    document: dict[str, Any] = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    return document


def _job(name: str) -> dict[str, Any]:
    job: dict[str, Any] = _workflow()["jobs"][name]
    return job


def _runs(context: dict[str, Any]) -> bool:
    return bool(gha_expr.evaluate(str(_job(HOLD)["if"]), context))


def _context(
    auto_merge: Any,
    prepare: str,
    hook: str,
    version_pr: str,
) -> dict[str, Any]:
    return {
        "inputs.auto-merge": auto_merge,
        "needs.prepare.result": prepare,
        "needs.version-update-hook.result": hook,
        "needs.version-pr.result": version_pr,
    }


# Every green outcome of a run: the no-hook path (prepare and the hook job
# skipped), a hook that was not needed (prepare green, hook skipped) and the
# hook path.
GREEN = (
    ("skipped", "skipped", "success"),
    ("success", "skipped", "success"),
    ("success", "success", "success"),
)


# A green hook job after a skipped prepare (see _red).
IMPOSSIBLE = ("skipped", "success")


def _red() -> list[tuple[str, str, str]]:
    """Return every combination of results that is not a green run.

    The hook job runs only on prepare's green verdict, so a green hook job
    after a skipped prepare cannot happen and is left out.
    """
    return [
        (prepare, hook, version_pr)
        for prepare, hook, version_pr in itertools.product(RESULTS, repeat=3)
        if (prepare, hook, version_pr) not in GREEN and (prepare, hook) != IMPOSSIBLE
    ]


@pytest.mark.parametrize("combo", GREEN)
def test_a_green_run_never_holds(combo: tuple[str, str, str]) -> None:
    """A fully successful run, on any path, does not start the job.

    Args:
        combo: Results of prepare, the hook job and version-pr.
    """
    assert_that(_runs(_context(True, *combo))).is_false()


@pytest.mark.parametrize("combo", _red())
def test_every_red_or_cancelled_run_holds(combo: tuple[str, str, str]) -> None:
    """Any failed, cancelled or upstream-skipped result starts the job.

    Args:
        combo: Results of prepare, the hook job and version-pr.
    """
    for status in ("success", "failure", "cancelled"):
        context = {**_context(True, *combo), "job.status": status}
        assert_that(_runs(context)).described_as(f"{combo} {status}").is_true()


@pytest.mark.parametrize("combo", [*GREEN, *_red()])
@pytest.mark.parametrize("auto_merge", [False, None, ""])
def test_no_auto_merge_never_starts_the_job(
    combo: tuple[str, str, str],
    auto_merge: Any,
) -> None:
    """A caller without auto-merge gets no token-bearing job, whatever failed.

    Args:
        combo: Results of prepare, the hook job and version-pr.
        auto_merge: The input value (false, unset or empty).
    """
    assert_that(_runs(_context(auto_merge, *combo))).is_false()


def test_the_condition_runs_after_a_cancelled_run() -> None:
    """``always()``, not ``!cancelled()``, so a cancelled run still holds."""
    condition = str(_job(HOLD)["if"])
    assert_that(condition).contains("always()").does_not_contain("cancelled()")
    context = {
        **_context(True, "success", "success", "cancelled"),
        "job.status": "cancelled",
    }
    assert_that(_runs(context)).is_true()


def test_the_job_needs_every_upstream_job() -> None:
    """It waits for prepare, the hook job and version-pr, and needs nothing else."""
    assert_that(_job(HOLD)["needs"]).is_equal_to(list(UPSTREAM))


def test_the_job_is_outside_the_version_pr_concurrency_group() -> None:
    """A newer run's pending version-pr cannot replace and cancel the hold."""
    assert_that(_job(HOLD)).does_not_contain_key("concurrency")
    assert_that(_job("version-pr")["concurrency"]).is_equal_to(
        {"group": VERSION_PR_GROUP, "cancel-in-progress": False},
    )


def test_the_job_has_its_own_ten_minute_cap() -> None:
    """A literal 10 minutes, not the caller's timeout-minutes input.

    The short life bounds how long the contents-write token can be used, and
    a caller's low timeout must not cut the hold short.
    """
    assert_that(_job(HOLD)["timeout-minutes"]).is_equal_to(10)
    assert_that(_job("version-pr")["timeout-minutes"]).is_equal_to(
        "${{ inputs.timeout-minutes }}",
    )


def test_the_job_token_is_read_only() -> None:
    """The workflow token asks for contents: read only."""
    assert_that(_job(HOLD)["permissions"]).is_equal_to({"contents": "read"})


def _mints() -> list[dict[str, Any]]:
    return [s for s in _job(HOLD)["steps"] if str(s.get("uses", "")).startswith(MINT)]


def _release_mint() -> dict[str, Any]:
    release = [s for s in _mints() if s.get("id") != TOOLING_MINT]
    assert_that(release).is_length(1)
    return release[0]


def test_the_release_mint_asks_for_exactly_contents_and_pull_requests_write() -> None:
    """One release App mint, scoped to the calling repository, no workflows.

    GitHub refuses ``disablePullRequestAutoMerge`` without contents: write
    (live runs 46597037577 and 46597652982 on #910), so this is the least
    grant that can turn auto-merge off.
    """
    given = _release_mint()["with"]
    permissions = {k: v for k, v in given.items() if k.startswith("permission-")}
    assert_that(permissions).is_equal_to(
        {"permission-contents": "write", "permission-pull-requests": "write"},
    )
    assert_that(given["repositories"]).is_equal_to(
        "${{ github.event.repository.name }}",
    )
    assert_that(given["owner"]).is_equal_to("${{ github.repository_owner }}")
    assert_that(given["private-key"]).is_equal_to(
        "${{ secrets.RELEASE_APP_PRIVATE_KEY }}",
    )


def test_no_workflows_scope_and_the_tooling_mint_reads_only() -> None:
    """No workflows scope anywhere; the tooling mint keeps contents: read only."""
    for step in _mints():
        assert_that(step["with"]).does_not_contain_key("permission-workflows")
    tooling = [s for s in _mints() if s.get("id") == TOOLING_MINT]
    assert_that(tooling).is_length(1)
    given = tooling[0]["with"]
    permissions = {k: v for k, v in given.items() if k.startswith("permission-")}
    assert_that(permissions).is_equal_to({"permission-contents": "read"})


def test_only_the_hold_step_receives_the_release_token() -> None:
    """The write token is minted after the tooling checks and used by one step."""
    steps = _job(HOLD)["steps"]
    users = [s.get("name") for s in steps if RELEASE_TOKEN in json.dumps(s)]
    assert_that(users).is_equal_to([HOLD_STEP])
    names = [s.get("name") for s in steps]
    mint = steps.index(_release_mint())
    assert_that(names.index("Refuse a diverging tooling-ref")).is_less_than(mint)
    assert_that(names.index("Checkout lgtm-ci tooling")).is_less_than(mint)


def test_the_job_runs_no_caller_code() -> None:
    """Only the tooling is checked out; no artifact, no caller path runs."""
    for step in _job(HOLD)["steps"]:
        uses = str(step.get("uses", ""))
        assert_that(uses).does_not_contain("download-artifact")
        if uses.startswith(CHECKOUT):
            assert_that(step["with"]["path"]).is_equal_to(".lgtm-ci-tooling")
            assert_that(step["with"]["repository"]).is_equal_to(
                "${{ job.workflow_repository || 'lgtm-hq/lgtm-ci' }}",
            )
            assert_that(step["with"]["persist-credentials"]).is_false()
        text = json.dumps(step)
        assert_that(text).does_not_contain("version-update-script")
        assert_that(text).does_not_contain("hook-")


@pytest.mark.parametrize(
    ("mode", "endpoints", "expected"),
    [
        ("replace", "", "minimal"),
        ("append", "", "minimal"),
        ("append", GHE, "minimal+ghe"),
        ("replace", GHE, "ghe"),
    ],
)
def test_the_job_keeps_the_minimal_baseline_and_honours_the_caller(
    mode: str,
    endpoints: str,
    expected: str,
) -> None:
    """github-minimal whatever egress-preset says; allowed-endpoints applies (#2287)."""
    steps = _job(HOLD)["steps"]
    harden = [s for s in steps if str(s.get("uses", "")).startswith(HARDEN)]
    assert_that(harden).is_length(1)
    presets = json.loads(_workflow()["env"]["LGTM_CI_EGRESS_PRESETS"])
    minimal = set(presets["github-minimal"].split())
    context = {
        "env.LGTM_CI_EGRESS_PRESETS": _workflow()["env"]["LGTM_CI_EGRESS_PRESETS"],
        "inputs.egress-preset": "release-version-pr",
        "inputs.allowed-endpoints": endpoints,
        "inputs.allowed-endpoints-mode": mode,
        "inputs.hook-allowed-endpoints": "registry.npmjs.org:443",
    }
    value = harden[0]["with"]["allowed-endpoints"]
    reached = set(_text(evaluate(value, context)).split())
    want = {
        "minimal": minimal,
        "minimal+ghe": minimal | {GHE},
        "ghe": {GHE},
    }[expected]
    assert_that(reached).is_equal_to(want)


def test_the_hold_holds_every_own_pr_with_the_release_token() -> None:
    """The hold step runs the hold script over every own PR, then the recheck."""
    steps = _job(HOLD)["steps"]
    names = [s.get("name") for s in steps]
    hold = steps[names.index(HOLD_STEP)]
    assert_that(hold["run"].strip()).is_equal_to(HOLD_SCRIPT)
    env = hold["env"]
    assert_that(env["HOLD_ALL_OWN"]).is_equal_to("true")
    assert_that(env).does_not_contain_key("PR_NUMBER", "BRANCH")
    assert_that(env["GH_TOKEN"]).is_equal_to("${{ steps.app-token.outputs.token }}")
    assert_that(env["RELEASE_AUTHOR"]).is_equal_to(
        "${{ steps.app-token.outputs.app-slug }}[bot]",
    )
    assert_that(env["BRANCH_PREFIX"]).is_equal_to(
        "${{ inputs.release-branch-prefix }}${{ inputs.tag-prefix }}",
    )
    assert_that(env["DEFAULT_BRANCH"]).is_equal_to(
        "${{ github.event.repository.default_branch }}",
    )
    assert_that(names[-2:]).is_equal_to([HOLD_STEP, RECHECK])


@pytest.mark.parametrize(
    ("hold", "reported"),
    [("failure", True), ("cancelled", True), ("success", False), ("skipped", False)],
)
def test_the_failure_report_reports_a_failed_or_cancelled_hold(
    hold: str,
    reported: bool,
) -> None:
    """report-release-failure needs the hold job and fires when it did not hold.

    Args:
        hold: The hold job's result.
        reported: Whether the report must run, the other jobs being green or
            cancelled (not failed).
    """
    report = _job(REPORT)
    assert_that(report["needs"]).is_equal_to([*UPSTREAM, HOLD])
    context = {
        "inputs.report-failures": True,
        "needs.prepare.result": "success",
        "needs.version-update-hook.result": "success",
        "needs.version-pr.result": "cancelled",
        f"needs.{HOLD}.result": hold,
        "job.status": "cancelled",
    }
    assert_that(gha_expr.evaluate(str(report["if"]), context)).is_equal_to(reported)


def test_version_pr_is_unchanged_by_the_hold_job() -> None:
    """version-pr keeps its id, name, needs, permissions and step list."""
    job = _job("version-pr")
    assert_that(job["name"]).is_equal_to("Create Version PR")
    assert_that(job["needs"]).is_equal_to(["prepare", "version-update-hook"])
    assert_that(job["permissions"]).is_equal_to(
        {"contents": "write", "pull-requests": "write", "actions": "read"},
    )
    assert_that(job).does_not_contain_key("outputs")
    listing = "\n".join(f"{s.get('id', '')}|{s.get('name', '')}" for s in job["steps"])
    digest = hashlib.sha256(listing.encode("utf-8")).hexdigest()
    assert_that(digest).is_equal_to(VERSION_PR_STEPS_SHA256)
    assert_that(json.dumps(job)).does_not_contain(HOLD)

# SPDX-License-Identifier: MIT
"""What a version-PR run is bound to between computing and publishing (#1870).

The review round of the release window added four bindings to
``reusable-release-version-pr.yml``: the release tag a run computes from
("Record release baseline"), the version PRs a run outside its window was let
through for (the window step's ``candidates``), the state the release branch
must still be in when a supersede caller's publication writes it
(``expected-head``), and the publication step itself, which for a supersede
caller is ``publish-version-pr.sh`` in place of the create-pull-request
action. The second round bound the version-pr job to the candidate the
prepare job saw, sent every run outside its release window through that
script as an update by number, made a verified signature a condition of
``ready``, and told the baseline how the version is computed. These tests
evaluate the workflow's real ``if:`` and env expressions; the scripts'
behaviour is in the bats suites under ``tests/bats``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import gha_expr
import pytest
from assertpy import assert_that
from release_version_pr_workflow import (
    APP_TOKEN,
    COMPUTING_JOBS,
    OPT_IN_DEFAULTS,
    RELEASE,
    TOOLING,
)
from release_version_pr_workflow import index as _index
from release_version_pr_workflow import render as _render
from release_version_pr_workflow import runs as _runs
from release_version_pr_workflow import step as _step
from release_version_pr_workflow import workflow as _workflow

DOCS = Path(__file__).resolve().parents[2] / "docs/guides/release-window.md"
WINDOW = "Decide release window"
GUARD = "Guard release commit"
BASELINE = "Record release baseline"
VERSION = "Calculate next version"
PR_CHECK = "Check existing version PR"
REVALIDATE = "Revalidate before publishing"
STASH = "Move tooling checkout out of the workspace before PR creation"
ACTION = "Create or update version PR"
SCRIPT = "Publish version PR from the validated head"
VERIFY = "Verify published version PR"
SUMMARY = "Write summary"
HOLD_STEP = "Hold auto-merge off after a failure"
HOLD_JOB = "hold-auto-merge"
DEFAULTS: dict[str, Any] = OPT_IN_DEFAULTS | {"inputs.auto-merge": False}
# Every earlier step agreed that this run publishes.
PUBLISHING: dict[str, Any] = {
    "steps.guard.outputs.is-release-commit": "false",
    "steps.check-pr.outputs.pr-exists": "false",
    "steps.version.outputs.release-needed": "true",
    "steps.changes.outputs.has-pr-changes": "true",
    "steps.mq-check.outputs.skip-branch-update": "",
    "steps.revalidate.outputs.publish": "true",
}
OPT_INS = [("scheduled", "refuse"), ("", "supersede"), ("scheduled", "supersede")]


def _opted_in(window: str, bump_change: str) -> dict[str, Any]:
    return DEFAULTS | {
        "inputs.release-window": window,
        "inputs.bump-change": bump_change,
    }


# --- the release baseline -----------------------------------------------------


@pytest.mark.parametrize("job", COMPUTING_JOBS)
def test_the_baseline_is_recorded_right_before_the_version_is_computed(
    job: str,
) -> None:
    """Nothing fetches between the record and the computation it describes.

    Args:
        job: Job that computes the version.
    """
    assert_that(_index(job, GUARD)).is_less_than(_index(job, BASELINE))
    assert_that(_index(job, BASELINE) + 1).is_equal_to(_index(job, VERSION))
    step = _step(job, BASELINE)
    assert_that(step["id"]).is_equal_to("baseline")
    assert_that(step["run"]).is_equal_to(f"{TOOLING}/record-release-baseline.sh")
    assert_that((RELEASE / "record-release-baseline.sh").is_file()).is_true()
    assert_that(step["env"]["TAG_PREFIX"]).is_equal_to("${{ inputs.tag-prefix }}")
    # It reads local tags only: no token reaches it.
    assert_that(step["env"]).does_not_contain_key("GH_TOKEN")
    assert_that(step).does_not_contain_key("uses")


@pytest.mark.parametrize("job", COMPUTING_JOBS)
@pytest.mark.parametrize(("window", "bump_change"), OPT_INS)
def test_either_opt_in_records_the_baseline_for_a_run_that_computes(
    job: str,
    window: str,
    bump_change: str,
) -> None:
    """The step runs exactly when the version step will, for an opted-in caller.

    Args:
        job: Job that computes the version.
        window: The ``release-window`` input.
        bump_change: The ``bump-change`` input.
    """
    context = _opted_in(window, bump_change) | {
        "steps.guard.outputs.is-release-commit": "false",
    }
    for proceed in ("true", ""):
        bound = context | {"steps.window.outputs.proceed": proceed}
        assert_that(_runs(job, BASELINE, bound)).is_true()
        assert_that(_runs(job, VERSION, bound)).is_true()
    outside = context | {"steps.window.outputs.proceed": "false"}
    assert_that(_runs(job, BASELINE, outside)).is_false()
    release_commit = context | {"steps.guard.outputs.is-release-commit": "true"}
    assert_that(_runs(job, BASELINE, release_commit)).is_false()


@pytest.mark.parametrize("job", COMPUTING_JOBS)
def test_without_the_inputs_no_baseline_is_recorded(job: str) -> None:
    """A caller that did not opt in never runs the step.

    Args:
        job: Job that computes the version.
    """
    context = DEFAULTS | {"steps.guard.outputs.is-release-commit": "false"}
    assert_that(_runs(job, BASELINE, context)).is_false()


def test_the_baseline_is_carried_from_prepare_through_to_the_revalidation() -> None:
    """One tag from the computation to the publication, across the hook job."""
    outputs = _workflow()["jobs"]["prepare"]["outputs"]
    assert_that(outputs["release-baseline"]).is_equal_to(
        "${{ steps.baseline.outputs.baseline }}",
    )
    assert_that(_step("prepare", BASELINE)["env"]).does_not_contain_key(
        "EXPECTED_BASELINE",
    )
    env = _step("version-pr", BASELINE)["env"]
    assert_that(env["EXPECTED_BASELINE"]).is_equal_to(
        "${{ needs.prepare.outputs.release-baseline }}",
    )
    revalidate = _step("version-pr", REVALIDATE)["env"]
    assert_that(revalidate["RELEASE_BASELINE"]).is_equal_to(
        "${{ steps.baseline.outputs.baseline }}",
    )


@pytest.mark.parametrize(("window", "bump_change"), OPT_INS)
def test_whenever_the_publish_guard_is_on_a_baseline_was_recorded(
    window: str,
    bump_change: str,
) -> None:
    """The revalidation requires a baseline with the guard: the step ran.

    Args:
        window: The ``release-window`` input.
        bump_change: The ``bump-change`` input.
    """
    context = _opted_in(window, bump_change) | PUBLISHING
    env = _step("version-pr", REVALIDATE)["env"]
    assert_that(_render(env["PUBLISH_GUARD"], context)).is_equal_to("true")
    assert_that(_runs("version-pr", REVALIDATE, context)).is_true()
    assert_that(_runs("version-pr", BASELINE, context)).is_true()
    text = (RELEASE / "revalidate-version-pr.sh").read_text(encoding="utf-8")
    assert_that(text).contains('"$PUBLISH_GUARD" == "true" && -z "$RELEASE_BASELINE"')


# --- the candidates of a run outside its window -------------------------------


@pytest.mark.parametrize(
    ("job", "name"),
    [("prepare", PR_CHECK), ("version-pr", PR_CHECK), ("version-pr", REVALIDATE)],
)
def test_the_window_candidates_reach_every_step_that_could_create_a_pr(
    job: str,
    name: str,
) -> None:
    """The permission to go on outside the window travels with its candidates.

    Args:
        job: Job the step is in.
        name: Step that decides whether a version PR is published.
    """
    env = _step(job, name)["env"]
    assert_that(env["WINDOW_REASON"]).is_equal_to("${{ steps.window.outputs.reason }}")
    assert_that(env["WINDOW_CANDIDATES"]).is_equal_to(
        "${{ steps.window.outputs.candidates }}",
    )
    assert_that(_index(job, WINDOW)).is_less_than(_index(job, name))


@pytest.mark.parametrize(
    "script", ["check-existing-version-pr.sh", "revalidate-version-pr.sh"]
)
def test_the_scripts_bind_an_open_candidate_run_to_its_candidates(script: str) -> None:
    """Both read the reason and stop a run whose candidates changed.

    Args:
        script: Script that decides whether a version PR is published.
    """
    text = (RELEASE / script).read_text(encoding="utf-8")
    assert_that(text).contains('"$WINDOW_REASON" == "open-candidate"')
    assert_that(text).contains('rs_require_same_candidates "$WINDOW_CANDIDATES"')


# --- the publication step -----------------------------------------------------


@pytest.mark.parametrize(
    ("window", "bump_change", "writer"),
    [
        ("", "refuse", ACTION),
        ("scheduled", "refuse", ACTION),
        ("", "supersede", SCRIPT),
        ("scheduled", "supersede", SCRIPT),
    ],
)
def test_exactly_one_step_publishes_and_supersede_picks_the_script(
    window: str,
    bump_change: str,
    writer: str,
) -> None:
    """A supersede caller never reaches the action, and nobody else the script.

    Args:
        window: The ``release-window`` input.
        bump_change: The ``bump-change`` input.
        writer: The step that publishes for these inputs.
    """
    context = _opted_in(window, bump_change) | PUBLISHING
    ran = [name for name in (ACTION, SCRIPT) if _runs("version-pr", name, context)]
    assert_that(ran).is_equal_to([writer])
    # The tooling is moved out only for the action, which commits the work tree.
    assert_that(_runs("version-pr", STASH, context)).is_equal_to(writer == ACTION)


@pytest.mark.parametrize("bump_change", ["refuse", "supersede"])
@pytest.mark.parametrize(
    "blocked",
    [
        {"steps.revalidate.outputs.publish": "false"},
        {"steps.revalidate.outputs.publish": ""},
        {"steps.mq-check.outputs.skip-branch-update": "true"},
        {"steps.changes.outputs.has-pr-changes": "false"},
        {"steps.version.outputs.release-needed": ""},
        {"steps.guard.outputs.is-release-commit": "true"},
    ],
)
def test_neither_step_publishes_unless_the_revalidation_said_so(
    bump_change: str,
    blocked: dict[str, str],
) -> None:
    """Both publication steps share every gate before them.

    Args:
        bump_change: The ``bump-change`` input.
        blocked: One gate that is not passed.
    """
    context = _opted_in("", bump_change) | PUBLISHING | blocked
    assert_that(_runs("version-pr", ACTION, context)).is_false()
    assert_that(_runs("version-pr", SCRIPT, context)).is_false()


def test_the_script_writes_only_from_the_state_the_revalidation_saw() -> None:
    """It gets the validated head, the validated tree and base, and the own PR."""
    assert_that(_index("version-pr", REVALIDATE)).is_less_than(
        _index("version-pr", SCRIPT)
    )
    step = _step("version-pr", SCRIPT)
    assert_that(step["id"]).is_equal_to("publish-pr")
    assert_that(step["run"]).is_equal_to(f"{TOOLING}/publish-version-pr.sh")
    assert_that((RELEASE / "publish-version-pr.sh").is_file()).is_true()
    assert_that(step).does_not_contain_key("uses")
    env = step["env"]
    assert_that(env["EXPECTED_HEAD"]).is_equal_to(
        "${{ steps.revalidate.outputs.expected-head }}",
    )
    assert_that(env["PR_NUMBER"]).is_equal_to(
        "${{ steps.revalidate.outputs.pr-number }}"
    )
    assert_that(env["BASE_SHA"]).is_equal_to("${{ steps.base.outputs.base-sha }}")
    assert_that(env["PREPARED_TREE"]).is_equal_to(
        "${{ steps.prepared-tree.outputs.tree }}",
    )
    assert_that(env["GH_TOKEN"]).is_equal_to(APP_TOKEN)
    text = (RELEASE / "publish-version-pr.sh").read_text(encoding="utf-8")
    assert_that(text).contains('--force-with-lease="refs/heads/${BRANCH}:${LEASE}"')


def test_the_script_publishes_the_same_pull_request_as_the_action() -> None:
    """Same branch, base, body, labels and commit title: only the write differs."""
    action = _step("version-pr", ACTION)["with"]
    env = _step("version-pr", SCRIPT)["env"]
    assert_that(env["PR_BODY"]).is_equal_to(action["body"])
    assert_that(env["PR_LABELS"]).is_equal_to(action["labels"])
    assert_that(env["DEFAULT_BRANCH"]).is_equal_to(action["base"])
    context = {
        "inputs.release-branch-prefix": "release/",
        "inputs.tag-prefix": "v",
        "steps.version.outputs.next-version": "1.2.3",
    }
    branch = _render(action["branch"], context).strip()
    assert_that(_render(env["BRANCH"], context)).is_equal_to(branch)
    assert_that(branch).is_equal_to("release/v1.2.3")
    title = " ".join(_render(action["commit-message"], context).split())
    assert_that(title).is_equal_to("chore(release): version 1.2.3")
    text = (RELEASE / "publish-version-pr.sh").read_text(encoding="utf-8")
    assert_that(text).contains('TITLE="chore(release): version ${NEXT_VERSION}"')
    # Signed like the action's commit: through the API, with no custom author.
    assert_that(action["sign-commits"]).is_true()
    assert_that(text).contains("git/commits")
    assert_that(text).does_not_contain("author:")


@pytest.mark.parametrize(
    ("action_number", "script_number", "expected"),
    [("43", "", "43"), ("", "44", "44"), ("", "", "41")],
)
def test_the_post_publication_check_reads_whichever_step_published(
    action_number: str,
    script_number: str,
    expected: str,
) -> None:
    """The PR and head to verify come from the step that ran, else the revalidation.

    Args:
        action_number: The action's pull request number.
        script_number: The script's pull request number.
        expected: The pull request the check verifies.
    """
    context = {
        "steps.create-pr.outputs.pull-request-number": action_number,
        "steps.create-pr.outputs.pull-request-head-sha": action_number and "a" * 40,
        "steps.publish-pr.outputs.pull-request-number": script_number,
        "steps.publish-pr.outputs.pull-request-head-sha": script_number and "b" * 40,
        "steps.revalidate.outputs.pr-number": "41",
        "steps.revalidate.outputs.pr-head": "c" * 40,
        "steps.revalidate.outputs.outcome": "unchanged",
        "steps.mq-check.outputs.queued": "",
        "steps.stash-tooling.outputs.digest": "",
    }
    env = _step("version-pr", VERIFY)["env"]
    assert_that(_render(env["PR_NUMBER"], context)).is_equal_to(expected)
    heads = {"43": "a" * 40, "44": "b" * 40, "41": "c" * 40}
    assert_that(_render(env["EXPECTED_HEAD"], context)).is_equal_to(heads[expected])
    # A previous head is meaningful only on an update of that same PR.
    update = context | {"steps.revalidate.outputs.publish": "true"}
    assert_that(_render(env["PREVIOUS_HEAD"], update)).is_empty()
    update["steps.revalidate.outputs.pr-number"] = expected
    assert_that(_render(env["PREVIOUS_HEAD"], update)).is_equal_to(
        "c" * 40 if action_number or script_number else "",
    )
    assert_that(_runs("version-pr", VERIFY, context)).is_true()
    summary = _step("version-pr", SUMMARY)["env"]
    url = {
        "steps.create-pr.outputs.pull-request-url": action_number and "action-url",
        "steps.publish-pr.outputs.pull-request-url": script_number and "script-url",
    }
    assert_that(_render(summary["PR_URL"], url)).is_equal_to(
        {"43": "action-url", "44": "script-url", "41": ""}[expected],
    )


@pytest.mark.parametrize(
    "known",
    [
        {"steps.publish-pr.outputs.pull-request-number": "44"},
        {"steps.publish-pr.outcome": "failure"},
        {"steps.create-pr.outcome": "failure"},
    ],
)
def test_a_red_job_holds_the_pr_a_failed_publication_may_have_left(
    known: dict[str, str],
) -> None:
    """The catch-all hold covers the script as it covers the action.

    Args:
        known: What the job knows about its publication when it fails.
    """
    context = {"job.status": "failure", "steps.stash-tooling.outputs.digest": ""}
    assert_that(_runs("version-pr", HOLD_STEP, context | known)).is_true()
    assert_that(_runs("version-pr", HOLD_STEP, context)).is_false()
    env = _step("version-pr", HOLD_STEP)["env"]
    assert_that(env["PR_NUMBER"]).contains(
        "steps.publish-pr.outputs.pull-request-number"
    )


def test_the_summary_names_a_failed_baseline_or_publication_step() -> None:
    """Neither added step can fail without the summary giving its reason."""
    env = _step("version-pr", SUMMARY)["env"]
    assert_that(env["PUBLISH_STEP"]).is_equal_to("${{ steps.publish-pr.outcome }}")
    assert_that(env["EARLY_FAILURE"]).contains("steps.baseline.outcome == 'failure'")
    assert_that(env["FAILURE_REASON"]).contains(
        "steps.baseline.outputs.failure-reason",
        "steps.publish-pr.outputs.failure-reason",
    )


@pytest.mark.parametrize(
    ("context", "early"),
    [
        ({"job.status": "failure", "steps.version.outcome": "failure"}, "true"),
        # A failed updater or tooling guard has no step ID to name.
        ({"job.status": "failure", "steps.revalidate.outcome": "skipped"}, "true"),
        ({"job.status": "failure", "steps.revalidate.outcome": "failure"}, "false"),
        ({"job.status": "failure", "steps.revalidate.outcome": "success"}, "false"),
        ({"job.status": "success", "steps.revalidate.outcome": "skipped"}, "false"),
    ],
)
def test_a_failure_before_publishing_reaches_the_summary(
    context: dict[str, Any],
    early: str,
) -> None:
    """A step that fails before the revalidation is never a skip (#2064).

    Args:
        context: Job status and step outcomes when the summary is written.
        early: The rendered ``EARLY_FAILURE``.
    """
    env = _step("version-pr", SUMMARY)["env"]
    assert_that(_render(env["EARLY_FAILURE"], context).lower()).is_equal_to(early)


@pytest.mark.parametrize(
    ("outcome", "reason"),
    [("failure", "version-calculation-failed"), ("success", ""), ("skipped", "")],
)
def test_a_failed_calculation_is_named_in_the_summary(
    outcome: str,
    reason: str,
) -> None:
    """The version step writes no reason of its own (#2064).

    Args:
        outcome: Outcome of the version step.
        reason: The rendered ``FAILURE_REASON``.
    """
    env = _step("version-pr", SUMMARY)["env"]
    rendered = _render(env["FAILURE_REASON"], {"steps.version.outcome": outcome})
    assert_that(rendered).is_equal_to(reason)


def test_untagged_releases_reach_the_summary() -> None:
    """What the guard and the revalidation found is written down (#2064)."""
    env = _step("version-pr", SUMMARY)["env"]
    assert_that(env["UNTAGGED_RELEASES"]).is_equal_to(
        "${{ steps.revalidate.outputs.untagged-releases }}",
    )
    assert_that(env["RELEASE_REASON"]).is_equal_to(
        "${{ steps.guard.outputs.release-reason }}",
    )


# --- a denied urgent dispatch and the hold job --------------------------------


@pytest.mark.parametrize(
    ("needs", "path"),
    [
        (
            {
                "needs.prepare.result": "skipped",
                "needs.version-update-hook.result": "skipped",
                "needs.version-pr.result": "failure",
            },
            "no hook: the window step fails in version-pr",
        ),
        (
            {
                "needs.prepare.result": "failure",
                "needs.version-update-hook.result": "skipped",
                "needs.version-pr.result": "skipped",
            },
            "hook: the window step fails in prepare",
        ),
    ],
)
def test_a_denied_urgent_dispatch_starts_the_hold_job_for_an_auto_merge_caller(
    needs: dict[str, str],
    path: str,
) -> None:
    """The refusal is red, and a red run holds every open own version PR.

    The window step refuses before it reads anything, but the run is not
    without effect: with ``auto-merge: true`` the hold job turns auto-merge
    off on an open candidate. The docs' event table says so.

    Args:
        needs: Results of the jobs the hold job waits for.
        path: Which job the window step failed in.
    """
    hold = _workflow()["jobs"][HOLD_JOB]
    context = {"job.status": "failure"} | needs
    armed = context | {"inputs.auto-merge": True}
    assert_that(gha_expr.evaluate(str(hold["if"]), armed)).described_as(path).is_true()
    unarmed = context | {"inputs.auto-merge": False}
    assert_that(gha_expr.evaluate(str(hold["if"]), unarmed)).is_false()
    steps = {step.get("name"): step for step in hold["steps"]}
    held = steps["Hold auto-merge off on every own version PR"]
    assert_that(held["run"]).is_equal_to(f"{TOOLING}/hold-version-pr-auto-merge.sh")
    assert_that(held["env"]["HOLD_ALL_OWN"]).is_equal_to("true")


def test_the_event_table_names_the_hold_job_for_a_denied_dispatch() -> None:
    """The docs no longer call a denied urgent dispatch free of side effects."""
    text = DOCS.read_text(encoding="utf-8")
    start = text.index("{#release-window}")
    section = text[start : text.index("<!-- End guidance -->", start)]
    rows = [line for line in section.splitlines() if "actor not listed" in line]
    assert_that(rows).is_length(1)
    assert_that(rows[0]).contains("hold-auto-merge").does_not_contain(
        "nothing read or written",
    )
    assert_that(section).does_not_contain("nothing read or written")


# --- second review round: bound to the candidate, the signature, the bump mode -

WINDOW_REASONS = ["", "scheduled", "urgent", "open-candidate"]
PREPARE_CHECK_ENV = "DEFER_CONFLICTS"


def _outside_window(reason: str) -> dict[str, Any]:
    return {"steps.window.outputs.reason": reason}


@pytest.mark.parametrize("bump_change", ["refuse", "supersede"])
@pytest.mark.parametrize("reason", WINDOW_REASONS)
def test_a_run_outside_its_window_never_reaches_the_action(
    bump_change: str,
    reason: str,
) -> None:
    """Outside the window the script publishes, whatever ``bump-change`` is.

    The action opens a pull request when it finds none; a run outside its
    window may only update the one it went on for.

    Args:
        bump_change: The ``bump-change`` input.
        reason: The window step's ``reason`` output.
    """
    context = _opted_in("scheduled", bump_change) | PUBLISHING | _outside_window(reason)
    by_script = bump_change == "supersede" or reason == "open-candidate"
    writer = SCRIPT if by_script else ACTION
    ran = [name for name in (ACTION, SCRIPT) if _runs("version-pr", name, context)]
    assert_that(ran).is_equal_to([writer])
    # The tooling is moved out only for the action, which commits the work tree.
    assert_that(_runs("version-pr", STASH, context)).is_equal_to(not by_script)


def test_the_script_is_told_what_it_may_do_outside_the_window() -> None:
    """It learns the window reason and whether this run retired a PR."""
    env = _step("version-pr", SCRIPT)["env"]
    assert_that(env["WINDOW_REASON"]).is_equal_to("${{ steps.window.outputs.reason }}")
    assert_that(env["SUPERSEDED_PR"]).is_equal_to(
        "${{ steps.revalidate.outputs.superseded-pr }}",
    )
    text = (RELEASE / "publish-version-pr.sh").read_text(encoding="utf-8")
    assert_that(text).contains(
        '"$OUTSIDE_WINDOW" == "true" && -z "$PR_NUMBER" && -z "$SUPERSEDED_PR"',
    )


def test_the_script_requires_a_verified_commit_before_it_writes_the_branch() -> None:
    """The refusal of an unverified commit comes before the branch write."""
    text = (RELEASE / "publish-version-pr.sh").read_text(encoding="utf-8")
    refusal = text.index('rs_fail "release commit not signed"')
    write = text.index('--force-with-lease="refs/heads/${BRANCH}:${LEASE}"')
    assert_that(refusal).is_less_than(write)
    # No warning path and no host exception are left.
    assert_that(text).does_not_contain("github_annotation")
    assert_that(text).does_not_contain("rs_host_signs_app_commits")
    # The write is confirmed from git's own report, not from its exit status.
    assert_that(text).contains("--porcelain")


@pytest.mark.parametrize(
    ("window", "bump_change", "reason", "expected"),
    [
        ("", "refuse", "", "false"),
        ("scheduled", "refuse", "scheduled", "false"),
        ("scheduled", "refuse", "urgent", "false"),
        ("scheduled", "refuse", "open-candidate", "true"),
        ("", "supersede", "", "true"),
        ("scheduled", "supersede", "scheduled", "true"),
        ("scheduled", "supersede", "open-candidate", "true"),
    ],
)
def test_ready_needs_a_verified_signature_wherever_the_script_publishes(
    window: str,
    bump_change: str,
    reason: str,
    expected: str,
) -> None:
    """``REQUIRE_SIGNED`` follows the rule that picks the publication step.

    Args:
        window: The ``release-window`` input.
        bump_change: The ``bump-change`` input.
        reason: The window step's ``reason`` output.
        expected: The rendered ``REQUIRE_SIGNED``.
    """
    context = _opted_in(window, bump_change) | _outside_window(reason)
    env = _step("version-pr", VERIFY)["env"]
    assert_that(_render(env["REQUIRE_SIGNED"], context)).is_equal_to(expected)
    by_script = _runs("version-pr", SCRIPT, context | PUBLISHING)
    assert_that(by_script).is_equal_to(expected == "true")


def test_auto_merge_is_enabled_only_for_a_pr_the_check_called_ready() -> None:
    """The signature check sits in the step whose ``ready`` gates auto-merge."""
    condition = str(_step("version-pr", "Enable auto-merge")["if"])
    assert_that(condition).contains("steps.verify-pr.outputs.ready == 'true'")
    text = (RELEASE / "verify-published-version-pr.sh").read_text(encoding="utf-8")
    proof = text.index("rs_require_unmodified_own_pr")
    ready = text.index('emit "true" "ready"')
    assert_that(proof).is_less_than(ready)


def test_prepare_hands_its_window_reason_and_candidates_to_version_pr() -> None:
    """version-pr is bound to what prepare saw, not to a list of its own."""
    outputs = _workflow()["jobs"]["prepare"]["outputs"]
    assert_that(outputs["window-reason"]).is_equal_to(
        "${{ steps.window.outputs.reason }}",
    )
    assert_that(outputs["window-candidates"]).is_equal_to(
        "${{ steps.window.outputs.candidates }}",
    )
    env = _step("version-pr", WINDOW)["env"]
    assert_that(env["PREPARE_RESULT"]).is_equal_to("${{ needs.prepare.result }}")
    assert_that(env["PREPARE_PROCEED"]).is_equal_to(
        "${{ needs.prepare.outputs.window-proceed }}",
    )
    assert_that(env["PREPARE_REASON"]).is_equal_to(
        "${{ needs.prepare.outputs.window-reason }}",
    )
    assert_that(env["PREPARE_CANDIDATES"]).is_equal_to(
        "${{ needs.prepare.outputs.window-candidates }}",
    )
    # prepare decides first: it is handed nothing.
    prepare_env = _step("prepare", WINDOW)["env"]
    for name in env:
        if name.startswith("PREPARE_"):
            assert_that(prepare_env).does_not_contain_key(name)
    # The later steps of version-pr read this job's window output, which for
    # a bound run is prepare's list.
    for name in (PR_CHECK, REVALIDATE):
        later = _step("version-pr", name)["env"]
        assert_that(later["WINDOW_CANDIDATES"]).is_equal_to(
            "${{ steps.window.outputs.candidates }}",
        )


@pytest.mark.parametrize("job", COMPUTING_JOBS)
def test_the_baseline_knows_how_the_version_is_computed(job: str) -> None:
    """The bump mode reaches the baseline step of both jobs.

    Args:
        job: A job that computes a version.
    """
    env = _step(job, BASELINE)["env"]
    assert_that(env["BUMP_MODE"]).is_equal_to("${{ inputs.bump }}")
    assert_that(env["TAG_PREFIX"]).is_equal_to("${{ inputs.tag-prefix }}")


def test_the_revalidation_reads_the_calculation_tag_again() -> None:
    """It gets the same bump mode the baseline was recorded with."""
    env = _step("version-pr", REVALIDATE)["env"]
    assert_that(env["BUMP_MODE"]).is_equal_to("${{ inputs.bump }}")
    text = (RELEASE / "revalidate-version-pr.sh").read_text(encoding="utf-8")
    assert_that(text).contains('rs_calculation_baseline "$BASE_SHA"')
    record = (RELEASE / "record-release-baseline.sh").read_text(encoding="utf-8")
    assert_that(record).contains('rs_run_baseline HEAD "$TAG_PREFIX" "$BUMP_MODE"')


def test_prepare_stops_on_an_armed_pr_with_a_read_only_token() -> None:
    """The hook job starts only after prepare's PR check; prepare cannot write."""
    job = _workflow()["jobs"]["prepare"]
    assert_that(job["permissions"]).is_equal_to(
        {"contents": "read", "pull-requests": "read"},
    )
    env = _step("prepare", PR_CHECK)["env"]
    assert_that(env[PREPARE_CHECK_ENV]).is_equal_to("true")
    assert_that(env).does_not_contain_key("HOLD_AUTO_MERGE")
    hook = _workflow()["jobs"]["version-update-hook"]
    assert_that(hook["needs"]).is_equal_to(["prepare"])
    assert_that(str(hook["if"])).is_equal_to(
        "needs.prepare.outputs.hook-needed == 'true'",
    )
    # A failed PR check leaves no output that could start the hook.
    assert_that(str(job["outputs"]["hook-needed"])).contains(
        "steps.check-pr.outputs.pr-exists == 'false'",
    )
    text = (RELEASE / "check-existing-version-pr.sh").read_text(encoding="utf-8")
    armed = text.index('rs_fail "version PR armed"')
    passed_on = text.index('set_github_output "obsolete-pr-number"')
    assert_that(armed).is_less_than(passed_on)


def test_a_red_prepare_starts_the_hold_job_for_an_auto_merge_caller() -> None:
    """The existing hold job is what turns an armed obsolete PR off."""
    condition = str(_workflow()["jobs"][HOLD_JOB]["if"])
    context = {
        "inputs.auto-merge": True,
        "needs.prepare.result": "failure",
        "needs.version-update-hook.result": "skipped",
        "needs.version-pr.result": "skipped",
    }
    assert_that(bool(gha_expr.evaluate(condition, context))).is_true()
    without = context | {"inputs.auto-merge": False}
    assert_that(bool(gha_expr.evaluate(condition, without))).is_false()


def test_tag_recovery_covers_skipping_existing_tags() -> None:
    """The documented retry must let the release and alias steps run (#2148)."""
    policy = DOCS.parents[1] / "release-tag-protection.md"
    recovery = policy.read_text(encoding="utf-8").split("## Recovery", 1)[1]

    assert_that(recovery).contains(
        "skip-if-unchanged: true", "skip-if-unchanged: false"
    )
    assert_that(recovery).contains("caller workflow").does_not_contain(
        "Re-run the failed job"
    )

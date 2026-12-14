# SPDX-License-Identifier: MIT
"""The release window and bump-change wiring of reusable-release-version-pr.yml.

Issue #1870 lets a caller batch releases: ``release-window: scheduled`` opens
a version PR only on a schedule event or an authorized urgent dispatch, and
``bump-change: supersede`` retires an obsolete version PR before its
replacement is published. Both are opt-in. These tests evaluate the real
``if:`` and env expressions of the workflow with the repository's expression
evaluator, so they prove what a caller with and without the inputs gets; the
scripts' own behaviour is covered by the bats suites under
``tests/bats/unit/release`` and ``tests/bats/integration``.
"""

from __future__ import annotations

from functools import cache
from pathlib import Path
from typing import Any

import gha_expr
import pytest
import yaml
from assertpy import assert_that

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github" / "workflows" / "reusable-release-version-pr.yml"
CALLER = ROOT / ".github" / "workflows" / "release-version-pr.yml"
RELEASE = ROOT / "scripts" / "ci" / "release"
TOOLING = ".lgtm-ci-tooling/scripts/ci/release"
COMPUTING_JOBS = ("prepare", "version-pr")
WINDOW = "Decide release window"
VERSION = "Calculate next version"
PR_CHECK = "Check existing version PR"
REVALIDATE = "Revalidate before publishing"
PUBLISH = "Create or update version PR"
VERIFY = "Verify published version PR"
LINK = "Link superseded version PR"
ENABLE = "Enable auto-merge"
SUMMARY = "Write summary"
APP_TOKEN = "${{ steps.app-token.outputs.token }}"
OPT_IN_INPUTS = {
    "release-window": ("string", ""),
    "urgent-release": ("boolean", False),
    "urgent-release-actors": ("string", ""),
    "bump-change": ("string", "refuse"),
}
DEFAULTS: dict[str, Any] = {
    "inputs.release-window": "",
    "inputs.urgent-release": False,
    "inputs.urgent-release-actors": "",
    "inputs.bump-change": "refuse",
}
# Every event a caller can start the version PR workflow on.
EVENTS = ("push", "schedule", "workflow_dispatch", "workflow_run")


@cache
def _workflow() -> dict[str, Any]:
    document: dict[str, Any] = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    return document


def _inputs() -> dict[str, Any]:
    # PyYAML reads the bare key ``on`` as a boolean; the workflow quotes it.
    inputs: dict[str, Any] = _workflow()["on"]["workflow_call"]["inputs"]
    return inputs


def _steps(job: str) -> list[dict[str, Any]]:
    steps: list[dict[str, Any]] = _workflow()["jobs"][job]["steps"]
    return steps


def _step(job: str, name: str) -> dict[str, Any]:
    matches = [step for step in _steps(job) if step.get("name") == name]
    assert_that(matches).described_as(f"{job}: {name}").is_length(1)
    return matches[0]


def _index(job: str, name: str) -> int:
    return [step.get("name") for step in _steps(job)].index(name)


def _runs(job: str, name: str, context: dict[str, Any]) -> bool:
    condition = str(_step(job, name).get("if", "success()"))
    return bool(gha_expr.evaluate(condition, context))


def _render(value: str, context: dict[str, Any]) -> str:
    return str(gha_expr.render(value, context))


# --- inputs -------------------------------------------------------------------


@pytest.mark.parametrize("name", sorted(OPT_IN_INPUTS))
def test_opt_in_inputs_are_optional_with_defaults_that_change_nothing(
    name: str,
) -> None:
    """Each #1870 input is optional, typed, and defaults to today's behaviour.

    Args:
        name: Input name.
    """
    kind, default = OPT_IN_INPUTS[name]
    spec = _inputs()[name]
    assert_that(spec["required"]).is_false()
    assert_that(spec["type"]).is_equal_to(kind)
    assert_that(spec["default"]).is_equal_to(default)
    assert_that(spec["description"]).contains("#1870")


def test_the_repository_own_caller_does_not_opt_in() -> None:
    """lgtm-ci's own releases keep their timing: its caller sets no #1870 input."""
    caller = yaml.safe_load(CALLER.read_text(encoding="utf-8"))
    given = caller["jobs"]["version-pr"]["with"]
    assert_that(set(given) & set(OPT_IN_INPUTS)).is_empty()
    # PyYAML reads the caller's unquoted ``on`` key as the boolean True.
    triggers = caller.get("on", caller.get(True))
    assert_that(triggers).does_not_contain_key("schedule")


# --- default callers ----------------------------------------------------------


@pytest.mark.parametrize("job", COMPUTING_JOBS)
@pytest.mark.parametrize("event", EVENTS)
def test_without_the_inputs_the_window_step_never_runs(job: str, event: str) -> None:
    """A caller that sets neither input never runs the window step, on any event.

    Args:
        job: Job that computes the version.
        event: Triggering event.
    """
    context = DEFAULTS | {"github.event_name": event}
    assert_that(_runs(job, WINDOW, context)).is_false()


@pytest.mark.parametrize("job", COMPUTING_JOBS)
@pytest.mark.parametrize("release_commit", ["true", "false"])
def test_without_the_inputs_the_version_step_runs_exactly_as_before(
    job: str,
    release_commit: str,
) -> None:
    """With the window step skipped, only the release-commit guard decides.

    Args:
        job: Job that computes the version.
        release_commit: The guard's ``is-release-commit`` output.
    """
    context = DEFAULTS | {
        "steps.guard.outputs.is-release-commit": release_commit,
        # A skipped step has no outputs: the path stays unbound (null).
    }
    assert_that(_runs(job, VERSION, context)).is_equal_to(release_commit == "false")


def test_without_the_inputs_the_guards_get_the_refusing_defaults() -> None:
    """The PR check and the revalidation refuse a bump change and guard nothing new."""
    for job in COMPUTING_JOBS:
        env = _step(job, PR_CHECK)["env"]
        assert_that(_render(env["BUMP_CHANGE"], DEFAULTS)).is_equal_to("refuse")
    env = _step("version-pr", REVALIDATE)["env"]
    assert_that(_render(env["BUMP_CHANGE"], DEFAULTS)).is_equal_to("refuse")
    assert_that(_render(env["PUBLISH_GUARD"], DEFAULTS)).is_equal_to("false")


@pytest.mark.parametrize("superseded", ["", "41"])
def test_without_supersede_the_link_step_never_runs(superseded: str) -> None:
    """No caller without ``bump-change: supersede`` reaches the link step.

    Args:
        superseded: The revalidation's ``superseded-pr`` output.
    """
    context = DEFAULTS | {
        "steps.revalidate.outputs.superseded-pr": superseded,
        "steps.create-pr.outputs.pull-request-number": "43",
        "steps.stash-tooling.outputs.digest": "",
    }
    assert_that(_runs("version-pr", LINK, context)).is_false()


@pytest.mark.parametrize(
    "script", ["check-existing-version-pr.sh", "revalidate-version-pr.sh"]
)
def test_the_scripts_default_to_refuse_when_the_env_is_absent(script: str) -> None:
    """An older workflow pin that passes no BUMP_CHANGE gets the old behaviour.

    Args:
        script: Script that reads ``BUMP_CHANGE``.
    """
    text = (RELEASE / script).read_text(encoding="utf-8")
    assert_that(text).contains(': "${BUMP_CHANGE:=refuse}"')


def test_the_revalidation_defaults_to_no_publish_guard() -> None:
    """Without PUBLISH_GUARD the revalidation never asks about other releases."""
    text = (RELEASE / "revalidate-version-pr.sh").read_text(encoding="utf-8")
    assert_that(text).contains(': "${PUBLISH_GUARD:=false}"')


# --- the window ---------------------------------------------------------------


@pytest.mark.parametrize("job", COMPUTING_JOBS)
@pytest.mark.parametrize("event", EVENTS)
def test_with_a_window_the_step_runs_on_every_event(job: str, event: str) -> None:
    """The script, not the workflow, tells a window run from a push.

    Args:
        job: Job that computes the version.
        event: Triggering event.
    """
    context = DEFAULTS | {
        "inputs.release-window": "scheduled",
        "github.event_name": event,
    }
    assert_that(_runs(job, WINDOW, context)).is_true()


@pytest.mark.parametrize("job", COMPUTING_JOBS)
def test_urgent_release_without_a_window_still_reaches_the_script(job: str) -> None:
    """The misconfiguration is refused by the script instead of being ignored.

    Args:
        job: Job that computes the version.
    """
    context = DEFAULTS | {"inputs.urgent-release": True}
    assert_that(_runs(job, WINDOW, context)).is_true()


@pytest.mark.parametrize("job", COMPUTING_JOBS)
@pytest.mark.parametrize(
    ("proceed", "expected"),
    [("true", True), ("false", False), ("", True)],
)
def test_a_no_op_window_skips_the_version_and_so_every_later_step(
    job: str,
    proceed: str,
    expected: bool,
) -> None:
    """Only an explicit ``proceed=false`` stops the run before the version.

    Args:
        job: Job that computes the version.
        proceed: The window step's ``proceed`` output.
        expected: Whether the version step runs.
    """
    context = DEFAULTS | {
        "inputs.release-window": "scheduled",
        "steps.guard.outputs.is-release-commit": "false",
        "steps.window.outputs.proceed": proceed,
    }
    assert_that(_runs(job, VERSION, context)).is_equal_to(expected)


def test_every_step_that_builds_or_publishes_needs_a_computed_version() -> None:
    """No early candidate: without a version nothing is built, published or merged."""
    needs_version = "steps.version.outputs.release-needed == 'true'"
    names = [str(step.get("name", "")) for step in _steps("version-pr")]
    between = names[names.index(PR_CHECK) : names.index(PUBLISH) + 1]
    for name in between:
        condition = " ".join(str(_step("version-pr", name).get("if", "")).split())
        if name.startswith(("Recheck harden-runner", "Notice skipped queued")):
            continue
        assert_that(condition).described_as(name).contains(needs_version)
    # Review, auto-merge and the link all hang off a published or verified PR.
    for name in (VERIFY, LINK):
        condition = " ".join(str(_step("version-pr", name)["if"]).split())
        assert_that(condition).contains("steps.create-pr.outputs.pull-request-number")
    enable = " ".join(str(_step("version-pr", ENABLE)["if"]).split())
    assert_that(enable).contains("steps.verify-pr.outputs.ready == 'true'")


@pytest.mark.parametrize("job", COMPUTING_JOBS)
def test_the_window_is_decided_before_anything_is_computed(job: str) -> None:
    """An unauthorized urgent dispatch fails before the base is even resolved.

    Args:
        job: Job that computes the version.
    """
    assert_that(_index(job, WINDOW)).is_less_than(_index(job, "Resolve release base"))
    assert_that(_index(job, WINDOW)).is_less_than(_index(job, VERSION))


@pytest.mark.parametrize("job", COMPUTING_JOBS)
def test_the_window_step_runs_lgtm_ci_code_with_the_caller_context(job: str) -> None:
    """The step passes the event, the inputs and the actor who triggered the run.

    Args:
        job: Job that computes the version.
    """
    step = _step(job, WINDOW)
    assert_that(step["id"]).is_equal_to("window")
    assert_that(step["run"]).is_equal_to(f"{TOOLING}/decide-release-window.sh")
    assert_that((RELEASE / "decide-release-window.sh").is_file()).is_true()
    env = step["env"]
    assert_that(env["RELEASE_WINDOW"]).is_equal_to("${{ inputs.release-window }}")
    assert_that(env["EVENT_NAME"]).is_equal_to("${{ github.event_name }}")
    assert_that(env["URGENT"]).is_equal_to("${{ inputs.urgent-release }}")
    assert_that(env["URGENT_ACTORS"]).is_equal_to("${{ inputs.urgent-release-actors }}")
    # A re-run by someone else is authorized again: not github.actor.
    assert_that(env["ACTOR"]).is_equal_to("${{ github.triggering_actor }}")
    assert_that(env["GH_TOKEN"]).is_equal_to(APP_TOKEN)
    assert_that(env["BRANCH_PREFIX"]).is_equal_to(
        "${{ inputs.release-branch-prefix }}${{ inputs.tag-prefix }}",
    )


def test_version_pr_keeps_a_no_op_that_prepare_decided() -> None:
    """prepare's decision reaches version-pr, which built no hook diff for a no-op."""
    outputs = _workflow()["jobs"]["prepare"]["outputs"]
    assert_that(outputs["window-proceed"]).is_equal_to(
        "${{ steps.window.outputs.proceed }}",
    )
    env = _step("version-pr", WINDOW)["env"]
    assert_that(env["PREPARE_PROCEED"]).is_equal_to(
        "${{ needs.prepare.outputs.window-proceed }}",
    )
    assert_that(_step("prepare", WINDOW)["env"]).does_not_contain_key("PREPARE_PROCEED")


@pytest.mark.parametrize(
    ("proceed", "release_commit", "needed"),
    [
        ("false", "false", False),
        ("true", "false", True),
        ("", "false", True),
        ("true", "true", False),
    ],
)
def test_the_hook_job_is_not_started_for_a_run_outside_the_window(
    proceed: str,
    release_commit: str,
    needed: bool,
) -> None:
    """No caller code runs for a no-op: prepare skips the version, so no hook.

    Args:
        proceed: The window step's ``proceed`` output.
        release_commit: The guard's ``is-release-commit`` output.
        needed: Whether the hook job starts.
    """
    context = DEFAULTS | {
        "inputs.release-window": "scheduled",
        "steps.guard.outputs.is-release-commit": release_commit,
        "steps.window.outputs.proceed": proceed,
    }
    version_ran = _runs("prepare", VERSION, context)
    hook_needed = str(_workflow()["jobs"]["prepare"]["outputs"]["hook-needed"])
    context |= {
        "steps.check-pr.outputs.pr-exists": "false" if version_ran else "",
        "steps.check-pr.outputs.pr-conflict": "",
        "steps.version.outputs.release-needed": "true" if version_ran else "",
    }
    # A value that is one expression keeps its type: the output is a boolean.
    assert_that(gha_expr.render(hook_needed, context)).is_equal_to(needed)


# --- bump changes -------------------------------------------------------------


@pytest.mark.parametrize(
    ("window", "bump_change", "guard"),
    [
        ("", "refuse", "false"),
        ("scheduled", "refuse", "true"),
        ("", "supersede", "true"),
        ("scheduled", "supersede", "true"),
    ],
)
def test_either_opt_in_turns_the_publish_guard_on(
    window: str,
    bump_change: str,
    guard: str,
) -> None:
    """A windowed or superseding caller never publishes beside an untagged release.

    Args:
        window: The ``release-window`` input.
        bump_change: The ``bump-change`` input.
        guard: Expected ``PUBLISH_GUARD``.
    """
    context = DEFAULTS | {
        "inputs.release-window": window,
        "inputs.bump-change": bump_change,
    }
    env = _step("version-pr", REVALIDATE)["env"]
    assert_that(_render(env["PUBLISH_GUARD"], context)).is_equal_to(guard)
    assert_that(_render(env["BUMP_CHANGE"], context)).is_equal_to(bump_change)


def test_the_obsolete_pr_is_retired_in_the_last_step_before_publication() -> None:
    """Retirement is a write: it sits with the final re-read, not in prepare."""
    assert_that(_index("version-pr", REVALIDATE)).is_less_than(
        _index("version-pr", PUBLISH)
    )
    revalidate = _step("version-pr", REVALIDATE)
    assert_that(revalidate["run"]).is_equal_to(f"{TOOLING}/revalidate-version-pr.sh")
    assert_that(revalidate["env"]["GH_TOKEN"]).is_equal_to(APP_TOKEN)
    # prepare holds a read-only token: it only passes the opt-in on.
    prepare_check = _step("prepare", PR_CHECK)["env"]
    assert_that(prepare_check["DEFER_CONFLICTS"]).is_equal_to("true")
    assert_that(prepare_check).does_not_contain_key("HOLD_AUTO_MERGE")
    permissions = _workflow()["jobs"]["prepare"]["permissions"]
    assert_that(permissions).is_equal_to({"contents": "read", "pull-requests": "read"})


@pytest.mark.parametrize(
    ("bump_change", "superseded", "published", "expected"),
    [
        ("supersede", "41", "43", True),
        ("supersede", "", "43", False),
        ("supersede", "41", "", False),
        ("refuse", "41", "43", False),
    ],
)
def test_the_link_step_runs_only_after_a_retirement_and_a_publication(
    bump_change: str,
    superseded: str,
    published: str,
    expected: bool,
) -> None:
    """The retired PR is linked once its replacement has a number.

    Args:
        bump_change: The ``bump-change`` input.
        superseded: The revalidation's ``superseded-pr`` output.
        published: The publication step's pull request number.
        expected: Whether the link step runs.
    """
    context = DEFAULTS | {
        "inputs.bump-change": bump_change,
        "steps.revalidate.outputs.superseded-pr": superseded,
        "steps.create-pr.outputs.pull-request-number": published,
        "steps.stash-tooling.outputs.digest": "",
    }
    assert_that(_runs("version-pr", LINK, context)).is_equal_to(expected)


def test_the_link_step_still_runs_after_a_failed_post_publication_check() -> None:
    """A red verification leaves the retired PR pointing at its replacement."""
    context = DEFAULTS | {
        "inputs.bump-change": "supersede",
        "steps.revalidate.outputs.superseded-pr": "41",
        "steps.create-pr.outputs.pull-request-number": "43",
        "steps.stash-tooling.outputs.digest": "",
        "job.status": "failure",
    }
    assert_that(_runs("version-pr", LINK, context)).is_true()
    assert_that(
        _runs("version-pr", LINK, context | {"job.status": "cancelled"})
    ).is_false()


def test_the_link_step_needs_a_restored_tooling_checkout() -> None:
    """Like every post-publication tooling step, it never runs a failed restore."""
    context = DEFAULTS | {
        "inputs.bump-change": "supersede",
        "steps.revalidate.outputs.superseded-pr": "41",
        "steps.create-pr.outputs.pull-request-number": "43",
        "steps.stash-tooling.outputs.digest": "abc",
        "steps.restore-tooling.outcome": "failure",
    }
    assert_that(_runs("version-pr", LINK, context)).is_false()
    restored = context | {"steps.restore-tooling.outcome": "success"}
    assert_that(_runs("version-pr", LINK, restored)).is_true()


def test_the_link_step_sits_between_verification_and_auto_merge() -> None:
    """It names the retired PR and its replacement and runs lgtm-ci code only."""
    assert_that(_index("version-pr", VERIFY)).is_less_than(_index("version-pr", LINK))
    assert_that(_index("version-pr", LINK)).is_less_than(_index("version-pr", ENABLE))
    step = _step("version-pr", LINK)
    assert_that(step["run"]).is_equal_to(f"{TOOLING}/link-superseded-version-pr.sh")
    assert_that((RELEASE / "link-superseded-version-pr.sh").is_file()).is_true()
    env = step["env"]
    assert_that(env["SUPERSEDED_PR"]).is_equal_to(
        "${{ steps.revalidate.outputs.superseded-pr }}",
    )
    assert_that(env["PR_NUMBER"]).is_equal_to(
        "${{ steps.create-pr.outputs.pull-request-number }}",
    )


def test_auto_merge_is_enabled_only_on_the_verified_replacement() -> None:
    """One eligible candidate: auto-merge binds to the PR the check verified."""
    env = _step("version-pr", ENABLE)["env"]
    assert_that(env["PR_NUMBER"]).is_equal_to(
        "${{ steps.verify-pr.outputs.pr-number }}"
    )
    assert_that(env["HEAD_SHA"]).is_equal_to("${{ steps.verify-pr.outputs.head-sha }}")
    assert_that(_index("version-pr", REVALIDATE)).is_less_than(
        _index("version-pr", ENABLE)
    )


# --- shared guarantees --------------------------------------------------------


def test_the_release_lock_stays_one_per_repository() -> None:
    """Competing runs still serialize in the job's group and none is cancelled."""
    concurrency = _workflow()["jobs"]["version-pr"]["concurrency"]
    assert_that(concurrency["group"]).is_equal_to(
        "reusable-release-version-pr-${{ github.repository }}",
    )
    assert_that(concurrency["cancel-in-progress"]).is_false()


def test_the_summary_reports_the_window_and_the_retired_pr() -> None:
    """The summary step gets the window decision and the superseded PR."""
    env = _step("version-pr", SUMMARY)["env"]
    assert_that(env["WINDOW_STEP"]).is_equal_to("${{ steps.window.outcome }}")
    assert_that(env["WINDOW_PROCEED"]).is_equal_to(
        "${{ steps.window.outputs.proceed }}"
    )
    assert_that(env["WINDOW_REASON"]).is_equal_to("${{ steps.window.outputs.reason }}")
    assert_that(env["SUPERSEDED_PR"]).is_equal_to(
        "${{ steps.revalidate.outputs.superseded-pr }}",
    )


def test_no_new_step_mints_or_widens_a_token() -> None:
    """The opt-in adds no token, permission or action: two script steps only."""
    for job in COMPUTING_JOBS:
        assert_that(_step(job, WINDOW)).does_not_contain_key("uses")
    assert_that(_step("version-pr", LINK)).does_not_contain_key("uses")
    permissions = _workflow()["jobs"]["version-pr"]["permissions"]
    assert_that(permissions).is_equal_to(
        {"contents": "write", "pull-requests": "write"}
    )


def test_no_new_script_names_github_dot_com_without_a_server_override() -> None:
    """GitHub Enterprise Server: links are built from GITHUB_SERVER_URL."""
    for name in ("decide-release-window.sh", "link-superseded-version-pr.sh"):
        text = (RELEASE / name).read_text(encoding="utf-8")
        for line in text.splitlines():
            if "https://github.com" in line:
                assert_that(line).contains("GITHUB_SERVER_URL:-")

#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Contract tests for reusable-release-version-pr and lgtm-ci caller

load "../../helpers/common"

@test "release-version-pr caller: delegates to same-repo reusable workflow" {
	local workflow="${PROJECT_ROOT}/.github/workflows/release-version-pr.yml"

	run grep -F "uses: ./.github/workflows/reusable-release-version-pr.yml" "$workflow"
	assert_success
}

@test "release-version-pr caller: is CHANGELOG-only (no ecosystems or update script)" {
	local workflow="${PROJECT_ROOT}/.github/workflows/release-version-pr.yml"

	run grep -E '^\s+ecosystems:' "$workflow"
	assert_failure
	run grep -E '^\s+version-update-script:' "$workflow"
	assert_failure
}

@test "release-version-pr caller: passes release app secrets" {
	local workflow="${PROJECT_ROOT}/.github/workflows/release-version-pr.yml"

	run grep -F "RELEASE_APP_ID: \${{ secrets.RELEASE_APP_ID }}" "$workflow"
	assert_success
	run grep -F "RELEASE_APP_PRIVATE_KEY: \${{ secrets.RELEASE_APP_PRIVATE_KEY }}" "$workflow"
	assert_success
}

@test "reusable-release-version-pr: defines workflow_call inputs and secrets" {
	local workflow="${PROJECT_ROOT}/.github/workflows/reusable-release-version-pr.yml"

	run grep -F "workflow_call:" "$workflow"
	assert_success
	run grep -F "ecosystems:" "$workflow"
	assert_success
	run grep -F "ecosystem-config:" "$workflow"
	assert_success
	run awk '
		/^      RELEASE_APP_ID:/ {
			while ((getline line) > 0) {
				if (line ~ /^      [A-Za-z_][A-Za-z0-9_-]+:/) {
					break
				}
				if (line ~ /^        required: false$/) {
					found_app_id = 1
					break
				}
			}
		}
		END { exit !found_app_id }
	' "$workflow"
	assert_success
	run awk '
		/^      RELEASE_APP_PRIVATE_KEY:/ {
			while ((getline line) > 0) {
				if (line ~ /^      [A-Za-z_][A-Za-z0-9_-]+:/) {
					break
				}
				if (line ~ /^        required: true$/) {
					found_private_key = 1
					break
				}
			}
		}
		END { exit !found_private_key }
	' "$workflow"
	assert_success
}

@test "reusable-release-version-pr: creates GitHub App token before authenticated checkout" {
	local workflow="${PROJECT_ROOT}/.github/workflows/reusable-release-version-pr.yml"

	run awk '
		# First mint and first authenticated checkout; prepare and version-pr
		# each mint their own token (#849).
		/- name: Create GitHub App installation token/ && !token_line { token_line = NR; after_token = 1 }
		after_token && !checkout_line && /^      - name: Checkout repository/ {
			in_auth_checkout = 1
		}
		in_auth_checkout && /fetch-depth: 0/ { checkout_line = NR }
		in_auth_checkout && /^      - name:/ && $0 !~ /Checkout repository/ {
			in_auth_checkout = 0
		}
		END { exit !(token_line && checkout_line && token_line < checkout_line) }
	' "$workflow"
	assert_success
	run grep -F "actions/create-github-app-token" "$workflow"
	assert_success
}

@test "reusable-release-version-pr: uses App token for create-pull-request" {
	local workflow="${PROJECT_ROOT}/.github/workflows/reusable-release-version-pr.yml"

	run awk '
		/- name: Create or update version PR/ { in_step = 1 }
		in_step && /peter-evans\/create-pull-request/ { saw_cpr = 1 }
		in_step && /token: \$\{\{ steps\.app-token\.outputs\.token \}\}/ { saw_token = 1 }
		in_step && /^      - name:/ && $0 !~ /Create or update version PR/ { in_step = 0 }
		END { exit !(saw_cpr && saw_token) }
	' "$workflow"
	assert_success
}

@test "reusable-release-version-pr: gates create-pull-request on merge-queue skip" {
	local workflow="${PROJECT_ROOT}/.github/workflows/reusable-release-version-pr.yml"

	run grep -F "check-version-pr-merge-queue.sh" "$workflow"
	assert_success
	run awk '
		/- name: Create or update version PR/ { in_step = 1 }
		in_step && /skip-branch-update != '\''true'\''/ { found = 1; exit }
		in_step && /^      - name:/ && $0 !~ /Create or update version PR/ { in_step = 0 }
		END { exit !found }
	' "$workflow"
	assert_success
}

@test "reusable-release-version-pr: wires CHANGELOG-only expect flag when ecosystems empty" {
	local workflow="${PROJECT_ROOT}/.github/workflows/reusable-release-version-pr.yml"

	run grep -F "EXPECT_VERSION_FILES:" "$workflow"
	assert_success
	run grep -F "inputs.ecosystems != ''" "$workflow"
	assert_success
	run grep -F "inputs.version-update-script != ''" "$workflow"
	assert_success
}

@test "reusable-release-version-pr: uses version-specific release branch prefix" {
	local workflow="${PROJECT_ROOT}/.github/workflows/reusable-release-version-pr.yml"

	run grep -F "release-branch-prefix:" "$workflow"
	assert_success
	run grep -F "steps.version.outputs.next-version" "$workflow"
	assert_success
}

@test "reusable-release-version-pr: serializes with cancel-in-progress false" {
	local workflow="${PROJECT_ROOT}/.github/workflows/reusable-release-version-pr.yml"

	run awk '
		/^  version-pr:/ { in_job = 1 }
		in_job && /^  [A-Za-z_][A-Za-z0-9_-]*:/ && $0 !~ /version-pr:/ { in_job = 0 }
		in_job && /cancel-in-progress: false/ { found_cancel = 1 }
		in_job && /group: reusable-release-version-pr-/ { found_group = 1 }
		END { exit !(found_cancel && found_group) }
	' "$workflow"
	assert_success
}

@test "reusable-release-version-pr: enforces caller-tunable job timeout" {
	local workflow="${PROJECT_ROOT}/.github/workflows/reusable-release-version-pr.yml"

	run grep -F 'default: 20' "$workflow"
	assert_success
	run awk '
		/^  version-pr:/ { in_job = 1 }
		in_job && /^  [A-Za-z_][A-Za-z0-9_-]*:/ && $0 !~ /version-pr:/ { in_job = 0 }
		in_job && /timeout-minutes: \$\{\{ inputs\.timeout-minutes \}\}/ { found = 1; exit }
		END { exit !found }
	' "$workflow"
	assert_success
}

@test "reusable-release-version-pr: runs guard before version calculation" {
	local workflow="${PROJECT_ROOT}/.github/workflows/reusable-release-version-pr.yml"

	run awk '
		/- name: Guard release commit/ { saw_guard = 1 }
		saw_guard && /- name: Calculate next version/ { saw_calc = 1; exit }
		END { exit !saw_calc }
	' "$workflow"
	assert_success
}

@test "reusable-release-version-pr: moves the tooling out before PR creation and back after it" {
	local workflow="${PROJECT_ROOT}/.github/workflows/reusable-release-version-pr.yml"
	require_python_yaml

	# One tooling checkout and one tooling App mint in the job (#1622): the
	# tooling is packed under runner.temp before the PR and restored from that
	# tarball after it, never fetched a second time.
	run "$PY" - "$workflow" <<'PY'
import sys
import yaml

steps = yaml.safe_load(open(sys.argv[1]))["jobs"]["version-pr"]["steps"]
names = [step.get("name") for step in steps]
stash = names.index("Move tooling checkout out of the workspace before PR creation")
create = names.index("Create or update version PR")
restore = names.index("Restore tooling for post-PR steps")
assert stash < create < restore, (stash, create, restore)
assert steps[stash]["id"] == "stash-tooling"
assert steps[stash]["run"] == (
    ".lgtm-ci-tooling/scripts/ci/release/stash-tooling-checkout.sh"
)
# Whenever the tooling was moved out, even after a failed step.
assert steps[restore]["if"] == (
    "always() && steps.stash-tooling.outputs.digest != ''"
), steps[restore]["if"]
assert "uses" not in steps[restore]
assert steps[restore]["env"] == {
    "TARBALL": "${{ runner.temp }}/tooling-stash/tooling.tar.gz",
    "EXPECTED_DIGEST": "${{ steps.stash-tooling.outputs.digest }}",
}
assert "# lgtm-ci-inline:begin verify-extract-hook-tooling" in steps[restore]["run"]
checkouts = [
    i
    for i, step in enumerate(steps)
    if (step.get("with") or {}).get("path") == ".lgtm-ci-tooling"
]
assert len(checkouts) == 1 and checkouts[0] < stash, checkouts
mints = [i for i, step in enumerate(steps) if step.get("id") == "tooling-app-token"]
assert mints == [checkouts[0] - 1], mints
# Every post-PR step that runs the tooling comes after the restore.
for index, step in enumerate(steps):
    if ".lgtm-ci-tooling/" in str(step.get("run", "")) and index > create:
        assert index > restore, step.get("name")
# A tooling-ref predating the stash script fails with a clear error first.
guard = names.index("Refuse a tooling-ref without the tooling stash script")
assert guard == stash - 1, (guard, stash)
assert steps[guard]["if"].startswith(steps[stash]["if"] + " && hashFiles("), steps[guard]["if"]
assert "stash-tooling-checkout.sh') == ''" in steps[guard]["if"]
assert steps[guard]["run"].endswith("; exit 1"), steps[guard]["run"]
# A failed restore (a planted .lgtm-ci-tooling, a changed tarball) stops every
# later step that runs anything from the tooling tree: each runs only when the
# stash never ran (the original checkout is intact) or the restore succeeded.
assert steps[restore]["id"] == "restore-tooling"
gate = (
    "&& (steps.stash-tooling.outputs.digest == ''"
    " || steps.restore-tooling.outcome == 'success')"
)
gated = []
for step in steps[restore + 1 :]:
    text = " ".join(
        str(step.get(key, "")) for key in ("run", "uses", "with", "working-directory")
    )
    if ".lgtm-ci-tooling" in text:
        condition = " ".join(str(step.get("if", "")).split())
        assert condition.endswith(gate), (step.get("name"), condition)
        gated.append(step["name"])
assert gated == [
    "Verify published version PR",
    # #1870: comments on the retired PR; supersede callers only.
    "Link superseded version PR",
    "Get PR author",
    "Request CODEOWNER review",
    "Enable auto-merge",
    "Write summary",
    "Hold auto-merge off after a failure",
], gated
# The gate is added to each step's own condition, never in place of it.
by_name = {step.get("name"): " ".join(str(step.get("if", "")).split()) for step in steps}
assert by_name["Write summary"].startswith("always() && ("), by_name["Write summary"]
# Final fixes: the PR known last (publication, revalidation, first check),
# or a publication that failed without a number.
# #1870: "publication" is the action's step or, for a supersede caller,
# publish-pr; both are read wherever one was.
# #910: review request and author lookup only after the post-publication check.
starts = {
    "Hold auto-merge off after a failure": (
        "failure() && ((steps.create-pr.outputs.pull-request-number"
        " || steps.publish-pr.outputs.pull-request-number"
        " || steps.revalidate.outputs.pr-number || steps.check-pr.outputs.pr-number) != ''"
        " || steps.create-pr.outcome == 'failure'"
        " || steps.publish-pr.outcome == 'failure') && ("
    ),
    "Verify published version PR": (
        "(steps.create-pr.outputs.pull-request-number != ''"
        " || steps.publish-pr.outputs.pull-request-number != ''"
        " || steps.revalidate.outputs.outcome == 'unchanged')"
        " && steps.mq-check.outputs.queued != 'true' && !cancelled() && ("
    ),
}
for name, start in starts.items():
    if not by_name[name].startswith(start):
        raise SystemExit(f"{name}: unexpected condition: {by_name[name]}")
assert by_name["Request CODEOWNER review"].startswith(
    "steps.verify-pr.outputs.ready == 'true' && !cancelled() && ("
), by_name["Request CODEOWNER review"]
assert by_name["Enable auto-merge"].startswith("inputs.auto-merge"), by_name["Enable auto-merge"]
assert by_name["Get PR author"].startswith(
    "steps.verify-pr.outputs.ready == 'true' && !cancelled() && ("
), by_name["Get PR author"]
PY
	assert_success
}

# =============================================================================
# #910: version-PR race, stale publish, exact and fail-closed PR check
# =============================================================================

@test "reusable-release-version-pr #910: both computing jobs resolve the live base before guard, version, PR check" {
	local workflow="${PROJECT_ROOT}/.github/workflows/reusable-release-version-pr.yml"
	require_python_yaml

	run "$PY" - "$workflow" <<'PY'
import sys
import yaml

jobs = yaml.safe_load(open(sys.argv[1]))["jobs"]
for job in ("prepare", "version-pr"):
    steps = jobs[job]["steps"]
    names = [step.get("name") for step in steps]
    order = [
        names.index("Resolve release base"),
        names.index("Guard release commit"),
        names.index("Calculate next version"),
        names.index("Check existing version PR"),
    ]
    assert order == sorted(order), (job, order)
    by_name = dict(zip(names, steps))
    base = by_name["Resolve release base"]
    assert base["id"] == "base", job
    assert base["run"] == ".lgtm-ci-tooling/scripts/ci/release/resolve-release-base.sh", job
    assert base["env"]["DEFAULT_BRANCH"] == "${{ github.event.repository.default_branch }}", job
    guard = by_name["Guard release commit"]["env"]
    assert guard["RELEASE_TIP_CHECK"] == "true", job
    assert guard["TAG_PREFIX"] == "${{ inputs.tag-prefix }}", job
    check = by_name["Check existing version PR"]
    assert check["env"]["RELEASE_AUTHOR"] == "${{ steps.app-token.outputs.app-slug }}[bot]", job
    assert check["env"]["NEXT_VERSION"] == "${{ steps.version.outputs.next-version }}", job
    condition = " ".join(check["if"].split())
    assert "steps.version.outputs.release-needed == 'true'" in condition, (job, condition)
    # #1870: also not outside a release window. The window step runs only
    # for callers that set release-window (or urgent-release); without it
    # the output is empty and the second clause is always true.
    # tests/python/test_release_window_wiring.py evaluates these conditions;
    # here they are pinned as text, with a message instead of a bare assert.
    version_if = " ".join(by_name["Calculate next version"]["if"].split())
    window = by_name["Decide release window"]
    pinned = {
        "version step if": (
            version_if,
            "steps.guard.outputs.is-release-commit == 'false'"
            " && steps.window.outputs.proceed != 'false'",
        ),
        "window step id": (window["id"], "window"),
        "window step if": (
            window["if"],
            "inputs.release-window != '' || inputs.urgent-release",
        ),
        "window step before the release base": (
            names.index("Decide release window") < names.index("Resolve release base"),
            True,
        ),
    }
    for what, (actual, expected) in pinned.items():
        if actual != expected:
            raise SystemExit(f"{job}: {what}: expected {expected!r}, got {actual!r}")

# prepare chooses the base; the hook checks it out; version-pr is bound to it.
assert jobs["prepare"]["outputs"]["base-sha"] == "${{ steps.base.outputs.base-sha }}"
prepare = {s.get("name"): s for s in jobs["prepare"]["steps"]}
assert "EXPECTED_BASE" not in prepare["Resolve release base"]["env"]
hook_checkout = next(
    s for s in jobs["version-update-hook"]["steps"] if s.get("name") == "Checkout repository"
)
assert hook_checkout["with"]["ref"] == (
    "${{ needs.prepare.outputs.base-sha || 'release-base-missing' }}"
), hook_checkout["with"]
vpr = {s.get("name"): s for s in jobs["version-pr"]["steps"]}
assert vpr["Resolve release base"]["env"]["EXPECTED_BASE"] == (
    "${{ needs.prepare.outputs.base-sha }}"
)
PY
	assert_success
}

@test "reusable-release-version-pr #910: publish only after revalidation, review and auto-merge only after the post-publication check" {
	local workflow="${PROJECT_ROOT}/.github/workflows/reusable-release-version-pr.yml"
	require_python_yaml

	run "$PY" - "$workflow" <<'PY'
import sys
import yaml

steps = yaml.safe_load(open(sys.argv[1]))["jobs"]["version-pr"]["steps"]
names = [step.get("name") for step in steps]
by_name = dict(zip(names, steps))


def cond(name):
    return " ".join(str(by_name[name].get("if", "")).split())


order = [
    names.index("Check for version file changes"),
    # Fix round 1: the fresh-state decision comes before the queue decision.
    names.index("Record prepared tree"),
    names.index("Revalidate before publishing"),
    names.index("Check version PR merge queue"),
    names.index("Move tooling checkout out of the workspace before PR creation"),
    names.index("Create or update version PR"),
    names.index("Restore tooling for post-PR steps"),
    names.index("Verify published version PR"),
    names.index("Get PR author"),
    names.index("Request CODEOWNER review"),
    names.index("Recheck harden-runner agent before Enable auto-merge"),
    names.index("Enable auto-merge"),
    names.index("Write summary"),
]
assert order == sorted(order), order
revalidate = by_name["Revalidate before publishing"]
assert revalidate["id"] == "revalidate"
assert revalidate["run"] == ".lgtm-ci-tooling/scripts/ci/release/revalidate-version-pr.sh"
assert revalidate["env"]["BASE_SHA"] == "${{ steps.base.outputs.base-sha }}"
publish = "&& steps.revalidate.outputs.publish == 'true'"
for name in (
    "Create or update version PR",
    "Move tooling checkout out of the workspace before PR creation",
):
    assert cond(name).endswith(publish), (name, cond(name))
assert publish in cond("Refuse a tooling-ref without the tooling stash script")
assert "steps.revalidate.outputs.publish == 'true')" in cond(
    "Recheck harden-runner agent before Create or update version PR"
)
verify = by_name["Verify published version PR"]
assert verify["id"] == "verify-pr"
assert verify["run"] == ".lgtm-ci-tooling/scripts/ci/release/verify-published-version-pr.sh"
assert verify["env"]["BASE_SHA"] == "${{ steps.base.outputs.base-sha }}"
ready = "steps.verify-pr.outputs.ready == 'true'"
for name in (
    "Get PR author",
    "Request CODEOWNER review",
    "Enable auto-merge",
    "Recheck harden-runner agent before Enable auto-merge",
):
    assert ready in cond(name), (name, cond(name))
for name in ("Get PR author", "Request CODEOWNER review", "Enable auto-merge"):
    assert by_name[name]["env"]["PR_NUMBER"] == "${{ steps.verify-pr.outputs.pr-number }}", name
# Nothing before the check turns auto-merge on (an earlier run's auto-merge
# is covered by the behaviour tests of revalidate and verify).
check = names.index("Verify published version PR")
for step in steps[:check]:
    text = str(step.get("run", ""))
    assert "enable-auto-merge.sh" not in text, step.get("name")
# Fix round 1: the merge binds to the verified head; verify binds to the
# head this run published or found unchanged.
assert by_name["Enable auto-merge"]["env"]["HEAD_SHA"] == "${{ steps.verify-pr.outputs.head-sha }}"
# #1870: a supersede caller publishes through publish-pr; its head is read
# after the action's (always empty for that caller) and before the PR's.
expected_head = (
    "${{ steps.create-pr.outputs.pull-request-head-sha"
    " || steps.publish-pr.outputs.pull-request-head-sha"
    " || steps.revalidate.outputs.pr-head }}"
)
if verify["env"]["EXPECTED_HEAD"] != expected_head:
    raise SystemExit(f"Verify published version PR: EXPECTED_HEAD is {verify['env']['EXPECTED_HEAD']!r}")
assert revalidate["env"]["PREPARED_TREE"] == "${{ steps.prepared-tree.outputs.tree }}"
assert "skip-branch-update" not in cond("Revalidate before publishing")
mq = by_name["Check version PR merge queue"]
assert mq["env"]["PR_NUMBER"] == "${{ steps.revalidate.outputs.pr-number }}"
assert mq["env"]["REQUIRE_READABLE"] == "true"
assert mq["env"]["REFUSE_QUEUED"] == "${{ steps.revalidate.outputs.publish }}"
assert cond("Check version PR merge queue").endswith("&& steps.revalidate.outputs.pr-number != ''")
assert "steps.mq-check.outputs.queued != 'true'" in cond("Verify published version PR")
PY
	assert_success
}

@test "reusable-release-version-pr #910: work-tree steps hold no token (wiring contract; behaviour is in the checkout and tree tests)" {
	local workflow="${PROJECT_ROOT}/.github/workflows/reusable-release-version-pr.yml"
	require_python_yaml

	run "$PY" - "$workflow" <<'PY'
import sys
import yaml

jobs = yaml.safe_load(open(sys.argv[1]))["jobs"]
for job, names in (
    ("prepare", ["Check out release base"]),
    ("version-pr", ["Check out release base", "Record prepared tree"]),
):
    steps = {s.get("name"): s for s in jobs[job]["steps"]}
    order = [s.get("name") for s in jobs[job]["steps"]]
    for name in names:
        step = steps[name]
        text = str(step.get("env", "")) + str(step.get("with", ""))
        for needle in ("GH_TOKEN", "GITHUB_TOKEN", "token", "secrets.", "app-token"):
            assert needle not in text, (job, name, needle)
    assert order.index("Resolve release base") + 1 == order.index("Check out release base"), job
    checkout = steps["Check out release base"]
    assert checkout["env"] == {"BASE_SHA": "${{ steps.base.outputs.base-sha }}"}, checkout["env"]
    assert checkout["run"] == ".lgtm-ci-tooling/scripts/ci/release/checkout-release-base.sh"
# No job-level env carries a token either.
for job in ("prepare", "version-pr"):
    assert "token" not in str(jobs[job].get("env", {})).lower(), job
PY
	assert_success
}

@test "reusable-release-version-pr #910: new steps run only lgtm-ci scripts, never caller code (wiring contract, not a behaviour proof)" {
	local workflow="${PROJECT_ROOT}/.github/workflows/reusable-release-version-pr.yml"
	require_python_yaml

	run "$PY" - "$workflow" <<'PY'
import sys
import yaml

jobs = yaml.safe_load(open(sys.argv[1]))["jobs"]
new = {
    "Resolve release base",
    "Check out release base",
    "Record prepared tree",
    "Revalidate before publishing",
    "Verify published version PR",
    "Check existing version PR",
    "Guard release commit",
}
for job in ("prepare", "version-pr"):
    for step in jobs[job]["steps"]:
        text = str(step.get("run", "")) + str(step.get("env", ""))
        # The caller's script runs only in the tokenless hook job.
        assert "run-version-update-hook.sh" not in text, (job, step.get("name"))
        if step.get("name") in new:
            assert "uses" not in step, (job, step.get("name"))
            assert step["run"].startswith(".lgtm-ci-tooling/scripts/ci/release/"), step["run"]
            assert "inputs.version-update-script" not in text, step.get("name")
hook = jobs["version-update-hook"]
assert "secrets." not in str(hook), "hook job must not see secrets"
assert "app-token" not in str(hook), "hook job must not see the App token"
assert "GH_TOKEN" not in str(hook)
PY
	assert_success
}

@test "reusable-release-version-pr #910 fix round 2: conflicts are decided where the write token is, and a failure holds the own PR" {
	local workflow="${PROJECT_ROOT}/.github/workflows/reusable-release-version-pr.yml"
	require_python_yaml

	run "$PY" - "$workflow" <<'PY'
import sys
import yaml

jobs = yaml.safe_load(open(sys.argv[1]))["jobs"]
prepare = {s.get("name"): s for s in jobs["prepare"]["steps"]}
vpr_steps = jobs["version-pr"]["steps"]
vpr = {s.get("name"): s for s in vpr_steps}
names = [s.get("name") for s in vpr_steps]
# prepare (read-only token) defers; version-pr (write token) holds.
assert prepare["Check existing version PR"]["env"]["DEFER_CONFLICTS"] == "true"
assert "HOLD_AUTO_MERGE" not in prepare["Check existing version PR"]["env"]
assert vpr["Check existing version PR"]["env"]["HOLD_AUTO_MERGE"] == "true"
assert "DEFER_CONFLICTS" not in vpr["Check existing version PR"]["env"]
assert "steps.check-pr.outputs.pr-conflict != 'true'" in jobs["prepare"]["outputs"]["hook-needed"]
assert jobs["prepare"]["permissions"] == {"contents": "read", "pull-requests": "read"}
# The catch-all runs on failure, after the summary and right before the
# final recheck (which stays last, #1203), with the write token.
hold = vpr["Hold auto-merge off after a failure"]
assert names.index("Write summary") + 1 == names.index("Hold auto-merge off after a failure")
assert names[-1] == "Recheck harden-runner agent"
assert names.index("Hold auto-merge off after a failure") == len(names) - 2
assert hold["run"] == ".lgtm-ci-tooling/scripts/ci/release/hold-version-pr-auto-merge.sh"
# #1870: the PR known last also counts when publish-pr published it.
hold_number = (
    "${{ steps.create-pr.outputs.pull-request-number"
    " || steps.publish-pr.outputs.pull-request-number"
    " || steps.revalidate.outputs.pr-number || steps.check-pr.outputs.pr-number }}"
)
if hold["env"]["PR_NUMBER"] != hold_number:
    raise SystemExit(f"Hold auto-merge off after a failure: PR_NUMBER is {hold['env']['PR_NUMBER']!r}")
assert hold["env"]["BRANCH_PREFIX"] == "${{ inputs.release-branch-prefix }}${{ inputs.tag-prefix }}"
assert hold["env"]["GH_TOKEN"] == "${{ steps.app-token.outputs.token }}"
# Final fixes (Opus F1): only a hook diff built in this run attempt.
assert "needs.version-update-hook.result == 'success'" in vpr["Download version update changes"]["if"]
assert vpr["Apply version update changes"]["env"]["HOOK_RESULT"] == "${{ needs.version-update-hook.result }}"
PY
	assert_success
}

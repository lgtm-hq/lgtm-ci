#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Whole version-PR runs for the release window and bump changes
# (#1870), driven through the real scripts in the order the workflow runs
# them: window, base, guard, version, PR check, prepared tree, revalidation.
#
# A real bare origin holds branches and tags, a stub gh holds the pull
# requests. Two stand-ins replace what GitHub does: rs_publish_pr (with
# auto-merge on, as the "Enable auto-merge" step leaves a published PR) for
# the create-pull-request action, and merge_version_pr for a squash merge
# followed by the auto-tag workflow. Nothing here tags or pushes to a real remote.

load "../../helpers/common"
load "../../helpers/github_env"
load "../../helpers/release_state"

RELEASE="${PROJECT_ROOT}/scripts/ci/release"

setup() {
	setup_temp_dir
	setup_github_env
	rs_setup_world
	# The caller under test. Empty window and refuse are the defaults.
	OPT_WINDOW="scheduled"
	OPT_BUMP="supersede"
	OPT_ACTORS="alice"
	NEXT_PR=40
	# A stable starting point: everything so far is released as v1.1.0.
	rs_land_tag v1.1.0
}

teardown() {
	teardown_github_env
	teardown_temp_dir
}

# Last value of <name>= in the output of the step that just ran.
out() {
	sed -n "s/^$1=//p" <<<"$output" | tail -n 1
}

in_work() {
	run env REPO="$RS_REPO" DEFAULT_BRANCH=main RELEASE_AUTHOR="$RS_BOT" BRANCH_PREFIX=release/v \
		TAG_PREFIX=v "$@" bash -c 'cd "$RS_WORK" && "$0" 2>&1' "$SCRIPT"
}

# Everything a run does before it publishes. Sets RUN_RESULT to
# failed:<step>, noop:<reason> or computed, and RUN_VERSION, RUN_BASE, RUN_TREE.
# Usage: release_compute <event> [urgent] [actor]
release_compute() {
	local event="$1" urgent="${2:-false}" actor="${3:-octocat}"
	RUN_RESULT="" RUN_VERSION="" RUN_BASE="" RUN_TREE="" RUN_REASON=""
	RUN_PR="" RUN_SUPERSEDED="" RUN_LOG=""
	git -C "$RS_WORK" clean -qfd
	if [[ -n "$OPT_WINDOW" || "$urgent" == "true" ]]; then
		SCRIPT="${RELEASE}/decide-release-window.sh" in_work RELEASE_WINDOW="$OPT_WINDOW" \
			EVENT_NAME="$event" URGENT="$urgent" URGENT_ACTORS="$OPT_ACTORS" ACTOR="$actor"
		RUN_LOG="$output"
		((status == 0)) || { RUN_RESULT="failed:window" && return 0; }
		RUN_REASON="$(out reason)"
		[[ "$(out proceed)" == "true" ]] || { RUN_RESULT="noop:outside-window" && return 0; }
	fi
	SCRIPT="${RELEASE}/resolve-release-base.sh" in_work
	((status == 0)) || { RUN_LOG="$output" && RUN_RESULT="failed:base" && return 0; }
	RUN_BASE="$(out base-sha)"
	SCRIPT="${RELEASE}/checkout-release-base.sh" in_work BASE_SHA="$RUN_BASE"
	((status == 0)) || { RUN_LOG="$output" && RUN_RESULT="failed:checkout" && return 0; }
	SCRIPT="${RELEASE}/guard-release-commit.sh" in_work RELEASE_TIP_CHECK=true
	((status == 0)) || { RUN_LOG="$output" && RUN_RESULT="failed:guard" && return 0; }
	[[ "$(out is-release-commit)" == "false" ]] || { RUN_RESULT="noop:release-commit" && return 0; }
	SCRIPT="${RELEASE}/calculate-version.sh" in_work MAX_BUMP=minor
	((status == 0)) || { RUN_LOG="$output" && RUN_RESULT="failed:version" && return 0; }
	[[ "$(out release-needed)" == "true" ]] || { RUN_RESULT="noop:no-release" && return 0; }
	RUN_VERSION="$(out next-version)"
	SCRIPT="${RELEASE}/check-existing-version-pr.sh" in_work NEXT_VERSION="$RUN_VERSION" \
		HOLD_AUTO_MERGE=true BUMP_CHANGE="$OPT_BUMP"
	RUN_LOG="$output"
	((status == 0)) || { RUN_RESULT="failed:check-pr" && return 0; }
	# The prepared release changes, as the changelog step leaves them.
	printf '%s\n' "release ${RUN_VERSION}" >"${RS_WORK}/CHANGELOG.md"
	RUN_TREE="$(rs_prepared_tree)"
	RUN_RESULT="computed"
}

# The revalidation and, when it says so, the publication. Sets RUN_RESULT to
# failed:revalidate, noop:<outcome> or published:<number>.
# Usage: release_publish [interrupt]   (interrupt: the job dies before publication)
release_publish() {
	local guard="false" number
	[[ "$RUN_RESULT" == "computed" ]] || return 0
	[[ -n "$OPT_WINDOW" || "$OPT_BUMP" == "supersede" ]] && guard="true"
	SCRIPT="${RELEASE}/revalidate-version-pr.sh" in_work BASE_SHA="$RUN_BASE" PREPARED_TREE="$RUN_TREE" \
		NEXT_VERSION="$RUN_VERSION" BRANCH="release/v${RUN_VERSION}" BUMP_CHANGE="$OPT_BUMP" \
		PUBLISH_GUARD="$guard"
	RUN_LOG="$output"
	((status == 0)) || { RUN_RESULT="failed:revalidate" && return 0; }
	RUN_SUPERSEDED="$(out superseded-pr)"
	if [[ "$(out publish)" != "true" ]]; then
		RUN_RESULT="noop:$(out outcome)"
		RUN_PR="$(out pr-number)"
		return 0
	fi
	if [[ "${1:-}" == "interrupt" ]]; then
		RUN_RESULT="interrupted"
		return 0
	fi
	number="$(out pr-number)"
	if [[ -z "$number" ]]; then
		NEXT_PR=$((NEXT_PR + 1))
		number="$NEXT_PR"
	fi
	rs_publish_pr "$number" "$RUN_VERSION" "$RUN_BASE" "release ${RUN_VERSION}" on >/dev/null
	RUN_PR="$number"
	RUN_RESULT="published:${number}"
}

# Require <text> in the log of the step that decided the run, and print the
# log when it is missing. Usage: assert_run_log "<text>"
assert_run_log() {
	if [[ "$RUN_LOG" != *"$1"* ]]; then
		printf 'expected the run log to contain: %s\n--- run log ---\n%s\n' "$1" "$RUN_LOG" >&2
		return 1
	fi
}

# One whole run. Usage: release_run <event> [urgent] [actor]
release_run() {
	release_compute "$@"
	release_publish
}

# Squash-merge own PR <number> for <version>; with "tag" the auto-tag
# workflow has run too. Usage: merge_version_pr <number> <version> [tag]
merge_version_pr() {
	rs_land "chore(release): version $2 (#$1)"
	jq --argjson n "$1" 'map(select(.number != $n))' "$RS_GH/pulls.json" >"$RS_GH/tmp" &&
		mv "$RS_GH/tmp" "$RS_GH/pulls.json"
	if [[ "${3:-}" == "tag" ]]; then
		rs_land_tag "v$2"
	fi
}

open_prs() {
	jq -r 'map("\(.number):\(.head.ref)") | join(" ")' "$RS_GH/pulls.json"
}

release_branches() {
	git -C "$RS_REMOTE" for-each-ref --format='%(refname:short)' 'refs/heads/release/*' | tr '\n' ' '
}

# Tags of the v family on origin, one per line.
cli_tags() {
	git -C "$RS_REMOTE" tag --list 'v*' --sort=v:refname | tr '\n' ' '
}

writes() {
	grep -E '^pr (merge|close|comment)' "$RS_GH/calls.log" || true
}

# --- the window ---------------------------------------------------------------

@test "multiple pushes before the window open no early PR; the window opens exactly one for the batch" {
	rs_land "fix: first change of the day"
	release_run push
	assert_equal "$RUN_RESULT" "noop:outside-window"
	rs_land "fix: second change of the day"
	release_run push
	assert_equal "$RUN_RESULT" "noop:outside-window"
	rs_land "docs: third change of the day"
	release_run workflow_run
	assert_equal "$RUN_RESULT" "noop:outside-window"
	# No candidate of any kind before the window.
	assert_equal "$(open_prs)" ""
	assert_equal "$(release_branches)" ""
	assert_equal "$(writes)" ""

	release_run schedule
	assert_equal "$RUN_RESULT" "published:41"
	assert_equal "$RUN_VERSION" "1.1.1"
	assert_equal "$(open_prs)" "41:release/v1.1.1"
	# The one PR is built on the tip, so it holds the whole batch.
	assert_equal "$(git -C "$RS_REMOTE" rev-parse 'release/v1.1.1^')" "$(rs_remote_tip)"
}

@test "an empty window opens nothing: no releasable commit since the last release" {
	release_run schedule
	assert_equal "$RUN_RESULT" "noop:no-release"
	rs_land "chore: tidy up"
	rs_land "docs: explain"
	release_run schedule
	assert_equal "$RUN_RESULT" "noop:no-release"
	assert_equal "$(open_prs)" ""
	assert_equal "$(release_branches)" ""
	assert_equal "$(writes)" ""
}

@test "duplicate dispatch and retry: a second window run is a no-op naming the same PR" {
	rs_land "fix: a change"
	release_run schedule
	assert_equal "$RUN_RESULT" "published:41"
	local head
	head="$(git -C "$RS_REMOTE" rev-parse release/v1.1.1)"
	release_run schedule
	assert_equal "$RUN_RESULT" "noop:unchanged"
	assert_equal "$RUN_PR" "41"
	release_run schedule
	assert_equal "$RUN_RESULT" "noop:unchanged"
	assert_equal "$(open_prs)" "41:release/v1.1.1"
	assert_equal "$(git -C "$RS_REMOTE" rev-parse release/v1.1.1)" "$head"
}

@test "same-bump refresh: a push while the PR is open updates that PR in place, never a second one" {
	rs_land "fix: a change"
	release_run schedule
	assert_equal "$RUN_RESULT" "published:41"
	rs_land "fix: another change, same bump"
	release_run push
	assert_equal "$RUN_REASON" "open-candidate"
	assert_equal "$RUN_RESULT" "published:41"
	assert_equal "$RUN_VERSION" "1.1.1"
	assert_equal "$(open_prs)" "41:release/v1.1.1"
	assert_equal "$(git -C "$RS_REMOTE" rev-parse 'release/v1.1.1^')" "$(rs_remote_tip)"
	run grep -c '^pr close' "$RS_GH/calls.log"
	assert_output "0"
}

# --- #1846: the bump grows ----------------------------------------------------

@test "#1846 patch to minor: the stale patch PR is retired and one minor PR replaces it" {
	rs_land "fix: a patch change"
	release_run schedule
	assert_equal "$RUN_RESULT" "published:41"
	assert_equal "$RUN_VERSION" "1.1.1"
	rs_land "feat: a feature lands before the patch PR merged"
	release_run push
	assert_equal "$RUN_REASON" "open-candidate"
	assert_equal "$RUN_VERSION" "1.2.0"
	assert_equal "$RUN_SUPERSEDED" "41"
	assert_equal "$RUN_RESULT" "published:42"
	# No open stale patch PR; it was closed, not merged, with auto-merge off.
	assert_equal "$(open_prs)" "42:release/v1.2.0"
	assert_equal "$(jq -r '[.state, (.merged | tostring), (.auto_merge | tostring)] | join(" ")' "$RS_GH/pr-41.json")" "closed false null"
	# The patch was never released: no tag, no release commit on main.
	assert_equal "$(cli_tags)" "v1.0.0 v1.1.0 "
	run git -C "$RS_REMOTE" log --format=%s main
	refute_output --partial "chore(release): version 1.1.1"

	merge_version_pr 42 1.2.0 tag
	assert_equal "$(cli_tags)" "v1.0.0 v1.1.0 v1.2.0 "
	release_run schedule
	assert_equal "$RUN_RESULT" "noop:release-commit"
	assert_equal "$(open_prs)" ""
}

@test "#1846 without the opt-in: the same state is refused red and the patch PR stays open" {
	OPT_BUMP="refuse"
	rs_land "fix: a patch change"
	release_run schedule
	assert_equal "$RUN_RESULT" "published:41"
	rs_land "feat: a feature lands before the patch PR merged"
	release_run push
	assert_equal "$RUN_RESULT" "failed:check-pr"
	assert_equal "$(open_prs)" "41:release/v1.1.1"
	run grep -c '^pr close' "$RS_GH/calls.log"
	assert_output "0"
}

@test "interruption between retirement and replacement: the next window publishes the one replacement" {
	rs_land "fix: a patch change"
	release_run schedule
	rs_land "feat: the bump grows"
	release_compute push
	release_publish interrupt
	assert_equal "$RUN_RESULT" "interrupted"
	assert_equal "$RUN_SUPERSEDED" "41"
	# Safe in between: no open candidate at all, nothing can merge.
	assert_equal "$(open_prs)" ""
	# A re-run of the push is outside the window; it creates nothing.
	release_run push
	assert_equal "$RUN_RESULT" "noop:outside-window"
	release_run schedule
	assert_equal "$RUN_RESULT" "published:42"
	assert_equal "$RUN_VERSION" "1.2.0"
	assert_equal "$(open_prs)" "42:release/v1.2.0"
	release_run schedule
	assert_equal "$RUN_RESULT" "noop:unchanged"
}

@test "interruption replay by an authorized urgent dispatch publishes at once" {
	rs_land "fix: a patch change"
	release_run schedule
	rs_land "feat: the bump grows"
	release_compute push
	release_publish interrupt
	release_run workflow_dispatch true alice
	assert_equal "$RUN_REASON" "urgent"
	assert_equal "$RUN_RESULT" "published:42"
	assert_equal "$(open_prs)" "42:release/v1.2.0"
}

# --- competing attempts and one tag -------------------------------------------

@test "racing publish: the PR merges while another run is computing: no stale publish, no second PR" {
	rs_land "fix: a change"
	release_run schedule
	assert_equal "$RUN_RESULT" "published:41"
	# A second attempt computes on the same base, then the first PR merges.
	release_compute schedule
	assert_equal "$RUN_RESULT" "computed"
	merge_version_pr 41 1.1.1
	release_publish
	assert_equal "$RUN_RESULT" "noop:already-released"
	assert_equal "$(open_prs)" ""
	# The tag lands; every later attempt is a no-op and no second tag exists.
	rs_land_tag v1.1.1
	release_run schedule
	assert_equal "$RUN_RESULT" "noop:release-commit"
	release_run workflow_dispatch true alice
	assert_equal "$RUN_RESULT" "noop:release-commit"
	assert_equal "$(cli_tags)" "v1.0.0 v1.1.0 v1.1.1 "
	assert_equal "$(open_prs)" ""
	run git -C "$RS_REMOTE" log --format=%s main
	assert_equal "$(grep -c '^chore(release): version 1.1.1' <<<"$output")" "1"
}

@test "changed base: a commit lands between compute and publish: red, nothing published" {
	rs_land "fix: a change"
	release_compute schedule
	rs_land "fix: lands during the run"
	release_publish
	assert_equal "$RUN_RESULT" "failed:revalidate"
	assert_run_log "::error title=default branch moved::"
	assert_equal "$(open_prs)" ""
	assert_equal "$(release_branches)" ""
	# Recovery: re-run all jobs of the scheduled run.
	release_run schedule
	assert_equal "$RUN_RESULT" "published:41"
}

@test "overlapping publish: a release is merged but not tagged: the window refuses, then recovers" {
	rs_land "fix: a change"
	release_run schedule
	merge_version_pr 41 1.1.1
	rs_land "feat: lands while v1.1.1 is being tagged"
	release_run schedule
	assert_equal "$RUN_RESULT" "failed:revalidate"
	assert_run_log "::error title=publish in flight::the release of v1.1.1 "
	assert_equal "$(open_prs)" ""
	assert_equal "$(release_branches)" "release/v1.1.1 "
	# The tag lands; re-running the same scheduled run publishes the next one.
	rs_land_tag v1.1.1 'main~1'
	release_run schedule
	assert_equal "$RUN_RESULT" "published:42"
	assert_equal "$RUN_VERSION" "1.2.0"
	assert_equal "$(cli_tags)" "v1.0.0 v1.1.0 v1.1.1 "
}

@test "foreign or modified PR: neither is refreshed or retired, and nothing is published" {
	rs_land "fix: a patch change"
	release_run schedule
	assert_equal "$RUN_RESULT" "published:41"
	# Someone pushed a commit onto the release branch.
	local head
	head="$(git -C "$RS_REMOTE" rev-parse release/v1.1.1)"
	jq -n --arg h "$head" --arg bot "$RS_BOT" '[
		{sha: "2222222222222222222222222222222222222222", author: {login: $bot}, commit: {message: "chore(release): version 1.1.1"}},
		{sha: $h, author: {login: "alice"}, commit: {message: "docs: hand edit"}}
	]' >"$RS_GH/commits-41.json"
	rs_land "feat: the bump grows"
	release_run push
	assert_equal "$RUN_RESULT" "failed:revalidate"
	assert_run_log "::error title=version PR modified::"
	assert_equal "$(open_prs)" "41:release/v1.1.1"
	assert_equal "$(git -C "$RS_REMOTE" rev-parse release/v1.1.1)" "$head"
	run grep -c '^pr close' "$RS_GH/calls.log"
	assert_output "0"
}

# --- urgent override ----------------------------------------------------------

@test "urgent dispatch by a listed actor opens the PR now, through the same checks" {
	rs_land "fix: an urgent fix"
	release_run push
	assert_equal "$RUN_RESULT" "noop:outside-window"
	release_run workflow_dispatch true alice
	assert_equal "$RUN_REASON" "urgent"
	assert_equal "$RUN_RESULT" "published:41"
	assert_equal "$RUN_VERSION" "1.1.1"
	# The next scheduled run finds that PR unchanged.
	release_run schedule
	assert_equal "$RUN_RESULT" "noop:unchanged"
	assert_equal "$(open_prs)" "41:release/v1.1.1"
}

@test "urgent bypasses the timing only: a moved base still stops an authorized urgent run" {
	rs_land "fix: an urgent fix"
	release_compute workflow_dispatch true alice
	rs_land "fix: lands during the run"
	release_publish
	assert_equal "$RUN_RESULT" "failed:revalidate"
	assert_equal "$(open_prs)" ""
}

@test "urgent bypasses the timing only: with nothing to release an urgent run opens nothing" {
	release_run workflow_dispatch true alice
	assert_equal "$RUN_RESULT" "noop:no-release"
	assert_equal "$(open_prs)" ""
}

@test "unauthorized urgent dispatch fails and changes nothing; the next scheduled run is as usual and idempotent" {
	rs_land "fix: a change"
	release_run workflow_dispatch true mallory
	assert_equal "$RUN_RESULT" "failed:window"
	assert_run_log "::error title=urgent release not authorized::"
	assert_equal "$(open_prs)" ""
	assert_equal "$(release_branches)" ""
	assert_equal "$(cat "$RS_GH/calls.log")" ""
	release_run schedule
	assert_equal "$RUN_RESULT" "published:41"
	release_run schedule
	assert_equal "$RUN_RESULT" "noop:unchanged"
	assert_equal "$(open_prs)" "41:release/v1.1.1"
}

@test "unauthorized urgent dispatch does not disturb an open candidate" {
	rs_land "fix: a change"
	release_run schedule
	local head
	head="$(git -C "$RS_REMOTE" rev-parse release/v1.1.1)"
	: >"$RS_GH/calls.log"
	release_run workflow_dispatch true mallory
	assert_equal "$RUN_RESULT" "failed:window"
	assert_equal "$(cat "$RS_GH/calls.log")" ""
	assert_equal "$(git -C "$RS_REMOTE" rev-parse release/v1.1.1)" "$head"
}

# --- callers that did not opt in ----------------------------------------------

@test "a caller without the inputs releases on every push, exactly as before" {
	OPT_WINDOW=""
	OPT_BUMP="refuse"
	rs_land "fix: a change"
	release_run push
	assert_equal "$RUN_RESULT" "published:41"
	assert_equal "$RUN_VERSION" "1.1.1"
	# No window step ran, so no window reason and no extra API read.
	assert_equal "$RUN_REASON" ""
	run grep -c '/commits' "$RS_GH/calls.log"
	assert_output "0"
	rs_land "fix: another change"
	release_run push
	assert_equal "$RUN_RESULT" "published:41"
	release_run workflow_dispatch
	assert_equal "$RUN_RESULT" "noop:unchanged"
}

@test "a caller without the inputs: a release still being tagged does not stop the next version" {
	OPT_WINDOW=""
	OPT_BUMP="refuse"
	rs_land "fix: a change"
	release_run push
	merge_version_pr 41 1.1.1
	rs_land "feat: lands while v1.1.1 is being tagged"
	release_run push
	assert_equal "$RUN_RESULT" "published:42"
}

# --- independent tag families -------------------------------------------------

@test "Actions tags stay independent: a CLI window never reads or touches the Actions family" {
	rs_land_tag actions-v2.0.0 v1.0.0
	local actions_head="3333333333333333333333333333333333333333"
	rs_set_pulls "$(rs_pr_json 30 release/actions-v2.0.1 "$actions_head" "$RS_BOT" "$RS_REPO" main on)"
	rs_land "fix: a CLI change"
	# The Actions PR is not this family's candidate: pushes stay outside.
	release_run push
	assert_equal "$RUN_RESULT" "noop:outside-window"
	release_run schedule
	assert_equal "$RUN_RESULT" "published:41"
	# The CLI version comes from the v tags, not from actions-v2.0.0.
	assert_equal "$RUN_VERSION" "1.1.1"
	assert_equal "$(open_prs)" "30:release/actions-v2.0.1 41:release/v1.1.1"
	assert_equal "$(jq -r '.[] | select(.number == 30) | .auto_merge.merge_method' "$RS_GH/pulls.json")" "squash"
	run grep -E '(pr (merge|close|comment) 30|pulls/30)' "$RS_GH/calls.log"
	assert_failure
	# An Actions release publishes on its own timing in between: it neither
	# refreshes nor moves the CLI candidate.
	rs_land_tag actions-v2.0.1
	release_run schedule
	assert_equal "$RUN_RESULT" "noop:unchanged"
	assert_equal "$RUN_PR" "41"
	assert_equal "$(git -C "$RS_REMOTE" tag --list 'actions-v*' | tr '\n' ' ')" "actions-v2.0.0 actions-v2.0.1 "
	assert_equal "$(cli_tags)" "v1.0.0 v1.1.0 "
}

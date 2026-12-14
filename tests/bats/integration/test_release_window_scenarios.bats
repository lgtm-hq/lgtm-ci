#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Whole version-PR runs for the release window and bump changes
# (#1870), driven through the real scripts in the order the workflow runs
# them: window, base, guard, baseline, version, PR check, prepared tree,
# revalidation, publication.
#
# A real bare origin holds branches and tags, a stub gh holds the pull
# requests and stores what the API is sent. A supersede caller publishes
# through the real publish-version-pr.sh, so the release branch is written
# by the script's own lease-protected update of that origin. Stand-ins
# replace the rest: rs_publish_pr for the create-pull-request action of a
# caller without supersede, arm_pr for "Enable auto-merge", and
# merge_version_pr for a squash merge followed by the auto-tag workflow.
# Nothing here tags or writes to a real remote.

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
	# The next pull request number, for the API stub and the stand-in alike.
	echo 41 >"$RS_GH/next-pr"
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
	RUN_PR="" RUN_SUPERSEDED="" RUN_LOG="" RUN_CANDIDATES="" RUN_BASELINE=""
	git -C "$RS_WORK" clean -qfd
	if [[ -n "$OPT_WINDOW" || "$urgent" == "true" ]]; then
		SCRIPT="${RELEASE}/decide-release-window.sh" in_work RELEASE_WINDOW="$OPT_WINDOW" \
			EVENT_NAME="$event" URGENT="$urgent" URGENT_ACTORS="$OPT_ACTORS" ACTOR="$actor"
		RUN_LOG="$output"
		((status == 0)) || { RUN_RESULT="failed:window" && return 0; }
		RUN_REASON="$(out reason)"
		RUN_CANDIDATES="$(out candidates)"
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
	if [[ -n "$OPT_WINDOW" || "$OPT_BUMP" == "supersede" ]]; then
		SCRIPT="${RELEASE}/record-release-baseline.sh" in_work
		((status == 0)) || { RUN_LOG="$output" && RUN_RESULT="failed:baseline" && return 0; }
		RUN_BASELINE="$(out baseline)"
	fi
	SCRIPT="${RELEASE}/calculate-version.sh" in_work MAX_BUMP=minor
	((status == 0)) || { RUN_LOG="$output" && RUN_RESULT="failed:version" && return 0; }
	[[ "$(out release-needed)" == "true" ]] || { RUN_RESULT="noop:no-release" && return 0; }
	RUN_VERSION="$(out next-version)"
	SCRIPT="${RELEASE}/check-existing-version-pr.sh" in_work NEXT_VERSION="$RUN_VERSION" \
		HOLD_AUTO_MERGE=true BUMP_CHANGE="$OPT_BUMP" WINDOW_REASON="$RUN_REASON" \
		WINDOW_CANDIDATES="$RUN_CANDIDATES"
	RUN_LOG="$output"
	((status == 0)) || { RUN_RESULT="failed:check-pr" && return 0; }
	# The prepared release changes, as the changelog step leaves them.
	printf '%s\n' "release ${RUN_VERSION}" >"${RS_WORK}/CHANGELOG.md"
	RUN_TREE="$(rs_prepared_tree)"
	RUN_RESULT="computed"
}

# "Enable auto-merge" for a published PR, as a caller with auto-merge: true
# leaves it. Usage: arm_pr <number>
arm_pr() {
	jq --argjson n "$1" 'map(if .number == $n then .auto_merge = {merge_method: "squash"} else . end)' \
		"$RS_GH/pulls.json" >"$RS_GH/tmp" && mv "$RS_GH/tmp" "$RS_GH/pulls.json"
	rm -f "$RS_GH/pr-$1.json" "$RS_GH/pr-$1.reads"
}

# The revalidation and, when it says so, the publication. Sets RUN_RESULT to
# failed:revalidate, failed:publish, noop:<outcome> or published:<number>.
# Usage: release_publish [interrupt]   (interrupt: the job dies before publication)
release_publish() {
	local guard="false" number expected
	[[ "$RUN_RESULT" == "computed" ]] || return 0
	[[ -n "$OPT_WINDOW" || "$OPT_BUMP" == "supersede" ]] && guard="true"
	SCRIPT="${RELEASE}/revalidate-version-pr.sh" in_work BASE_SHA="$RUN_BASE" PREPARED_TREE="$RUN_TREE" \
		NEXT_VERSION="$RUN_VERSION" BRANCH="release/v${RUN_VERSION}" BUMP_CHANGE="$OPT_BUMP" \
		PUBLISH_GUARD="$guard" RELEASE_BASELINE="$RUN_BASELINE" WINDOW_REASON="$RUN_REASON" \
		WINDOW_CANDIDATES="$RUN_CANDIDATES"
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
	expected="$(out expected-head)"
	if [[ "$OPT_BUMP" == "supersede" ]]; then
		# The real publication: only from the branch state just validated.
		SCRIPT="${RELEASE}/publish-version-pr.sh" in_work BASE_SHA="$RUN_BASE" PREPARED_TREE="$RUN_TREE" \
			NEXT_VERSION="$RUN_VERSION" BRANCH="release/v${RUN_VERSION}" EXPECTED_HEAD="$expected" \
			PR_NUMBER="$number" PR_BODY="## Release v${RUN_VERSION}" PR_LABELS="release-bump"
		RUN_LOG="$output"
		((status == 0)) || { RUN_RESULT="failed:publish" && return 0; }
		number="$(out pull-request-number)"
		arm_pr "$number"
	else
		if [[ -z "$number" ]]; then
			number="$(cat "$RS_GH/next-pr")"
			echo $((number + 1)) >"$RS_GH/next-pr"
		fi
		rs_publish_pr "$number" "$RUN_VERSION" "$RUN_BASE" "release ${RUN_VERSION}" on >/dev/null
	fi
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

@test "unauthorized urgent dispatch: the window step itself reads and writes nothing while a candidate is open" {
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

# --- what a run is bound to between computing and publishing -------------------

# Close own PR <number> by hand, without merging it.
close_pr_by_hand() {
	jq --argjson n "$1" 'map(select(.number != $n))' "$RS_GH/pulls.json" >"$RS_GH/tmp" &&
		mv "$RS_GH/tmp" "$RS_GH/pulls.json"
	rm -f "$RS_GH/pr-$1.json"
}

# Put own PR <number> into the merge queue.
queue_pr() {
	jq -n --argjson n "$1" \
		'{data: {repository: {pullRequest: {number: $n, mergeQueueEntry: {position: 1, state: "QUEUED"}}}}}' \
		>"$RS_GH/queue-$1.json"
}

auto_merge() {
	jq -r --argjson n "$1" '.[] | select(.number == $n) | if .auto_merge == null then "off" else "on" end' \
		"$RS_GH/pulls.json"
}

# The prepare job's "Check existing version PR": read-only token, before the
# hook job. Usage: prepare_check <next-version>
prepare_check() {
	SCRIPT="${RELEASE}/check-existing-version-pr.sh" in_work NEXT_VERSION="$1" DEFER_CONFLICTS=true \
		BUMP_CHANGE="$OPT_BUMP" WINDOW_REASON="open-candidate" \
		WINDOW_CANDIDATES="$(jq -r 'map("\(.number):\(.head.ref | sub("^release/v"; "")):\(.head.sha)") | join(" ")' "$RS_GH/pulls.json")"
}

@test "a release is tagged while the window run prepares: nothing stale is published, and a re-run starts from the new tag" {
	rs_land "fix: a fix"
	release_run schedule
	assert_equal "$RUN_RESULT" "published:41"
	# The 1.1.1 version PR merges; its tag is still to come. A feature lands.
	merge_version_pr 41 1.1.1
	local release
	release="$(rs_remote_tip)"
	rs_land "feat: lands while v1.1.1 is being tagged"
	release_compute schedule
	assert_equal "$RUN_RESULT" "computed"
	# Computed from v1.1.0: the changelog of this run still holds the fix.
	assert_equal "$RUN_VERSION" "1.2.0"
	assert_equal "${RUN_BASELINE%@*}" "v1.1.0"
	# The tag arrives before the revalidation reads the tags; main is unmoved.
	rs_land_tag v1.1.1 "$release"
	release_publish
	assert_equal "$RUN_RESULT" "failed:revalidate"
	assert_run_log "::error title=release baseline changed::version 1.2.0 and its files were computed from release ${RUN_BASELINE}"
	assert_run_log "is now v1.1.1@${release}"
	assert_equal "$(open_prs)" ""
	assert_equal "$(release_branches)" "release/v1.1.1 "
	# Re-run all jobs: the same version, now computed from v1.1.1.
	release_run schedule
	assert_equal "$RUN_RESULT" "published:42"
	assert_equal "$RUN_VERSION" "1.2.0"
	assert_equal "${RUN_BASELINE%@*}" "v1.1.1"
	assert_equal "$(cli_tags)" "v1.0.0 v1.1.0 v1.1.1 "
}

@test "outside the window: the candidate is closed while the run computes: no version PR is created before the window" {
	rs_land "fix: a change"
	release_run schedule
	assert_equal "$RUN_RESULT" "published:41"
	rs_land "fix: another change"
	release_compute push
	assert_equal "$RUN_REASON" "open-candidate"
	assert_equal "$RUN_RESULT" "computed"
	[[ "$RUN_CANDIDATES" == 41:1.1.1:* ]]
	# Someone closes the PR after the window step; main does not move.
	close_pr_by_hand 41
	local branch_before
	branch_before="$(git -C "$RS_REMOTE" rev-parse release/v1.1.1)"
	release_publish
	assert_equal "$RUN_RESULT" "failed:revalidate"
	assert_run_log "::error title=release candidate changed::"
	assert_run_log "the open version PRs are now: none"
	assert_equal "$(open_prs)" ""
	assert_equal "$(git -C "$RS_REMOTE" rev-parse release/v1.1.1)" "$branch_before"
	# Later pushes are outside the window; the window opens the PR again.
	release_run push
	assert_equal "$RUN_RESULT" "noop:outside-window"
	release_run schedule
	assert_equal "$RUN_RESULT" "published:42"
	assert_equal "$(open_prs)" "42:release/v1.1.1"
}

@test "outside the window: only this run's own retirement of the candidate is followed by a replacement" {
	rs_land "fix: a patch change"
	release_run schedule
	rs_land "feat: the bump grows"
	release_compute push
	assert_equal "$RUN_REASON" "open-candidate"
	release_publish
	assert_equal "$RUN_SUPERSEDED" "41"
	assert_equal "$RUN_RESULT" "published:42"
	assert_equal "$(open_prs)" "42:release/v1.2.0"
}

@test "queued obsolete PR, seen early: prepare stops before the hook job and nothing is retired or published" {
	rs_land "fix: a patch change"
	release_run schedule
	assert_equal "$RUN_RESULT" "published:41"
	rs_land "feat: the bump grows"
	queue_pr 41
	: >"$RS_GH/calls.log"
	prepare_check 1.2.0
	assert_failure
	assert_output --partial "::error title=version PR queued::obsolete version PR #41 for 1.1.1 is in the merge queue"
	refute_output --partial "obsolete-pr-number="
	# prepare failed, so no hook job and no version-pr job start; nothing was
	# written with its read-only token.
	assert_equal "$(writes)" ""
	assert_equal "$(open_prs)" "41:release/v1.1.1"
	assert_equal "$(release_branches)" "release/v1.1.1 "
}

@test "obsolete PR enters the merge queue while a slow hook runs: version-pr stops before it builds anything" {
	rs_land "fix: a patch change"
	release_run schedule
	assert_equal "$RUN_RESULT" "published:41"
	rs_land "feat: the bump grows"
	# prepare: not queued, so the hook job starts. Its token cannot disarm.
	prepare_check 1.2.0
	assert_success
	assert_line "obsolete-pr-number=41"
	assert_equal "$(auto_merge 41)" "on"
	# The hook takes its time; the armed PR is queued meanwhile.
	queue_pr 41
	release_compute push
	assert_equal "$RUN_RESULT" "failed:check-pr"
	assert_run_log "::error title=version PR queued::version PR #41 is in the merge queue and can still merge from it"
	assert_run_log "Nothing was built or published. Remove #41 from the merge queue by hand"
	# Not dequeued, not closed, not written to; no replacement exists.
	assert_equal "$(writes)" ""
	assert_equal "$(open_prs)" "41:release/v1.1.1"
	assert_equal "$(release_branches)" "release/v1.1.1 "
}

@test "obsolete PR outside the queue after a slow hook: version-pr disarms it before it builds the replacement" {
	rs_land "fix: a patch change"
	release_run schedule
	rs_land "feat: the bump grows"
	prepare_check 1.2.0
	assert_success
	assert_equal "$(auto_merge 41)" "on"
	release_compute push
	assert_equal "$RUN_RESULT" "computed"
	# Held at "Check existing version PR", before the changelog and updaters.
	assert_equal "$(jq -r '.auto_merge | tostring' "$RS_GH/pr-41.json")" "null"
	release_publish
	assert_equal "$RUN_RESULT" "published:42"
}

@test "an unexpected branch under the replacement's name: refused before the patch PR is retired" {
	rs_land "fix: a patch change"
	release_run schedule
	assert_equal "$RUN_RESULT" "published:41"
	rs_land "feat: the bump grows"
	# Someone holds work on release/v1.2.0, with no pull request.
	local theirs
	theirs="$(rs_push_release_branch 1.2.0 "$(rs_remote_tip)" "notes written by hand")"
	rs_commit_json "$theirs" "chore(release): version 1.2.0" alice alice true valid "$(rs_remote_tip)" \
		>"$RS_GH/commit-${theirs}.json"
	release_run push
	assert_equal "$RUN_RESULT" "failed:revalidate"
	assert_run_log "::error title=release branch occupied::branch release/v1.2.0 exists at ${theirs} with no open version pull request"
	# Their branch is untouched and the patch PR was not closed, only disarmed.
	assert_equal "$(git -C "$RS_REMOTE" rev-parse release/v1.2.0)" "$theirs"
	assert_equal "$(open_prs)" "41:release/v1.1.1"
	run grep -c '^pr close' "$RS_GH/calls.log"
	assert_output "0"
	assert_equal "$(jq -r '.auto_merge | tostring' "$RS_GH/pr-41.json")" "null"
}

@test "a commit reaches the release branch after the validation: it is not overwritten and the run is red" {
	rs_land "fix: a change"
	release_run schedule
	assert_equal "$RUN_RESULT" "published:41"
	local published
	published="$(git -C "$RS_REMOTE" rev-parse release/v1.1.1)"
	rs_land "fix: another change, same bump"
	# Between the revalidation and the branch write, someone adds a commit.
	{
		echo 'cd "$RS_OTHER" || exit 1'
		echo 'git fetch -q origin'
		echo 'git checkout -q --detach origin/release/v1.1.1'
		echo 'git commit -q --allow-empty -m "docs: a hand edit on the release branch"'
		echo 'git push -q origin HEAD:refs/heads/release/v1.1.1'
		echo 'git rev-parse HEAD >"$RS_GH/human-head"'
		echo 'git checkout -q main'
	} >"$RS_GH/on-commit"
	release_run push
	assert_equal "$RUN_RESULT" "failed:publish"
	local human
	human="$(cat "$RS_GH/human-head")"
	assert_run_log "::error title=release branch moved::release/v1.1.1 was at ${published} when this run validated it and is ${human} now"
	# Their commit is the branch head, on top of what was published before.
	assert_equal "$(git -C "$RS_REMOTE" rev-parse release/v1.1.1)" "$human"
	assert_equal "$(git -C "$RS_REMOTE" rev-parse 'release/v1.1.1^')" "$published"
	assert_equal "$(open_prs)" "41:release/v1.1.1"
	# The next run sees a PR that holds more than the workflow's commit.
	rm -f "$RS_GH/on-commit"
	jq -n --arg h "$human" --arg p "$published" --arg bot "$RS_BOT" '[
		{sha: $p, author: {login: $bot}, committer: {login: $bot},
			commit: {message: "chore(release): version 1.1.1", verification: {verified: true, reason: "valid"}}},
		{sha: $h, author: {login: "alice"}, committer: {login: "alice"},
			commit: {message: "docs: a hand edit on the release branch", verification: {verified: false, reason: "unsigned"}}}
	]' >"$RS_GH/commits-41.json"
	jq --arg h "$human" 'map(if .number == 41 then .head.sha = $h else . end)' "$RS_GH/pulls.json" \
		>"$RS_GH/tmp" && mv "$RS_GH/tmp" "$RS_GH/pulls.json"
	rm -f "$RS_GH/pr-41.json"
	release_run push
	assert_equal "$RUN_RESULT" "failed:revalidate"
	assert_run_log "::error title=version PR modified::version PR #41 holds 2 commits"
	assert_equal "$(git -C "$RS_REMOTE" rev-parse release/v1.1.1)" "$human"
}

@test "denied urgent dispatch with auto-merge: the red run's hold job disarms the open candidate and changes nothing else" {
	rs_land "fix: a change"
	release_run schedule
	assert_equal "$RUN_RESULT" "published:41"
	assert_equal "$(auto_merge 41)" "on"
	local head
	head="$(git -C "$RS_REMOTE" rev-parse release/v1.1.1)"
	: >"$RS_GH/calls.log"
	release_run workflow_dispatch true mallory
	assert_equal "$RUN_RESULT" "failed:window"
	# The window step itself read and wrote nothing.
	assert_equal "$(cat "$RS_GH/calls.log")" ""
	# version-pr failed, so a caller with auto-merge: true gets the
	# hold-auto-merge job: every open own version PR is held.
	SCRIPT="${RELEASE}/hold-version-pr-auto-merge.sh" in_work HOLD_ALL_OWN=true
	assert_success
	assert_equal "$(writes)" "pr merge 41 --repo ${RS_REPO} --disable-auto"
	assert_equal "$(jq -r '.auto_merge | tostring' "$RS_GH/pr-41.json")" "null"
	# Still open, at the same head; nothing was closed or published.
	assert_equal "$(open_prs)" "41:release/v1.1.1"
	assert_equal "$(git -C "$RS_REMOTE" rev-parse release/v1.1.1)" "$head"
	assert_equal "$(release_branches)" "release/v1.1.1 "
}

@test "denied urgent dispatch with nothing open: the hold job finds nothing to hold" {
	rs_land "fix: a change"
	release_run workflow_dispatch true mallory
	assert_equal "$RUN_RESULT" "failed:window"
	SCRIPT="${RELEASE}/hold-version-pr-auto-merge.sh" in_work HOLD_ALL_OWN=true
	assert_success
	assert_output --partial "No own version PR is open; nothing to hold"
	assert_equal "$(writes)" ""
}

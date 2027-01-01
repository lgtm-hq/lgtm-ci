#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Tests for the opt-in checks of revalidate-version-pr.sh (#1870):
# superseding an obsolete version PR, refreshing only an unmodified one, and
# refusing to publish beside a release whose tag is missing.
#
# The world is the #1846 incident: v1.0.0 is tagged, a patch PR for 1.0.1 is
# open, then a feature lands and the run computes 1.1.0.

load "../../../helpers/common"
load "../../../helpers/github_env"
load "../../../helpers/release_state"

SCRIPT="${PROJECT_ROOT}/scripts/ci/release/revalidate-version-pr.sh"

setup() {
	setup_temp_dir
	setup_github_env
	rs_setup_world
	PATCH_BASE="$(rs_remote_tip)"
	PATCH_HEAD="$(rs_push_release_branch 1.0.1 "$PATCH_BASE")"
	rs_land "feat: a feature after the patch PR opened"
	rs_sync_work
	BASE="$(rs_remote_tip)"
	echo "release 1.1.0" >"${RS_WORK}/CHANGELOG.md"
	TREE="$(rs_prepared_tree)"
}

teardown() {
	teardown_github_env
	teardown_temp_dir
}

run_revalidate() {
	run env REPO="$RS_REPO" DEFAULT_BRANCH=main BASE_SHA="$BASE" PREPARED_TREE="$TREE" NEXT_VERSION=1.1.0 \
		TAG_PREFIX=v BRANCH_PREFIX=release/v BRANCH=release/v1.1.0 RELEASE_AUTHOR="$RS_BOT" "$@" \
		bash -c 'cd "$RS_WORK" && "$0" 2>&1' "$SCRIPT"
}

# The open patch PR of the incident. Usage: open_patch_pr [auto]
open_patch_pr() {
	rs_set_pulls "$(rs_pr_json 41 release/v1.0.1 "$PATCH_HEAD" "$RS_BOT" "$RS_REPO" main "${1:-off}")"
}

calls() {
	grep -E -- "$1" "$RS_GH/calls.log" || true
}

# The baseline the run recorded when it computed, for the checkout as it is.
record_baseline() {
	rs_record_baseline "$@"
}

# The commit list of own PR <number>: one commit <sha> as GitHub reports it.
# Usage: pr_commit <number> <sha> <message> [author] [committer] [verified] [reason]
pr_commit() {
	local number="$1"
	shift
	rs_commit_json "$@" | jq -s '.' >"$RS_GH/commits-${number}.json"
}

# Line number of the first call matching <pattern>, or nothing.
call_line() {
	grep -n -E "$1" "$RS_GH/calls.log" | head -n 1 | cut -d: -f1
}

# --- default: unchanged ------------------------------------------------------

@test "without the opt-in the #1846 state is refused exactly as before: red, the PR stays open" {
	open_patch_pr on
	run_revalidate
	assert_failure
	assert_output --partial "::error title=other version PR open::"
	assert_output --partial "close #41 and re-run all jobs of this run"
	assert_equal "$(calls '^pr close')" ""
	assert_equal "$(calls '/commits')" ""
	assert_equal "$(jq -r '.[0].number' "$RS_GH/pulls.json")" "41"
}

@test "without the opt-in an untagged release of another version in the base does not stop a run" {
	rs_land "chore(release): version 1.0.1"
	rs_land "feat: lands while 1.0.1 is being tagged"
	rs_sync_work
	BASE="$(rs_remote_tip)"
	TREE="$(rs_prepared_tree)"
	run_revalidate
	assert_success
	assert_line "publish=true"
}

# --- supersede: patch -> minor -----------------------------------------------

@test "#1846 patch to minor: the patch PR is disarmed, closed with a link, and one replacement may publish" {
	open_patch_pr on
	run_revalidate BUMP_CHANGE=supersede GITHUB_RUN_ID=555
	assert_success
	assert_line "publish=true"
	assert_line "outcome=publish"
	assert_line "pr-number="
	assert_line "superseded-pr=41"
	assert_line "superseded-version=1.0.1"
	# No open stale patch PR is left, and it did not merge.
	assert_equal "$(jq 'length' "$RS_GH/pulls.json")" "0"
	assert_equal "$(jq -r '[.state, (.merged | tostring), (.auto_merge | tostring)] | join(" ")' "$RS_GH/pr-41.json")" "closed false null"
	run grep -F "pr close 41 --repo ${RS_REPO} --comment" "$RS_GH/calls.log"
	assert_success
	assert_output --partial "now need version 1.1.0, a higher bump than 1.0.1"
	assert_output --partial "https://github.com/${RS_REPO}/pulls?q=is%3Apr+head%3Arelease%2Fv1.1.0"
	assert_output --partial "/actions/runs/555"
	# A later step finds this comment by its first line (#2241).
	assert_equal "$(jq -r '.[].body' "$RS_GH/comments-41.json" | head -1)" "<!-- lgtm-ci:version-pr-closed -->"
}

@test "supersede order: commits read, queue read, auto-merge off, then close; nothing is closed first" {
	open_patch_pr on
	run_revalidate BUMP_CHANGE=supersede
	assert_success
	local commits queue disarm close
	commits="$(call_line '/pulls/41/commits')"
	queue="$(call_line '^api graphql ')"
	disarm="$(call_line '^pr merge 41 .*--disable-auto')"
	close="$(call_line '^pr close 41 ')"
	[[ -n "$commits" && -n "$queue" && -n "$disarm" && -n "$close" ]]
	((commits < queue && queue < disarm && disarm < close))
}

@test "supersede never touches the release branches on origin: publication is the next step's" {
	open_patch_pr
	local before
	before="$(git -C "$RS_REMOTE" for-each-ref refs/heads)"
	run_revalidate BUMP_CHANGE=supersede
	assert_success
	assert_equal "$(git -C "$RS_REMOTE" for-each-ref refs/heads)" "$before"
	assert_equal "$(git -C "$RS_REMOTE" show-ref --tags)" "$(git -C "$RS_WORK" show-ref --tags)"
}

@test "supersede: a patch PR with a human commit on top is refused and its branch is left alone" {
	open_patch_pr on
	jq -n --arg h "$PATCH_HEAD" --arg bot "$RS_BOT" '[
		{sha: "2222222222222222222222222222222222222222", author: {login: $bot}, commit: {message: "chore(release): version 1.0.1"}},
		{sha: $h, author: {login: "alice"}, commit: {message: "docs: reword the changelog"}}
	]' >"$RS_GH/commits-41.json"
	run_revalidate BUMP_CHANGE=supersede
	assert_failure
	assert_output --partial "::error title=version PR modified::version PR #41 holds 2 commits"
	assert_output --partial "Its branch was not changed"
	# What the message says is enough: a branch that stays would stop the next run.
	assert_output --partial "close it, delete or rename its branch, then re-run all jobs"
	refute_output --partial "publish=true"
	assert_equal "$(calls '^pr close')" ""
	# The red exit still disarms it: a modified stale PR must not auto-merge.
	assert_equal "$(jq -r '.auto_merge | tostring' "$RS_GH/pr-41.json")" "null"
	assert_equal "$(jq -r '.state' "$RS_GH/pr-41.json")" "open"
}

@test "supersede: a single commit that someone else wrote is not the workflow's and is refused" {
	open_patch_pr
	jq -n --arg h "$PATCH_HEAD" '[{sha: $h, author: {login: "alice"}, commit: {message: "chore(release): version 1.0.1"}}]' \
		>"$RS_GH/commits-41.json"
	run_revalidate BUMP_CHANGE=supersede
	assert_failure
	assert_output --partial "::error title=version PR modified::version PR #41 holds commit ${PATCH_HEAD} by alice"
	assert_equal "$(calls '^pr close')" ""
}

@test "supersede: a commit without a GitHub author is refused, not taken for the bot's" {
	open_patch_pr
	jq -n --arg h "$PATCH_HEAD" '[{sha: $h, author: null, commit: {message: "chore(release): version 1.0.1"}}]' \
		>"$RS_GH/commits-41.json"
	run_revalidate BUMP_CHANGE=supersede
	assert_failure
	assert_output --partial "::error title=version PR modified::"
	assert_equal "$(calls '^pr close')" ""
}

@test "supersede: the bot's commit with another subject is refused" {
	open_patch_pr
	jq -n --arg h "$PATCH_HEAD" --arg bot "$RS_BOT" '[{sha: $h, author: {login: $bot}, commit: {message: "chore(release): version 1.0.2\n\nbody"}}]' \
		>"$RS_GH/commits-41.json"
	run_revalidate BUMP_CHANGE=supersede
	assert_failure
	assert_output --partial "::error title=version PR modified::"
}

@test "supersede: the PR head moved while it was read: red, nothing closed" {
	open_patch_pr
	jq -n --arg bot "$RS_BOT" '[{sha: "3333333333333333333333333333333333333333", author: {login: $bot}, commit: {message: "chore(release): version 1.0.1"}}]' \
		>"$RS_GH/commits-41.json"
	run_revalidate BUMP_CHANGE=supersede
	assert_failure
	assert_output --partial "::error title=release branch moved::"
	assert_equal "$(calls '^pr close')" ""
}

@test "supersede: an unreadable or malformed commit list is red, never 'unmodified'" {
	open_patch_pr
	echo 1 >"$RS_GH/commits-41.rc"
	run_revalidate BUMP_CHANGE=supersede
	assert_failure
	assert_output --partial "::error title=version PR unreadable::"
	echo 0 >"$RS_GH/commits-41.rc"
	echo '[{"sha": "nope"}]' >"$RS_GH/commits-41.json"
	run_revalidate BUMP_CHANGE=supersede
	assert_failure
	assert_output --partial "::error title=version PR unreadable::the commit list of pull request #41 has a malformed page or entry"
	echo '[]' >"$RS_GH/commits-41.json"
	run_revalidate BUMP_CHANGE=supersede
	assert_failure
	assert_output --partial "::error title=version PR modified::version PR #41 holds 0 commits"
	assert_equal "$(calls '^pr close')" ""
}

@test "overlapping publish: the patch PR is in the merge queue: red, not closed, not dequeued" {
	open_patch_pr on
	jq -n '{data: {repository: {pullRequest: {number: 41, mergeQueueEntry: {position: 1, state: "QUEUED"}}}}}' \
		>"$RS_GH/queue-41.json"
	run_revalidate BUMP_CHANGE=supersede
	assert_failure
	assert_output --partial "::error title=version PR queued::version PR #41 is in the merge queue"
	refute_output --partial "publish=true"
	assert_equal "$(calls '^pr close')" ""
}

@test "overlapping publish: the patch PR enters the merge queue while auto-merge is turned off: red, not closed" {
	open_patch_pr on
	# Not queued at the first read; queued right after the write.
	jq -n '{data: {repository: {pullRequest: {number: 41, mergeQueueEntry: {position: 1, state: "QUEUED"}}}}}' \
		>"$RS_GH/queue-41.next.json"
	run_revalidate BUMP_CHANGE=supersede
	assert_failure
	assert_output --partial "::error title=version PR queued::version PR #41 is in the merge queue and can still merge from it"
	assert_output --partial "not removed from the queue or closed"
	refute_output --partial "publish=true"
	assert_equal "$(calls '^pr close')" ""
	# The hold itself took effect before the second queue read.
	assert_equal "$(jq -r '.auto_merge | tostring' "$RS_GH/pr-41.json")" "null"
}

@test "overlapping publish: the merge queue cannot be read: red, never 'not queued'" {
	open_patch_pr
	echo 1 >"$RS_GH/queue-41.rc"
	run_revalidate BUMP_CHANGE=supersede
	assert_failure
	assert_output --partial "::error title=merge queue unreadable::"
	assert_equal "$(calls '^pr close')" ""
}

@test "overlapping publish: the patch PR merges while it is retired: red, nothing published" {
	open_patch_pr on
	touch "$RS_GH/close.merged"
	run_revalidate BUMP_CHANGE=supersede
	assert_failure
	assert_output --partial "::error title=obsolete version PR merged::version PR #41 for 1.0.1 merged while it was being retired"
	refute_output --partial "publish=true"
	refute_output --partial "superseded-pr="
}

@test "supersede: auto-merge cannot be turned off: the PR is not closed and nothing is published" {
	open_patch_pr on
	touch "$RS_GH/sticky-auto"
	run_revalidate BUMP_CHANGE=supersede
	assert_failure
	assert_output --partial "::error title=auto-merge still on::"
	assert_equal "$(calls '^pr close')" ""
	refute_output --partial "publish=true"
}

@test "supersede: GitHub refuses the close: red, nothing published" {
	open_patch_pr
	echo 1 >"$RS_GH/close.rc"
	run_revalidate BUMP_CHANGE=supersede
	assert_failure
	assert_output --partial "::error title=version PR close failed::"
	refute_output --partial "publish=true"
}

@test "supersede: a close that reports success but leaves the PR open is red" {
	open_patch_pr
	touch "$RS_GH/close.noop"
	run_revalidate BUMP_CHANGE=supersede
	assert_failure
	assert_output --partial "::error title=version PR close failed::obsolete version PR #41 for 1.0.1 is still open"
	refute_output --partial "publish=true"
}

@test "supersede: the PR was retargeted between the reads: left untouched, red" {
	open_patch_pr
	rs_pr_json 41 release/v1.0.1 "$PATCH_HEAD" "$RS_BOT" "$RS_REPO" develop >"$RS_GH/pr-41.next.json"
	run_revalidate BUMP_CHANGE=supersede
	assert_failure
	assert_output --partial "::error title=not the workflow's own PR::"
	assert_equal "$(calls '^pr close')" ""
}

@test "interruption after the disarm: a replay finds auto-merge off, closes and publishes" {
	open_patch_pr off
	run_revalidate BUMP_CHANGE=supersede
	assert_success
	assert_line "publish=true"
	assert_line "superseded-pr=41"
	assert_equal "$(calls '--disable-auto')" ""
}

@test "interruption after the retirement: a replay finds no open PR and publishes the one replacement" {
	open_patch_pr on
	run_revalidate BUMP_CHANGE=supersede
	assert_success
	: >"$RS_GH/calls.log"
	run_revalidate BUMP_CHANGE=supersede
	assert_success
	assert_line "publish=true"
	assert_line "pr-number="
	refute_output --partial "superseded-pr="
	assert_equal "$(calls '^pr (close|merge)')" ""
}

@test "replay after the replacement was published: green no-op naming it, no second PR" {
	local head
	head="$(rs_publish_pr 43 1.1.0 "$BASE" "release 1.1.0")"
	run_revalidate BUMP_CHANGE=supersede
	assert_success
	assert_line "publish=false"
	assert_line "outcome=unchanged"
	assert_line "pr-number=43"
	assert_line "pr-head=${head}"
}

@test "supersede with both the patch PR and its replacement open: red, both disarmed, neither closed" {
	local head
	open_patch_pr on
	head="$(rs_push_release_branch 1.1.0 "$BASE" "release 1.1.0")"
	rs_set_pulls "$(rs_pr_json 41 release/v1.0.1 "$PATCH_HEAD" "$RS_BOT" "$RS_REPO" main on)" \
		"$(rs_pr_json 43 release/v1.1.0 "$head" "$RS_BOT" "$RS_REPO" main on)"
	run_revalidate BUMP_CHANGE=supersede
	assert_failure
	assert_output --partial "::error title=several version PRs open::"
	assert_equal "$(calls '^pr close')" ""
	assert_equal "$(jq -r '.auto_merge | tostring' "$RS_GH/pr-41.json")" "null"
	assert_equal "$(jq -r '.auto_merge | tostring' "$RS_GH/pr-43.json")" "null"
}

@test "stale PR refusal: an open PR for a HIGHER version than computed is never superseded" {
	local head
	head="$(rs_push_release_branch 2.0.0 "$PATCH_BASE")"
	rs_set_pulls "$(rs_pr_json 44 release/v2.0.0 "$head" "$RS_BOT" "$RS_REPO" main on)"
	run_revalidate BUMP_CHANGE=supersede
	assert_failure
	assert_output --partial "::error title=other version PR open::"
	assert_equal "$(calls '^pr close')" ""
	assert_equal "$(jq -r '.auto_merge | tostring' "$RS_GH/pr-44.json")" "null"
}

@test "stale PR refusal: a prerelease PR is not a lower bump and is never superseded" {
	local head
	head="$(rs_push_release_branch 1.0.1-rc.1 "$PATCH_BASE")"
	rs_set_pulls "$(rs_pr_json 45 release/v1.0.1-rc.1 "$head")"
	run_revalidate BUMP_CHANGE=supersede
	assert_failure
	assert_output --partial "::error title=other version PR open::"
	assert_equal "$(calls '^pr close')" ""
}

@test "a foreign PR on the old release branch is not the workflow's: never read as obsolete, never closed" {
	rs_set_pulls "$(rs_pr_json 46 release/v1.0.1 "$PATCH_HEAD" alice)"
	run_revalidate BUMP_CHANGE=supersede
	assert_success
	assert_line "publish=true"
	refute_output --partial "superseded-pr="
	assert_equal "$(calls '^pr (close|merge)')" ""
}

@test "a foreign PR on the new release branch stops the run before anything is retired" {
	open_patch_pr on
	local head
	head="$(rs_push_release_branch 1.1.0 "$BASE")"
	rs_set_pulls "$(rs_pr_json 41 release/v1.0.1 "$PATCH_HEAD" "$RS_BOT" "$RS_REPO" main on)" \
		"$(rs_pr_json 47 release/v1.1.0 "$head" alice)"
	run_revalidate BUMP_CHANGE=supersede
	assert_failure
	assert_output --partial "::error title=release branch occupied::"
	assert_equal "$(calls '^pr close')" ""
}

@test "changed base: main moved after compute: red before the patch PR is touched by the retirement" {
	open_patch_pr
	rs_land "fix: landed during the run"
	run_revalidate BUMP_CHANGE=supersede
	assert_failure
	assert_output --partial "::error title=default branch moved::"
	assert_equal "$(calls '^pr close')" ""
	assert_equal "$(calls '/commits')" ""
}

# --- supersede: same-bump refresh --------------------------------------------

@test "same-bump refresh: an unmodified own PR on an older base is updated in place, not duplicated" {
	local head
	head="$(rs_publish_pr 43 1.1.0 "$PATCH_BASE" "release 1.1.0" on)"
	run_revalidate BUMP_CHANGE=supersede
	assert_success
	assert_line "publish=true"
	assert_line "pr-number=43"
	assert_line "pr-head=${head}"
	refute_output --partial "superseded-pr="
	assert_equal "$(jq -r '.auto_merge | tostring' "$RS_GH/pr-43.json")" "null"
	assert_equal "$(calls '^pr close')" ""
}

@test "same-bump refresh: an own PR that holds a human commit is refused and never overwritten" {
	local head
	head="$(rs_publish_pr 43 1.1.0 "$PATCH_BASE" "release 1.1.0" on)"
	jq -n --arg h "$head" --arg bot "$RS_BOT" '[
		{sha: "2222222222222222222222222222222222222222", author: {login: $bot}, commit: {message: "chore(release): version 1.1.0"}},
		{sha: $h, author: {login: "alice"}, commit: {message: "fix: hand edit"}}
	]' >"$RS_GH/commits-43.json"
	run_revalidate BUMP_CHANGE=supersede
	assert_failure
	assert_output --partial "::error title=version PR modified::version PR #43 holds 2 commits"
	refute_output --partial "publish=true"
	assert_equal "$(jq -r '.auto_merge | tostring' "$RS_GH/pr-43.json")" "null"
}

@test "#2219 without the opt-in a same-version PR is refreshed only when it is the workflow's own" {
	local head
	head="$(rs_publish_pr 43 1.1.0 "$PATCH_BASE" "release 1.1.0")"
	run_revalidate
	assert_success
	assert_line "publish=true"
	assert_line "pr-number=43"
	assert_line "expected-head=${head}"
	pr_commit 43 "$head" "fix: by hand" alice alice
	run_revalidate
	assert_failure
	assert_output --partial "::error title=version PR modified::"
}

@test "#2219 a higher bump: a person's commit on the old branch that its PR does not show: nothing is closed" {
	local theirs
	open_patch_pr on
	theirs="$(rs_push_release_branch 1.0.1 "$PATCH_BASE" "a person's change")"
	rs_commit_json "$theirs" "fix: by hand" alice alice >"$RS_GH/commit-${theirs}.json"
	run_revalidate BUMP_CHANGE=supersede
	assert_failure
	assert_output --partial "::error title=release branch moved::branch release/v1.0.1 exists at ${theirs} while version PR #41 is at ${PATCH_HEAD}"
	refute_output --partial "publish=true"
	assert_equal "$(calls '^pr close')" ""
	assert_equal "$(jq -r '[.state, (.auto_merge | tostring)] | join(" ")' "$RS_GH/pr-41.json")" "open null"
	assert_equal "$(git -C "$RS_REMOTE" rev-parse release/v1.0.1)" "$theirs"
}

@test "#2219 a higher bump: the workflow's own push that GitHub missed does not block the new version" {
	open_patch_pr on
	rs_push_release_branch 1.0.1 "$BASE" "the push GitHub missed" >/dev/null
	run_revalidate BUMP_CHANGE=supersede
	assert_success
	assert_line "publish=true"
	assert_line "superseded-pr=41"
	assert_equal "$(jq -r .state "$RS_GH/pr-41.json")" "closed"
}

@test "#2219 a higher bump: the old branch is gone: nothing is closed" {
	open_patch_pr
	git -C "$RS_REMOTE" update-ref -d refs/heads/release/v1.0.1
	run_revalidate BUMP_CHANGE=supersede
	assert_failure
	assert_output --partial "release/v1.0.1 is at no commit, not at a commit that was checked"
	assert_equal "$(calls '^pr close')" ""
}

@test "#2219 a caller that does not say which commits it checked closes nothing" {
	local commits
	open_patch_pr
	for commits in "" "'$PATCH_HEAD'" "'' ''" "'$PATCH_HEAD' ''" "'' '$PATCH_HEAD'"; do
		run bash -euc 'cd "$RS_WORK"; for lib in log github release_state release_prs; do source "$0/scripts/ci/lib/$lib.sh"; done
			eval "rs_close_own_pr \"$RS_REPO\" 41 \"$RS_BOT\" release/v1.0.1 main closing $1"' "$PROJECT_ROOT" "$commits"
		assert_failure
		assert_equal "$(calls '^pr close')" ""
	done
}

# --- publish guard -----------------------------------------------------------

@test "publish in flight: another version's release commit has no tag yet: red, nothing published" {
	rs_land "chore(release): version 1.0.1 (#41)"
	rs_land "feat: lands while 1.0.1 is being tagged"
	rs_sync_work
	BASE="$(rs_remote_tip)"
	TREE="$(rs_prepared_tree)"
	run_revalidate PUBLISH_GUARD=true RELEASE_BASELINE="$(record_baseline)"
	assert_failure
	assert_output --partial "::error title=publish in flight::the release of v1.0.1 is merged and its tag does not exist yet"
	assert_output --partial "Re-run all jobs of this run once the tag exists"
	refute_output --partial "publish=true"
	run grep -c '^failure-reason=publish-in-flight$' "$GITHUB_OUTPUT"
	assert_output "1"
}

@test "publish in flight: a tag prefix that holds a slash is named whole in the refusal" {
	rs_land_tag cli/v1.0.0 "$PATCH_BASE"
	rs_land "chore(release): version 1.0.1 (#41)"
	rs_land "feat: lands while cli/v1.0.1 is being tagged"
	rs_sync_work
	BASE="$(rs_remote_tip)"
	TREE="$(rs_prepared_tree)"
	jq -n '[{number: 41, head: {ref: "release/cli/v1.0.1"}}]' >"$RS_GH/commit-pulls.json"
	# A family with its own prefix beside v tags gives its version (bump:
	# explicit); the automatic bump is refused for it.
	run_revalidate PUBLISH_GUARD=true RELEASE_BASELINE="$(record_baseline cli/v explicit)" BUMP_MODE=explicit \
		TAG_PREFIX=cli/v BRANCH_PREFIX=release/cli/v BRANCH=release/cli/v1.1.0
	assert_failure
	assert_output --partial "::error title=publish in flight::the release of cli/v1.0.1 is merged and its tag does not exist yet, so version 1.1.0 would repeat its changes."
	refute_output --partial "publish=true"
	run grep -c '^failure-reason=publish-in-flight$' "$GITHUB_OUTPUT"
	assert_output "1"
}

@test "publish in flight clears once the tag exists: the same run input publishes" {
	rs_land "chore(release): version 1.0.1 (#41)"
	rs_land_tag v1.0.1
	rs_land "feat: lands after 1.0.1 was tagged"
	rs_sync_work
	BASE="$(rs_remote_tip)"
	TREE="$(rs_prepared_tree)"
	run_revalidate PUBLISH_GUARD=true RELEASE_BASELINE="$(record_baseline)"
	assert_success
	assert_line "publish=true"
}

# An earlier release whose tag is still missing, behind a later release that
# already has its own: v1.0.0, then 1.0.1 merged and not tagged, then 1.1.0
# merged and tagged, then the fix this run releases as 1.1.1. The newest tag
# (v1.1.0) is reachable and hides nothing. Sets BASE and TREE; prints the
# 1.0.1 release commit.
older_untagged_newer_tagged() {
	local older
	rs_land "chore(release): version 1.0.1 (#41)"
	older="$(rs_remote_tip)"
	rs_land "feat: the next feature"
	rs_land "chore(release): version 1.1.0 (#42)"
	rs_land_tag v1.1.0
	rs_land "fix: after the newer release"
	rs_sync_work
	BASE="$(rs_remote_tip)"
	TREE="$(rs_prepared_tree)"
	printf '%s\n' "$older"
}

# This run's own version in that history. Usage: run_next <args...>
run_next() {
	run_revalidate NEXT_VERSION=1.1.1 BRANCH=release/v1.1.1 PUBLISH_GUARD=true "$@"
}

@test "publish in flight: an earlier release is still untagged behind a newer tagged one: red, nothing published" {
	local older
	older="$(older_untagged_newer_tagged)"
	rs_sync_work
	BASE="$(rs_remote_tip)"
	TREE="$(rs_prepared_tree)"
	# The newest stable tag is the newer release's, and it is reachable.
	assert_equal "$(record_baseline)" "v1.1.0@$(git -C "$RS_REMOTE" rev-parse 'v1.1.0^{commit}')"
	run_next RELEASE_BASELINE="$(record_baseline)"
	assert_failure
	assert_output --partial "::error title=publish in flight::the release of v1.0.1 is merged and its tag does not exist yet"
	refute_output --partial "publish=true"
	run grep -c '^failure-reason=publish-in-flight$' "$GITHUB_OUTPUT"
	assert_output "1"
	# The older release commit is the one that was looked up.
	assert_equal "$(calls "repos/${RS_REPO}/commits/${older}/pulls" | grep -c .)" "1"
}

@test "publish in flight: the earlier release gets its tag: the same history publishes" {
	local older
	older="$(older_untagged_newer_tagged)"
	rs_land_tag v1.0.1 "$older"
	rs_sync_work
	BASE="$(rs_remote_tip)"
	TREE="$(rs_prepared_tree)"
	run_next RELEASE_BASELINE="$(record_baseline)"
	assert_success
	assert_line "publish=true"
	assert_equal "$(calls '/commits/[0-9a-f]+/pulls')" ""
}

@test "publish in flight: an earlier untagged release of another tag family behind a newer tag is not this family's" {
	local older
	older="$(older_untagged_newer_tagged)"
	rs_sync_work
	BASE="$(rs_remote_tip)"
	TREE="$(rs_prepared_tree)"
	jq -n '[{number: 41, head: {ref: "release/actions-v1.0.1"}}]' >"$RS_GH/commit-pulls-${older}.json"
	run_next RELEASE_BASELINE="$(record_baseline)"
	assert_success
	assert_line "publish=true"
}

@test "publish in flight: an earlier untagged release that no pull request explains is in flight (fail closed)" {
	local older
	older="$(older_untagged_newer_tagged)"
	rs_sync_work
	BASE="$(rs_remote_tip)"
	TREE="$(rs_prepared_tree)"
	echo '[]' >"$RS_GH/commit-pulls-${older}.json"
	run_next RELEASE_BASELINE="$(record_baseline)"
	assert_failure
	assert_output --partial "::error title=publish in flight::the release of v1.0.1"
	refute_output --partial "publish=true"
}

@test "publish in flight: the earlier release's pull requests cannot be read: red, never 'nothing in flight'" {
	older_untagged_newer_tagged >/dev/null
	rs_sync_work
	BASE="$(rs_remote_tip)"
	TREE="$(rs_prepared_tree)"
	echo 1 >"$RS_GH/commit-pulls.rc"
	run_next RELEASE_BASELINE="$(record_baseline)"
	assert_failure
	assert_output --partial "::error title=release lookup failed::"
	refute_output --partial "publish=true"
}

@test "publish in flight: two unfinished releases on both sides of the newest tag are both named" {
	older_untagged_newer_tagged >/dev/null
	rs_land "chore(release): version 1.1.1 (#43)"
	rs_land "fix: after both"
	rs_sync_work
	BASE="$(rs_remote_tip)"
	TREE="$(rs_prepared_tree)"
	run_revalidate NEXT_VERSION=1.1.2 BRANCH=release/v1.1.2 PUBLISH_GUARD=true RELEASE_BASELINE="$(record_baseline)"
	assert_failure
	assert_output --partial "::error title=publish in flight::the release of v1.1.1 v1.0.1 is merged"
}

# Land <count> releases after the history so far, each one tagged:
# 2.0.<n> for n = 1..<count>.
land_tagged_releases() {
	local n
	for ((n = 1; n <= $1; n++)); do
		rs_land "chore(release): version 2.0.${n} (#$((100 + n)))"
		rs_land_tag "v2.0.${n}"
	done
}

@test "publish in flight: the scan is bounded: the tenth-newest release commit is still seen, the eleventh is not" {
	rs_land "chore(release): version 1.0.1 (#41)"
	# Nine newer releases, all tagged: the untagged one is the tenth-newest.
	land_tagged_releases 9
	rs_land "fix: after nine releases"
	rs_sync_work
	BASE="$(rs_remote_tip)"
	TREE="$(rs_prepared_tree)"
	run_revalidate NEXT_VERSION=2.0.10 BRANCH=release/v2.0.10 PUBLISH_GUARD=true RELEASE_BASELINE="$(record_baseline)"
	assert_failure
	assert_output --partial "::error title=publish in flight::the release of v1.0.1"
	# One more tagged release pushes it out of the bound.
	rs_land "chore(release): version 2.0.10 (#110)"
	rs_land_tag v2.0.10
	rs_land "fix: after ten releases"
	rs_sync_work
	BASE="$(rs_remote_tip)"
	TREE="$(rs_prepared_tree)"
	: >"$RS_GH/calls.log"
	run_revalidate NEXT_VERSION=2.0.11 BRANCH=release/v2.0.11 PUBLISH_GUARD=true RELEASE_BASELINE="$(record_baseline)"
	assert_success
	assert_line "publish=true"
	assert_equal "$(calls '/commits/[0-9a-f]+/pulls')" ""
}

@test "publish in flight: a commit that only quotes a release subject in its body is not a release" {
	(
		cd "$RS_OTHER" || exit 1
		git pull -q --no-rebase origin main
		git commit -q --allow-empty -m "docs: explain the release commit" -m "chore(release): version 9.9.9"
		git push -q origin main
	)
	rs_sync_work
	BASE="$(rs_remote_tip)"
	TREE="$(rs_prepared_tree)"
	run_revalidate PUBLISH_GUARD=true RELEASE_BASELINE="$(record_baseline)"
	assert_success
	assert_line "publish=true"
	assert_equal "$(calls '/commits/[0-9a-f]+/pulls')" ""
}

@test "publish guard: a late duplicate release commit of a tagged version is not in flight" {
	rs_land "chore(release): version 1.0.1"
	rs_land_tag v1.0.1
	rs_land "chore(release): version 1.0.1"
	rs_land "feat: after the duplicate"
	rs_sync_work
	BASE="$(rs_remote_tip)"
	TREE="$(rs_prepared_tree)"
	run_revalidate PUBLISH_GUARD=true RELEASE_BASELINE="$(record_baseline)"
	assert_success
	assert_line "publish=true"
}

@test "independent tag families: an Actions-family release still being tagged does not block the CLI family" {
	rs_land_tag actions-v2.0.0 "$PATCH_BASE"
	rs_land "chore(release): version 2.0.1 (#50)"
	rs_land "feat: lands while actions-v2.0.1 is being tagged"
	rs_sync_work
	BASE="$(rs_remote_tip)"
	TREE="$(rs_prepared_tree)"
	jq -n '[{number: 50, head: {ref: "release/actions-v2.0.1"}}]' >"$RS_GH/commit-pulls.json"
	run_revalidate PUBLISH_GUARD=true RELEASE_BASELINE="$(record_baseline)"
	assert_success
	assert_line "publish=true"
	# The same commit read as this family's own release would be in flight.
	jq -n '[{number: 50, head: {ref: "release/v2.0.1"}}]' >"$RS_GH/commit-pulls.json"
	run_revalidate PUBLISH_GUARD=true RELEASE_BASELINE="$(record_baseline)"
	assert_failure
	assert_output --partial "::error title=publish in flight::the release of v2.0.1 "
}

@test "publish guard: an untagged release commit that no pull request explains is in flight (fail closed)" {
	rs_land "chore(release): version 1.0.1"
	rs_land "feat: lands after a release commit pushed without a PR"
	rs_sync_work
	BASE="$(rs_remote_tip)"
	TREE="$(rs_prepared_tree)"
	echo '[]' >"$RS_GH/commit-pulls.json"
	run_revalidate PUBLISH_GUARD=true RELEASE_BASELINE="$(record_baseline)"
	assert_failure
	assert_output --partial "::error title=publish in flight::"
}

@test "publish guard: the release commit's pull requests cannot be read: red, never 'nothing in flight'" {
	rs_land "chore(release): version 1.0.1 (#41)"
	rs_land "feat: lands while 1.0.1 is being tagged"
	rs_sync_work
	BASE="$(rs_remote_tip)"
	TREE="$(rs_prepared_tree)"
	echo 1 >"$RS_GH/commit-pulls.rc"
	run_revalidate PUBLISH_GUARD=true RELEASE_BASELINE="$(record_baseline)"
	assert_failure
	assert_output --partial "::error title=release lookup failed::"
	refute_output --partial "publish=true"
	echo 0 >"$RS_GH/commit-pulls.rc"
	echo '[{"number": 41}]' >"$RS_GH/commit-pulls.json"
	run_revalidate PUBLISH_GUARD=true RELEASE_BASELINE="$(record_baseline)"
	assert_failure
	assert_output --partial "::error title=release lookup unreadable::"
}

@test "publish guard: with nothing in flight the ordinary publish is unchanged" {
	run_revalidate PUBLISH_GUARD=true RELEASE_BASELINE="$(record_baseline)" BUMP_CHANGE=supersede
	assert_success
	assert_line "publish=true"
	assert_line "outcome=publish"
	assert_equal "$(calls '^pr ')" ""
}

# --- input validation --------------------------------------------------------

@test "an unknown bump-change value fails instead of being read as refuse" {
	run_revalidate BUMP_CHANGE=replace
	assert_failure
	assert_output --partial "::error title=bump-change unknown::"
}

@test "a publish guard value that is not a boolean fails" {
	run_revalidate PUBLISH_GUARD=yes
	assert_failure
	assert_output --partial "::error title=publish guard unknown::"
}

@test "GitHub Enterprise Server: the retirement comment links the instance, not github.com" {
	open_patch_pr
	run_revalidate BUMP_CHANGE=supersede GITHUB_SERVER_URL=https://ghe.example.test
	assert_success
	run grep -F "pr close 41" "$RS_GH/calls.log"
	assert_output --partial "https://ghe.example.test/${RS_REPO}/pulls?q=is%3Apr+head%3Arelease%2Fv1.1.0"
	refute_output --partial "https://github.com"
}

# --- publish guard: every page of a release commit's pull requests ------------

# 1.0.1 is merged and not tagged yet; a feature landed after it.
untagged_release_then_feature() {
	rs_land "chore(release): version 1.0.1 (#41)"
	rs_land "feat: lands while 1.0.1 is being tagged"
	rs_sync_work
	BASE="$(rs_remote_tip)"
	TREE="$(rs_prepared_tree)"
}

# A full first page of associations with other branches.
other_branches_page() {
	jq -n '[range(0; 100) | {number: (. + 100), head: {ref: "backport/\(.)"}}]'
}

@test "publish guard: this family's release branch on a later page is still found: in flight" {
	untagged_release_then_feature
	{
		other_branches_page
		jq -n '[{number: 41, head: {ref: "release/v1.0.1"}}]'
	} >"$RS_GH/commit-pulls.json"
	run_revalidate PUBLISH_GUARD=true RELEASE_BASELINE="$(record_baseline)"
	assert_failure
	assert_output --partial "::error title=publish in flight::the release of v1.0.1 is merged and its tag does not exist yet"
	refute_output --partial "publish=true"
	# The whole list was asked for, not its first page.
	[[ -n "$(calls '^api --paginate repos/[^ ]+/commits/[0-9a-f]+/pulls\?per_page=100$')" ]]
}

@test "publish guard: every page names other branches only: another family's release, not in flight" {
	untagged_release_then_feature
	{
		other_branches_page
		jq -n '[{number: 300, head: {ref: "release/actions-v1.0.1"}}]'
	} >"$RS_GH/commit-pulls.json"
	run_revalidate PUBLISH_GUARD=true RELEASE_BASELINE="$(record_baseline)"
	assert_success
	assert_line "publish=true"
}

@test "publish guard: a malformed later page is red, never 'another family'" {
	untagged_release_then_feature
	{
		other_branches_page
		echo '[{"number": 41}]'
	} >"$RS_GH/commit-pulls.json"
	run_revalidate PUBLISH_GUARD=true RELEASE_BASELINE="$(record_baseline)"
	assert_failure
	assert_output --partial "::error title=release lookup unreadable::the pull request list of release commit"
	assert_output --partial "has a malformed page or entry"
	refute_output --partial "publish=true"
}

@test "publish guard: a request that fails after its first page is red, never 'another family'" {
	untagged_release_then_feature
	# gh printed one page and then failed on the next.
	other_branches_page >"$RS_GH/commit-pulls.json"
	echo 1 >"$RS_GH/commit-pulls.rc"
	run_revalidate PUBLISH_GUARD=true RELEASE_BASELINE="$(record_baseline)"
	assert_failure
	assert_output --partial "::error title=release lookup failed::"
	refute_output --partial "publish=true"
}

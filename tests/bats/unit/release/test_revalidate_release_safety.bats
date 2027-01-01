#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Tests for what revalidate-version-pr.sh binds a run to before it
# publishes (#1870): the release tag the version was computed from, the state
# of the destination branch, proof that a commit is the workflow's own, and
# the version PR a run outside its window was let through for.
#
# The world is the one of test_revalidate_supersede.bats: v1.0.0 is tagged, a
# patch branch for 1.0.1 exists, then a feature lands and the run computes
# 1.1.0 on that tip.

load "../../../helpers/common"
load "../../../helpers/github_env"
load "../../../helpers/release_state"

SCRIPT="${PROJECT_ROOT}/scripts/ci/release/revalidate-version-pr.sh"
GHES="https://ghe.example.test"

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

open_patch_pr() {
	rs_set_pulls "$(rs_pr_json 41 release/v1.0.1 "$PATCH_HEAD" "$RS_BOT" "$RS_REPO" main "${1:-off}")"
}

calls() {
	grep -E -- "$1" "$RS_GH/calls.log" || true
}

failure_reason() {
	sed -n 's/^failure-reason=//p' "$GITHUB_OUTPUT" | tail -n 1
}

# The commit list of own PR <number>: one commit <sha> as GitHub reports it.
# Usage: pr_commit <number> <sha> <message> [author] [committer] [verified] [reason]
pr_commit() {
	local number="$1"
	shift
	rs_commit_json "$@" | jq -s '.' >"$RS_GH/commits-${number}.json"
}

# A release branch for 1.1.0 that a person made by hand on the base, with
# the commit as GitHub reports it for that person. Prints its head.
human_branch() {
	local head
	head="$(rs_push_release_branch 1.1.0 "$BASE" "hand-made release notes")"
	rs_commit_json "$head" "chore(release): version 1.1.0" alice alice true valid "$BASE" \
		>"$RS_GH/commit-${head}.json"
	printf '%s\n' "$head"
}

# v1.0.0 is the newest tag; a fix and its 1.0.1 release commit are merged
# (the tag is still to come), then a feature lands and the run computes 1.1.0.
# Sets RELEASE to the 1.0.1 release commit.
release_in_flight_then_feature() {
	rs_land "fix: a fix"
	rs_land "chore(release): version 1.0.1 (#41)"
	RELEASE="$(rs_remote_tip)"
	rs_land "feat: lands while 1.0.1 is being tagged"
	rs_sync_work
	BASE="$(rs_remote_tip)"
	TREE="$(rs_prepared_tree)"
}

# --- release baseline --------------------------------------------------------

@test "a release tagged between calculation and revalidation, on an unchanged base: red, nothing published" {
	release_in_flight_then_feature
	local computed_from
	computed_from="$(rs_record_baseline)"
	assert_equal "${computed_from%@*}" "v1.0.0"
	# The other version's tag arrives; the default branch does not move.
	rs_land_tag v1.0.1 "$RELEASE"
	run_revalidate PUBLISH_GUARD=true RELEASE_BASELINE="$computed_from"
	assert_failure
	assert_output --partial "::error title=release baseline changed::version 1.1.0 and its files were computed from release ${computed_from}"
	assert_output --partial "is now v1.0.1@${RELEASE}"
	assert_output --partial "Re-run all jobs of this run"
	refute_output --partial "publish=true"
	assert_equal "$(failure_reason)" "release-baseline-changed"
	assert_equal "$(rs_remote_tip)" "$BASE"
}

@test "that state passes every other guard: only the recorded baseline stops it" {
	release_in_flight_then_feature
	rs_land_tag v1.0.1 "$RELEASE"
	# A run that computed after the tag carries the new baseline: the tip is
	# unchanged, v1.1.0 is absent and nothing is in flight any more.
	run_revalidate PUBLISH_GUARD=true RELEASE_BASELINE="v1.0.1@${RELEASE}"
	assert_success
	assert_line "publish=true"
}

@test "no release tag when the version was computed and one arrives: red" {
	git -C "$RS_REMOTE" tag -d v1.0.0 >/dev/null
	git -C "$RS_OTHER" tag -d v1.0.0 >/dev/null
	rs_sync_work
	assert_equal "$(rs_record_baseline)" "none"
	rs_land_tag v1.0.0 "$PATCH_BASE"
	run_revalidate PUBLISH_GUARD=true RELEASE_BASELINE=none
	assert_failure
	assert_output --partial "::error title=release baseline changed::version 1.1.0 and its files were computed from release none"
	assert_output --partial "is now v1.0.0@${PATCH_BASE}"
	refute_output --partial "publish=true"
}

@test "no release tag then and none now: the baseline holds and the run publishes" {
	git -C "$RS_REMOTE" tag -d v1.0.0 >/dev/null
	rs_sync_work
	run_revalidate PUBLISH_GUARD=true RELEASE_BASELINE=none
	assert_success
	assert_line "publish=true"
}

@test "the newest release tag moved to another commit: red" {
	local computed_from
	computed_from="$(rs_record_baseline)"
	(
		cd "$RS_OTHER" || exit 1
		git fetch -q origin
		git tag -f v1.0.0 "$PATCH_BASE" >/dev/null
		git push -q -f origin v1.0.0
	)
	run_revalidate PUBLISH_GUARD=true RELEASE_BASELINE="$computed_from"
	assert_failure
	assert_output --partial "::error title=release baseline changed::"
	assert_output --partial "is now v1.0.0@${PATCH_BASE}"
}

@test "the newest release tag was deleted: red" {
	local computed_from
	computed_from="$(rs_record_baseline)"
	git -C "$RS_REMOTE" tag -d v1.0.0 >/dev/null
	run_revalidate PUBLISH_GUARD=true RELEASE_BASELINE="$computed_from"
	assert_failure
	assert_output --partial "::error title=release baseline changed::"
	assert_output --partial "is now none"
}

@test "another tag family's release arriving leaves this family's baseline alone" {
	local computed_from
	computed_from="$(rs_record_baseline)"
	rs_land_tag actions-v9.0.0 "$BASE"
	run_revalidate PUBLISH_GUARD=true RELEASE_BASELINE="$computed_from"
	assert_success
	assert_line "publish=true"
}

# --- the tag the automatic version is computed from ---------------------------
#
# calculate-version.sh starts at the newest vX.Y.Z or bare X.Y.Z tag, whatever
# TAG_PREFIX is. Each case keeps the default branch where it is (a fixed
# base): only a tag arrives between the calculation and the revalidation.

# What calculate-version.sh computes in the run's checkout right now.
calculated_version() {
	(cd "$RS_WORK" && GITHUB_OUTPUT=/dev/null MAX_BUMP=minor \
		"${PROJECT_ROOT}/scripts/ci/release/calculate-version.sh" 2>/dev/null) | sed -n 's/^next-version=//p'
}

@test "fixed base, no tag at all, a bare tag arrives while the run prepares: red, although the v family still has none" {
	git -C "$RS_REMOTE" tag -d v1.0.0 >/dev/null
	rs_sync_work
	local computed_from before after
	computed_from="$(rs_record_baseline)"
	assert_equal "$computed_from" "none"
	before="$(calculated_version)"
	# A bare tag lands on a commit the base contains; main does not move.
	rs_land_tag 1.0.1 "$PATCH_BASE"
	run_revalidate PUBLISH_GUARD=true RELEASE_BASELINE="$computed_from"
	assert_failure
	assert_output --partial "::error title=release baseline changed::version 1.1.0 was computed from release none, and the automatic version in the history of ${BASE} would now be computed from 1.0.1@${PATCH_BASE}"
	assert_output --partial "a version tag arrived, moved or went away while this run prepared"
	refute_output --partial "publish=true"
	assert_equal "$(failure_reason)" "release-baseline-changed"
	assert_equal "$(rs_remote_tip)" "$BASE"
	# The reason it must stop: the same calculation now gives another version.
	rs_sync_work
	after="$(calculated_version)"
	[[ -n "$before" && -n "$after" && "$before" != "$after" ]]
}

@test "fixed base, v tags, a bare tag arrives: the calculation does not change and neither does the baseline" {
	local computed_from before
	computed_from="$(rs_record_baseline)"
	before="$(calculated_version)"
	rs_land_tag 9.9.9 "$BASE"
	run_revalidate PUBLISH_GUARD=true RELEASE_BASELINE="$computed_from"
	assert_success
	assert_line "publish=true"
	rs_sync_work
	assert_equal "$(calculated_version)" "$before"
}

@test "fixed base, bare tags only with an empty prefix, a newer bare tag arrives: red" {
	git -C "$RS_REMOTE" tag -d v1.0.0 >/dev/null
	rs_land_tag 1.0.0 "$(git -C "$RS_REMOTE" rev-parse "${PATCH_BASE}^")"
	rs_sync_work
	local computed_from
	computed_from="$(rs_record_baseline "")"
	assert_equal "${computed_from%@*}" "1.0.0"
	rs_land_tag 1.0.1 "$PATCH_BASE"
	run_revalidate PUBLISH_GUARD=true RELEASE_BASELINE="$computed_from" TAG_PREFIX= BRANCH_PREFIX=release/ BRANCH=release/1.1.0
	assert_failure
	assert_output --partial "::error title=release baseline changed::"
	assert_output --partial "is now 1.0.1@${PATCH_BASE}"
	refute_output --partial "publish=true"
}

@test "custom prefix with a given version: a v tag arriving is another family's and changes nothing" {
	rs_land_tag cli/v0.9.0 "$PATCH_BASE"
	rs_sync_work
	local computed_from
	computed_from="$(rs_record_baseline cli/v explicit)"
	assert_equal "$computed_from" "cli/v0.9.0@${PATCH_BASE}"
	rs_land_tag v1.0.1 "$BASE"
	run_revalidate PUBLISH_GUARD=true RELEASE_BASELINE="$computed_from" BUMP_MODE=explicit \
		TAG_PREFIX=cli/v BRANCH_PREFIX=release/cli/v BRANCH=release/cli/v1.1.0
	assert_success
	assert_line "publish=true"
}

@test "custom prefix with a given version: its own tag arriving on the fixed base is red" {
	rs_land_tag cli/v0.9.0 "$PATCH_BASE"
	rs_sync_work
	local computed_from
	computed_from="$(rs_record_baseline cli/v explicit)"
	rs_land_tag cli/v1.0.0 "$BASE"
	run_revalidate PUBLISH_GUARD=true RELEASE_BASELINE="$computed_from" BUMP_MODE=explicit \
		TAG_PREFIX=cli/v BRANCH_PREFIX=release/cli/v BRANCH=release/cli/v1.1.0
	assert_failure
	assert_output --partial "::error title=release baseline changed::"
	assert_output --partial "is now cli/v1.0.0@${BASE}"
}

@test "custom prefix with the automatic bump, no version tag anywhere, a v tag arrives: red, the calculation would start there" {
	git -C "$RS_REMOTE" tag -d v1.0.0 >/dev/null
	rs_sync_work
	local computed_from
	computed_from="$(rs_record_baseline cli/v)"
	assert_equal "$computed_from" "none"
	rs_land_tag v0.5.0 "$PATCH_BASE"
	run_revalidate PUBLISH_GUARD=true RELEASE_BASELINE="$computed_from" \
		TAG_PREFIX=cli/v BRANCH_PREFIX=release/cli/v BRANCH=release/cli/v1.1.0
	assert_failure
	assert_output --partial "::error title=release baseline changed::version 1.1.0 was computed from release none, and the automatic version in the history of ${BASE} would now be computed from v0.5.0@${PATCH_BASE}"
	refute_output --partial "publish=true"
}

@test "custom prefix beside v tags with the automatic bump: no baseline is recorded, so the publish guard stops the run" {
	rs_land_tag cli/v0.9.0 "$PATCH_BASE"
	rs_sync_work
	assert_equal "$(rs_record_baseline cli/v)" ""
	run_revalidate PUBLISH_GUARD=true RELEASE_BASELINE="" \
		TAG_PREFIX=cli/v BRANCH_PREFIX=release/cli/v BRANCH=release/cli/v1.1.0
	assert_failure
	assert_output --partial "::error title=release baseline unreadable::"
	refute_output --partial "publish=true"
}

@test "an unknown bump mode in the revalidation is refused" {
	run_revalidate PUBLISH_GUARD=true RELEASE_BASELINE="$(rs_record_baseline)" BUMP_MODE=guess
	assert_failure
	assert_output --partial "::error title=bump mode unknown::"
	refute_output --partial "publish=true"
}

@test "the publish guard without a recorded baseline is red, never 'no release since'" {
	run_revalidate PUBLISH_GUARD=true
	assert_failure
	assert_output --partial "::error title=release baseline unreadable::no release baseline was recorded"
	refute_output --partial "publish=true"
}

@test "a baseline that is neither none nor tag@commit is red" {
	run_revalidate PUBLISH_GUARD=true RELEASE_BASELINE=v1.0.0
	assert_failure
	assert_output --partial "::error title=release baseline unreadable::RELEASE_BASELINE 'v1.0.0'"
	run_revalidate RELEASE_BASELINE="v1.0.0@abc"
	assert_failure
	assert_output --partial "::error title=release baseline unreadable::"
}

@test "without the opt-in the run publishes a branch that must not exist yet" {
	run_revalidate
	assert_success
	assert_line "publish=true"
	assert_line "expected-head=absent"
}

# --- destination branch ------------------------------------------------------

@test "an unexpected replacement branch without a pull request stops the run before the patch PR is retired" {
	open_patch_pr on
	local head before
	head="$(human_branch)"
	before="$(git -C "$RS_REMOTE" for-each-ref refs/heads)"
	run_revalidate BUMP_CHANGE=supersede
	assert_failure
	assert_output --partial "::error title=release branch occupied::branch release/v1.1.0 exists at ${head} with no open version pull request"
	assert_output --partial "It was not overwritten and nothing was published"
	refute_output --partial "publish=true"
	assert_equal "$(failure_reason)" "release-branch-occupied"
	# Nothing was retired: the destination is read before the obsolete PR.
	assert_equal "$(calls '^pr close')" ""
	assert_equal "$(calls '/pulls/41/commits')" ""
	assert_equal "$(jq -r '.[0].number' "$RS_GH/pulls.json")" "41"
	assert_equal "$(git -C "$RS_REMOTE" for-each-ref refs/heads)" "$before"
	# The red exit still leaves the stale patch PR disarmed.
	assert_equal "$(jq -r '.auto_merge | tostring' "$RS_GH/pr-41.json")" "null"
}

@test "an unexpected release branch without a pull request and no version PR open: refused, not overwritten" {
	local head
	head="$(human_branch)"
	run_revalidate BUMP_CHANGE=supersede
	assert_failure
	assert_output --partial "::error title=release branch occupied::branch release/v1.1.0 exists at ${head}"
	assert_output --partial "(author alice, committer alice, verified true, signature valid)"
	refute_output --partial "publish=true"
	assert_equal "$(git -C "$RS_REMOTE" rev-parse refs/heads/release/v1.1.0)" "$head"
}

@test "spoofed provenance on a branch: naming the bot as author and using its subject proves nothing" {
	local head
	head="$(rs_push_release_branch 1.1.0 "$BASE" "forged")"
	# No signature at all.
	rs_commit_json "$head" "chore(release): version 1.1.0" "$RS_BOT" alice false unsigned "$BASE" \
		>"$RS_GH/commit-${head}.json"
	run_revalidate BUMP_CHANGE=supersede
	assert_failure
	assert_output --partial "is not proven to be the release workflow's (author ${RS_BOT}, committer alice, verified false, signature unsigned)"
	# A person's own verified signature.
	rs_commit_json "$head" "chore(release): version 1.1.0" "$RS_BOT" alice true valid "$BASE" \
		>"$RS_GH/commit-${head}.json"
	run_revalidate BUMP_CHANGE=supersede
	assert_failure
	assert_output --partial "::error title=release branch occupied::"
	# A signature GitHub could not verify.
	rs_commit_json "$head" "chore(release): version 1.1.0" "$RS_BOT" "$RS_BOT" false bad_email "$BASE" \
		>"$RS_GH/commit-${head}.json"
	run_revalidate BUMP_CHANGE=supersede
	assert_failure
	assert_output --partial "signature bad_email"
	refute_output --partial "publish=true"
}

@test "a signed commit of the App that is not the release commit on this history does not explain a branch" {
	local head
	head="$(rs_push_release_branch 1.1.0 "$BASE" "something else")"
	rs_commit_json "$head" $'chore(release): version 1.1.0\n\nand a body' "$RS_BOT" "$RS_BOT" true valid "$BASE" \
		>"$RS_GH/commit-${head}.json"
	run_revalidate BUMP_CHANGE=supersede
	assert_failure
	assert_output --partial "its head commit is not the release commit for 1.1.0"
	rs_commit_json "$head" "chore(release): version 1.1.0" "$RS_BOT" "$RS_BOT" true valid \
		4444444444444444444444444444444444444444 >"$RS_GH/commit-${head}.json"
	run_revalidate BUMP_CHANGE=supersede
	assert_failure
	assert_output --partial "which is not in the history of ${BASE}"
	rs_commit_json "$head" "chore(release): version 1.1.0" >"$RS_GH/commit-${head}.json"
	run_revalidate BUMP_CHANGE=supersede
	assert_failure
	assert_output --partial "its head commit has 0 parents, not one"
}

@test "a leftover release commit of the workflow itself explains the branch: it is replaced from exactly that head" {
	local head
	head="$(rs_push_release_branch 1.1.0 "$PATCH_BASE" "release 1.1.0 from an earlier run")"
	run_revalidate BUMP_CHANGE=supersede
	assert_success
	assert_line "publish=true"
	assert_line "pr-number="
	assert_line "expected-head=${head}"
}

@test "no destination branch yet: the publication may only create it" {
	run_revalidate BUMP_CHANGE=supersede
	assert_success
	assert_line "publish=true"
	assert_line "expected-head=absent"
}

@test "superseding reports the destination state the replacement must be written from" {
	open_patch_pr on
	run_revalidate BUMP_CHANGE=supersede
	assert_success
	assert_line "superseded-pr=41"
	assert_line "expected-head=absent"
}

@test "the head commit of an unexplained branch cannot be read: red, never 'the workflow's own'" {
	rs_push_release_branch 1.1.0 "$PATCH_BASE" >/dev/null
	echo 1 >"$RS_GH/commit.read.rc"
	run_revalidate BUMP_CHANGE=supersede
	assert_failure
	assert_output --partial "::error title=release branch unreadable::"
	refute_output --partial "publish=true"
	echo 0 >"$RS_GH/commit.read.rc"
	local head
	head="$(git -C "$RS_REMOTE" rev-parse refs/heads/release/v1.1.0)"
	echo '{"sha": "nope"}' >"$RS_GH/commit-${head}.json"
	run_revalidate BUMP_CHANGE=supersede
	assert_failure
	assert_output --partial "came back without the expected fields"
}

@test "#2219 a server that does not sign: the bot's leftover branch is replaced, for every caller" {
	local head bump
	head="$(rs_push_release_branch 1.1.0 "$PATCH_BASE")"
	touch "$RS_GH/unsigned"
	for bump in refuse supersede; do
		run_revalidate BUMP_CHANGE="$bump" GITHUB_SERVER_URL="$GHES"
		assert_success
		assert_line "publish=true"
		assert_line "expected-head=${head}"
	done
}

@test "#2219 without the opt-in a person's commit on the branch is refused as well, and says what to do" {
	local head
	head="$(human_branch)"
	run_revalidate
	assert_failure
	assert_output --partial "::error title=release branch occupied::branch release/v1.1.0 exists at ${head} with no open version pull request"
	assert_output --partial "Delete or rename the branch (move anything it holds elsewhere first), then re-run all jobs"
	refute_output --partial "publish=true"
	assert_equal "$(git -C "$RS_REMOTE" rev-parse refs/heads/release/v1.1.0)" "$head"
}

# --- provenance of a version PR ----------------------------------------------

@test "same-bump refresh reports the head the branch must still have when it is written" {
	local head
	head="$(rs_publish_pr 43 1.1.0 "$PATCH_BASE" "release 1.1.0" on)"
	run_revalidate BUMP_CHANGE=supersede
	assert_success
	assert_line "publish=true"
	assert_line "pr-number=43"
	assert_line "expected-head=${head}"
}

@test "spoofed provenance on a version PR: an unsigned commit that names the bot is refused on github.com" {
	local head
	head="$(rs_publish_pr 43 1.1.0 "$PATCH_BASE" "release 1.1.0" on)"
	pr_commit 43 "$head" "chore(release): version 1.1.0" "$RS_BOT" "$RS_BOT" false unsigned
	run_revalidate BUMP_CHANGE=supersede
	assert_failure
	assert_output --partial "::error title=version PR modified::commit ${head} of version PR #43 names ${RS_BOT} as its author, but GitHub does not report it as signed by the release App (committer ${RS_BOT}, verified false, signature unsigned)"
	refute_output --partial "publish=true"
	assert_equal "$(calls '/events')" ""
	assert_equal "$(jq -r '.auto_merge | tostring' "$RS_GH/pr-43.json")" "null"
}

@test "spoofed provenance on a version PR: a person's own verified signature is not the App's" {
	local head
	head="$(rs_publish_pr 43 1.1.0 "$PATCH_BASE" "release 1.1.0" on)"
	pr_commit 43 "$head" "chore(release): version 1.1.0" "$RS_BOT" alice true valid
	run_revalidate BUMP_CHANGE=supersede
	assert_failure
	assert_output --partial "GitHub does not report it as signed by the release App (committer alice, verified true, signature valid)"
	refute_output --partial "publish=true"
}

@test "spoofed provenance on a version PR: a signature GitHub could not verify is refused" {
	local head
	head="$(rs_publish_pr 43 1.1.0 "$PATCH_BASE" "release 1.1.0" on)"
	pr_commit 43 "$head" "chore(release): version 1.1.0" "$RS_BOT" "$RS_BOT" false unknown_key
	run_revalidate BUMP_CHANGE=supersede
	assert_failure
	assert_output --partial "(committer ${RS_BOT}, verified false, signature unknown_key)"
}

@test "spoofed provenance on the obsolete PR: it is not retired on an author name alone" {
	open_patch_pr on
	pr_commit 41 "$PATCH_HEAD" "chore(release): version 1.0.1" "$RS_BOT" alice false unsigned
	run_revalidate BUMP_CHANGE=supersede
	assert_failure
	assert_output --partial "::error title=version PR modified::"
	assert_equal "$(calls '^pr close')" ""
	refute_output --partial "publish=true"
}

@test "a commit GitHub signed for the App with its web-flow committer is the workflow's own" {
	local head
	head="$(rs_publish_pr 43 1.1.0 "$PATCH_BASE" "release 1.1.0" on)"
	pr_commit 43 "$head" "chore(release): version 1.1.0" "$RS_BOT" web-flow true valid
	run_revalidate BUMP_CHANGE=supersede
	assert_success
	assert_line "publish=true"
}

@test "an amended message on the same parent and tree is not 'unchanged': red, and auto-merge is held off" {
	local head
	head="$(rs_publish_pr 43 1.1.0 "$BASE" "release 1.1.0" on)"
	pr_commit 43 "$head" $'chore(release): version 1.1.0\n\nReviewed-by: nobody'
	run_revalidate BUMP_CHANGE=supersede
	assert_failure
	assert_output --partial "::error title=version PR modified::version PR #43 holds commit ${head} by ${RS_BOT} ('chore(release): version 1.1.0')"
	assert_output --partial "with the message 'chore(release): version 1.1.0' alone"
	refute_output --partial "outcome=unchanged"
	refute_output --partial "publish="
	assert_equal "$(jq -r '.auto_merge | tostring' "$RS_GH/pr-43.json")" "null"
}

@test "another subject or another author on the same parent and tree is not 'unchanged' either" {
	local head
	head="$(rs_publish_pr 43 1.1.0 "$BASE" "release 1.1.0" on)"
	pr_commit 43 "$head" "chore(release): version 1.1.0 (hotfix)"
	run_revalidate BUMP_CHANGE=supersede
	assert_failure
	assert_output --partial "::error title=version PR modified::"
	pr_commit 43 "$head" "chore(release): version 1.1.0" alice alice true valid
	run_revalidate BUMP_CHANGE=supersede
	assert_failure
	assert_output --partial "holds commit ${head} by alice"
	refute_output --partial "outcome=unchanged"
}

@test "the workflow's own commit on the same parent and tree is unchanged, after it was proven" {
	local head
	head="$(rs_publish_pr 43 1.1.0 "$BASE" "release 1.1.0" on)"
	run_revalidate BUMP_CHANGE=supersede
	assert_success
	assert_line "publish=false"
	assert_line "outcome=unchanged"
	assert_line "pr-head=${head}"
	[[ -n "$(calls '/pulls/43/commits')" ]]
	# Unchanged: its auto-merge is left as it is.
	assert_equal "$(calls '--disable-auto')" ""
}

@test "#2219 without the opt-in a changed commit message is not reported unchanged either" {
	local head
	head="$(rs_publish_pr 43 1.1.0 "$BASE" "release 1.1.0" on)"
	pr_commit 43 "$head" $'chore(release): version 1.1.0\n\nReviewed-by: nobody'
	run_revalidate
	assert_failure
	assert_output --partial "::error title=version PR modified::"
	refute_output --partial "outcome=unchanged"
}

# An instance that does not sign the commits an App creates reports them with
# verification.reason "unsigned" (#2219). There the bot's account, by its id, as
# author and committer is enough. It keeps a person's commit from being overwritten
# by mistake; it is no proof against a writer who pretends to be the bot.

@test "#2219 a server that does not sign: the bot's own PR is refreshed, and its account is asked for once" {
	local head bump
	head="$(rs_publish_pr 43 1.1.0 "$PATCH_BASE" "release 1.1.0" on)"
	touch "$RS_GH/unsigned"
	for bump in refuse supersede; do
		: >"$RS_GH/calls.log"
		run_revalidate BUMP_CHANGE="$bump" GITHUB_SERVER_URL="$GHES"
		assert_success
		assert_line "publish=true"
		assert_line "pr-number=43"
		assert_line "expected-head=${head}"
		assert_equal "$(calls '^api users/' | wc -l | tr -d ' ')" "1"
	done
	# A server that signs is not asked.
	rm "$RS_GH/unsigned"
	: >"$RS_GH/calls.log"
	run_revalidate
	assert_success
	assert_equal "$(calls '^api users/')" ""
}

# What stops a run on a server that does not sign. Usage: refused_there <title>
refused_there() {
	local bump
	for bump in refuse supersede; do
		run_revalidate BUMP_CHANGE="$bump" GITHUB_SERVER_URL="$GHES"
		assert_failure
		assert_output --partial "::error title=$1::"
		refute_output --partial "publish=true"
		refute_output --partial "outcome=unchanged"
	done
}

@test "#2219 a server that does not sign: a person's commit is never overwritten" {
	local head who
	head="$(rs_publish_pr 43 1.1.0 "$PATCH_BASE" "by hand" on)"
	# As author, as committer, and with a login that only looks like the bot's.
	for who in "alice alice" "${RS_BOT} alice" "alice ${RS_BOT}"; do
		# shellcheck disable=SC2086 # two words on purpose
		pr_commit 43 "$head" "chore(release): version 1.1.0" $who false unsigned
		refused_there "version PR modified"
	done
	rs_commit_json "$head" "chore(release): version 1.1.0" "" "" false unsigned |
		jq -s --arg bot "$RS_BOT" '.[0].author = {login: $bot, id: 7} | .[0].committer = {login: $bot, id: 7}' >"$RS_GH/commits-43.json"
	refused_there "version PR modified"
	assert_equal "$(git -C "$RS_REMOTE" rev-parse refs/heads/release/v1.1.0)" "$head"
}

@test "#2219 a server that does not sign: a bad or unknown signature is not the same as none" {
	local head reason
	head="$(rs_publish_pr 43 1.1.0 "$PATCH_BASE" "release 1.1.0" on)"
	for reason in bad_email unknown_key unknown_signature_type gpgverify_error invalid malformed_signature; do
		pr_commit 43 "$head" "chore(release): version 1.1.0" "$RS_BOT" "$RS_BOT" false "$reason"
		refused_there "version PR modified"
	done
	rs_commit_json "$head" "chore(release): version 1.1.0" | jq -s 'del(.[0].commit.verification)' >"$RS_GH/commits-43.json"
	refused_there "version PR modified"
}

@test "#2219 a server that does not sign and cannot tell the bot's account: a clear error, nothing is published" {
	local account
	rs_publish_pr 43 1.1.0 "$PATCH_BASE" "release 1.1.0" on >/dev/null
	touch "$RS_GH/unsigned"
	for account in '{}' '{"login": "release-app[bot]", "type": "Bot"}' '{"login": "other[bot]", "id": 4242, "type": "Bot"}' \
		'{"login": "release-app[bot]", "id": 4242, "type": "User"}' '{"login": "release-app[bot]", "id": "4242", "type": "Bot"}'; do
		echo "$account" >"$RS_GH/account.json"
		refused_there "release identity unknown"
		assert_output --partial "does not say which account ${RS_BOT} is"
	done
	echo 1 >"$RS_GH/account.rc"
	refused_there "release identity unknown"
	assert_output --partial "could not read the account of ${RS_BOT}"
}

@test "#2219 a server that does not sign: the bot's obsolete PR is retired as anywhere else" {
	open_patch_pr on
	touch "$RS_GH/unsigned"
	run_revalidate BUMP_CHANGE=supersede GITHUB_SERVER_URL="$GHES"
	assert_success
	assert_line "superseded-pr=41"
}

@test "a commit GitHub reports no verification for proves nothing: refresh, unchanged and retirement are refused" {
	local head
	# The own PR for this version: no verification object at all.
	head="$(rs_publish_pr 43 1.1.0 "$PATCH_BASE" "release 1.1.0" on)"
	jq -n --arg sha "$head" --arg bot "$RS_BOT" '[{sha: $sha, author: {login: $bot}, committer: {login: $bot},
		commit: {message: "chore(release): version 1.1.0"}}]' >"$RS_GH/commits-43.json"
	run_revalidate BUMP_CHANGE=supersede
	assert_failure
	assert_output --partial "::error title=version PR modified::"
	assert_output --partial "verified false, signature not-reported"
	refute_output --partial "publish=true"
	# A null verification is the same.
	jq '.[0].commit.verification = null' "$RS_GH/commits-43.json" >"$RS_GH/tmp" && mv "$RS_GH/tmp" "$RS_GH/commits-43.json"
	run_revalidate BUMP_CHANGE=supersede
	assert_failure
	assert_output --partial "signature not-reported"
	# The obsolete PR, with the same gap in what GitHub reports.
	open_patch_pr on
	jq -n --arg sha "$PATCH_HEAD" --arg bot "$RS_BOT" '[{sha: $sha, author: {login: $bot}, committer: {login: $bot},
		commit: {message: "chore(release): version 1.0.1"}}]' >"$RS_GH/commits-41.json"
	git -C "$RS_REMOTE" update-ref -d refs/heads/release/v1.1.0
	run_revalidate BUMP_CHANGE=supersede
	assert_failure
	assert_output --partial "::error title=version PR modified::commit ${PATCH_HEAD} of version PR #41"
	assert_equal "$(calls '^pr close')" ""
}

@test "the event history of a pull request is no proof and is not read" {
	run grep -n -E 'issues/.*/events|rs_require_app_moved_head' "${PROJECT_ROOT}/scripts/ci/lib/release_supersede.sh"
	assert_failure
}

@test "#2219 github.com and *.ghe.com sign: the bot's account alone is never enough there" {
	local head server
	head="$(rs_publish_pr 43 1.1.0 "$PATCH_BASE" "release 1.1.0" on)"
	touch "$RS_GH/unsigned"
	for server in https://github.com https://github.com/ https://acme.ghe.com; do
		run_revalidate GITHUB_SERVER_URL="$server"
		assert_failure
		assert_output --partial "::error title=version PR modified::commit ${head}"
	done
	assert_equal "$(calls '^api users/')" ""
}

@test "GitHub Enterprise Server with commit signing: the signature is the proof and no event list is read" {
	rs_publish_pr 43 1.1.0 "$PATCH_BASE" "release 1.1.0" on >/dev/null
	run_revalidate BUMP_CHANGE=supersede GITHUB_SERVER_URL="$GHES"
	assert_success
	assert_line "publish=true"
	assert_equal "$(calls '/events')" ""
}

# --- the candidate of a run outside its window --------------------------------

@test "outside the window: the candidate was closed after the window step: red, no version PR is created" {
	# The window step saw #41 open; someone closed it; main did not move.
	run_revalidate WINDOW_REASON=open-candidate WINDOW_CANDIDATES="41:1.0.1:${PATCH_HEAD}" \
		BUMP_CHANGE=supersede PUBLISH_GUARD=true RELEASE_BASELINE="$(rs_record_baseline)"
	assert_failure
	assert_output --partial "::error title=release candidate changed::this run is outside the release window and went on only to keep version PR #41 (1.0.1 at ${PATCH_HEAD}) current"
	assert_output --partial "the open version PRs are now: none"
	assert_output --partial "the next scheduled window, or an authorized urgent dispatch, opens the version PR"
	refute_output --partial "publish=true"
	assert_equal "$(failure_reason)" "release-candidate-changed"
	assert_equal "$(calls '^pr ')" ""
}

@test "outside the window: a closed candidate stops a window-only caller too" {
	run_revalidate WINDOW_REASON=open-candidate WINDOW_CANDIDATES="41:1.0.1:${PATCH_HEAD}" \
		PUBLISH_GUARD=true RELEASE_BASELINE="$(rs_record_baseline)"
	assert_failure
	assert_output --partial "::error title=release candidate changed::"
	refute_output --partial "publish=true"
}

@test "outside the window: the observed candidate is retired by this run, and only then replaced" {
	open_patch_pr on
	run_revalidate WINDOW_REASON=open-candidate WINDOW_CANDIDATES="41:1.0.1:${PATCH_HEAD}" BUMP_CHANGE=supersede
	assert_success
	assert_line "publish=true"
	assert_line "superseded-pr=41"
}

@test "outside the window: the observed candidate for the same version is refreshed" {
	local head
	head="$(rs_publish_pr 43 1.1.0 "$PATCH_BASE" "release 1.1.0" on)"
	run_revalidate WINDOW_REASON=open-candidate WINDOW_CANDIDATES="43:1.1.0:${head}"
	assert_success
	assert_line "publish=true"
	assert_line "pr-number=43"
}

@test "outside the window: the candidate's head moved since the window step: red, not refreshed" {
	rs_publish_pr 43 1.1.0 "$PATCH_BASE" "release 1.1.0" on >/dev/null
	run_revalidate WINDOW_REASON=open-candidate \
		WINDOW_CANDIDATES="43:1.1.0:5555555555555555555555555555555555555555"
	assert_failure
	assert_output --partial "::error title=release candidate changed::"
	refute_output --partial "publish=true"
	# The red exit leaves the PR that is open now disarmed.
	assert_equal "$(jq -r '.auto_merge | tostring' "$RS_GH/pr-43.json")" "null"
}

@test "outside the window: another version PR took the candidate's place: red, neither refreshed nor retired" {
	local head
	head="$(rs_publish_pr 43 1.1.0 "$PATCH_BASE" "release 1.1.0" on)"
	run_revalidate WINDOW_REASON=open-candidate WINDOW_CANDIDATES="41:1.0.1:${PATCH_HEAD}" BUMP_CHANGE=supersede
	assert_failure
	assert_output --partial "the open version PRs are now: #43 (1.1.0 at ${head})"
	assert_equal "$(calls '^pr close')" ""
	refute_output --partial "publish=true"
}

@test "outside the window without a candidate list is red, never 'free to create'" {
	run_revalidate WINDOW_REASON=open-candidate
	assert_failure
	assert_output --partial "::error title=release candidate unknown::"
	refute_output --partial "publish=true"
}

@test "a scheduled or urgent run is not bound to a candidate: with no version PR open it creates one" {
	run_revalidate WINDOW_REASON=scheduled
	assert_success
	assert_line "publish=true"
	run_revalidate WINDOW_REASON=urgent
	assert_success
	assert_line "publish=true"
}

# --- outside the window: an update of the candidate by number -----------------
#
# A run outside its window publishes through publish-version-pr.sh, whatever
# bump-change is: the revalidation proves the candidate unmodified and hands
# out the head its branch must still be at. The create-pull-request action,
# which opens a pull request when it finds none, is not used for it.

@test "outside the window, window-only caller: the stale candidate is to be updated by number from its validated head" {
	local head
	head="$(rs_publish_pr 43 1.1.0 "$PATCH_BASE" "release 1.1.0" on)"
	run_revalidate WINDOW_REASON=open-candidate WINDOW_CANDIDATES="43:1.1.0:${head}" \
		PUBLISH_GUARD=true RELEASE_BASELINE="$(rs_record_baseline)"
	assert_success
	assert_line "publish=true"
	assert_line "pr-number=43"
	assert_line "pr-head=${head}"
	assert_line "expected-head=${head}"
	refute_output --partial "superseded-pr="
	# Proven the workflow's own before it may be overwritten.
	[[ -n "$(calls '/pulls/43/commits')" ]]
	assert_equal "$(jq -r '.auto_merge | tostring' "$RS_GH/pr-43.json")" "null"
}

@test "outside the window, window-only caller: a candidate that holds someone else's commit is not overwritten" {
	local head
	head="$(rs_publish_pr 43 1.1.0 "$PATCH_BASE" "release 1.1.0" on)"
	pr_commit 43 "$head" "chore(release): version 1.1.0" "$RS_BOT" alice true valid
	run_revalidate WINDOW_REASON=open-candidate WINDOW_CANDIDATES="43:1.1.0:${head}" \
		PUBLISH_GUARD=true RELEASE_BASELINE="$(rs_record_baseline)"
	assert_failure
	assert_output --partial "::error title=version PR modified::"
	refute_output --partial "publish=true"
	refute_output --partial "expected-head="
	assert_equal "$(git -C "$RS_REMOTE" rev-parse refs/heads/release/v1.1.0)" "$head"
}

@test "outside the window, window-only caller: an unsigned candidate is not overwritten on github.com" {
	local head
	head="$(rs_publish_pr 43 1.1.0 "$PATCH_BASE" "release 1.1.0" on)"
	touch "$RS_GH/unsigned"
	run_revalidate WINDOW_REASON=open-candidate WINDOW_CANDIDATES="43:1.1.0:${head}" \
		PUBLISH_GUARD=true RELEASE_BASELINE="$(rs_record_baseline)" GITHUB_SERVER_URL=https://github.com
	assert_failure
	assert_output --partial "::error title=version PR modified::"
	refute_output --partial "publish=true"
	assert_equal "$(calls '/events')" ""
}

@test "outside the window, window-only caller: a candidate that already holds these changes is unchanged, after it was proven" {
	local head
	head="$(rs_publish_pr 43 1.1.0 "$BASE" "release 1.1.0")"
	run_revalidate WINDOW_REASON=open-candidate WINDOW_CANDIDATES="43:1.1.0:${head}" \
		PUBLISH_GUARD=true RELEASE_BASELINE="$(rs_record_baseline)"
	assert_success
	assert_line "publish=false"
	assert_line "outcome=unchanged"
	refute_output --partial "expected-head="
	[[ -n "$(calls '/pulls/43/commits')" ]]
}

@test "outside the window, window-only caller: the candidate's branch moved while it was read: red" {
	local head moved
	head="$(rs_publish_pr 43 1.1.0 "$PATCH_BASE" "release 1.1.0")"
	# The open list still names the head the window step saw; the branch on
	# origin is somewhere else by now.
	moved="$(rs_push_release_branch 1.1.0 "$PATCH_BASE" "moved by someone")"
	rs_commit_json "$moved" "chore(release): version 1.1.0" alice >"$RS_GH/commit-${moved}.json"
	run_revalidate RS_RETRY_DELAY=0 WINDOW_REASON=open-candidate WINDOW_CANDIDATES="43:1.1.0:${head}" \
		PUBLISH_GUARD=true RELEASE_BASELINE="$(rs_record_baseline)"
	assert_failure
	assert_output --partial "::error title=release branch moved::"
	refute_output --partial "publish=true"
}

@test "inside the window a window-only caller refreshes its PR from the head that was proven" {
	local head
	head="$(rs_publish_pr 43 1.1.0 "$PATCH_BASE" "release 1.1.0")"
	run_revalidate WINDOW_REASON=scheduled PUBLISH_GUARD=true RELEASE_BASELINE="$(rs_record_baseline)"
	assert_success
	assert_line "publish=true"
	assert_line "pr-number=43"
	assert_line "expected-head=${head}"
}

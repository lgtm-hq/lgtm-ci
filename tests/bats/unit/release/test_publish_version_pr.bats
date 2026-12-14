#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Tests for publish-version-pr.sh (#1870): the release commit is
# written to the release branch only from the state the revalidation saw
# (absent, or one exact head), so a change that reached the branch after the
# validation is never overwritten.
#
# The branch write is real: a bare origin, the script's own fetch and its
# lease-protected update. The stub gh stands in for the API that stores the
# blobs, the tree, the commit and the pull request (tests/helpers/release_state).

load "../../../helpers/common"
load "../../../helpers/github_env"
load "../../../helpers/release_state"

SCRIPT="${PROJECT_ROOT}/scripts/ci/release/publish-version-pr.sh"
RELEASE_BRANCH="release/v1.1.0"

setup() {
	setup_temp_dir
	setup_github_env
	rs_setup_world
	(
		cd "$RS_OTHER" || exit 1
		git pull -q --no-rebase origin main
		mkdir -p pkg
		echo "0.9.0" >pkg/VERSION
		echo "gone in the release" >obsolete.txt
		git add pkg/VERSION obsolete.txt
		git commit -q -m "feat: files a release touches"
		git push -q origin main
	)
	rs_sync_work
	BASE="$(rs_remote_tip)"
	# The prepared release: a new file, a changed one, a deleted one and an
	# executable.
	(
		cd "$RS_WORK" || exit 1
		echo "release 1.1.0" >CHANGELOG.md
		echo "1.1.0" >pkg/VERSION
		rm obsolete.txt
		printf '#!/bin/sh\n' >tool.sh
		chmod +x tool.sh
	)
	TREE="$(rs_prepared_tree)"
}

teardown() {
	teardown_github_env
	teardown_temp_dir
}

run_publish() {
	run env REPO="$RS_REPO" DEFAULT_BRANCH=main BASE_SHA="$BASE" PREPARED_TREE="$TREE" NEXT_VERSION=1.1.0 \
		BRANCH="$RELEASE_BRANCH" RELEASE_AUTHOR="$RS_BOT" PR_BODY="## Release v1.1.0" \
		PR_LABELS="release-bump" "$@" bash -c 'cd "$RS_WORK" && "$0" 2>&1' "$SCRIPT"
}

out() {
	sed -n "s/^$1=//p" <<<"$output" | tail -n 1
}

calls() {
	grep -E -- "$1" "$RS_GH/calls.log" || true
}

# Head of the release branch on origin, or nothing.
branch_head() {
	git -C "$RS_REMOTE" rev-parse --verify --quiet "refs/heads/${RELEASE_BRANCH}" || true
}

failure_reason() {
	sed -n 's/^failure-reason=//p' "$GITHUB_OUTPUT" | tail -n 1
}

# What happens on origin after the validation, while this run publishes: the
# stub runs <commands> in the other clone right after the release commit was
# created and before the branch is written. $RS_GH/human-head gets the head
# the other party left.
meanwhile() {
	{
		echo 'cd "$RS_OTHER" || exit 1'
		echo 'git fetch -q origin'
		printf '%s\n' "$@"
		echo 'git checkout -q main'
	} >"$RS_GH/on-commit"
}

# The own version PR #43 on an older base, as a run before this one left it.
# Prints its head.
open_own_pr() {
	local older
	older="$(git -C "$RS_REMOTE" rev-parse "${BASE}^")"
	rs_publish_pr 43 1.1.0 "$older" "release 1.1.0, before the last merge"
}

# --- create-only --------------------------------------------------------------

@test "no branch yet: the signed release commit becomes the branch and the pull request is opened" {
	run_publish EXPECTED_HEAD=absent
	assert_success
	local head
	head="$(branch_head)"
	[[ -n "$head" ]]
	assert_line "pull-request-head-sha=${head}"
	assert_line "pull-request-number=90"
	assert_line "pull-request-operation=created"
	assert_line "pull-request-url=https://github.com/${RS_REPO}/pull/90"
	assert_line "pull-request-commits-verified=true"
	# Exactly the prepared tree on the release base, with the release message.
	assert_equal "$(git -C "$RS_REMOTE" rev-parse "${head}^{tree}")" "$TREE"
	assert_equal "$(git -C "$RS_REMOTE" rev-list --parents -n 1 "$head")" "${head} ${BASE}"
	assert_equal "$(git -C "$RS_REMOTE" log -1 --format=%B "$head")" "chore(release): version 1.1.0"
	# The pull request is the bot's, from the release branch into main.
	assert_equal "$(jq -r '.[0] | [.number, .head.ref, .head.sha, .base.ref, .title] | join(" ")' "$RS_GH/pulls.json")" \
		"90 ${RELEASE_BRANCH} ${head} main chore(release): version 1.1.0"
	assert_equal "$(jq -r '.[0].body' "$RS_GH/pulls.json")" "## Release v1.1.0"
	assert_equal "$(jq -c '.labels' "$RS_GH/labels.json")" '["release-bump"]'
	assert_equal "$(grep -c "^pull-request-head-sha=${head}$" "$GITHUB_OUTPUT")" "1"
}

@test "the uploaded tree holds the new, changed, deleted and executable files of the prepared release" {
	run_publish EXPECTED_HEAD=absent
	assert_success
	local head
	head="$(branch_head)"
	run git -C "$RS_REMOTE" ls-tree -r "$head"
	assert_output --partial "CHANGELOG.md"
	assert_output --regexp "100755 blob [0-9a-f]+	tool.sh"
	refute_output --partial "obsolete.txt"
	assert_equal "$(git -C "$RS_REMOTE" show "${head}:pkg/VERSION")" "1.1.0"
	assert_equal "$(git -C "$RS_REMOTE" show "${head}:file.txt")" "one"
	# One blob per added or changed file; the deletion uploads nothing.
	assert_equal "$(calls '/git/blobs' | wc -l | tr -d ' ')" "3"
}

@test "it does not touch the work tree, the index or the checked-out commit" {
	local status_before head_before
	status_before="$(git -C "$RS_WORK" status --porcelain)"
	head_before="$(git -C "$RS_WORK" rev-parse HEAD)"
	run_publish EXPECTED_HEAD=absent
	assert_success
	assert_equal "$(git -C "$RS_WORK" status --porcelain)" "$status_before"
	assert_equal "$(git -C "$RS_WORK" rev-parse HEAD)" "$head_before"
}

@test "create-only: a branch that appeared after the validation is not overwritten and no pull request is opened" {
	meanwhile 'git checkout -q --detach origin/main' \
		'git commit -q --allow-empty -m "docs: work someone pushed to the release branch"' \
		"git push -q origin HEAD:refs/heads/${RELEASE_BRANCH}" \
		'git rev-parse HEAD >"$RS_GH/human-head"'
	run_publish EXPECTED_HEAD=absent
	assert_failure
	local human
	human="$(cat "$RS_GH/human-head")"
	assert_output --partial "::error title=release branch moved::${RELEASE_BRANCH} was absent when this run validated it and is ${human} now"
	assert_output --partial "it changed after the validation and was not overwritten"
	assert_equal "$(failure_reason)" "release-branch-moved"
	# The other party's commit is still the branch.
	assert_equal "$(branch_head)" "$human"
	assert_equal "$(jq 'length' "$RS_GH/pulls.json")" "0"
	assert_equal "$(calls ' repos/[^ ]+/pulls ')" ""
	refute_output --partial "pull-request-number="
	refute_output --partial "pull-request-head-sha="
}

@test "create-only: a second publication from the same validation is refused, the first one stays" {
	run_publish EXPECTED_HEAD=absent
	assert_success
	local first
	first="$(branch_head)"
	run_publish EXPECTED_HEAD=absent
	assert_failure
	assert_output --partial "::error title=release branch moved::${RELEASE_BRANCH} was absent when this run validated it and is ${first} now"
	assert_equal "$(branch_head)" "$first"
	assert_equal "$(jq 'length' "$RS_GH/pulls.json")" "1"
}

# --- expected head ------------------------------------------------------------

@test "expected head: the own PR's branch moves from exactly the validated head and the PR is updated" {
	local was head
	was="$(open_own_pr)"
	run_publish EXPECTED_HEAD="$was" PR_NUMBER=43
	assert_success
	head="$(branch_head)"
	[[ "$head" != "$was" ]]
	assert_line "pull-request-head-sha=${head}"
	assert_line "pull-request-number=43"
	assert_line "pull-request-operation=updated"
	assert_equal "$(git -C "$RS_REMOTE" rev-list --parents -n 1 "$head")" "${head} ${BASE}"
	assert_equal "$(git -C "$RS_REMOTE" rev-parse "${head}^{tree}")" "$TREE"
	assert_equal "$(jq -r '[.title, .body] | join(" | ")' "$RS_GH/patched-43.json")" \
		"chore(release): version 1.1.0 | ## Release v1.1.0"
	# One pull request, still #43, now at the new head.
	assert_equal "$(jq -r 'map("\(.number):\(.head.sha)") | join(" ")' "$RS_GH/pulls.json")" "43:${head}"
	assert_equal "$(calls '--method POST repos/[^ ]+/pulls ')" ""
}

@test "expected head: a commit pushed after the validation is not lost: red, the branch keeps it, the PR is not touched" {
	local was human
	was="$(open_own_pr)"
	meanwhile "git checkout -q --detach origin/${RELEASE_BRANCH}" \
		'git commit -q --allow-empty -m "fix: a hand edit on the release branch"' \
		"git push -q origin HEAD:refs/heads/${RELEASE_BRANCH}" \
		'git rev-parse HEAD >"$RS_GH/human-head"'
	run_publish EXPECTED_HEAD="$was" PR_NUMBER=43
	assert_failure
	human="$(cat "$RS_GH/human-head")"
	assert_output --partial "::error title=release branch moved::${RELEASE_BRANCH} was at ${was} when this run validated it and is ${human} now"
	assert_equal "$(failure_reason)" "release-branch-moved"
	# The hand edit and the commit under it are both still there.
	assert_equal "$(branch_head)" "$human"
	assert_equal "$(git -C "$RS_REMOTE" rev-parse "${human}^")" "$was"
	assert_equal "$(calls '--method PATCH')" ""
	[[ ! -f "$RS_GH/patched-43.json" ]]
	refute_output --partial "pull-request-head-sha="
}

@test "expected head: a branch replaced by another commit after the validation is not overwritten" {
	local was human
	was="$(open_own_pr)"
	meanwhile 'git checkout -q --detach origin/main' \
		'git commit -q --allow-empty -m "chore(release): version 1.1.0"' \
		"git push -q -f origin HEAD:refs/heads/${RELEASE_BRANCH}" \
		'git rev-parse HEAD >"$RS_GH/human-head"'
	run_publish EXPECTED_HEAD="$was" PR_NUMBER=43
	assert_failure
	human="$(cat "$RS_GH/human-head")"
	assert_output --partial "::error title=release branch moved::"
	assert_equal "$(branch_head)" "$human"
}

@test "expected head: a branch deleted after the validation is not recreated" {
	local was
	was="$(open_own_pr)"
	meanwhile "git push -q origin :refs/heads/${RELEASE_BRANCH}"
	run_publish EXPECTED_HEAD="$was" PR_NUMBER=43
	assert_failure
	assert_output --partial "::error title=release branch moved::${RELEASE_BRANCH} was at ${was} when this run validated it and is absent now"
	assert_equal "$(branch_head)" ""
}

@test "expected head: a leftover branch without a pull request is replaced from its head and a PR is opened" {
	local was
	was="$(rs_push_release_branch 1.1.0 "$(git -C "$RS_REMOTE" rev-parse "${BASE}^")" "leftover")"
	run_publish EXPECTED_HEAD="$was"
	assert_success
	assert_line "pull-request-operation=created"
	assert_line "pull-request-number=90"
	[[ "$(branch_head)" != "$was" ]]
}

@test "the pull request to update is no longer the workflow's own: red, it is not written to" {
	local was
	was="$(open_own_pr)"
	rs_pr_json 43 "$RELEASE_BRANCH" "$was" alice >"$RS_GH/pr-43.json"
	run_publish EXPECTED_HEAD="$was" PR_NUMBER=43
	assert_failure
	assert_output --partial "::error title=not the workflow's own PR::"
	assert_equal "$(calls '--method PATCH')" ""
}

# --- failures before the branch is written ------------------------------------

@test "GitHub builds another tree than the prepared one: red before any commit, the branch stays absent" {
	touch "$RS_GH/tree.corrupt"
	run_publish EXPECTED_HEAD=absent
	assert_failure
	assert_output --partial "::error title=prepared tree mismatch::"
	assert_equal "$(failure_reason)" "prepared-tree-mismatch"
	assert_equal "$(calls '/git/commits')" ""
	assert_equal "$(branch_head)" ""
	assert_equal "$(jq 'length' "$RS_GH/pulls.json")" "0"
}

@test "GitHub stores a file as another blob than was sent: red, nothing published" {
	touch "$RS_GH/blob.corrupt"
	run_publish EXPECTED_HEAD=absent
	assert_failure
	assert_output --partial "::error title=release commit upload failed::GitHub stored"
	assert_equal "$(calls '/git/(trees|commits)')" ""
	assert_equal "$(branch_head)" ""
}

@test "the commit cannot be created: red, the branch is not written" {
	echo 1 >"$RS_GH/commit.rc"
	run_publish EXPECTED_HEAD=absent
	assert_failure
	assert_output --partial "::error title=release commit failed::could not create the release commit"
	assert_equal "$(branch_head)" ""
}

@test "a prepared tree that equals the release base has nothing to publish" {
	TREE="$(git -C "$RS_WORK" rev-parse "${BASE}^{tree}")"
	run_publish EXPECTED_HEAD=absent
	assert_failure
	assert_output --partial "::error title=nothing to publish::"
	assert_equal "$(cat "$RS_GH/calls.log")" ""
}

@test "without a validated branch state nothing is uploaded or written" {
	run_publish
	assert_failure
	assert_output --partial "::error title=publication misconfigured::EXPECTED_HEAD ''"
	run_publish EXPECTED_HEAD=main
	assert_failure
	assert_output --partial "::error title=publication misconfigured::"
	run_publish EXPECTED_HEAD=absent PR_NUMBER=43
	assert_failure
	assert_output --partial "version PR #43 is to be updated, but its branch is expected to be absent"
	assert_equal "$(cat "$RS_GH/calls.log")" ""
	assert_equal "$(branch_head)" ""
}

@test "malformed inputs are refused before anything is read" {
	run_publish EXPECTED_HEAD=absent BASE_SHA=main
	assert_failure
	assert_output --partial "::error title=publication misconfigured::"
	run_publish EXPECTED_HEAD=absent PR_NUMBER=abc
	assert_failure
	assert_output --partial "::error title=version PR unknown::"
	run_publish EXPECTED_HEAD=absent RELEASE_AUTHOR=alice
	assert_failure
	assert_output --partial "::error title=release identity unknown::"
	assert_equal "$(cat "$RS_GH/calls.log")" ""
}

# --- after the branch is written ----------------------------------------------

@test "the pull request cannot be opened after the branch was written: red, and the head is reported for the hold" {
	echo 1 >"$RS_GH/create.rc"
	run_publish EXPECTED_HEAD=absent
	assert_failure
	assert_output --partial "::error title=version PR creation failed::"
	local head
	head="$(branch_head)"
	[[ -n "$head" ]]
	assert_line "pull-request-head-sha=${head}"
	refute_output --partial "pull-request-number="
}

@test "an instance that does not sign: the commit is published with a warning and reported as not verified" {
	touch "$RS_GH/unsigned"
	run_publish EXPECTED_HEAD=absent GITHUB_SERVER_URL=https://ghe.example.test
	assert_success
	assert_output --partial "::warning title=release commit not signed::"
	assert_line "pull-request-commits-verified=false"
	assert_line "pull-request-url=https://ghe.example.test/${RS_REPO}/pull/90"
}

@test "labels are trimmed and added; none are sent when the caller has none" {
	run_publish EXPECTED_HEAD=absent PR_LABELS=" release-bump , automerge ,"
	assert_success
	assert_equal "$(jq -c '.labels' "$RS_GH/labels.json")" '["release-bump","automerge"]'
	rm -f "$RS_GH/labels.json"
	local was
	was="$(branch_head)"
	run_publish EXPECTED_HEAD="$was" PR_NUMBER=90 PR_LABELS=""
	assert_success
	[[ ! -f "$RS_GH/labels.json" ]]
}

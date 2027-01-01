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

# Two publications of one tree on one base with one message, made in the same
# second, are the same commit object. git then finds the branch already at
# the commit it is asked to push, reports it "up to date", sends nothing,
# asks the server for no lease and exits 0: the create-only condition was
# never applied. commit.date pins the second, so both runs build one commit
# every time (on a fast runner the test above did so by chance).
@test "create-only: a second publication that builds the identical commit in the same second is refused, not read as written" {
	echo "2026-01-01T00:00:00Z" >"$RS_GH/commit.date"
	run_publish EXPECTED_HEAD=absent
	assert_success
	local first
	first="$(branch_head)"
	assert_line "pull-request-number=90"
	run_publish EXPECTED_HEAD=absent
	# The reproduction itself: GitHub created the very same commit twice.
	assert_equal "$(sort -u "$RS_GH/api-commits")" "$first"
	assert_equal "$(grep -c . "$RS_GH/api-commits")" "2"
	assert_failure
	assert_output --partial "::error title=release branch moved::${RELEASE_BRANCH} was absent when this run validated it and is ${first} now"
	assert_output --partial "[up to date]"
	assert_equal "$(failure_reason)" "release-branch-moved"
	# The first publication stays, and the second one opened nothing.
	assert_equal "$(branch_head)" "$first"
	assert_equal "$(jq -r 'map("\(.number):\(.head.sha)") | join(" ")' "$RS_GH/pulls.json")" "90:${first}"
	assert_equal "$(grep -c -- '--method POST repos/[^ ]*/pulls ' "$RS_GH/calls.log")" "1"
	refute_output --partial "pull-request-number="
	refute_output --partial "pull-request-head-sha="
}

@test "create-only: a second publication that builds another commit is refused by the server's lease" {
	echo "2026-01-01T00:00:00Z" >"$RS_GH/commit.date"
	run_publish EXPECTED_HEAD=absent
	assert_success
	local first
	first="$(branch_head)"
	echo "2026-01-01T00:00:07Z" >"$RS_GH/commit.date"
	run_publish EXPECTED_HEAD=absent
	assert_equal "$(sort -u "$RS_GH/api-commits" | grep -c .)" "2"
	assert_failure
	assert_output --partial "::error title=release branch moved::${RELEASE_BRANCH} was absent when this run validated it and is ${first} now"
	assert_output --partial "stale info"
	assert_equal "$(branch_head)" "$first"
	assert_equal "$(jq 'length' "$RS_GH/pulls.json")" "1"
}

@test "expected head: a branch that already holds the identical commit is not read as moved by this run" {
	# The other writer's commit is the one this run builds. Nothing was
	# written by this run, so nothing is reported as published.
	local was
	was="$(open_own_pr)"
	echo "2026-01-01T00:00:00Z" >"$RS_GH/commit.date"
	meanwhile "git -C \"\$RS_REMOTE\" update-ref refs/heads/${RELEASE_BRANCH} \"\$(tail -n 1 \"\$RS_GH/api-commits\")\""
	run_publish EXPECTED_HEAD="$was" PR_NUMBER=43
	assert_failure
	assert_output --partial "::error title=release branch moved::${RELEASE_BRANCH} was at ${was} when this run validated it and is $(tail -n 1 "$RS_GH/api-commits") now"
	assert_equal "$(calls '--method PATCH')" ""
	refute_output --partial "pull-request-head-sha="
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

@test "#2219 a PR opened from the branch into another base after the validation: the branch is not moved" {
	local was number
	was="$(open_own_pr)"
	rs_pr_json 50 "$RELEASE_BRANCH" "$was" alice "$RS_REPO" stable >"$RS_GH/theirs.json"
	meanwhile "jq --slurpfile pr '$RS_GH/theirs.json' '. + \$pr' '$RS_GH/pulls.json' >'$RS_GH/tmp'" \
		"mv '$RS_GH/tmp' '$RS_GH/pulls.json'"
	# For an update by number, and for a new PR from a branch that was left.
	for number in 43 ""; do
		if [[ -z "$number" ]]; then echo '[]' >"$RS_GH/pulls.json"; fi
		run_publish EXPECTED_HEAD="$was" PR_NUMBER="$number"
		assert_failure
		assert_output --partial "::error title=release branch occupied::pull request #50 by alice is open from ${RELEASE_BRANCH} into stable"
		assert_equal "$(branch_head)" "$was"
		assert_equal "$(calls '--method (PATCH|POST) repos/[^ ]*/pulls')" ""
	done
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

# --- the signature ------------------------------------------------------------

# Nothing is written and nothing is opened: the branch does not exist
# afterwards and no pull request call was made.
assert_nothing_published() {
	assert_failure
	assert_equal "$(failure_reason)" "release-commit-not-signed"
	assert_output --partial "${RELEASE_BRANCH} was not written and nothing was published"
	assert_equal "$(branch_head)" ""
	assert_equal "$(jq 'length' "$RS_GH/pulls.json")" "0"
	assert_equal "$(calls ' repos/[^ ]+/pulls')" ""
	refute_output --partial "::warning"
	refute_output --partial "pull-request-head-sha="
	refute_output --partial "pull-request-number="
	refute_output --partial "pull-request-commits-verified="
}

@test "github.com reports the release commit unsigned: red before the branch is written, no warning and no push" {
	touch "$RS_GH/unsigned"
	run_publish EXPECTED_HEAD=absent
	assert_output --partial "::error title=release commit not signed::GitHub did not report release commit $(tail -n 1 "$RS_GH/api-commits") as verified (verified: false, reason: unsigned)"
	# Every caller needs the signature now: another input does not help.
	refute_output --partial "bump-change"
	assert_nothing_published
}

@test "#2219 a server that does not sign: the commit is published, when the bot's account is known" {
	touch "$RS_GH/unsigned"
	run_publish EXPECTED_HEAD=absent GITHUB_SERVER_URL=https://ghe.example.test
	assert_success
	assert_line "pull-request-operation=created"
	assert_line "pull-request-commits-verified=false"
	assert_equal "$(branch_head)" "$(tail -n 1 "$RS_GH/api-commits")"
}

@test "#2219 a server that does not sign: an unknown account or a bad signature stops before the branch is written" {
	touch "$RS_GH/unsigned"
	echo '{}' >"$RS_GH/account.json"
	run_publish EXPECTED_HEAD=absent GITHUB_SERVER_URL=https://ghe.example.test
	assert_output --partial "::error title=release identity unknown::"
	assert_failure
	assert_equal "$(failure_reason)" "release-identity-unknown"
	assert_equal "$(branch_head)" ""
	assert_equal "$(calls '--method POST')" ""
	rm "$RS_GH/account.json"
	echo '{"verified": false, "reason": "bad_email"}' >"$RS_GH/commit.verification"
	run_publish EXPECTED_HEAD=absent GITHUB_SERVER_URL=https://ghe.example.test
	assert_output --partial "::error title=release commit not signed::"
	assert_nothing_published
}

@test "an unsigned commit never replaces an own PR's head on github.com" {
	local was
	was="$(open_own_pr)"
	touch "$RS_GH/unsigned"
	run_publish EXPECTED_HEAD="$was" PR_NUMBER=43 GITHUB_SERVER_URL=https://github.com
	assert_failure
	assert_equal "$(failure_reason)" "release-commit-not-signed"
	assert_equal "$(branch_head)" "$was"
	assert_equal "$(calls '--method PATCH')" ""
}

@test "the commit reply holds no verification: unreadable is not signed" {
	echo absent >"$RS_GH/commit.verification"
	run_publish EXPECTED_HEAD=absent
	assert_output --partial "(verified: unreadable, reason: none given)"
	assert_nothing_published
}

@test "a malformed verification is not signed: null, a string, a number, an object without the field" {
	local value
	for value in 'null' '"true"' '1' '{}' '{"verified": "true"}' '{"verified": null}' '{"verified": 1, "reason": "valid"}' '[true]'; do
		echo "$value" >"$RS_GH/commit.verification"
		run_publish EXPECTED_HEAD=absent
		assert_output --partial "(verified: unreadable,"
		assert_nothing_published
	done
}

@test "a signature GitHub did not verify is not signed, whatever its reason" {
	local reason
	for reason in unknown_key bad_email unverified_email gpgverify_unavailable invalid; do
		jq -n --arg reason "$reason" '{verified: false, reason: $reason}' >"$RS_GH/commit.verification"
		run_publish EXPECTED_HEAD=absent
		assert_output --partial "(verified: false, reason: ${reason})"
		assert_nothing_published
	done
}

@test "the script holds no way to publish an unverified commit: no warning path, no host exception" {
	run grep -n -E 'github_annotation|GITHUB_SERVER_URL.*==|rs_host_signs' "$SCRIPT"
	assert_failure
	run grep -c 'VERIFIED" != "true"' "$SCRIPT"
	assert_output "1"
}

# --- update by number ---------------------------------------------------------

# Own PR #43 as a closed pull request (merged or not), its branch left behind.
close_own_pr() {
	rs_pr_json 43 "$RELEASE_BRANCH" "$1" | jq --argjson merged "${2:-false}" '.state = "closed" | .merged = $merged' \
		>"$RS_GH/pr-43.json"
	echo '[]' >"$RS_GH/pulls.json"
}

@test "update: the pull request was closed after the validation: red, its branch is not written and none is opened" {
	local was
	was="$(open_own_pr)"
	close_own_pr "$was"
	run_publish EXPECTED_HEAD="$was" PR_NUMBER=43
	assert_failure
	assert_output --partial "::error title=version PR not open::version PR #43 is closed (merged=false) before its branch was written"
	assert_output --partial "No pull request was created or reopened"
	assert_equal "$(failure_reason)" "version-pr-not-open"
	assert_equal "$(branch_head)" "$was"
	assert_equal "$(calls '--method (PATCH|POST) repos/[^ ]+/pulls')" ""
	assert_equal "$(jq 'length' "$RS_GH/pulls.json")" "0"
	refute_output --partial "pull-request-head-sha="
}

@test "update outside the window: the candidate was closed before the write: release-candidate-changed, nothing recreated" {
	local was
	was="$(open_own_pr)"
	close_own_pr "$was"
	run_publish EXPECTED_HEAD="$was" PR_NUMBER=43 WINDOW_REASON=open-candidate
	assert_failure
	assert_output --partial "::error title=release candidate changed::version PR #43 is closed"
	assert_equal "$(failure_reason)" "release-candidate-changed"
	assert_equal "$(branch_head)" "$was"
	assert_equal "$(calls '--method (PATCH|POST) repos/[^ ]+/pulls')" ""
	assert_equal "$(jq 'length' "$RS_GH/pulls.json")" "0"
}

@test "update outside the window: the candidate merged before the write: nothing is written or opened" {
	local was
	was="$(open_own_pr)"
	close_own_pr "$was" true
	run_publish EXPECTED_HEAD="$was" PR_NUMBER=43 WINDOW_REASON=open-candidate
	assert_failure
	assert_output --partial "::error title=release candidate changed::version PR #43 is closed (merged=true)"
	assert_equal "$(branch_head)" "$was"
	assert_equal "$(calls '--method (PATCH|POST) repos/[^ ]+/pulls')" ""
}

@test "update: the pull request is at another head than the validated one: red, its branch is not written" {
	local was other
	was="$(open_own_pr)"
	other="$(git -C "$RS_REMOTE" rev-parse "${BASE}^")"
	rs_pr_json 43 "$RELEASE_BRANCH" "$other" >"$RS_GH/pr-43.json"
	run_publish EXPECTED_HEAD="$was" PR_NUMBER=43
	assert_failure
	assert_output --partial "::error title=release branch moved::version PR #43 is at ${other}, not at the head this run validated (${was})"
	assert_equal "$(branch_head)" "$was"
	assert_equal "$(calls '--method PATCH')" ""
}

@test "update: the pull request is closed while its branch is written: it is not reopened and none is opened in its place" {
	local was
	was="$(open_own_pr)"
	# Open at the first read (before the write), closed at the next one.
	rs_pr_json 43 "$RELEASE_BRANCH" "$was" >"$RS_GH/pr-43.json"
	jq '.state = "closed"' "$RS_GH/pr-43.json" >"$RS_GH/pr-43.next.json"
	run_publish EXPECTED_HEAD="$was" PR_NUMBER=43 WINDOW_REASON=open-candidate
	assert_failure
	assert_output --partial "::error title=release candidate changed::version PR #43 is closed (merged=false) after ${RELEASE_BRANCH} was moved to"
	assert_output --partial "No pull request was created or reopened"
	assert_equal "$(calls '--method (PATCH|POST) repos/[^ ]+/pulls')" ""
	refute_output --partial "pull-request-number="
	refute_output --partial "pull-request-operation="
}

@test "outside the window with no PR to update and none retired: red before anything is sent" {
	run_publish EXPECTED_HEAD=absent WINDOW_REASON=open-candidate
	assert_failure
	assert_output --partial "::error title=release candidate changed::this run is outside the release window"
	assert_output --partial "no pull request was created"
	assert_equal "$(failure_reason)" "release-candidate-changed"
	assert_equal "$(cat "$RS_GH/calls.log")" ""
	assert_equal "$(branch_head)" ""
}

@test "outside the window: the open candidate is updated by its number and no pull request is opened" {
	local was head
	was="$(open_own_pr)"
	run_publish EXPECTED_HEAD="$was" PR_NUMBER=43 WINDOW_REASON=open-candidate
	assert_success
	head="$(branch_head)"
	[[ "$head" != "$was" ]]
	assert_line "pull-request-number=43"
	assert_line "pull-request-operation=updated"
	assert_equal "$(jq -r 'map("\(.number):\(.head.sha)") | join(" ")' "$RS_GH/pulls.json")" "43:${head}"
	assert_equal "$(calls '--method POST repos/[^ ]+/pulls ')" ""
}

@test "outside the window: the replacement of a PR this run retired is the one pull request it may open" {
	run_publish EXPECTED_HEAD=absent WINDOW_REASON=open-candidate SUPERSEDED_PR=41
	assert_success
	assert_line "pull-request-operation=created"
	assert_line "pull-request-number=90"
}

@test "a superseded PR that is not a number is refused" {
	run_publish EXPECTED_HEAD=absent SUPERSEDED_PR="41 42"
	assert_failure
	assert_output --partial "::error title=publication misconfigured::SUPERSEDED_PR"
	assert_equal "$(cat "$RS_GH/calls.log")" ""
}

@test "labels are trimmed and added; none are sent when the caller has none" {
	echo "2026-01-01T00:00:00Z" >"$RS_GH/commit.date"
	run_publish EXPECTED_HEAD=absent PR_LABELS=" release-bump , automerge ,"
	assert_success
	assert_equal "$(jq -c '.labels' "$RS_GH/labels.json")" '["release-bump","automerge"]'
	rm -f "$RS_GH/labels.json"
	local was
	was="$(branch_head)"
	# A later publication: another second, so another commit.
	echo "2026-01-01T00:00:09Z" >"$RS_GH/commit.date"
	run_publish EXPECTED_HEAD="$was" PR_NUMBER=90 PR_LABELS=""
	assert_success
	[[ ! -f "$RS_GH/labels.json" ]]
}

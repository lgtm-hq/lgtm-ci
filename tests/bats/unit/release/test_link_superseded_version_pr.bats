#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Tests for scripts/ci/release/link-superseded-version-pr.sh (#1870)
#
# The retired version PR gets a comment naming its replacement. The step is
# never red: a failure is a warning, because the retirement and the
# publication already passed their own checks.

load "../../../helpers/common"
load "../../../helpers/github_env"
load "../../../helpers/release_state"

SCRIPT="${PROJECT_ROOT}/scripts/ci/release/link-superseded-version-pr.sh"
HEAD_SHA="1111111111111111111111111111111111111111"

setup() {
	setup_temp_dir
	setup_github_env
	RS_GH="${BATS_TEST_TMPDIR}/gh-stub"
	export RS_GH RS_REPO RS_BOT
	rs_stub_gh
	# The retired PR as GitHub reports it after the close.
	rs_pr_json 41 release/v1.0.1 "$HEAD_SHA" | jq '.state = "closed"' >"$RS_GH/pr-41.json"
}

teardown() {
	teardown_github_env
	teardown_temp_dir
}

run_link() {
	run env REPO="$RS_REPO" DEFAULT_BRANCH=main BRANCH_PREFIX=release/v RELEASE_AUTHOR="$RS_BOT" \
		SUPERSEDED_PR=41 SUPERSEDED_VERSION=1.0.1 PR_NUMBER=43 NEXT_VERSION=1.1.0 "$@" \
		bash -c '"$0" 2>&1' "$SCRIPT"
}

comments() {
	grep -E '^pr comment' "$RS_GH/calls.log" || true
}

@test "the retired PR gets one comment naming its replacement and version" {
	run_link
	assert_success
	assert_line "linked=true"
	assert_equal "$(comments)" "pr comment 41 --repo ${RS_REPO} --body Replaced by #43, the version PR for 1.1.0."
}

@test "the retired PR is read again and must still be the workflow's own before the comment" {
	rs_pr_json 41 release/v1.0.1 "$HEAD_SHA" mallory | jq '.state = "closed"' >"$RS_GH/pr-41.json"
	run_link
	assert_success
	assert_line "linked=false"
	assert_output --partial "::warning title=superseded PR not linked::"
	refute_output --partial "::error"
	assert_equal "$(comments)" ""
}

@test "a PR that was retargeted since is not commented on" {
	rs_pr_json 41 release/v1.0.1 "$HEAD_SHA" "$RS_BOT" "$RS_REPO" develop >"$RS_GH/pr-41.json"
	run_link
	assert_success
	assert_line "linked=false"
	assert_equal "$(comments)" ""
}

@test "a failed comment is a warning: the run stays green and writes no failure reason" {
	echo 1 >"$RS_GH/comment.rc"
	run_link
	assert_success
	assert_line "linked=false"
	assert_output --partial "::warning title=superseded PR not linked::the comment on #41 could not be written."
	assert_output --partial "The closing comment of #41 still names the replacement's branch"
	refute_output --partial "::error"
	run grep -c '^failure-reason=' "$GITHUB_OUTPUT"
	assert_output "0"
}

@test "an unreadable retired PR is a warning and nothing is written" {
	rm -f "$RS_GH/pr-41.json"
	run_link
	assert_success
	assert_line "linked=false"
	refute_output --partial "::error"
	assert_equal "$(comments)" ""
}

@test "malformed numbers or versions are refused before any call" {
	run_link SUPERSEDED_PR=abc
	assert_success
	assert_line "linked=false"
	run_link PR_NUMBER=
	assert_success
	assert_line "linked=false"
	run_link SUPERSEDED_VERSION='1.0.1; rm'
	assert_success
	assert_line "linked=false"
	assert_equal "$(cat "$RS_GH/calls.log")" ""
}

@test "the retired PR and its replacement cannot be the same pull request" {
	run_link PR_NUMBER=41
	assert_success
	assert_line "linked=false"
	assert_equal "$(cat "$RS_GH/calls.log")" ""
}

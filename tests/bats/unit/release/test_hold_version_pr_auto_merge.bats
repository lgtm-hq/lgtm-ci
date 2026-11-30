#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Tests for scripts/ci/release/hold-version-pr-auto-merge.sh (#910,
# fix round 2): the version-pr job's catch-all on failure. Once the job knows
# its own PR, no red run leaves that PR's auto-merge on.

load "../../../helpers/common"
load "../../../helpers/github_env"
load "../../../helpers/release_state"

SCRIPT="${PROJECT_ROOT}/scripts/ci/release/hold-version-pr-auto-merge.sh"
SHA1="1111111111111111111111111111111111111111"

setup() {
	setup_temp_dir
	setup_github_env
	rs_git_env
	RS_GH="${BATS_TEST_TMPDIR}/gh-stub"
	export RS_GH
	rs_stub_gh
}

teardown() {
	teardown_github_env
	teardown_temp_dir
}

run_hold() {
	run env REPO="$RS_REPO" DEFAULT_BRANCH=main RELEASE_AUTHOR="$RS_BOT" PR_NUMBER=42 \
		BRANCH=release/v1.1.0 "$@" bash -c '"$0" 2>&1' "$SCRIPT"
}

@test "turns auto-merge off on the own PR and reads it back as off" {
	rs_pr_json 42 release/v1.1.0 "$SHA1" "$RS_BOT" "$RS_REPO" main on >"$RS_GH/pr-42.json"
	run_hold
	assert_success
	run cat "$RS_GH/calls.log"
	assert_output --partial "pr merge 42 --repo ${RS_REPO} --disable-auto"
	assert_equal "$(jq -r '.auto_merge' "$RS_GH/pr-42.json")" "null"
}

@test "a PR that is no longer the workflow's own is left untouched (red)" {
	rs_pr_json 42 release/v1.1.0 "$SHA1" "$RS_BOT" "$RS_REPO" develop on >"$RS_GH/pr-42.json"
	run_hold
	assert_failure
	assert_output --partial "::error title=not the workflow's own PR::"
	run cat "$RS_GH/calls.log"
	refute_output --partial "--disable-auto"
}

@test "auto-merge that stays on is red" {
	rs_pr_json 42 release/v1.1.0 "$SHA1" "$RS_BOT" "$RS_REPO" main on >"$RS_GH/pr-42.json"
	touch "$RS_GH/sticky-auto"
	run_hold
	assert_failure
	assert_output --partial "::error title=auto-merge still on::"
}

@test "no PR number: nothing to hold" {
	run_hold PR_NUMBER=
	assert_success
	run cat "$RS_GH/calls.log"
	assert_output ""
}

@test "a malformed PR number is refused" {
	run_hold PR_NUMBER="42; rm"
	assert_failure
	assert_output --partial "::error title=version PR unknown::"
}

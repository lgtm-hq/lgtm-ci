#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Tests for scripts/ci/lib/github/host.sh and the scripts that use it (#2123)

load "../../../../helpers/common"
load "../../../../helpers/mocks"

setup() {
	setup_temp_dir
	save_path
	export LIB_DIR
	unset GH_HOST GH_ENTERPRISE_TOKEN
}

teardown() {
	restore_path
	teardown_temp_dir
}

_host() {
	run env GH_TOKEN=secret GITHUB_SERVER_URL="$1" bash -c \
		'source "$LIB_DIR/github/host.sh"; echo "${GH_HOST-none} ${GH_ENTERPRISE_TOKEN-none}"'
	assert_success
}

@test "host: gh asks the server of the run" {
	_host "https://github.com"
	assert_output "github.com none"
	_host "https://acme.ghe.com"
	assert_output "acme.ghe.com none"
	_host "https://git.example.com/"
	assert_output "git.example.com secret"
}

@test "host: anything that is no plain server address changes nothing" {
	local url
	for url in "" "http://acme.ghe.com" "https://a b" "https://user@evil.example" "https://a/b" "https://"; do
		_host "$url"
		assert_output "none none"
	done
}

@test "host: the scripts that post and that wait send every call there" {
	mock_command_multi "gh" '*) echo "$GH_HOST" >>"$BATS_TEST_TMPDIR/hosts"; echo "[]" ;;'
	export GH_TOKEN=t GITHUB_REPOSITORY=o/r GITHUB_RUN_ID=1 WAIT_BUDGET_SECONDS=0
	export GITHUB_SERVER_URL="https://acme.ghe.com" GITHUB_OUTPUT="$BATS_TEST_TMPDIR/out"
	run bash "$PROJECT_ROOT/scripts/ci/actions/wait-for-artifacts.sh" 1 "x-*"
	assert_failure
	echo hello >"$BATS_TEST_TMPDIR/body.md"
	run env STEP=post PR_NUMBER=5 MARKER=m MODE=upsert BODY_FILE="$BATS_TEST_TMPDIR/body.md" \
		EVENT_NAME=pull_request EVENT_PULL_REQUEST_HEAD_REPO_FULL_NAME=o/r \
		bash "$PROJECT_ROOT/scripts/ci/actions/post-pr-comment.sh"
	run sort -u "$BATS_TEST_TMPDIR/hosts"
	assert_output "acme.ghe.com"
	run grep -c . "$BATS_TEST_TMPDIR/hosts"
	assert [ "$output" -ge 2 ]
}

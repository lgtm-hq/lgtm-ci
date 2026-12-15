#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Pin the Bash reference behavior for the port parity tests.

load "../../../helpers/common"
load "../../../helpers/mocks"

@test "port parity reference appends to the fixture and invokes both tools" {
	unset GH_TOKEN GITHUB_TOKEN
	mock_command_record gh
	mock_command_record curl
	export GITHUB_OUTPUT="$BATS_TEST_TMPDIR/output"
	export GITHUB_STEP_SUMMARY="$BATS_TEST_TMPDIR/summary"
	export LABEL=ready
	cd "$BATS_TEST_TMPDIR"
	install_fixture port-parity/input/message.txt message.txt

	run bash "$FIXTURES_DIR/port-parity/original.sh" "two words"

	assert_success
	assert_line "hello two words"
	[[ "$(cat message.txt)" == $'hello\nready' ]]
	[[ "$(cat "$GITHUB_OUTPUT")" == "result=ready" ]]
	[[ "$(cat "$GITHUB_STEP_SUMMARY")" == "two words" ]]
	[[ "$(cat mock_calls_gh)" == "api two words" ]]
	[[ "$(cat mock_calls_curl)" == "-K -" ]]
}

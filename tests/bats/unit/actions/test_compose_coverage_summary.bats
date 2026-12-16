#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Unit tests for scripts/ci/actions/compose-coverage-summary.sh (#1787)

load "../../../helpers/common"

SCRIPT="${PROJECT_ROOT}/scripts/ci/actions/compose-coverage-summary.sh"

setup() {
	setup_temp_dir
	export GITHUB_OUTPUT="${BATS_TEST_TMPDIR}/output"
	export TEST_SUMMARY_FILE="${BATS_TEST_TMPDIR}/test-summary.md"
	export COMMENT_OUTPUT="${BATS_TEST_TMPDIR}/test-summary.md"
	export RESULTS_STATE_FILE="${BATS_TEST_TMPDIR}/state"
	: >"$GITHUB_OUTPUT"
	printf '## 🧪 UI Tests Report\n\n### 📊 Status: ❌ FAILED\n\nNo test results are available\n' \
		>"$TEST_SUMMARY_FILE"
	COVERAGE_BODY="$(printf '## 📊 Code Coverage Report\n\n### 📊 Status: ✅ PASSED\n\n### 📊 Coverage Details\n\n| **Lines** | 🟢 100%% | 80%% |')"
	export COVERAGE_BODY
}

teardown() {
	teardown_temp_dir
}

# state_file STATE VERDICT: what render-test-summary.sh writes.
state_file() {
	printf 'state=%s\nverdict=%s\n' "$1" "$2" >"$RESULTS_STATE_FILE"
}

@test "compose-coverage-summary.sh: only success with real, passing counts keeps the table alone" {
	state_file ok passed
	JOB_RESULT=success run bash "$SCRIPT"
	assert_success
	run cat "$GITHUB_OUTPUT"
	assert_output "mode=coverage"
	run grep -c 'Code Coverage Report' "$COMMENT_OUTPUT"
	assert_output "0"
}

@test "compose-coverage-summary.sh: failed tests behind a green job go above the table" {
	printf '### 📊 Status: ❌ FAILED\n\n| Failed | 2 |\n' >"$TEST_SUMMARY_FILE"
	state_file ok failed
	JOB_RESULT=success run bash "$SCRIPT"
	assert_success
	run cat "$GITHUB_OUTPUT"
	assert_output "mode=combined"
	run cat "$COMMENT_OUTPUT"
	assert_line --index 0 "### 📊 Status: ❌ FAILED"
	assert_output --partial "| Failed | 2 |"
	assert_output --partial "### 📊 Coverage status: ✅ PASSED"
	refute_output --partial "### 📊 Status: ✅ PASSED"
}

@test "compose-coverage-summary.sh: no counts (none) after success keeps the notice above the table" {
	printf '### 📊 Status: ⚠️ NO COUNTS\n\nthe test job passed and it reported no test counts\n' \
		>"$TEST_SUMMARY_FILE"
	state_file none none
	JOB_RESULT=success run bash "$SCRIPT"
	assert_success
	run cat "$GITHUB_OUTPUT"
	assert_output "mode=combined"
	run cat "$COMMENT_OUTPUT"
	assert_line --index 0 "### 📊 Status: ⚠️ NO COUNTS"
	assert_output --partial "reported no test counts"
	assert_output --partial "### 📊 Coverage status: ✅ PASSED"
}

@test "compose-coverage-summary.sh: a failed or cancelled producer goes above the table" {
	local result
	state_file ok passed
	for result in failure cancelled skipped; do
		printf '### 📊 Status: %s\n' "$result" >"$TEST_SUMMARY_FILE"
		: >"$GITHUB_OUTPUT"
		JOB_RESULT="$result" run bash "$SCRIPT"
		assert_success
		run cat "$GITHUB_OUTPUT"
		assert_output "mode=combined"
		run cat "$COMMENT_OUTPUT"
		assert_line --index 0 "### 📊 Status: ${result}"
		assert_output --partial "### 📊 Coverage status: ✅ PASSED"
		assert_output --partial "| **Lines** | 🟢 100% | 80% |"
		refute_output --partial "### 📊 Status: ✅ PASSED"
	done
}

@test "compose-coverage-summary.sh: missing, countless or unverified results after success are not hidden" {
	local pair
	for pair in "unavailable none" "error none" "ok none" "ok " " passed"; do
		printf '### 📊 Status: ⚠️ NO COUNTS\n' >"$TEST_SUMMARY_FILE"
		# "state verdict", either side possibly empty.
		state_file "${pair% *}" "${pair#* }"
		: >"$GITHUB_OUTPUT"
		JOB_RESULT=success run bash "$SCRIPT"
		assert_success
		run cat "$GITHUB_OUTPUT"
		assert_output "mode=combined"
		run head -1 "$COMMENT_OUTPUT"
		assert_output "### 📊 Status: ⚠️ NO COUNTS"
	done
}

@test "compose-coverage-summary.sh: a state file that is missing reads as not passing" {
	rm -f "$RESULTS_STATE_FILE"
	JOB_RESULT=success run bash "$SCRIPT"
	assert_success
	run cat "$GITHUB_OUTPUT"
	assert_output "mode=combined"
}

@test "compose-coverage-summary.sh: no rendered test summary fails rather than posting the table alone" {
	: >"$TEST_SUMMARY_FILE"
	state_file ok failed
	JOB_RESULT=success run bash "$SCRIPT"
	assert_failure
	assert_output --partial "::error title=test summary missing::"
	run cat "$GITHUB_OUTPUT"
	assert_output ""
}

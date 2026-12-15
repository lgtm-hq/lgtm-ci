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

@test "compose-coverage-summary.sh: a passed producer with real or no counts keeps the table alone" {
	local state
	for state in ok none; do
		printf '%s\n' "$state" >"$RESULTS_STATE_FILE"
		: >"$GITHUB_OUTPUT"
		JOB_RESULT=success run bash "$SCRIPT"
		assert_success
		run cat "$GITHUB_OUTPUT"
		assert_output "mode=coverage"
	done
	run grep -c 'Code Coverage Report' "$COMMENT_OUTPUT"
	assert_output "0"
}

@test "compose-coverage-summary.sh: a failed or cancelled producer goes above the table" {
	local result
	printf 'ok\n' >"$RESULTS_STATE_FILE"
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

@test "compose-coverage-summary.sh: missing or countless results after success are not hidden" {
	local state
	for state in unavailable error ""; do
		printf '### 📊 Status: ⚠️ NO COUNTS\n' >"$TEST_SUMMARY_FILE"
		printf '%s' "$state" >"$RESULTS_STATE_FILE"
		: >"$GITHUB_OUTPUT"
		JOB_RESULT=success run bash "$SCRIPT"
		assert_success
		run cat "$GITHUB_OUTPUT"
		assert_output "mode=combined"
		run head -1 "$COMMENT_OUTPUT"
		assert_output "### 📊 Status: ⚠️ NO COUNTS"
	done
}

@test "compose-coverage-summary.sh: a state file that is missing reads as not ok" {
	rm -f "$RESULTS_STATE_FILE"
	JOB_RESULT=success run bash "$SCRIPT"
	assert_success
	run cat "$GITHUB_OUTPUT"
	assert_output "mode=combined"
}

@test "compose-coverage-summary.sh: no rendered test summary fails rather than posting the table alone" {
	: >"$TEST_SUMMARY_FILE"
	JOB_RESULT=failure run bash "$SCRIPT"
	assert_failure
	assert_output --partial "::error title=test summary missing::"
	run cat "$GITHUB_OUTPUT"
	assert_output ""
}

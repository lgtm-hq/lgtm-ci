#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Tests for scripts/ci/actions/check-rich-coverage-report.sh (#1775)

load "../../../helpers/common"

setup() {
	setup_temp_dir
	cd "$BATS_TEST_TMPDIR" || return 1
	export GITHUB_OUTPUT="${BATS_TEST_TMPDIR}/github-output"
	: >"$GITHUB_OUTPUT"
	SCRIPT="${PROJECT_ROOT}/scripts/ci/actions/check-rich-coverage-report.sh"
}

teardown() {
	teardown_temp_dir
}

# Usage: check OUTCOME REPORT
check() {
	: >"$GITHUB_OUTPUT"
	run env DOWNLOAD_OUTCOME="$1" COVERAGE_REPORT="$2" bash "$SCRIPT"
}

# Usage: assert_available VALUE
assert_available() {
	run cat "$GITHUB_OUTPUT"
	assert_output "available=$1"
}

@test "check-rich-coverage-report: a downloaded report is available" {
	mkdir -p coverage-test-summary/coverage
	echo '{}' >coverage-test-summary/coverage/coverage-summary.json
	check success coverage-test-summary/coverage/coverage-summary.json
	assert_success
	refute_output --partial "::notice::"
	assert_available true
}

@test "check-rich-coverage-report: a failed or skipped download is not available, even with a file there" {
	local outcome
	mkdir -p coverage-test-summary
	echo '{}' >coverage-test-summary/summary.json
	for outcome in failure skipped cancelled ""; do
		check "$outcome" coverage-test-summary/summary.json
		assert_success
		assert_output --partial "::notice::The coverage artifact was not downloaded"
		assert_available false
	done
}

@test "check-rich-coverage-report: an artifact without the report is not available" {
	mkdir -p coverage-test-summary
	echo 'why' >coverage-test-summary/COVERAGE-SUMMARY-NOT-STAGED.txt
	check success coverage-test-summary/custom/summary.json
	assert_success
	assert_output --partial "::notice::The coverage artifact holds no report"
	assert_available false
}

@test "check-rich-coverage-report: a directory or an empty path is not a report" {
	mkdir -p coverage-test-summary/coverage
	check success coverage-test-summary/coverage
	assert_success
	assert_available false
	check success ""
	assert_success
	assert_available false
}

@test "check-rich-coverage-report: a conclusion is never read, only the outcome" {
	run grep -c "conclusion" "$SCRIPT"
	assert_output "1"
	run grep -n "DOWNLOAD_OUTCOME" "${PROJECT_ROOT}/.github/workflows/reusable-publish-test-summary.yml"
	assert_output --partial 'steps.download-coverage.outcome'
}

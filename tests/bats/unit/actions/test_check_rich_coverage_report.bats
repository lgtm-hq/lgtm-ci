#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Tests for scripts/ci/actions/check-rich-coverage-report.sh (#1775)

load "../../../helpers/common"

setup() {
	setup_temp_dir
	# A checkout, and a download directory beside it, as on a runner.
	export GITHUB_WORKSPACE="${BATS_TEST_TMPDIR}/checkout"
	DOWNLOAD="${BATS_TEST_TMPDIR}/runner-temp/coverage-download.abc"
	mkdir -p "$GITHUB_WORKSPACE" "$DOWNLOAD"
	cd "$GITHUB_WORKSPACE" || return 1
	export GITHUB_OUTPUT="${BATS_TEST_TMPDIR}/github-output"
	: >"$GITHUB_OUTPUT"
	SCRIPT="${PROJECT_ROOT}/scripts/ci/actions/check-rich-coverage-report.sh"
}

teardown() {
	teardown_temp_dir
}

# Put a report at a path under a directory.
# Usage: put DIRECTORY PATH
put() {
	mkdir -p "$(dirname "$1/$2")"
	echo '{"total":{"lines":{"pct":100}}}' >"$1/$2"
}

# Usage: check OUTCOME DIRECTORY COVERAGE_FILE
check() {
	: >"$GITHUB_OUTPUT"
	run env DOWNLOAD_OUTCOME="$1" DOWNLOAD_DIR="$2" COVERAGE_FILE="$3" bash "$SCRIPT"
}

# Usage: assert_unavailable
assert_unavailable() {
	run cat "$GITHUB_OUTPUT"
	assert_output "available=false
report="
}

@test "check-rich-coverage-report: a downloaded report is available at its resolved path" {
	put "$DOWNLOAD" coverage/coverage-summary.json
	check success "$DOWNLOAD" coverage/coverage-summary.json
	assert_success
	refute_output --partial "::notice::"
	refute_output --partial "::warning::"
	run cat "$GITHUB_OUTPUT"
	assert_output "available=true
report=${DOWNLOAD}/coverage/coverage-summary.json"

	check success "${DOWNLOAD}/" coverage/coverage-summary.json
	run grep "^report=" "$GITHUB_OUTPUT"
	assert_output "report=${DOWNLOAD}/coverage/coverage-summary.json"
}

@test "check-rich-coverage-report: a failed or skipped download is not available, even with a file there" {
	local outcome
	put "$DOWNLOAD" summary.json
	for outcome in failure skipped cancelled ""; do
		check "$outcome" "$DOWNLOAD" summary.json
		assert_success
		assert_output --partial "::notice::The coverage artifact was not downloaded"
		assert_unavailable
	done
}

@test "check-rich-coverage-report: a marker-only download is not available, whatever the checkout holds" {
	# The Round 3 review case: the artifact holds only the marker, and the
	# checkout holds a report where a download into it would have landed.
	local summary
	echo 'why' >"${DOWNLOAD}/COVERAGE-SUMMARY-NOT-STAGED.txt"
	for summary in custom/summary.json coverage/coverage-summary.json; do
		put "${GITHUB_WORKSPACE}/coverage-test-summary" "$summary"
		put "$GITHUB_WORKSPACE" "$summary"
		check success "$DOWNLOAD" "$summary"
		assert_success
		assert_output --partial "::notice::The coverage artifact holds no report at ${summary}"
		assert_unavailable
	done
}

@test "check-rich-coverage-report: an empty or relative download directory never selects the checkout" {
	local directory
	put "$GITHUB_WORKSPACE" custom/summary.json
	put "${GITHUB_WORKSPACE}/coverage-test-summary" custom/summary.json
	for directory in "" "." "coverage-test-summary" "./coverage-test-summary"; do
		check success "$directory" custom/summary.json
		assert_success
		assert_output --partial "::warning::The coverage download directory is not an absolute path to a directory"
		assert_unavailable
	done
}

@test "check-rich-coverage-report: a download directory inside the checkout is refused" {
	local directory
	put "$GITHUB_WORKSPACE" custom/summary.json
	put "${GITHUB_WORKSPACE}/coverage-test-summary" custom/summary.json
	for directory in "$GITHUB_WORKSPACE" "${GITHUB_WORKSPACE}/" "${GITHUB_WORKSPACE}/coverage-test-summary"; do
		check success "$directory" custom/summary.json
		assert_success
		assert_output --partial "::warning::The coverage download directory is inside the checkout"
		assert_unavailable
	done
	# A sibling whose name only starts like the checkout is not inside it.
	mkdir -p "${GITHUB_WORKSPACE}-temp"
	put "${GITHUB_WORKSPACE}-temp" custom/summary.json
	check success "${GITHUB_WORKSPACE}-temp" custom/summary.json
	run grep "^available=" "$GITHUB_OUTPUT"
	assert_output "available=true"
}

@test "check-rich-coverage-report: a coverage-file that leaves the download directory is refused" {
	local file
	put "$GITHUB_WORKSPACE" summary.json
	put "$DOWNLOAD" inside/summary.json
	put "${BATS_TEST_TMPDIR}/runner-temp" summary.json
	for file in "" "${GITHUB_WORKSPACE}/summary.json" "../summary.json" "inside/../../summary.json" ".."; do
		check success "$DOWNLOAD" "$file"
		assert_success
		assert_output --partial "::warning::coverage-file is not a path inside the coverage artifact"
		assert_unavailable
	done
	# Dots that are not a parent step are ordinary names.
	put "$DOWNLOAD" "a..b/.summary.json"
	check success "$DOWNLOAD" "a..b/.summary.json"
	run grep "^available=" "$GITHUB_OUTPUT"
	assert_output "available=true"
}

@test "check-rich-coverage-report: a directory at the report's path, or a missing directory, is not a report" {
	mkdir -p "${DOWNLOAD}/coverage"
	check success "$DOWNLOAD" coverage
	assert_success
	assert_unavailable
	check success "${BATS_TEST_TMPDIR}/runner-temp/absent" summary.json
	assert_success
	assert_unavailable
}

@test "check-rich-coverage-report: the workflow hands it the fresh directory and reads its outcome, never a conclusion" {
	local workflow="${PROJECT_ROOT}/.github/workflows/reusable-publish-test-summary.yml"
	run grep -c 'DOWNLOAD_OUTCOME: ${{ steps.download-coverage.outcome }}' "$workflow"
	assert_output "1"
	run grep -c 'DOWNLOAD_DIR: ${{ steps.coverage-dir.outputs.path }}' "$workflow"
	assert_output "1"
	run grep -c 'coverage-test-summary' "$workflow"
	assert_output "0"
}

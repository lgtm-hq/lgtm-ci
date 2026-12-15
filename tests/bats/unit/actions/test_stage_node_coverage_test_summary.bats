#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Unit tests for stage-node-coverage-test-summary.sh

load "../../../helpers/common"

setup() {
	setup_temp_dir
	cd "$BATS_TEST_TMPDIR" || return 1
	export SCRIPT="$PROJECT_ROOT/scripts/ci/actions/stage-node-coverage-test-summary.sh"
}

teardown() {
	teardown_temp_dir
}

# Every file under node-coverage-staged, sorted; nothing when it is absent.
staged_files() {
	[[ -d node-coverage-staged ]] || return 0
	find node-coverage-staged -type f | LC_ALL=C sort
}

# Stage as the single-threshold gate does: the parser's report and percentage.
# Usage: stage_gated PERCENT [SUMMARY_FILE]
stage_gated() {
	WORKING_DIRECTORY=. COVERAGE_SUMMARY_FILE="${2:-custom/summary.json}" \
		GATE_EVIDENCE_FILE=coverage/coverage-summary.json GATE_LINE_PERCENT="$1" \
		COVERAGE=true run bash "$SCRIPT"
}

@test "stage-node-coverage-test-summary: preserves working-directory prefix" {
	mkdir -p apps/web/coverage
	echo '{"total":{}}' >apps/web/coverage/coverage-summary.json

	WORKING_DIRECTORY=apps/web \
		COVERAGE_SUMMARY_FILE=coverage/coverage-summary.json \
		COVERAGE=true \
		run bash "$SCRIPT"
	assert_success
	assert_file_exists node-coverage-staged/apps/web/coverage/coverage-summary.json
}

@test "stage-node-coverage-test-summary: fails when coverage requested but summary missing" {
	WORKING_DIRECTORY=apps/web \
		COVERAGE_SUMMARY_FILE=coverage/coverage-summary.json \
		COVERAGE=true \
		run bash "$SCRIPT"
	assert_failure
	assert_output --partial "::error::"
	assert_output --partial "apps/web/coverage/coverage-summary.json"
	# No summary, only the marker that replaces an earlier attempt's artifact.
	run staged_files
	assert_output "node-coverage-staged/COVERAGE-SUMMARY-NOT-STAGED.txt"
}

@test "stage-node-coverage-test-summary: skips with notice when coverage not requested and summary missing" {
	WORKING_DIRECTORY=apps/web \
		COVERAGE_SUMMARY_FILE=coverage/coverage-summary.json \
		COVERAGE=false \
		run bash "$SCRIPT"
	assert_success
	assert_output --partial "::notice::"
	run test ! -e node-coverage-staged
	assert_success
}

@test "stage-node-coverage-test-summary: fails when coverage flag omitted" {
	run env -u COVERAGE \
		WORKING_DIRECTORY=apps/web \
		COVERAGE_SUMMARY_FILE=coverage/coverage-summary.json \
		bash "$SCRIPT"
	assert_failure
	assert_output --partial "::error::COVERAGE is required"
	run test ! -e node-coverage-staged
	assert_success
}

@test "stage-node-coverage-test-summary: never zero-falls-back on missing summary" {
	WORKING_DIRECTORY=apps/web \
		COVERAGE_SUMMARY_FILE=coverage/coverage-summary.json \
		COVERAGE=false \
		run bash "$SCRIPT"
	assert_success
	refute_output --partial '"total"'
	run test ! -e node-coverage-staged
	assert_success
}

@test "stage-node-coverage-test-summary: stages the report the gate judged at the summary's path (#1775)" {
	mkdir -p apps/web/coverage apps/web/custom
	install_fixture vitest/coverage-summary-0.json apps/web/coverage/coverage-summary.json
	install_fixture vitest/coverage-summary-100.json apps/web/custom/summary.json

	WORKING_DIRECTORY=apps/web \
		COVERAGE_SUMMARY_FILE=custom/summary.json \
		GATE_EVIDENCE_FILE=coverage/coverage-summary.json \
		GATE_LINE_PERCENT=0 \
		COVERAGE=true \
		run bash "$SCRIPT"
	assert_success
	run staged_files
	assert_output "node-coverage-staged/apps/web/custom/summary.json"
	run cmp node-coverage-staged/apps/web/custom/summary.json apps/web/coverage/coverage-summary.json
	assert_success
}

@test "stage-node-coverage-test-summary: no parsed percentage stages no report, whatever the report computes (#1775)" {
	# A per-file report: no total for the parser, 80% for the comment's reader.
	local summary percent
	mkdir -p coverage custom
	install_fixture coverage/istanbul-lines-only.json coverage/coverage-summary.json
	install_fixture vitest/coverage-summary-0.json custom/summary.json
	for summary in custom/summary.json coverage/coverage-summary.json; do
		for percent in "" "  "; do
			stage_gated "$percent" "$summary"
			assert_success
			assert_output --partial "::notice::The coverage gate had no parsed line percentage"
			run staged_files
			assert_output "node-coverage-staged/COVERAGE-SUMMARY-NOT-STAGED.txt"
		done
	done
}

@test "stage-node-coverage-test-summary: an unset percentage is no percentage (#1775)" {
	mkdir -p coverage
	install_fixture vitest/coverage-summary-100.json coverage/coverage-summary.json
	run env -u GATE_LINE_PERCENT COVERAGE_SUMMARY_FILE=coverage/coverage-summary.json \
		GATE_EVIDENCE_FILE=coverage/coverage-summary.json COVERAGE=true bash "$SCRIPT"
	assert_success
	run staged_files
	assert_output "node-coverage-staged/COVERAGE-SUMMARY-NOT-STAGED.txt"
}

@test "stage-node-coverage-test-summary: a measured 0 is a percentage and its report is staged (#1775)" {
	local summary
	mkdir -p coverage
	install_fixture vitest/coverage-summary-0.json coverage/coverage-summary.json
	for summary in custom/summary.json coverage/coverage-summary.json; do
		stage_gated 0 "$summary"
		assert_success
		run staged_files
		assert_output "node-coverage-staged/${summary}"
	done
}

@test "stage-node-coverage-test-summary: a report whose line percentage is not the gate's is not staged (#1775)" {
	local percent
	mkdir -p coverage
	install_fixture vitest/coverage-summary-standard.json coverage/coverage-summary.json
	# The report says 85.5: equal as a number stages it, anything else does not.
	for percent in 85.5 85.50 " 85.5 "; do
		stage_gated "$percent"
		assert_success
		run staged_files
		assert_output "node-coverage-staged/custom/summary.json"
	done
	for percent in 85 86 0 100 abc; do
		stage_gated "$percent"
		assert_success
		assert_output --partial "is not the one the coverage gate judged"
		run staged_files
		assert_output "node-coverage-staged/COVERAGE-SUMMARY-NOT-STAGED.txt"
	done
}

@test "stage-node-coverage-test-summary: a gate report that is absent or unreadable is not staged (#1775)" {
	mkdir -p custom coverage
	install_fixture vitest/coverage-summary-100.json custom/summary.json
	stage_gated 100
	assert_success
	assert_output --partial "::notice::The report the coverage gate judged is absent"
	run staged_files
	assert_output "node-coverage-staged/COVERAGE-SUMMARY-NOT-STAGED.txt"

	install_fixture coverage/istanbul-summary-malformed.json coverage/coverage-summary.json
	stage_gated 90
	assert_success
	run staged_files
	assert_output "node-coverage-staged/COVERAGE-SUMMARY-NOT-STAGED.txt"
}

@test "stage-node-coverage-test-summary: a marker replaces a summary staged earlier in the same workspace (#1775)" {
	mkdir -p coverage
	install_fixture vitest/coverage-summary-100.json coverage/coverage-summary.json
	stage_gated 100
	run staged_files
	assert_output "node-coverage-staged/custom/summary.json"
	stage_gated ""
	run staged_files
	assert_output "node-coverage-staged/COVERAGE-SUMMARY-NOT-STAGED.txt"
}

@test "stage-node-coverage-test-summary: without a gate report the summary is staged as always (#1775)" {
	# A per-metric threshold, or none: GATE_EVIDENCE_FILE is empty and the
	# percentage is not read.
	mkdir -p coverage
	install_fixture coverage/istanbul-lines-only.json coverage/coverage-summary.json
	COVERAGE_SUMMARY_FILE=coverage/coverage-summary.json GATE_EVIDENCE_FILE="" GATE_LINE_PERCENT="" \
		COVERAGE=true run bash "$SCRIPT"
	assert_success
	run staged_files
	assert_output "node-coverage-staged/coverage/coverage-summary.json"
}

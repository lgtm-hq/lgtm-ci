#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Tests for scripts/ci/actions/check-coverage-threshold.sh

load "../../../helpers/common"
load "../../../helpers/coverage_gate_golden"

setup() {
	setup_temp_dir
}

teardown() {
	teardown_temp_dir
}

@test "check-coverage-threshold: outputs for readable percentages are unchanged (#1692)" {
	local name
	for name in threshold-below threshold-met threshold-zero; do
		run golden_matches "${PROJECT_ROOT}/tests/fixtures/coverage-gate-golden/${name}.txt" coverage_gate_render "$name" "${BATS_TEST_TMPDIR}/${name}"
		assert_success
	done
}

@test "check-coverage-threshold: an unreadable percentage fails, even at threshold 0 (#1692)" {
	local threshold outputs="${BATS_TEST_TMPDIR}/github-output"
	for threshold in 80 0; do
		: >"$outputs"
		run env GITHUB_OUTPUT="$outputs" COVERAGE=invalid THRESHOLD="$threshold" \
			bash "${PROJECT_ROOT}/scripts/ci/actions/check-coverage-threshold.sh"
		assert_failure 1
		assert_output --partial "Invalid COVERAGE value: invalid"
		run grep -c "passed=true" "$outputs"
		assert_output "0"
	done
}

@test "check-coverage-threshold: a threshold or coverage above 100 is refused, never compared (#1692)" {
	local outputs="${BATS_TEST_TMPDIR}/github-output" pair coverage threshold
	for pair in 100:100.5 150:80 100.01:0 80:101; do
		coverage="${pair%%:*}" threshold="${pair##*:}"
		: >"$outputs"
		run env GITHUB_OUTPUT="$outputs" COVERAGE="$coverage" THRESHOLD="$threshold" FAIL_ON_ERROR=false \
			bash "${PROJECT_ROOT}/scripts/ci/actions/check-coverage-threshold.sh"
		assert_failure 1
		assert_output --partial "must be a number from 0 to 100"
		run grep -c "passed=" "$outputs"
		assert_output "0"
	done
	: >"$outputs"
	run env GITHUB_OUTPUT="$outputs" COVERAGE=100 THRESHOLD=100 \
		bash "${PROJECT_ROOT}/scripts/ci/actions/check-coverage-threshold.sh"
	assert_success
	run grep "^passed=" "$outputs"
	assert_output "passed=true"
}

# =============================================================================
# Per-metric thresholds (#1775)
# =============================================================================

# Run the gate with a fresh GITHUB_OUTPUT.
# Usage: gate [NAME=VALUE ...]
gate() {
	: >"${BATS_TEST_TMPDIR}/github-output"
	run env GITHUB_OUTPUT="${BATS_TEST_TMPDIR}/github-output" "$@" \
		bash "${PROJECT_ROOT}/scripts/ci/actions/check-coverage-threshold.sh"
}

# Usage: assert_gate_output NAME VALUE
assert_gate_output() {
	run grep "^$1=" "${BATS_TEST_TMPDIR}/github-output"
	assert_output "$1=$2"
}

SUMMARY="${BATS_TEST_DIRNAME}/../../../fixtures/vitest/coverage-summary-distinct-statements.json"

@test "check-coverage-threshold: omitted per-metric thresholds leave the legacy line check as it was" {
	gate COVERAGE=85.00 THRESHOLD=80 THRESHOLD_LINES= THRESHOLD_BRANCHES= THRESHOLD_FUNCTIONS= \
		THRESHOLD_STATEMENTS= COVERAGE_FILE="$SUMMARY" COVERAGE_FORMAT=istanbul
	assert_success
	assert_gate_output passed true
	assert_gate_output message "Coverage 85.00% meets threshold 80%"

	gate COVERAGE=62.50 THRESHOLD=0 THRESHOLD_LINES= COVERAGE_FILE="$SUMMARY"
	assert_success
	assert_gate_output message "Coverage check skipped (threshold is 0)"
}

@test "check-coverage-threshold: an explicit line threshold of 0 is enforced, not skipped" {
	gate COVERAGE=62.50 THRESHOLD=0 THRESHOLD_LINES=0
	assert_success
	assert_gate_output passed true
	assert_gate_output message "Coverage meets its thresholds: lines 62.50% >= 0%"
}

@test "check-coverage-threshold: a per-metric line threshold wins over the legacy one" {
	gate COVERAGE=82 THRESHOLD=80 THRESHOLD_LINES=85
	assert_failure 1
	assert_gate_output passed false
	assert_gate_output message "Coverage does not meet its thresholds: lines 82% < 85%"

	gate COVERAGE=82 THRESHOLD=90 THRESHOLD_LINES=80
	assert_success
	assert_gate_output passed true
}

@test "check-coverage-threshold: all four thresholds are read from the report and met" {
	gate COVERAGE=1 THRESHOLD=0 THRESHOLD_LINES=85 THRESHOLD_BRANCHES=70 THRESHOLD_FUNCTIONS=90 \
		THRESHOLD_STATEMENTS=82 COVERAGE_FILE="$SUMMARY" COVERAGE_FORMAT=istanbul
	assert_success
	assert_gate_output passed true
	assert_gate_output message "Coverage meets its thresholds: lines 85.5% >= 85%; branches 72.28% >= 70%; functions 90% >= 90%; statements 82.27% >= 82%"
}

@test "check-coverage-threshold: one unmet threshold fails and names the metric" {
	gate THRESHOLD=80 THRESHOLD_BRANCHES=70 THRESHOLD_FUNCTIONS=90 THRESHOLD_STATEMENTS=82.28 \
		COVERAGE_FILE="$SUMMARY" COVERAGE_FORMAT=istanbul
	assert_failure 1
	assert_gate_output passed false
	assert_gate_output message "Coverage does not meet its thresholds: statements 82.27% < 82.28%"
}

@test "check-coverage-threshold: fail-on-error false reports an unmet threshold without failing" {
	gate THRESHOLD_BRANCHES=75 COVERAGE_FILE="$SUMMARY" FAIL_ON_ERROR=false
	assert_success
	assert_gate_output passed false
	assert_gate_output message "Coverage does not meet its thresholds: branches 72.28% < 75%"
}

@test "check-coverage-threshold: a threshold on a metric the report does not measure is not met, even at 0" {
	local threshold
	for threshold in 80 0; do
		gate THRESHOLD=80 THRESHOLD_FUNCTIONS="$threshold" \
			COVERAGE_FILE="${FIXTURES_DIR}/coverage/coverage.json" COVERAGE_FORMAT=coverage-py
		assert_failure 1
		assert_gate_output passed false
		assert_gate_output message "Coverage does not meet its thresholds: functions not measured (threshold ${threshold}%)"
	done
}

@test "check-coverage-threshold: real coverage.py branches meet 50% and miss 70% (#1719)" {
	local version file
	for version in 7.18 7.4.0 7.10.0 7.11.0 7.18.1; do
		file="${FIXTURES_DIR}/coverage/coverage-py-branches-${version}.json"
		gate THRESHOLD=0 THRESHOLD_BRANCHES=50 COVERAGE_FILE="$file"
		assert_success
		assert_gate_output passed true
		gate THRESHOLD=0 THRESHOLD_BRANCHES=70 COVERAGE_FILE="$file"
		assert_failure 1
		assert_gate_output passed false
		assert_file_contains "${BATS_TEST_TMPDIR}/github-output" 'branches 50(\.0)?% < 70%'
	done
}

@test "check-coverage-threshold: missing coverage.py branch data is unavailable even at zero (#1719)" {
	gate THRESHOLD=0 THRESHOLD_BRANCHES=0 COVERAGE_FILE="${FIXTURES_DIR}/pytest/coverage-no-branches.json"
	assert_failure 1
	assert_gate_output passed false
	assert_gate_output message "Coverage does not meet its thresholds: branches not measured (threshold 0%)"
}

@test "check-coverage-threshold: code without branches is 100% in every coverage.py version (#1719)" {
	local version
	for version in 7.4.0 7.18.1; do
		gate THRESHOLD=100 THRESHOLD_BRANCHES=100 \
			COVERAGE_FILE="${FIXTURES_DIR}/coverage/coverage-py-no-branches-in-code-${version}.json"
		assert_success
		assert_gate_output passed true
	done
}

@test "check-coverage-threshold: unreadable coverage.py branches cannot fall back to another metric or key (#1719)" {
	local file="${BATS_TEST_TMPDIR}/coverage.json" fields
	for fields in '"num_branches":0,"covered_branches":1' '"num_branches":0' '"missing_branches":2' \
		'"num_branches":0,"covered_branches":0,"percent_branches_covered":40' \
		'"num_branches":0,"covered_branches":0,"missing_branches":2' \
		'"num_branches":10,"covered_branches":9,"missing_branches":9' \
		'"num_branches":10,"covered_branches":10,"missing_branches":0,"num_partial_branches":3' \
		'"missing_branches":2,"percent_branches_covered":100' \
		'"num_partial_branches":2,"percent_covered_branches":100' \
		'"num_branches":2,"covered_branches":1,"percent_branches_covered":null,"percent_covered_branches":50' \
		'"num_branches":2,"covered_branches":1,"percent_branches_covered":90' \
		'"num_branches":2,"covered_branches":1,"percent_branches_covered":50,"percent_covered_branches":90'; do
		printf '{"totals":{"percent_covered":95,%s}}' "$fields" >"$file"
		gate THRESHOLD=0 THRESHOLD_BRANCHES=0 COVERAGE_FILE="$file" FAIL_ON_ERROR=false
		assert_failure 1
		assert_gate_output passed false
		assert_gate_output message "Unreadable coverage values (not numbers from 0 to 100): branches"
	done
}

@test "check-coverage-threshold: a branch threshold without a report is not met and says what is missing" {
	gate COVERAGE=95 THRESHOLD=80 THRESHOLD_BRANCHES=70
	assert_failure 1
	assert_gate_output passed false
	assert_gate_output message "Coverage does not meet its thresholds: branches not measured (threshold 70%): no evidence was given (coverage-file, or coverage-percent for lines)"
}

@test "check-coverage-threshold: a missing report measures nothing, so no threshold is met" {
	gate COVERAGE=95 THRESHOLD_LINES=50 COVERAGE_FILE="${BATS_TEST_TMPDIR}/absent.json"
	assert_failure 1
	assert_gate_output passed false
	assert_gate_output message "Coverage does not meet its thresholds: lines not measured (threshold 50%)"
}

@test "check-coverage-threshold: malformed evidence fails whatever fail-on-error says" {
	gate THRESHOLD_BRANCHES=10 FAIL_ON_ERROR=false \
		COVERAGE_FILE="${FIXTURES_DIR}/coverage/istanbul-summary-malformed.json"
	assert_failure 1
	assert_gate_output passed false
	assert_gate_output message "Unreadable coverage values (not numbers from 0 to 100): lines; branches"

	# Unreadable where no threshold is set is still never a pass.
	gate THRESHOLD_FUNCTIONS=10 FAIL_ON_ERROR=false \
		COVERAGE_FILE="${FIXTURES_DIR}/coverage/istanbul-summary-malformed.json"
	assert_failure 1
	assert_gate_output passed false
}

@test "check-coverage-threshold: a malformed per-metric threshold is refused by name, never compared" {
	local name value
	for name in THRESHOLD_LINES THRESHOLD_BRANCHES THRESHOLD_FUNCTIONS THRESHOLD_STATEMENTS; do
		for value in abc 100.5 -1 80%; do
			gate COVERAGE=100 THRESHOLD=0 "${name}=${value}" COVERAGE_FILE="$SUMMARY" FAIL_ON_ERROR=false
			assert_failure 1
			assert_output --partial "coverage threshold is not a number from 0 to 100"
			run grep -c "passed=" "${BATS_TEST_TMPDIR}/github-output"
			assert_output "0"
		done
	done
}

@test "check-coverage-threshold: an unknown coverage-format is refused" {
	gate THRESHOLD_BRANCHES=10 COVERAGE_FILE="$SUMMARY" COVERAGE_FORMAT=clover
	assert_failure 1
	assert_output --partial "Invalid COVERAGE_FORMAT"
}

@test "check-coverage-threshold: a missing line percentage does not meet an explicit line threshold of 0 (#1775)" {
	# No coverage-percent and no report is no measurement: unset, empty and
	# blank all read the same, with or without an empty coverage-file.
	gate COVERAGE= COVERAGE_FILE= THRESHOLD_LINES=0
	assert_failure 1
	assert_gate_output passed false
	assert_gate_output message "Coverage does not meet its thresholds: lines not measured (threshold 0%): no evidence was given (coverage-file, or coverage-percent for lines)"

	gate THRESHOLD_LINES=0
	assert_failure 1
	assert_gate_output passed false

	gate COVERAGE="  " THRESHOLD_LINES=50 FAIL_ON_ERROR=false
	assert_success
	assert_gate_output passed false
}

@test "check-coverage-threshold: a measured 0% still meets an explicit line threshold of 0 (#1775)" {
	gate COVERAGE=0 THRESHOLD_LINES=0
	assert_success
	assert_gate_output passed true
	assert_gate_output message "Coverage meets its thresholds: lines 0% >= 0%"
}

@test "check-coverage-threshold: the single threshold still reads a missing percentage as 0 (#1775)" {
	gate COVERAGE= THRESHOLD=80
	assert_failure 1
	assert_gate_output passed false
	assert_gate_output message "Coverage 0% is below threshold 80%"

	gate THRESHOLD=0
	assert_success
	assert_gate_output message "Coverage check skipped (threshold is 0)"
}

@test "check-coverage-threshold: blanks around the single threshold are ignored, as around every threshold (#1775)" {
	gate COVERAGE=90 THRESHOLD=" 80 "
	assert_success
	assert_gate_output message "Coverage 90% meets threshold 80%"

	gate COVERAGE=70 THRESHOLD=" 80 "
	assert_failure 1
	assert_gate_output message "Coverage 70% is below threshold 80%"

	gate COVERAGE=90 THRESHOLD="8 0"
	assert_failure 1
	assert_output --partial "Invalid THRESHOLD value"
}

@test "check-coverage-threshold: a negative single threshold is refused (#1775)" {
	gate COVERAGE=90 THRESHOLD=-1
	assert_failure 1
	assert_output --partial "Invalid THRESHOLD value: -1"
	run grep -c "passed=" "${BATS_TEST_TMPDIR}/github-output"
	assert_output "0"
}

@test "check-coverage-threshold: a zero-padded threshold is decimal (#1775)" {
	gate COVERAGE=90 THRESHOLD_LINES=085
	assert_success
	assert_gate_output message "Coverage meets its thresholds: lines 90% >= 85%"

	gate COVERAGE=84 THRESHOLD=085
	assert_failure 1
	assert_gate_output message "Coverage 84% is below threshold 85%"
}

@test "check-coverage-threshold: a blank per-metric input selects the per-metric check, as the workflow condition does (#1775)" {
	# inputs.<name> != '' is true for a blank, so the workflow stages
	# coverage-summary-file for the comment; the gate reads that report too.
	gate COVERAGE=1 THRESHOLD=80 THRESHOLD_LINES=" " COVERAGE_FILE="$SUMMARY" COVERAGE_FORMAT=istanbul
	assert_success
	assert_gate_output message "Coverage meets its thresholds: lines 85.5% >= 80%"
}

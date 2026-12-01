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
# Per-metric thresholds read from the coverage report (#1775)
# =============================================================================

STANDARD="${PROJECT_ROOT}/tests/fixtures/vitest/coverage-summary-standard.json" # 85.5/72.3/90/85.5
LINE_ONLY_LCOV="${PROJECT_ROOT}/tests/fixtures/coverage/lcov-line-only.info"

# _gate NAME=VALUE...: run the gate with a fresh GITHUB_OUTPUT.
_gate() {
	: >"${BATS_TEST_TMPDIR}/github-output"
	run env GITHUB_OUTPUT="${BATS_TEST_TMPDIR}/github-output" THRESHOLD=0 "$@" \
		bash "${PROJECT_ROOT}/scripts/ci/actions/check-coverage-threshold.sh"
}

# _gate_output NAME: one output of the last _gate run.
_gate_output() {
	grep "^$1=" "${BATS_TEST_TMPDIR}/github-output" | cut -d= -f2-
}

@test "check-coverage-threshold: every metric met passes and names each threshold (#1775)" {
	_gate COVERAGE_FILE="$STANDARD" COVERAGE_FORMAT=istanbul THRESHOLD=85 THRESHOLD_BRANCHES=72 \
		THRESHOLD_FUNCTIONS=90 THRESHOLD_STATEMENTS=85.5
	assert_success
	run _gate_output passed
	assert_output "true"
	run _gate_output message
	assert_output "Coverage meets its thresholds: lines 85.5% >= 85%; branches 72.3% >= 72%; functions 90.0% >= 90%; statements 85.5% >= 85.5%"
}

@test "check-coverage-threshold: one metric below fails and names it (#1775)" {
	_gate COVERAGE_FILE="$STANDARD" COVERAGE_FORMAT=istanbul THRESHOLD=80 THRESHOLD_BRANCHES=80
	assert_failure 1
	run _gate_output passed
	assert_output "false"
	run _gate_output message
	assert_output "Coverage is below its thresholds: branches 72.3% < 80%"
}

@test "check-coverage-threshold: fail-on-error false reports the miss and exits 0 (#1775)" {
	_gate COVERAGE_FILE="$STANDARD" THRESHOLD_FUNCTIONS=95 FAIL_ON_ERROR=false
	assert_success
	run _gate_output passed
	assert_output "false"
}

@test "check-coverage-threshold: a metric the report does not measure is not met (#1775)" {
	_gate COVERAGE_FILE="$LINE_ONLY_LCOV" COVERAGE_FORMAT=lcov THRESHOLD_BRANCHES=50
	assert_failure 1
	run _gate_output message
	assert_output "Coverage is below its thresholds: branches not measured by the report (threshold 50%)"
	printf '%s' '{"totals":{"percent_covered":90,"num_statements":10,"covered_lines":9}}' \
		>"${BATS_TEST_TMPDIR}/coverage.json"
	_gate COVERAGE_FILE="${BATS_TEST_TMPDIR}/coverage.json" COVERAGE_FORMAT=coverage-py THRESHOLD_FUNCTIONS=10
	assert_failure 1
	run _gate_output message
	assert_output "Coverage is below its thresholds: functions not measured by the report (threshold 10%)"
}

@test "check-coverage-threshold: per-metric thresholds of 0 or empty keep the line check of before (#1775)" {
	_gate COVERAGE=60 THRESHOLD=50 THRESHOLD_STATEMENTS=0 THRESHOLD_FUNCTIONS="" THRESHOLD_BRANCHES=0.0 \
		COVERAGE_FILE="$LINE_ONLY_LCOV" COVERAGE_FORMAT=lcov
	assert_success
	run _gate_output message
	assert_output "Coverage 60% meets threshold 50%"
}

@test "check-coverage-threshold: an unreadable report is refused, whatever the threshold (#1775)" {
	local file="${BATS_TEST_TMPDIR}/summary.json"
	printf '%s' '{"total":{"lines":{"pct":90},"branches":{"pct":"n/a"},"functions":{"pct":90},"statements":{"pct":90}}}' >"$file"
	_gate COVERAGE_FILE="$file" COVERAGE_FORMAT=istanbul THRESHOLD_FUNCTIONS=50
	assert_failure 1
	assert_output --partial "branches value is not a number"
	run _gate_output passed
	assert_output ""
}

@test "check-coverage-threshold: per-metric thresholds need a coverage file that exists (#1775)" {
	_gate THRESHOLD_BRANCHES=50
	assert_failure 1
	assert_output --partial "needs coverage-file"
	_gate THRESHOLD_BRANCHES=50 COVERAGE_FILE="${BATS_TEST_TMPDIR}/absent.json"
	assert_failure 1
	assert_output --partial "Coverage file not found"
	run _gate_output passed
	assert_output ""
}

@test "check-coverage-threshold: a malformed per-metric threshold is refused by name (#1775)" {
	local value metric
	for metric in BRANCHES FUNCTIONS STATEMENTS; do
		for value in abc 80% 100.5 -1 '$(touch pwned)'; do
			_gate COVERAGE_FILE="$STANDARD" "THRESHOLD_${metric}=${value}"
			assert_failure 1
			assert_output --partial "The ${metric,,} threshold is not a number from 0 to 100"
			refute_output --partial "$value"
		done
	done
	[[ ! -e pwned ]]
	_gate COVERAGE_FILE="$STANDARD" THRESHOLD=abc THRESHOLD_BRANCHES=50
	assert_failure 1
	assert_output --partial "The lines threshold is not a number from 0 to 100"
}

@test "check-coverage-threshold: the gate and the strict comment agree on every case (#1775)" {
	local entry fixture format passed t_lines t_branches t_functions t_statements
	local comment_out="${BATS_TEST_TMPDIR}/comment-output"
	local -a cases=(
		"$STANDARD istanbul 85 72 90 85"
		"$STANDARD istanbul 86 72 0 0"
		"$STANDARD istanbul 0 73 0 0"
		"$STANDARD istanbul 0 0 0 86"
		"$LINE_ONLY_LCOV lcov 50 0 0 10"
		"$LINE_ONLY_LCOV lcov 0 0 10 0"
		"${PROJECT_ROOT}/tests/fixtures/coverage/lcov-full.info lcov 0 10 10 0"
		"${PROJECT_ROOT}/tests/fixtures/coverage/sample_cobertura.xml cobertura 0 0 10 0"
		"${PROJECT_ROOT}/tests/fixtures/coverage/sample_cobertura.xml cobertura 10 10 0 0"
	)
	for entry in "${cases[@]}"; do
		read -r fixture format t_lines t_branches t_functions t_statements <<<"$entry"
		_gate COVERAGE_FILE="$fixture" COVERAGE_FORMAT="$format" THRESHOLD="$t_lines" \
			THRESHOLD_BRANCHES="$t_branches" THRESHOLD_FUNCTIONS="$t_functions" \
			THRESHOLD_STATEMENTS="$t_statements" FAIL_ON_ERROR=false
		passed="$(_gate_output passed)"
		[[ -n "$passed" ]] || {
			echo "the gate gave no verdict for: $entry"
			return 1
		}
		: >"$comment_out"
		env GITHUB_OUTPUT="$comment_out" COVERAGE_FILE="$fixture" FORMAT="$format" STRICT_THRESHOLDS=true \
			THRESHOLD_LINES="$t_lines" THRESHOLD_BRANCHES="$t_branches" THRESHOLD_FUNCTIONS="$t_functions" \
			THRESHOLD_STATEMENTS="$t_statements" \
			bash "${PROJECT_ROOT}/scripts/ci/actions/generate-coverage-comment.sh" >/dev/null 2>&1
		grep -qx "passed=${passed}" "$comment_out" || {
			echo "the gate (passed=${passed}) and the comment disagree for: $entry"
			return 1
		}
	done
}

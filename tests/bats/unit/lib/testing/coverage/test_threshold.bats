#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Tests for scripts/ci/lib/testing/coverage/threshold.sh

load "../../../../../helpers/common"

setup() {
	setup_temp_dir
	export LIB_DIR
}

teardown() {
	teardown_temp_dir
}

# =============================================================================
# check_coverage_threshold tests
# =============================================================================

@test "check_coverage_threshold: returns 0 when coverage >= threshold" {
	run bash -c 'source "$LIB_DIR/testing/coverage/threshold.sh" && check_coverage_threshold 85 80 && echo "pass"'
	assert_success
	assert_output "pass"
}

@test "check_coverage_threshold: returns 0 when coverage equals threshold" {
	run bash -c 'source "$LIB_DIR/testing/coverage/threshold.sh" && check_coverage_threshold 80 80 && echo "pass"'
	assert_success
	assert_output "pass"
}

@test "check_coverage_threshold: returns 1 when coverage < threshold" {
	run bash -c 'source "$LIB_DIR/testing/coverage/threshold.sh" && check_coverage_threshold 75 80 || echo "fail"'
	assert_success
	assert_output "fail"
}

@test "check_coverage_threshold: handles decimal coverage" {
	run bash -c 'source "$LIB_DIR/testing/coverage/threshold.sh" && check_coverage_threshold 85.5 85 && echo "pass"'
	assert_success
	assert_output "pass"
}

@test "check_coverage_threshold: handles decimal threshold" {
	run bash -c 'source "$LIB_DIR/testing/coverage/threshold.sh" && check_coverage_threshold 80 79.9 && echo "pass"'
	assert_success
	assert_output "pass"
}

@test "check_coverage_threshold: returns 0 for zero coverage with zero threshold" {
	run bash -c 'source "$LIB_DIR/testing/coverage/threshold.sh" && check_coverage_threshold 0 0 && echo "pass"'
	assert_success
	assert_output "pass"
}

@test "check_coverage_threshold: handles 100% coverage" {
	run bash -c 'source "$LIB_DIR/testing/coverage/threshold.sh" && check_coverage_threshold 100 80 && echo "pass"'
	assert_success
	assert_output "pass"
}

@test "check_coverage_threshold: returns 2 for invalid coverage (negative)" {
	run bash -c 'source "$LIB_DIR/testing/coverage/threshold.sh" && check_coverage_threshold -5 80 2>&1'
	assert_failure 2
	assert_output --partial "not a valid"
}

@test "check_coverage_threshold: returns 2 for invalid threshold (negative)" {
	run bash -c 'source "$LIB_DIR/testing/coverage/threshold.sh" && check_coverage_threshold 80 -5 2>&1'
	assert_failure 2
	assert_output --partial "not a valid"
}

@test "check_coverage_threshold: returns 2 for non-numeric coverage" {
	run bash -c 'source "$LIB_DIR/testing/coverage/threshold.sh" && check_coverage_threshold "abc" 80 2>&1'
	assert_failure 2
	assert_output --partial "not a valid"
}

@test "check_coverage_threshold: returns 2 for non-numeric threshold" {
	run bash -c 'source "$LIB_DIR/testing/coverage/threshold.sh" && check_coverage_threshold 80 "xyz" 2>&1'
	assert_failure 2
	assert_output --partial "not a valid"
}

@test "check_coverage_threshold: uses default values when empty" {
	run bash -c 'source "$LIB_DIR/testing/coverage/threshold.sh" && check_coverage_threshold && echo "pass"'
	assert_success
	assert_output "pass"
}

# =============================================================================
# get_coverage_delta tests
# =============================================================================

@test "get_coverage_delta: returns positive delta" {
	run bash -c 'source "$LIB_DIR/testing/coverage/threshold.sh" && get_coverage_delta 85 80'
	assert_success
	assert_output "+5.00"
}

@test "get_coverage_delta: returns negative delta" {
	run bash -c 'source "$LIB_DIR/testing/coverage/threshold.sh" && get_coverage_delta 75 80'
	assert_success
	assert_output "-5.00"
}

@test "get_coverage_delta: returns zero delta" {
	run bash -c 'source "$LIB_DIR/testing/coverage/threshold.sh" && get_coverage_delta 80 80'
	assert_success
	assert_output "+0.00"
}

@test "get_coverage_delta: handles decimal values" {
	run bash -c 'source "$LIB_DIR/testing/coverage/threshold.sh" && get_coverage_delta 85.5 80.25'
	assert_success
	assert_output "+5.25"
}

@test "get_coverage_delta: returns 2 for invalid current value" {
	run bash -c 'source "$LIB_DIR/testing/coverage/threshold.sh" && get_coverage_delta "abc" 80 2>&1'
	assert_failure 2
	assert_output --partial "not a valid"
}

@test "get_coverage_delta: returns 2 for invalid previous value" {
	run bash -c 'source "$LIB_DIR/testing/coverage/threshold.sh" && get_coverage_delta 80 "xyz" 2>&1'
	assert_failure 2
	assert_output --partial "not a valid"
}

@test "get_coverage_delta: formats output with two decimal places" {
	run bash -c 'source "$LIB_DIR/testing/coverage/threshold.sh" && get_coverage_delta 85.123 80.456'
	assert_success
	# Check format is X.XX (two decimal places)
	[[ "$output" =~ ^[+-][0-9]+\.[0-9]{2}$ ]]
}

@test "get_coverage_delta: handles large delta" {
	run bash -c 'source "$LIB_DIR/testing/coverage/threshold.sh" && get_coverage_delta 100 0'
	assert_success
	assert_output "+100.00"
}

@test "get_coverage_delta: handles negative numbers in delta calculation" {
	# This tests that we can calculate delta even if current is lower
	run bash -c 'source "$LIB_DIR/testing/coverage/threshold.sh" && get_coverage_delta 0 100'
	assert_success
	assert_output "-100.00"
}

# =============================================================================
# Function export tests
# =============================================================================

@test "threshold.sh: exports check_coverage_threshold function" {
	run bash -c 'source "$LIB_DIR/testing/coverage/threshold.sh" && bash -c "check_coverage_threshold 85 80 && echo ok"'
	assert_success
	assert_output "ok"
}

@test "threshold.sh: exports get_coverage_delta function" {
	run bash -c 'source "$LIB_DIR/testing/coverage/threshold.sh" && bash -c "get_coverage_delta 85 80"'
	assert_success
	assert_output "+5.00"
}

# =============================================================================
# Guard pattern tests
# =============================================================================

@test "threshold.sh: can be sourced multiple times without error" {
	run bash -c '
		source "$LIB_DIR/testing/coverage/threshold.sh"
		source "$LIB_DIR/testing/coverage/threshold.sh"
		source "$LIB_DIR/testing/coverage/threshold.sh"
		check_coverage_threshold 85 80 && echo "ok"
	'
	assert_success
	assert_output "ok"
}

@test "threshold.sh: sets _LGTM_CI_TESTING_COVERAGE_THRESHOLD_LOADED guard" {
	run bash -c 'source "$LIB_DIR/testing/coverage/threshold.sh" && echo "${_LGTM_CI_TESTING_COVERAGE_THRESHOLD_LOADED}"'
	assert_success
	assert_output "1"
}

# =============================================================================
# Per-metric thresholds and the one enforcement decision (#1775)
# =============================================================================

# Print the four resolved thresholds as "L|B|F|S".
# Usage: resolved LEGACY LINES BRANCHES FUNCTIONS STATEMENTS
resolved() {
	bash -c 'source "$LIB_DIR/testing/coverage/threshold.sh"
		coverage_thresholds_resolve "$@" || exit 1
		echo "${COVERAGE_ENFORCED_LINES}|${COVERAGE_ENFORCED_BRANCHES}|${COVERAGE_ENFORCED_FUNCTIONS}|${COVERAGE_ENFORCED_STATEMENTS}"' \
		resolve "$@"
}

# Print the decision and the four verdicts for four values under thresholds.
# Usage: decided "LEGACY LINES BRANCHES FUNCTIONS STATEMENTS" VALUE...
decided() {
	local thresholds="$1"
	shift
	bash -c 'source "$LIB_DIR/testing/coverage/threshold.sh"
		IFS="," read -r legacy lines branches functions statements <<<"$1"
		shift
		coverage_thresholds_resolve "$legacy" "$lines" "$branches" "$functions" "$statements" || exit 1
		coverage_threshold_decision "$@"
		echo "${COVERAGE_DECISION}: ${COVERAGE_VERDICT_LINES} ${COVERAGE_VERDICT_BRANCHES} ${COVERAGE_VERDICT_FUNCTIONS} ${COVERAGE_VERDICT_STATEMENTS}"' \
		decide "$thresholds" "$@"
}

@test "coverage_is_percentage: only a plain number from 0 to 100" {
	local value
	for value in 0 0.0 80 99.99 100 100.0; do
		run bash -c 'source "$LIB_DIR/testing/coverage/threshold.sh" && coverage_is_percentage "$1"' is "$value"
		assert_success
	done
	for value in "" -1 100.01 101 80% 1e2 .5 5. abc "8 0" n/a; do
		run bash -c 'source "$LIB_DIR/testing/coverage/threshold.sh" && coverage_is_percentage "$1"' is "$value"
		assert_failure
	done
}

@test "coverage_thresholds_resolve: nothing configured leaves every metric without a threshold" {
	run resolved "" "" "" "" ""
	assert_success
	assert_output "|||"
	run resolved 0 "" "" "" ""
	assert_success
	assert_output "|||"
}

@test "coverage_thresholds_resolve: the legacy threshold is the line threshold, and 0 disables it" {
	run resolved 80 "" "" "" ""
	assert_success
	assert_output "80|||"
	run resolved 0.0 "" "" "" ""
	assert_success
	assert_output "|||"
}

@test "coverage_thresholds_resolve: an explicit per-metric 0 is a threshold, an omitted one is none" {
	run resolved 0 0 "" 0 ""
	assert_success
	assert_output "0||0|"
}

@test "coverage_thresholds_resolve: a per-metric line threshold wins over the legacy one" {
	run resolved 80 85 "" "" ""
	assert_success
	assert_output "85|||"
	# An explicit 0 wins too: the caller asked for a line threshold of 0%.
	run resolved 80 0 "" "" ""
	assert_success
	assert_output "0|||"
}

@test "coverage_thresholds_resolve: all four, with blanks around a value trimmed" {
	run resolved 0 " 85 " 70 90.5 82
	assert_success
	assert_output "85|70|90.5|82"
}

@test "coverage_thresholds_resolve: a threshold that is not a number from 0 to 100 is refused by name" {
	local index value
	for value in abc 101 -5 80% "::warning::x"; do
		for index in 1 2 3 4 5; do
			local args=("" "" "" "" "")
			args[index - 1]="$value"
			run resolved "${args[@]}"
			assert_failure
			assert_output --partial "coverage threshold is not a number from 0 to 100"
			# The value is never echoed: it may carry a workflow command.
			refute_output --partial "::warning::"
		done
	done
}

@test "coverage_metric_verdict: none, met, below, unavailable and unreadable" {
	local row value threshold expected
	while IFS="," read -r value threshold expected; do
		run bash -c 'source "$LIB_DIR/testing/coverage/threshold.sh" && coverage_metric_verdict "$1" "$2"' \
			verdict "$value" "$threshold"
		assert_success
		assert_output "$expected"
	done <<'ROWS'
85,,none
n/a,,none
85,80,met
80,80,met
79.99,80,below
0,0,met
n/a,80,unavailable
n/a,0,unavailable
invalid,80,unreadable
invalid,,unreadable
Unknown,80,unreadable
150,80,unreadable
,80,unreadable
ROWS
}

@test "coverage_threshold_decision: no threshold configured decides nothing" {
	run decided ",,,," 85 70 90 80
	assert_success
	assert_output "none: none none none none"
}

@test "coverage_threshold_decision: every configured threshold met passes" {
	run decided "80,,,," 85 n/a n/a n/a
	assert_success
	assert_output "passed: met none none none"
	run decided ",85,70,90,80" 85 70 90 80
	assert_success
	assert_output "passed: met met met met"
}

@test "coverage_threshold_decision: one unmet threshold fails" {
	run decided ",85,70,90,80" 85 69.99 90 80
	assert_success
	assert_output "failed: met below met met"
}

@test "coverage_threshold_decision: a threshold on a metric that is not measured fails, even at 0" {
	run decided "80,,,80," 85 70 n/a 80
	assert_success
	assert_output "failed: met none unavailable none"
	run decided ",,,0," 85 70 n/a 80
	assert_success
	assert_output "failed: none none unavailable none"
}

@test "coverage_threshold_decision: an unreadable value is never a pass, with a threshold or without" {
	run decided "80,,,," invalid 70 90 80
	assert_success
	assert_output "unreadable: unreadable none none none"
	run decided "80,,,," 85 invalid 90 80
	assert_success
	assert_output "unreadable: met unreadable none none"
	run decided ",,,," 85 70 90 invalid
	assert_success
	assert_output "unreadable: none none none unreadable"
}

@test "coverage_thresholds_resolve: a zero-padded threshold is plain decimal, never octal (#1775)" {
	run resolved 085 "" 007.50 000 0.5
	assert_success
	assert_output "85|7.50|0|0.5"
	run resolved 0 085 "" "" ""
	assert_success
	assert_output "85|||"
	# A padded zero is still the single threshold's "disabled".
	run resolved 000 "" "" "" ""
	assert_success
	assert_output "|||"
}

@test "coverage_thresholds_resolve: blanks around the single threshold are ignored like the others (#1775)" {
	run resolved " 80 " "" " 70" "" ""
	assert_success
	assert_output "80|70||"
	run resolved "8 0" "" "" "" ""
	assert_failure
}

@test "coverage_verdict_emoji: follows the verdict on decimals, without shell arithmetic (#1775)" {
	local row verdict value threshold expected
	while IFS="," read -r verdict value threshold expected; do
		run bash -c 'source "$LIB_DIR/testing/coverage/threshold.sh" && coverage_verdict_emoji "$1" "$2" "$3"' \
			emoji "$verdict" "$value" "$threshold"
		assert_success
		assert_output "$expected"
	done <<'ROWS'
met,90,85,🟢
met,085,085,🟢
below,84.99,85,🟡
below,75,85,🟡
below,74.99,85,🔴
below,08,085,🔴
none,90,,
unavailable,n/a,85,
ROWS
}

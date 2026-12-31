#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Tests for scripts/ci/lib/testing/coverage/metrics.sh (#1775)

load "../../../../../helpers/common"

setup() {
	setup_temp_dir
	export LIB_DIR
}

teardown() {
	teardown_temp_dir
}

# Print the four metrics and the reader as "L|B|F|S|READER".
# Usage: metrics FILE [FORMAT]
metrics() {
	bash -c 'source "$LIB_DIR/testing/coverage/metrics.sh"
		coverage_metrics_read "$@"
		echo "${COVERAGE_METRIC_LINES}|${COVERAGE_METRIC_BRANCHES}|${COVERAGE_METRIC_FUNCTIONS}|${COVERAGE_METRIC_STATEMENTS}|${COVERAGE_METRICS_READER}"' \
		read "$@"
}

@test "coverage_metrics_read: an Istanbul summary measures all four metrics" {
	run metrics "${FIXTURES_DIR}/vitest/coverage-summary-distinct-statements.json" istanbul
	assert_success
	assert_output "85.5|72.28|90|82.27|istanbul-summary"
}

@test "coverage_metrics_read: a summary's real 0% is a measurement" {
	run metrics "${FIXTURES_DIR}/vitest/coverage-summary-0.json" auto
	assert_success
	assert_output "0|0|0|0|istanbul-summary"
}

@test "coverage_metrics_read: istanbul's blank metric (an empty coverage map) is not measured" {
	run metrics "${FIXTURES_DIR}/vitest/coverage-summary-empty-map.json"
	assert_success
	assert_output "n/a|n/a|n/a|n/a|istanbul-summary"
}

@test "coverage_metrics_read: a per-file Istanbul report measures only the metrics its entries hold" {
	run metrics "${FIXTURES_DIR}/coverage/istanbul-lines-only.json" istanbul
	assert_success
	assert_output "80|n/a|n/a|n/a|istanbul-map"
}

@test "coverage_metrics_read: coverage.py measures lines; functions and statements never stand in" {
	run metrics "${FIXTURES_DIR}/coverage/coverage.json" coverage-py
	assert_success
	assert_output "85.71428571428571|100|n/a|n/a|coverage-py"
}

@test "coverage_metrics_read: coverage.py accepts a legacy branch percentage and rejects incomplete counts" {
	local file="${BATS_TEST_TMPDIR}/coverage.json"
	echo '{"totals":{"percent_covered":87.4,"percent_covered_branches":70,"num_branches":10,"covered_branches":7}}' >"$file"
	run metrics "$file" coverage-py
	assert_success
	assert_output "87.4|70|n/a|n/a|coverage-py"

	# Branch totals without a readable percentage: unreadable, never lines.
	echo '{"totals":{"percent_covered":87.4,"num_branches":10}}' >"$file"
	run metrics "$file" coverage-py
	assert_success
	assert_output "87.4|invalid|n/a|n/a|coverage-py"
}

@test "coverage_metrics_read: coverage.py prefers the current key, then the legacy key, then counts (#1719)" {
	local file="${BATS_TEST_TMPDIR}/coverage.json" totals
	totals='"percent_covered":90,"num_branches":3,"covered_branches":2'
	printf '{"totals":{%s,"percent_branches_covered":66.67,"percent_covered_branches":67}}' "$totals" >"$file"
	run metrics "$file"
	assert_success
	assert_output "90|66.67|n/a|n/a|coverage-py"
	printf '{"totals":{%s,"percent_covered_branches":67}}' "$totals" >"$file"
	run metrics "$file"
	assert_success
	assert_output "90|67|n/a|n/a|coverage-py"
	printf '{"totals":{%s}}' "$totals" >"$file"
	run metrics "$file"
	assert_success
	assert_output "90|66.66666666666667|n/a|n/a|coverage-py"
}

@test "coverage_metrics_read: a coverage.py branch percentage below 0.0001 reads as 0, not as 1e-05 (#2110)" {
	local file="${BATS_TEST_TMPDIR}/coverage.json" branches
	for branches in '"num_branches":10000000,"covered_branches":1' '"percent_branches_covered":1e-05' \
		'"percent_covered_branches":0.00009'; do
		printf '{"totals":{"percent_covered":90,%s}}' "$branches" >"$file"
		run metrics "$file"
		assert_success
		assert_output "90|0|n/a|n/a|coverage-py"
	done
	printf '{"totals":{"percent_covered":90,"num_branches":1000000,"covered_branches":1}}' >"$file"
	run metrics "$file"
	assert_success
	assert_output "90|0.0001|n/a|n/a|coverage-py"
}

@test "coverage_metrics_read: coverage.py distinguishes no branch data from no branches hit (#1719)" {
	run metrics "${FIXTURES_DIR}/pytest/coverage-no-branches.json"
	assert_success
	assert_output "75.0|n/a|n/a|n/a|coverage-py"
	run metrics "${FIXTURES_DIR}/pytest/coverage-0.json"
	assert_success
	assert_output "0|0|n/a|n/a|coverage-py"
}

@test "coverage_metrics_read: Cobertura measures lines, and branches when the root has a branch-rate" {
	run metrics "${FIXTURES_DIR}/coverage/sample_cobertura.xml" cobertura
	assert_success
	assert_output "85.00|80.00|n/a|n/a|cobertura"

	local file="${BATS_TEST_TMPDIR}/coverage.xml"
	echo '<?xml version="1.0"?><coverage line-rate="0.5"></coverage>' >"$file"
	run metrics "$file" cobertura
	assert_success
	assert_output "50.00|n/a|n/a|n/a|cobertura"
}

@test "coverage_metrics_read: LCOV measures the metrics it has totals for, and never statements" {
	run metrics "${FIXTURES_DIR}/coverage/lcov-full.info" lcov
	assert_success
	assert_output "62.50|33.33|66.67|n/a|lcov"
	run metrics "${FIXTURES_DIR}/coverage/lcov-line-only.info" lcov
	assert_success
	assert_output "50.00|n/a|n/a|n/a|lcov"
}

@test "coverage_metrics_read: a generic {\"coverage\": n} report measures lines only" {
	local file="${BATS_TEST_TMPDIR}/report.json"
	echo '{"coverage": 91.5}' >"$file"
	run metrics "$file" json
	assert_success
	assert_output "91.5|n/a|n/a|n/a|json"
}

@test "coverage_metrics_read: malformed evidence is invalid, never 0 and never not measured" {
	run metrics "${FIXTURES_DIR}/coverage/istanbul-summary-malformed.json"
	assert_success
	assert_output "invalid|invalid|90|82.27|istanbul-summary"
	run metrics "${FIXTURES_DIR}/coverage/not-coverage.json"
	assert_success
	assert_output "invalid|n/a|n/a|n/a|json"
	run metrics "${FIXTURES_DIR}/coverage/lcov-invalid.info" lcov
	assert_success
	assert_output "invalid|n/a|n/a|n/a|lcov"
}

@test "coverage_metrics_read: a report no reader knows has an invalid line percentage" {
	local file="${BATS_TEST_TMPDIR}/report.txt"
	echo "not a coverage report" >"$file"
	run metrics "$file" clover
	assert_success
	assert_output "invalid|n/a|n/a|n/a|"
}

@test "coverage_metrics_read: a missing file measures nothing" {
	run metrics "${BATS_TEST_TMPDIR}/absent.json" istanbul
	assert_success
	assert_output "n/a|n/a|n/a|n/a|"
}

@test "coverage_metrics_read: auto and an empty format both detect the report" {
	local expected
	expected="$(metrics "${FIXTURES_DIR}/coverage/lcov-full.info" lcov)"
	run metrics "${FIXTURES_DIR}/coverage/lcov-full.info" auto
	assert_output "$expected"
	run metrics "${FIXTURES_DIR}/coverage/lcov-full.info" ""
	assert_output "$expected"
}

@test "metrics.sh: can be sourced more than once" {
	run bash -c 'source "$LIB_DIR/testing/coverage/metrics.sh" && source "$LIB_DIR/testing/coverage/metrics.sh" && echo ok'
	assert_success
	assert_output "ok"
}

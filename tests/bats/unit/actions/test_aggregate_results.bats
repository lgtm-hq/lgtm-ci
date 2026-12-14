#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Tests for scripts/ci/actions/aggregate-results.sh (results.v1 legs, #1080)

load "../../../helpers/common"

setup() {
	setup_temp_dir
	export GITHUB_OUTPUT="${BATS_TEST_TMPDIR}/github_output"
	touch "$GITHUB_OUTPUT"
	cd "$BATS_TEST_TMPDIR" || exit 1
}

teardown() {
	teardown_temp_dir
}

# Write one results.v1 leg the way a runner upload lands after download:
# <results_dir>/<artifact-name>/results/<runner>/<value>/results.json
# Usage: _write_leg <results_dir> <runner> <key> <value> <passed> <failed> <skipped> <total> <coverage|-> <status>
_write_leg() {
	local results_dir="$1" runner="$2" key="$3" value="$4"
	local passed="$5" failed="$6" skipped="$7" total="$8" coverage="$9" status="${10}"
	local dir="${results_dir}/${results_dir}-${value}/results/${runner}/${value}"
	local coverage_json=""
	if [[ "$coverage" != "-" ]]; then
		coverage_json="\"coverage\": {\"lines\": ${coverage}},"
	fi

	mkdir -p "$dir"
	cat >"${dir}/results.json" <<EOF
{
  "tool": "${runner}",
  "status": "${status}",
  "counts": {"passed": ${passed}, "failed": ${failed}, "skipped": ${skipped}, "total": ${total}},
  "duration_ms": 100,
  ${coverage_json}
  "artifacts": [{"kind": "report", "path": "${runner}-${value}.json"}],
  "source": {"runner": "run-${runner}", "version": "abc"},
  "matrix": {"key": "${key}", "value": "${value}"}
}
EOF
}

@test "aggregate-results: sums python metrics across matrix legs" {
	_write_leg python-results pytest python-version "3.12" 5 1 0 6 80.00 failed
	_write_leg python-results pytest python-version "3.14" 7 0 1 8 90.00 passed

	run env RESULTS_DIR=python-results \
		bash "${PROJECT_ROOT}/scripts/ci/actions/aggregate-results.sh"

	assert_success
	assert_file_contains "$GITHUB_OUTPUT" "tests-passed=12"
	assert_file_contains "$GITHUB_OUTPUT" "tests-failed=1"
	assert_file_contains "$GITHUB_OUTPUT" "tests-skipped=1"
	assert_file_contains "$GITHUB_OUTPUT" "tests-total=14"
	assert_file_contains "$GITHUB_OUTPUT" "coverage-percent=85.00"
	assert_file_contains "$GITHUB_OUTPUT" "status=failed"
	assert_file_contains "$GITHUB_OUTPUT" "passed=false"
}

@test "aggregate-results: sums rust and node legs the same way" {
	_write_leg rust-results nextest rust-toolchain "stable" 5 0 0 5 80.00 passed
	_write_leg rust-results nextest rust-toolchain "beta" 7 0 0 7 90.00 passed
	_write_leg node-results vitest node-version "20" 5 0 0 5 - passed
	_write_leg node-results vitest node-version "22" 7 0 0 7 - passed

	run env RESULTS_DIR=rust-results \
		bash "${PROJECT_ROOT}/scripts/ci/actions/aggregate-results.sh"
	assert_success
	assert_file_contains "$GITHUB_OUTPUT" "tests-passed=12"
	assert_file_contains "$GITHUB_OUTPUT" "coverage-percent=85.00"
	assert_file_contains "$GITHUB_OUTPUT" "passed=true"

	: >"$GITHUB_OUTPUT"
	run env RESULTS_DIR=node-results \
		bash "${PROJECT_ROOT}/scripts/ci/actions/aggregate-results.sh"
	assert_success
	assert_file_contains "$GITHUB_OUTPUT" "tests-total=12"
	assert_file_contains "$GITHUB_OUTPUT" "coverage-percent="
	assert_file_contains "$GITHUB_OUTPUT" "status=passed"
	assert_file_contains "$GITHUB_OUTPUT" "passed=true"
}

@test "aggregate-results: a single leg's coverage literal is passed through verbatim" {
	_write_leg python-results pytest python-version "3.12" 5 0 0 5 85.71428571428571 passed

	run env RESULTS_DIR=python-results \
		bash "${PROJECT_ROOT}/scripts/ci/actions/aggregate-results.sh"

	assert_success
	assert_file_contains "$GITHUB_OUTPUT" "coverage-percent=85.71428571428571"

	: >"$GITHUB_OUTPUT"
	rm -rf python-results
	_write_leg python-results pytest python-version "3.12" 5 0 0 5 100.0 passed
	run env RESULTS_DIR=python-results \
		bash "${PROJECT_ROOT}/scripts/ci/actions/aggregate-results.sh"
	assert_success
	assert_file_contains "$GITHUB_OUTPUT" "coverage-percent=100.0"
}

@test "aggregate-results: marks failed when any leg is not passed; error wins over failed" {
	_write_leg python-results pytest python-version "3.12" 5 0 0 5 80.00 passed
	_write_leg python-results pytest python-version "3.14" 3 2 0 5 70.00 failed

	run env RESULTS_DIR=python-results \
		bash "${PROJECT_ROOT}/scripts/ci/actions/aggregate-results.sh"
	assert_success
	assert_file_contains "$GITHUB_OUTPUT" "passed=false"
	assert_file_contains "$GITHUB_OUTPUT" "status=failed"

	: >"$GITHUB_OUTPUT"
	_write_leg python-results pytest python-version "3.13" 0 0 0 0 - error
	run env RESULTS_DIR=python-results \
		bash "${PROJECT_ROOT}/scripts/ci/actions/aggregate-results.sh"
	assert_success
	assert_file_contains "$GITHUB_OUTPUT" "status=error"
	assert_file_contains "$GITHUB_OUTPUT" "passed=false"
}

@test "aggregate-results: a no-tests leg is status no-tests but not a failed verdict" {
	_write_leg python-results pytest python-version "3.12" 0 0 0 0 - no-tests

	run env RESULTS_DIR=python-results \
		bash "${PROJECT_ROOT}/scripts/ci/actions/aggregate-results.sh"

	assert_success
	assert_file_contains "$GITHUB_OUTPUT" "status=no-tests"
	assert_file_contains "$GITHUB_OUTPUT" "passed=true"
}

@test "aggregate-results: validates leg count against matrix json" {
	_write_leg python-results pytest python-version "3.12" 5 0 0 5 80.00 passed

	run env \
		RESULTS_DIR=python-results \
		MATRIX_JSON='{"include":[{"python-version":"3.12"},{"python-version":"3.14"}]}' \
		bash "${PROJECT_ROOT}/scripts/ci/actions/aggregate-results.sh"

	assert_failure
	assert_output --partial "Expected 2 matrix results, found 1"
}

@test "aggregate-results: rejects a leg that violates the schema before summing" {
	_write_leg python-results pytest python-version "3.12" 5 0 0 5 80.00 passed
	mkdir -p python-results/python-results-3.14/results/pytest/3.14
	echo '{"tool":"pytest","status":"green"}' >python-results/python-results-3.14/results/pytest/3.14/results.json

	run env RESULTS_DIR=python-results \
		bash "${PROJECT_ROOT}/scripts/ci/actions/aggregate-results.sh"

	assert_failure
	assert_output --partial '$.status: must be one of'
	assert_output --partial 'missing required property counts'
}

@test "aggregate-results: writes a schema-valid aggregate document on request" {
	_write_leg python-results pytest python-version "3.12" 5 1 0 6 80.00 failed
	_write_leg python-results pytest python-version "3.14" 7 0 1 8 90.00 passed

	run env RESULTS_DIR=python-results AGGREGATE_OUTPUT=out/results.json \
		bash "${PROJECT_ROOT}/scripts/ci/actions/aggregate-results.sh"

	assert_success
	run jq -c '{tool, status, counts, duration_ms, coverage, artifacts: (.artifacts | length), source}' out/results.json
	assert_output '{"tool":"pytest","status":"failed","counts":{"passed":12,"failed":1,"skipped":1,"total":14},"duration_ms":200,"coverage":{"lines":85.00},"artifacts":2,"source":{"runner":"aggregate-results","version":"abc"}}'
	run bash -c 'source "$LIB_DIR/testing/results.sh"; results_v1_validate out/results.json'
	assert_success
}

@test "aggregate-results: aggregate document keeps a single leg's coverage literal" {
	_write_leg python-results pytest python-version "3.12" 5 0 0 5 100.0 passed

	run env RESULTS_DIR=python-results AGGREGATE_OUTPUT=out/results.json \
		bash "${PROJECT_ROOT}/scripts/ci/actions/aggregate-results.sh"

	assert_success
	run grep -c '"lines": 100.0$' out/results.json
	assert_output "1"
}

@test "aggregate-results: fails without GITHUB_OUTPUT" {
	_write_leg python-results pytest python-version "3.12" 5 0 0 5 80.00 passed

	run env -u GITHUB_OUTPUT RESULTS_DIR=python-results \
		bash "${PROJECT_ROOT}/scripts/ci/actions/aggregate-results.sh"

	assert_failure
	assert_output --partial "GITHUB_OUTPUT is required"
}

@test "aggregate-results: fails when no results documents exist" {
	mkdir -p python-results
	run env RESULTS_DIR=python-results \
		bash "${PROJECT_ROOT}/scripts/ci/actions/aggregate-results.sh"

	assert_failure
	assert_output --partial "No results.json documents found"
}

@test "aggregate-results: requires RESULTS_DIR" {
	run env -u RESULTS_DIR \
		bash "${PROJECT_ROOT}/scripts/ci/actions/aggregate-results.sh"

	assert_failure
	assert_output --partial "RESULTS_DIR is required"
}

@test "aggregate-results: one no-tests leg beside passed legs is no-tests, not passed" {
	_write_leg python-results pytest python-version "3.12" 5 0 0 5 - passed
	_write_leg python-results pytest python-version "3.13" 0 0 0 0 - no-tests

	run env RESULTS_DIR=python-results AGGREGATE_OUTPUT=out/results.json \
		bash "${PROJECT_ROOT}/scripts/ci/actions/aggregate-results.sh"

	assert_success
	assert_file_contains "$GITHUB_OUTPUT" "status=no-tests"
	assert_file_contains "$GITHUB_OUTPUT" "passed=true"
	run jq -r .status out/results.json
	assert_output "no-tests"
}

@test "aggregate-results: integral JSON numbers written as 1.0 or 1e0 still sum" {
	mkdir -p python-results/a/results/pytest/3.12
	cat >python-results/a/results/pytest/3.12/results.json <<'EOF'
{"tool": "pytest", "status": "passed",
 "counts": {"passed": 2.0, "failed": 0, "skipped": 1e0, "total": 3.0},
 "duration_ms": 10.0, "artifacts": [], "source": {"runner": "run-pytest", "version": "abc"}}
EOF
	run env RESULTS_DIR=python-results \
		bash "${PROJECT_ROOT}/scripts/ci/actions/aggregate-results.sh"
	assert_success
	assert_file_contains "$GITHUB_OUTPUT" "tests-passed=2"
	assert_file_contains "$GITHUB_OUTPUT" "tests-skipped=1"
	assert_file_contains "$GITHUB_OUTPUT" "tests-total=3"
}

@test "aggregate-results: TESTS_TOTAL_EXCLUDES_SKIPPED keeps the Rust total as passed + failed" {
	_write_leg rust-results nextest rust-toolchain "stable" 5 2 3 10 - failed

	run env RESULTS_DIR=rust-results TESTS_TOTAL_EXCLUDES_SKIPPED=true AGGREGATE_OUTPUT=out/results.json \
		bash "${PROJECT_ROOT}/scripts/ci/actions/aggregate-results.sh"
	assert_success
	assert_file_contains "$GITHUB_OUTPUT" "tests-total=7"
	assert_file_contains "$GITHUB_OUTPUT" "tests-skipped=3"
	# The document keeps the inclusive total.
	run jq -r .counts.total out/results.json
	assert_output "10"
}

# =============================================================================
# Expected failures and unexpected passes (#1685)
# =============================================================================

# Add fields to the leg _write_leg wrote for <results_dir> and <value>.
# Usage: _amend_leg <results_dir> <runner> <value> <jq filter>
_amend_leg() {
	local file="${1}/${1}-${3}/results/${2}/${3}/results.json"
	jq "$4" "$file" >"${file}.tmp" && mv "${file}.tmp" "$file"
}

@test "aggregate-results: sums xfailed and xpassed; a leg without them counts 0 (#1685)" {
	_write_leg legs pytest python-version "3.12" 229 0 13 255 - passed
	_write_leg legs pytest python-version "3.13" 229 0 13 242 - passed
	_write_leg legs pytest python-version "3.14" 229 0 13 257 - passed
	_amend_leg legs pytest "3.12" '.counts.xfailed = 13'
	_amend_leg legs pytest "3.14" '.counts += {"xfailed": 13, "xpassed": 2}'

	run env RESULTS_DIR=legs AGGREGATE_OUTPUT=agg.json \
		bash "${PROJECT_ROOT}/scripts/ci/actions/aggregate-results.sh"
	assert_success
	run jq -c '.counts' agg.json
	assert_output '{"passed":687,"failed":0,"skipped":39,"total":754,"xfailed":26,"xpassed":2}'
}

@test "aggregate-results: legs without the new fields aggregate exactly as before (#1685)" {
	_write_leg legs pytest python-version "3.12" 5 1 0 6 - failed
	_write_leg legs pytest python-version "3.14" 7 0 1 8 - passed

	run env RESULTS_DIR=legs AGGREGATE_OUTPUT=agg.json \
		bash "${PROJECT_ROOT}/scripts/ci/actions/aggregate-results.sh"
	assert_success
	run jq -c '[.counts, has("expected_failures")]' agg.json
	assert_output '[{"passed":12,"failed":1,"skipped":1,"total":14},false]'
}

@test "aggregate-results: joins expected failure lists, drops repeats and cuts at 50 (#1685)" {
	_write_leg legs pytest python-version "3.12" 1 0 0 41 - passed
	_write_leg legs pytest python-version "3.13" 1 0 0 41 - passed
	_write_leg legs pytest python-version "3.14" 1 0 0 1 - passed
	# 3.12: a..(30 entries) + 5 omitted; 3.13: the same 30 again plus 10 new.
	_amend_leg legs pytest "3.12" \
		'.counts.xfailed = 35 | .expected_failures = {"tests": [range(30) | {"id": "t::\(.)", "reason": "bug"}], "omitted": 5}'
	_amend_leg legs pytest "3.13" \
		'.counts.xfailed = 40 | .expected_failures = {"tests": [range(40) | {"id": "t::\(.)", "reason": "bug"}], "omitted": 0}'

	run env RESULTS_DIR=legs AGGREGATE_OUTPUT=agg.json \
		bash "${PROJECT_ROOT}/scripts/ci/actions/aggregate-results.sh"
	assert_success
	# 40 distinct entries listed; the legs' own 5 omitted carried over.
	run jq -c '[.counts.xfailed, (.expected_failures | (.tests | length), .omitted, .tests[39].id)]' agg.json
	assert_output '[75,40,5,"t::39"]'

	# Over the cap: 3.14 adds 20 more distinct entries, 10 of which do not fit.
	_amend_leg legs pytest "3.14" \
		'.counts.xfailed = 20 | .expected_failures = {"tests": [range(20) | {"id": "u::\(.)", "reason": "r"}], "omitted": 0}'
	run env RESULTS_DIR=legs AGGREGATE_OUTPUT=agg2.json \
		bash "${PROJECT_ROOT}/scripts/ci/actions/aggregate-results.sh"
	assert_success
	run jq -c '.expected_failures | [(.tests | length), .omitted, .tests[49].id]' agg2.json
	assert_output '[50,15,"u::9"]'
}

@test "aggregate-results: publishes tests-xfailed and tests-xpassed outputs, 0 without them (#1702)" {
	_write_leg legs pytest python-version "3.12" 229 0 13 255 - passed
	_write_leg legs pytest python-version "3.14" 229 0 13 257 - passed
	_amend_leg legs pytest "3.12" '.counts.xfailed = 13'
	_amend_leg legs pytest "3.14" '.counts += {"xfailed": 13, "xpassed": 2}'
	run env RESULTS_DIR=legs bash "${PROJECT_ROOT}/scripts/ci/actions/aggregate-results.sh"
	assert_success
	assert_file_contains "$GITHUB_OUTPUT" "tests-xfailed=26"
	assert_file_contains "$GITHUB_OUTPUT" "tests-xpassed=2"

	: >"$GITHUB_OUTPUT"
	rm -rf legs
	_write_leg legs pytest python-version "3.12" 5 1 0 6 - failed
	run env RESULTS_DIR=legs bash "${PROJECT_ROOT}/scripts/ci/actions/aggregate-results.sh"
	assert_success
	assert_file_contains "$GITHUB_OUTPUT" "tests-xfailed=0"
	assert_file_contains "$GITHUB_OUTPUT" "tests-xpassed=0"
}

# =============================================================================
# Unexpected passes by id (#1831, release A)
# =============================================================================

@test "aggregate-results: coverage insertion preserves unexpected pass ids (#1831)" {
	_write_leg legs pytest python-version "3.12" 1 0 0 2 85.25 passed
	_amend_leg legs pytest "3.12" \
		'.counts.xpassed = 1 | .unexpected_passes = {"tests": [{"id": "@@COVERAGE@@"}], "omitted": 0}'
	run env RESULTS_DIR=legs AGGREGATE_OUTPUT=agg.json \
		bash "${PROJECT_ROOT}/scripts/ci/actions/aggregate-results.sh"
	assert_success
	run jq -c '[.coverage.lines, .unexpected_passes.tests[0].id]' agg.json
	assert_output '[85.25,"@@COVERAGE@@"]'
}

@test "aggregate-results: joins unexpected pass lists by id, drops repeats and cuts at 50 (#1831)" {
	_write_leg legs pytest python-version "3.12" 1 0 0 31 - passed
	_write_leg legs pytest python-version "3.13" 1 0 0 41 - passed
	_write_leg legs pytest python-version "3.14" 1 0 0 21 - passed
	# 3.12: 30 entries + 2 omitted; 3.13: the same 30 again plus 10 new.
	_amend_leg legs pytest "3.12" \
		'.counts.xpassed = 30 | .unexpected_passes = {"tests": [range(30) | {"id": "t::\(.)"}], "omitted": 2}'
	_amend_leg legs pytest "3.13" \
		'.counts.xpassed = 40 | .unexpected_passes = {"tests": [range(40) | {"id": "t::\(.)"}], "omitted": 0}'

	run env RESULTS_DIR=legs AGGREGATE_OUTPUT=agg.json \
		bash "${PROJECT_ROOT}/scripts/ci/actions/aggregate-results.sh"
	assert_success
	run jq -c '[.counts.xpassed, (.unexpected_passes | (.tests | length), .omitted, .tests[0], .tests[39].id)]' agg.json
	assert_output '[70,40,2,{"id":"t::0"},"t::39"]'

	# Over the cap: 3.14 adds 20 more distinct ids, 10 of which do not fit.
	_amend_leg legs pytest "3.14" \
		'.counts.xpassed = 20 | .unexpected_passes = {"tests": [range(20) | {"id": "u::\(.)"}], "omitted": 0}'
	run env RESULTS_DIR=legs AGGREGATE_OUTPUT=agg2.json \
		bash "${PROJECT_ROOT}/scripts/ci/actions/aggregate-results.sh"
	assert_success
	run jq -c '.unexpected_passes | [(.tests | length), .omitted, .tests[49].id]' agg2.json
	assert_output '[50,12,"u::9"]'
}

@test "aggregate-results: a release B leg next to a release A leg aggregates; none means no property (#1831)" {
	_write_leg legs pytest python-version "3.12" 10 0 0 12 - passed
	_write_leg legs pytest python-version "3.14" 10 0 0 12 - passed
	_amend_leg legs pytest "3.12" '.counts.xpassed = 2'
	_amend_leg legs pytest "3.14" \
		'.counts.xpassed = 2 | .unexpected_passes = {"tests": [{"id": "t::a"}, {"id": "t::b"}], "omitted": 0}'
	run env RESULTS_DIR=legs AGGREGATE_OUTPUT=agg.json \
		bash "${PROJECT_ROOT}/scripts/ci/actions/aggregate-results.sh"
	assert_success
	run jq -c '[.counts.xpassed, .unexpected_passes]' agg.json
	assert_output '[4,{"tests":[{"id":"t::a"},{"id":"t::b"}],"omitted":0}]'
	assert_file_contains "$GITHUB_OUTPUT" "tests-xpassed=4"

	# Counted unexpected passes without a list: the aggregate invents none.
	_amend_leg legs pytest "3.14" 'del(.unexpected_passes)'
	run env RESULTS_DIR=legs AGGREGATE_OUTPUT=agg2.json \
		bash "${PROJECT_ROOT}/scripts/ci/actions/aggregate-results.sh"
	assert_success
	run jq -c '[.counts.xpassed, has("unexpected_passes")]' agg2.json
	assert_output '[4,false]'
}

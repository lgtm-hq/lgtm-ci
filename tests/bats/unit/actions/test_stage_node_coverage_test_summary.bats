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
	run test ! -e node-coverage-staged
	assert_success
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
	echo '{"total":{"lines":{"pct":0}}}' >apps/web/coverage/coverage-summary.json
	echo '{"total":{"lines":{"pct":100}}}' >apps/web/custom/summary.json

	WORKING_DIRECTORY=apps/web \
		COVERAGE_SUMMARY_FILE=custom/summary.json \
		GATE_EVIDENCE_FILE=coverage/coverage-summary.json \
		COVERAGE=true \
		run bash "$SCRIPT"
	assert_success
	run cat node-coverage-staged/apps/web/custom/summary.json
	assert_output '{"total":{"lines":{"pct":0}}}'
	run test ! -e node-coverage-staged/apps/web/coverage
	assert_success
}

@test "stage-node-coverage-test-summary: stages nothing when the gate's report is absent (#1775)" {
	mkdir -p apps/web/custom
	echo '{"total":{"lines":{"pct":100}}}' >apps/web/custom/summary.json

	WORKING_DIRECTORY=apps/web \
		COVERAGE_SUMMARY_FILE=custom/summary.json \
		GATE_EVIDENCE_FILE=coverage/coverage-summary.json \
		COVERAGE=true \
		run bash "$SCRIPT"
	assert_success
	assert_output --partial "::notice::"
	run test ! -e node-coverage-staged
	assert_success
}

@test "stage-node-coverage-test-summary: an empty or equal gate report is the summary itself (#1775)" {
	local evidence
	mkdir -p coverage
	echo '{"total":{}}' >coverage/coverage-summary.json
	for evidence in "" coverage/coverage-summary.json; do
		rm -rf node-coverage-staged
		COVERAGE_SUMMARY_FILE=coverage/coverage-summary.json GATE_EVIDENCE_FILE="$evidence" \
			COVERAGE=true run bash "$SCRIPT"
		assert_success
		assert_file_exists node-coverage-staged/./coverage/coverage-summary.json
	done
	# The summary is still required when it is the gate's own report.
	rm -rf node-coverage-staged coverage
	COVERAGE_SUMMARY_FILE=coverage/coverage-summary.json GATE_EVIDENCE_FILE="" \
		COVERAGE=true run bash "$SCRIPT"
	assert_failure
	assert_output --partial "::error::"
}

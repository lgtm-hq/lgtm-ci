#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Tests for scripts/ci/actions/generate-coverage-badge.sh

load "../../../helpers/common"
load "../../../helpers/coverage_gate_golden"

setup() {
	setup_temp_dir
}

teardown() {
	teardown_temp_dir
}

@test "generate-coverage-badge: outputs for readable reports are unchanged (#1692)" {
	local name
	for name in "${COVERAGE_GATE_CASES[@]}"; do
		[[ "$name" == badge-* ]] || continue
		run golden_matches "${PROJECT_ROOT}/tests/fixtures/coverage-gate-golden/${name}.txt" coverage_gate_render "$name" "${BATS_TEST_TMPDIR}/${name}"
		assert_success
	done
}

@test "generate-coverage-badge: a percentage that is not a number draws an unknown grey badge (#1692)" {
	local outputs="${BATS_TEST_TMPDIR}/github-output" format
	for format in svg json; do
		: >"$outputs"
		run env GITHUB_OUTPUT="$outputs" STEP=generate COVERAGE_PERCENT=invalid FORMAT="$format" \
			OUTPUT_PATH="${BATS_TEST_TMPDIR}/badge.${format}" \
			bash "${PROJECT_ROOT}/scripts/ci/actions/generate-coverage-badge.sh"
		assert_success
		run cat "${BATS_TEST_TMPDIR}/badge.${format}"
		assert_output --partial "unknown"
		refute_output --partial "invalid"
		refute_output --regexp '[0-9]\.[0-9]%'
		refute_output --partial "#44cc11"
		refute_output --partial "#e05d44"
		run grep "badge-url" "$outputs"
		assert_output --partial "coverage-unknown-lightgrey"
	done
	local summary="${BATS_TEST_TMPDIR}/summary"
	: >"$summary"
	run env GITHUB_OUTPUT="$outputs" GITHUB_STEP_SUMMARY="$summary" STEP=summary COVERAGE_PERCENT=invalid \
		bash "${PROJECT_ROOT}/scripts/ci/actions/generate-coverage-badge.sh"
	assert_success
	run cat "$summary"
	assert_output --partial "Coverage: **unknown**"
}

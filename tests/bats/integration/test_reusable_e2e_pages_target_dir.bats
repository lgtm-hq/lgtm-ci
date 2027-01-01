#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: The inputs of the old publish job of reusable-test-e2e-matrix.yml are
#          inert (#770, #2203)

load "../../helpers/common"

E2E_MATRIX="${PROJECT_ROOT}/.github/workflows/reusable-test-e2e-matrix.yml"

# The input left behind on the matrix workflow must be genuinely inert: still
# accepted, since an unknown input to a reusable workflow is a hard
# startup_failure, but read by nothing except the deprecation warning.
@test "reusable-test-e2e-matrix: pages-target-dir is accepted but inert" {
	run awk '/^      pages-target-dir:$/{show=1;next} show&&/^      [a-z]/ {exit} show{print}' \
		"$E2E_MATRIX"
	assert_success
	assert_output --partial "DEPRECATED"

	run grep -c 'inputs\.pages-target-dir' "$E2E_MATRIX"
	assert_success
	[ "$output" -eq 1 ]
	run grep -q 'INPUT_VALUE: ${{ inputs.pages-target-dir }}' "$E2E_MATRIX"
	assert_success
}

@test "reusable-test-e2e-matrix: setting a deprecated publish input warns" {
	local input
	for input in publish-results pages-target-dir publish-egress-preset \
		publish-allowed-endpoints; do
		run awk -v name="          INPUT_NAME: ${input}" '
			$0 == name { found = 1 }
			END { exit !found }
		' "$E2E_MATRIX"
		assert_success
	done
	run grep -q 'warn-deprecated-workflow-input.sh' "$E2E_MATRIX"
	assert_success
}

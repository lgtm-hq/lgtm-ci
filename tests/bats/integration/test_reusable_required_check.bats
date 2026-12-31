#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Contract tests for reusable-required-check workflow

load "../../helpers/common"

WORKFLOW="${PROJECT_ROOT}/.github/workflows/reusable-required-check.yml"

@test "reusable-required-check: job-name input is required" {
	run awk '
		/^      job-name:/ {
			while ((getline line) > 0) {
				if (line ~ /^      [a-zA-Z0-9_-]+:/) {
					break
				}
				if (line ~ /^        required: true$/) {
					found = 1
					break
				}
			}
		}
		END { exit !found }
	' "$WORKFLOW"
	assert_success
}

@test "reusable-required-check: gate job uses job-name for display name" {
	run awk '
		/^  gate:/ { in_job = 1 }
		/^  [a-zA-Z0-9_-]+:/ && !/^  gate:/ { in_job = 0 }
		in_job && /^    name: \$\{\{ inputs\.job-name \}\}$/ { found = 1 }
		END { exit !found }
	' "$WORKFLOW"
	assert_success
}

@test "reusable-required-check: upstream-result input is required" {
	run awk '
		/^      upstream-result:/ {
			while ((getline line) > 0) {
				if (line ~ /^      [a-zA-Z0-9_-]+:/) {
					break
				}
				if (line ~ /^        required: true$/) {
					found = 1
					break
				}
			}
		}
		END { exit !found }
	' "$WORKFLOW"
	assert_success
}

@test "reusable-required-check: uses checkout-and-harden and tooling checkout" {
	run grep -E '^\s*uses:\s*\./\.lgtm-ci-tooling/\.github/actions/checkout-and-harden\s*$' "$WORKFLOW"
	assert_success
	run awk '
		/- name: Checkout repository/ { checkout = 1 }
		/- name: Checkout lgtm-ci tooling/ { tooling = 1 }
		tooling && /- name: Checkout and harden/ { found = 1 }
		END { exit !(checkout && tooling && found) }
	' "$WORKFLOW"
	assert_success
	run egress_tooling_checkout_order_ok "$WORKFLOW" "gate"
	assert_success
	run grep -Ei '^\s*uses:\s*.*step-security/harden-runner' "$WORKFLOW"
	assert_success
	run grep -E 'uses:[[:space:]]+\./\.lgtm-ci-tooling/\.github/actions/checkout-and-harden' "$WORKFLOW"
	assert_success
	run grep -E 'uses:[[:space:]]+step-security/harden-runner@' "$WORKFLOW"
	assert_success
	run awk '
		/Checkout lgtm-ci tooling/ { found = 1 }
		END { exit !found }
	' "$WORKFLOW"
	assert_success
	run grep -F 'scripts/ci/' "$WORKFLOW"
	assert_success
}

step_block() {
	awk -v step="$1" '
		$0 == "      - name: " step { in_step = 1; next }
		in_step && /^      - / { exit }
		in_step { print }
	' "$WORKFLOW"
}

@test "reusable-required-check: creates a fresh directory before downloading requested results" {
	run awk '
		/^      - name: Create results download directory$/ { create = NR }
		/^      - name: Collect results documents$/ { download = NR }
		/^      - name: Assert required check$/ { gate = NR }
		END { exit !(create && create < download && download < gate) }
	' "$WORKFLOW"
	assert_success
	run step_block "Create results download directory"
	assert_line "        id: results-dir"
	assert_line "        if: inputs.results-artifact-pattern != ''"
	assert_line "        run: bash .lgtm-ci-tooling/scripts/ci/actions/make-results-download-dir.sh"
	run step_block "Collect results documents"
	assert_line "        if: inputs.results-artifact-pattern != '' && steps.results-dir.outputs.path != ''"
	assert_output --partial "scripts/ci/actions/wait-for-artifacts.sh"
	assert_line "          RESULTS_PATTERN: \${{ inputs.results-artifact-pattern }}"
	assert_line "          DOWNLOAD_DIR: \${{ steps.results-dir.outputs.path }}"
	assert_line "          RESULTS_LIST: \${{ runner.temp }}/lgtm-ci-results.json"
}

@test "reusable-required-check: gate gets the download path only when results are requested" {
	run step_block "Assert required check"
	assert_line "        run: bash .lgtm-ci-tooling/scripts/ci/actions/assert-required-check.sh"
	assert_line "          UPSTREAM_RESULT: \${{ inputs.upstream-result }}"
	assert_line "          RESULTS_ARTIFACT_PATTERN: \${{ inputs.results-artifact-pattern }}"
	assert_line "          RESULTS_DIR: \${{ inputs.results-artifact-pattern != '' && steps.results-dir.outputs.path || '' }}"
	assert_line "          EXPECTED_COUNT: \${{ inputs.results-expected-count }}"
}

@test "reusable-required-check: gate job uses always() with draft-pr-skip guard" {
	run awk '
		/^  gate:/ { in_job = 1 }
		/^  [a-zA-Z0-9_-]+:/ && !/^  gate:/ { in_job = 0 }
		in_job && /^    if:/ { if_line = 1 }
		if_line && /always\(\)/ { found_always = 1 }
		if_line && /draft-pr-skip/ { found_draft = 1 }
		END { exit !(found_always && found_draft) }
	' "$WORKFLOW"
	assert_success
}

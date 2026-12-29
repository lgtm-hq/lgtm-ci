#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Contract tests for Cargo auto-tag inputs in reusable-release-auto-tag

load "../../helpers/common"

# Succeed when the step named $2 in workflow $1 has a line containing $3.
step_contains() {
	awk -v name="      - name: $2" -v text="$3" '
		$0 == name { inside = 1; next }
		inside && /^      - name:/ { exit }
		inside && index($0, text) { found = 1 }
		END { exit !found }
	' "$1"
}

@test "reusable-release-auto-tag: defines cargo version-source inputs" {
	local workflow="${PROJECT_ROOT}/.github/workflows/reusable-release-auto-tag.yml"

	run grep -F "version-source:" "$workflow"
	assert_success
	run grep -F "version-file:" "$workflow"
	assert_success
	run grep -F "skip-if-unchanged:" "$workflow"
	assert_success
}

@test "reusable-release-auto-tag: wires cargo version resolution scripts" {
	local workflow="${PROJECT_ROOT}/.github/workflows/reusable-release-auto-tag.yml"

	run grep -F "resolve-auto-tag-version.sh" "$workflow"
	assert_success
	run grep -F "detect-previous-tag-version.sh" "$workflow"
	assert_success
	run grep -F "check-version-unchanged.sh" "$workflow"
	assert_success
}

@test "reusable-release-auto-tag: an already released tag publishes nothing" {
	local workflow="${PROJECT_ROOT}/.github/workflows/reusable-release-auto-tag.yml"
	local gate="steps.tag.outputs.already-released != 'true'"

	# Release recheck and step, floating tag recheck and step, summary.
	run grep -cF "$gate" "$workflow"
	assert_output "5"
	local step
	for step in \
		"Recheck harden-runner agent before Create GitHub release" \
		"Create GitHub release" \
		"Recheck harden-runner agent before Update floating tag" \
		"Update floating tag" \
		"Release summary"; do
		run step_contains "$workflow" "$step" "$gate"
		assert_success
	done
}

@test "reusable-release-auto-tag: create-tag resolves through version-source" {
	local workflow="${PROJECT_ROOT}/.github/workflows/reusable-release-auto-tag.yml"
	local line
	# shellcheck disable=SC2016 # literal workflow expressions
	for line in \
		'VERSION_SOURCE: ${{ inputs.version-source }}' \
		'VERSION_FILE: ${{ inputs.version-file }}'; do
		run step_contains "$workflow" "Create release tag" "$line"
		assert_success
	done
}

@test "reusable-release-auto-tag: the unchanged check takes the version input as given" {
	local workflow="${PROJECT_ROOT}/.github/workflows/reusable-release-auto-tag.yml"
	local line
	# shellcheck disable=SC2016 # literal workflow expressions
	for line in \
		"VERSION_SOURCE: \${{ inputs.version != '' && 'input' || inputs.version-source }}" \
		'VERSION_FILE: ${{ inputs.version-file }}'; do
		run step_contains "$workflow" "Check version unchanged" "$line"
		assert_success
	done
}

@test "reusable-release-auto-tag: guards release commit before version resolve" {
	local workflow="${PROJECT_ROOT}/.github/workflows/reusable-release-auto-tag.yml"

	run awk '
		/- name: Guard release commit/ { saw_guard = 1 }
		saw_guard && /- name: Resolve version/ { saw_resolve = 1; exit }
		END { exit !saw_resolve }
	' "$workflow"
	assert_success
}

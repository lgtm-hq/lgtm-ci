#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Unit tests for scripts/ci/actions/validate-cache-mode.sh (#1778)
#
# The prepare job of the Node test facades accepts exactly the three
# cache-mode values the test job's cache steps compare with.

load "../../../helpers/common"

SCRIPT="${PROJECT_ROOT}/scripts/ci/actions/validate-cache-mode.sh"

@test "validate-cache-mode: accepts read-write, restore-only and off" {
	local mode
	for mode in read-write restore-only off; do
		run env CACHE_MODE="$mode" bash "$SCRIPT"
		assert_success
		assert_output "cache-mode: ${mode}"
	done
}

@test "validate-cache-mode: refuses an unknown, misspelt or empty value" {
	local mode
	for mode in "" none Off READ-WRITE read_write readwrite " off" "off " true false restore; do
		run env CACHE_MODE="$mode" bash "$SCRIPT"
		assert_failure
		assert_output "::error title=cache-mode refused::cache-mode must be read-write, restore-only or off"
	done
}

@test "validate-cache-mode: refuses an unset value" {
	run env -u CACHE_MODE bash "$SCRIPT"
	assert_failure
	assert_output --partial "cache-mode refused"
}

@test "validate-cache-mode: never echoes a refused value" {
	run env CACHE_MODE=$'off\n::warning::forged' bash "$SCRIPT"
	assert_failure
	refute_output --partial "forged"
}

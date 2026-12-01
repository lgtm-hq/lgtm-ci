#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Unit tests for scripts/ci/lib/rotating_window.sh (#1763)

load "../../../helpers/common"

setup() {
	export LIB="${PROJECT_ROOT}/scripts/ci/lib/rotating_window.sh"
}

@test "rotating_window.sh: sets _LGTM_CI_ROTATING_WINDOW_LOADED guard" {
	run bash -c 'source "$LIB" && source "$LIB" && echo "${_LGTM_CI_ROTATING_WINDOW_LOADED}"'
	assert_success
	assert_output "1"
}

@test "rotating_window: prints every item when they fit, nothing for none" {
	# Tick 2 would start a wrapping window at position 1; all fit, so none.
	run bash -c 'source "$LIB" && rotating_window 2 3 a b'
	assert_output $'a\nb'
	run bash -c 'source "$LIB" && rotating_window 9 3'
	assert_success
	assert_output ""
}

@test "rotating_window: consecutive ticks take consecutive windows and wrap" {
	run bash -c 'source "$LIB" && for t in 1 2 3 4; do rotating_window "$t" 2 a b c d e | paste -sd, -; done'
	assert_output $'a,b\nc,d\ne,a\nb,c'
}

@test "rotating_window: every item is reached within ceil(count / max) ticks" {
	run bash -c 'source "$LIB" && for t in 1 2 3; do rotating_window "$t" 3 a b c d e f g; done | sort -u | paste -sd, -'
	assert_output "a,b,c,d,e,f,g"
}

@test "rotating_window_start: is ((tick - 1) * max) mod count" {
	run bash -c 'source "$LIB" && rotating_window_start 1 20 50; rotating_window_start 3 20 50; rotating_window_start 4 20 50'
	assert_output $'0\n40\n10'
}

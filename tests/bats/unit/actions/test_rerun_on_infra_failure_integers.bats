#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: integer inputs of rerun-on-infra-failure.sh are read as base 10 (#2053)
# Bats isolates each test environment, including exported configuration.
# shellcheck disable=SC2030,SC2031

load "../../../helpers/rerun_on_infra_failure"

SIGNATURE="The runner has received a shutdown signal"

# Run the script on attempt $1 under MAX_RERUNS=$2 against a matching log.
_run_budget() {
	export RUN_ATTEMPT="$1" MAX_RERUNS="$2"
	_mock_gh "$SIGNATURE"
	run bash "$SCRIPT"
}

_assert_over_budget() {
	assert_success
	assert_output --partial "exceeds MAX_RERUNS=$1; not re-running"
	refute_output --partial "value too great for base"
	[ ! -s "$RERUN_CALLS" ]
	[ ! -s "$FETCH_CALLS" ]
}

_assert_rerun() {
	assert_success
	refute_output --partial "value too great for base"
	assert_equal "1" "$(_call_count "$RERUN_CALLS")"
}

# =============================================================================
# The re-run budget
# =============================================================================

@test "rerun-on-infra-failure: MAX_RERUNS=08 does not re-run attempt 9" {
	_run_budget 9 08
	_assert_over_budget 8
}

@test "rerun-on-infra-failure: MAX_RERUNS=09 does not re-run attempt 10" {
	_run_budget 10 09
	_assert_over_budget 9
}

@test "rerun-on-infra-failure: MAX_RERUNS=00 allows no re-run" {
	_run_budget 1 00
	_assert_over_budget 0
}

@test "rerun-on-infra-failure: MAX_RERUNS=08 still re-runs attempt 8" {
	_run_budget 8 08
	_assert_rerun
}

@test "rerun-on-infra-failure: MAX_RERUNS=010 is ten, not octal eight" {
	_run_budget 10 010
	_assert_rerun
}

@test "rerun-on-infra-failure: RUN_ATTEMPT=09 is over a budget of 8" {
	_run_budget 09 8
	_assert_over_budget 8
}

@test "rerun-on-infra-failure: a MAX_RERUNS that is not plain digits is rejected" {
	local value
	for value in -1 -08 +1 1.5 0x8 10#8 " 1" "1 " eight; do
		_run_budget 1 "$value"
		assert_failure
		assert_output --partial "::error::MAX_RERUNS must be a non-negative integer (got '${value}')"
		[ ! -s "$RERUN_CALLS" ]
		[ ! -s "$FETCH_CALLS" ]
	done
}

# =============================================================================
# The other bounds that may carry a leading zero
# =============================================================================

@test "rerun-on-infra-failure: LOG_FETCH_DELAY=08 waits eight seconds between fetches" {
	export LOG_FETCH_DELAY=08
	_mock_sleep
	_mock_gh_attempts "0:" "0:${SIGNATURE}"
	run bash "$SCRIPT"
	_assert_rerun
	run cat "$SLEEP_CALLS"
	assert_output "8"
}

@test "rerun-on-infra-failure: LOG_PROBE_MAX_JOBS=08 and LOG_PROBE_MAX_CALLS=09 keep the probe on" {
	export LOG_PROBE_MAX_JOBS=08 LOG_PROBE_MAX_CALLS=09
	_mock_sleep
	_mock_gh_attempts "0:" "0:${SIGNATURE}"
	run bash "$SCRIPT"
	_assert_rerun
	[ -s "$API_CALLS" ]
}

@test "rerun-on-infra-failure: ACQUISITION_MAX_JOBS=08 keeps the annotation check on" {
	export ACQUISITION_MAX_JOBS=08
	_mock_sleep
	_mock_gh_attempts "0:"
	_failed_jobs 0 $'1\ttest (3.14)\t0'
	_job_annotations 1 0 "The job repeatedly failed to be acquired (5 attempts)"
	run bash "$SCRIPT"
	_assert_rerun
	assert_output --partial "runner acquisition failure"
}

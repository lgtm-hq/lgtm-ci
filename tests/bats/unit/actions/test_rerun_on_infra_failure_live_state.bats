#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: rerun-on-infra-failure.sh reads the run's live state before a re-run (#1618)
# Bats isolates each test environment, including exported configuration.
# shellcheck disable=SC2030,SC2031

load "../../../helpers/rerun_on_infra_failure"

SIGNATURE="The runner has received a shutdown signal"

# A run as the API reports it: _live_json <status> <conclusion|null> <attempt>.
_live_json() {
	local conclusion="null"
	[[ "$2" == null ]] || conclusion="\"$2\""
	printf '{"status":"%s","conclusion":%s,"run_attempt":%s}' "$1" "$conclusion" "$3"
}

# Run the script and assert it passed, requesting <count> re-runs in all.
_expect_reruns() {
	run bash "$SCRIPT"
	assert_success
	assert_equal "$1" "$(_call_count "$RERUN_CALLS")"
}

# Make the stub's `run rerun` print <message> on stderr and exit 1.
_rerun_refused() {
	local gh="${BATS_TEST_TMPDIR}/bin/gh"
	mv "$gh" "${gh}.base"
	cat >"$gh" <<-EOF
		#!/usr/bin/env bash
		if [[ "\$1 \$2" == "run rerun" ]]; then
			echo "\$*" >>'${RERUN_CALLS}'
			echo '$1' >&2
			exit 1
		fi
		exec '${gh}.base' "\$@"
	EOF
	chmod +x "$gh"
}

@test "rerun-on-infra-failure: a duplicate delivery produces one re-run" {
	_mock_gh "$SIGNATURE"
	_expect_reruns 1
	# The reusable queues the second job behind the first, so it reads the run
	# after the first job's re-run was requested.
	_run_live 0 "$(_live_json queued null 2)"
	_expect_reruns 1
	assert_output --partial "::notice::Run ${RUN_ID} is now running; not re-running"
	assert_file_contains_literal "$GITHUB_STEP_SUMMARY" "it is queued on attempt 2, past the max of 1"
}

@test "rerun-on-infra-failure: a duplicate delivery after the re-run failed again is skipped" {
	_mock_gh "$SIGNATURE"
	_run_live 0 "$(_live_json completed failure 2)"
	_expect_reruns 0
	assert_output --partial "::notice::Run ${RUN_ID} was already re-run; not re-running"
}

@test "rerun-on-infra-failure: a run re-run by hand in the meantime is skipped and the job passes" {
	local state status conclusion
	for state in "in_progress null" "completed success" "completed failure"; do
		read -r status conclusion <<<"$state"
		_mock_gh "$SIGNATURE"
		_run_live 0 "$(_live_json "$status" "$conclusion" 2)"
		_expect_reruns 0
		refute_output --partial "::error::"
		assert_file_contains_literal "$GITHUB_STEP_SUMMARY" "This job did **not** request a re-run."
	done
}

@test "rerun-on-infra-failure: the live attempt, not the event's, decides the budget" {
	export MAX_RERUNS=3
	_mock_gh "$SIGNATURE"
	_run_live 0 "$(_live_json completed failure 4)"
	_expect_reruns 0
	assert_file_contains_literal "$GITHUB_STEP_SUMMARY" "it is now on attempt 4, past the max of 3"
}

@test "rerun-on-infra-failure: a changed attempt is not re-run" {
	export RUN_ATTEMPT=2 MAX_RERUNS=3
	_mock_gh "$SIGNATURE"
	_run_live 0 "$(_live_json completed failure 1)"
	_expect_reruns 0
	assert_output --partial "::notice::Run ${RUN_ID} changed attempt; not re-running"
}

@test "rerun-on-infra-failure: a run no longer concluded failure is not re-run" {
	_mock_gh "$SIGNATURE"
	_run_live 0 "$(_live_json completed cancelled 1)"
	_expect_reruns 0
	assert_file_contains_literal "$GITHUB_STEP_SUMMARY" "its conclusion is now \`cancelled\`"
}

@test "rerun-on-infra-failure: an unreadable live state re-runs nothing and passes" {
	local status
	# A failed read, then an answer without run_attempt.
	for status in 1 0; do
		_mock_gh "$SIGNATURE"
		_run_live "$status" '{"status":"completed","conclusion":"failure"}'
		_expect_reruns 0
		assert_output --partial "::warning::Could not read the live state of run ${RUN_ID}"
		assert_file_contains_literal "$GITHUB_STEP_SUMMARY" "could not read its live state"
	done
}

@test "rerun-on-infra-failure: the live state is the last read before the re-run" {
	_mock_gh "$SIGNATURE"
	_expect_reruns 1
	run tail -n 1 "$HEAD_CALLS"
	assert_output --partial "api repos/${GITHUB_REPOSITORY}/actions/runs/${RUN_ID} --jq"
	assert_output --partial ".run_attempt"
}

@test "rerun-on-infra-failure: the failed-job log of the judged attempt is read" {
	export RUN_ATTEMPT=2 MAX_RERUNS=3
	_mock_gh "$SIGNATURE"
	_expect_reruns 1
	run grep -F -- "run view ${RUN_ID} --repo ${GITHUB_REPOSITORY} --attempt 2 --log-failed" "$FETCH_CALLS"
	assert_success
}

@test "rerun-on-infra-failure: a re-run refused because the run is already running is a skip" {
	local message
	for message in \
		"run ${RUN_ID} cannot be rerun; This workflow is already running" \
		"run ${RUN_ID} cannot be rerun because it is already running"; do
		_mock_gh "$SIGNATURE"
		_rerun_refused "$message"
		_expect_reruns 1
		assert_output --partial "$message"
		assert_output --partial "::notice::Run ${RUN_ID} is now running; not re-running"
		refute_output --partial "Re-ran failed jobs"
	done
}

@test "rerun-on-infra-failure: any other refused re-run still fails the job" {
	_mock_gh "$SIGNATURE"
	_rerun_refused "run ${RUN_ID} cannot be rerun; Resource not accessible by integration"
	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "Resource not accessible by integration"
	assert_output --partial "gh run rerun exited 1"
}

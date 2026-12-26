#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: A signature counts only in a failed job whose shape agrees (#1617)
# Bats isolates each test environment, including exported configuration.
# shellcheck disable=SC2030,SC2031

load "../../../helpers/common"

# The matcher is sourced, not run through the script: it needs no gh mock.
setup() {
	unset INFRA_SIGNATURES
	# shellcheck source=../../../../scripts/ci/lib/infra-signatures.sh
	source "${PROJECT_ROOT}/scripts/ci/lib/infra-signatures.sh"
}

# _job <name> <step name>=<conclusion>...: a failed job of the jobs listing,
# steps numbered from 1; an empty conclusion is null (an unfinished step).
_job() {
	local name="$1"
	shift
	jq -nc --arg name "$name" '{id: 7, name: $name, conclusion: "failure",
		steps: [$ARGS.positional | to_entries[] | {number: (.key + 1),
			name: (.value | split("=")[0]),
			conclusion: (.value | split("=")[1] | if . == "" then null else . end)}]}' \
		--args "$@"
}

# _log <job name> <text>: one line of `gh run view --log-failed`.
_log() {
	printf '%s\tUNKNOWN STEP\t2026-12-26T10:00:00.0000000Z %s\n' "$1" "$2"
}

# _step_log <job name> <step name> <text>: a line whose step gh could name.
_step_log() {
	printf '%s\t%s\t2026-12-26T10:00:00.0000000Z %s\n' "$1" "$2" "$3"
}

COSIGN_GAVE_UP="[ERROR] cosign sign failed for img after 3 attempt(s): transient OIDC failure persisted (matched 'reading ID token')"
STEP_DIED="##[error]Process completed with exit code 1."

# The two lines an exhausted cosign retry ends its step with.
_cosign_log() {
	_log "$1" "$COSIGN_GAVE_UP"
	_log "$1" "$STEP_DIED"
}

LOSS=("Set up job=success" "Run tests=cancelled" "Post checkout=skipped")
FAILED=("Set up job=success" "Run tests=failure")

@test "infra signatures: a runner loss or shutdown counts only when no step failed" {
	local text
	for text in "lost communication with the server" "The runner has received a shutdown signal"; do
		run infra_match_signature "$(_log build "$text")" "$(_job build "${LOSS[@]}")"
		assert_success
		assert_output "${text} (job 7 \"build\", no failed step, interrupted step \"Run tests\", rule runner-loss)"
		# Spoofed: the step that printed it failed by itself.
		run infra_match_signature "$(_log build "$text")" "$(_job build "${FAILED[@]}")"
		assert_failure
		assert_output ""
	done
}

@test "infra signatures: a runner loss with an unfinished step counts" {
	run infra_match_signature "$(_log build "lost communication with the server")" \
		"$(_job build "Set up job=success" "Run tests=")"
	assert_success
}

@test "infra signatures: action download info counts only when Set up job failed" {
	local text="Failed to resolve action download info" steps
	run infra_match_signature "$(_log build "$text")" "$(_job build "Set up job=failure" "Run tests=skipped")"
	assert_success
	assert_output "${text} (job 7 \"build\", step \"Set up job\", rule set-up-job)"
	# Spoofed: another step printed it, one of them borrowing the name.
	for steps in "Run tests=failure" "Set up job=failure"; do
		run infra_match_signature "$(_log build "$text")" "$(_job build "Set up job=success" "$steps")"
		assert_failure
	done
}

@test "infra signatures: the signing markers count only in the lgtm-ci signing step" {
	local step
	for step in "Sign artifacts" "Sign image" "Sign SBOM files"; do
		run infra_match_signature "$(_cosign_log publish)" "$(_job publish "${step}=failure")"
		assert_success
		assert_output "reading ID token (job 7 \"publish\", step \"${step}\", rule signing-step)"
	done
	# Spoofed: a test step, or one that only resembles a signing step, printed
	# the exhausted-retry pair.
	for step in "Run tests" "Sign image and test"; do
		run infra_match_signature "$(_cosign_log publish)" "$(_job publish "${step}=failure")"
		assert_failure
	done
}

@test "infra signatures: another job's log never counts for a signing job" {
	run infra_match_signature "$(_cosign_log tests)" \
		"$(printf '%s\n' "$(_job publish "Sign image=failure")" "$(_job tests "${FAILED[@]}")")"
	assert_failure
}

@test "infra signatures: each job is judged on its own log" {
	local jobs
	jobs="$(printf '%s\n' "$(_job tests "${FAILED[@]}")" "$(_job build "${LOSS[@]}")")"
	# Only the job that failed by itself printed it.
	run infra_match_signature "$(_log tests "lost communication with the server")" "$jobs"
	assert_failure
	run infra_match_signature "$(_log build "lost communication with the server")" "$jobs"
	assert_success
}

@test "infra signatures: jobs sharing a name must all agree" {
	run infra_match_signature "$(_log build "lost communication with the server")" \
		"$(printf '%s\n' "$(_job build "${LOSS[@]}")" "$(_job build "${FAILED[@]}")")"
	assert_failure
}

@test "infra signatures: a plain caller signature counts only when no step failed" {
	export INFRA_SIGNATURES="registry flake"
	run infra_match_signature "$(_log build "a registry flake")" "$(_job build "${LOSS[@]}")"
	assert_success
	assert_output --partial "rule caller-no-failed-step"
	run infra_match_signature "$(_log build "a registry flake")" "$(_job build "${FAILED[@]}")"
	assert_failure
}

@test "infra signatures: a caller signature with a step name counts only in that failed step" {
	export INFRA_SIGNATURES=$'Run tests\tregistry flake\r\n\tno step name\nRun tests\t'
	run infra_match_signature "$(_log build "a registry flake")" "$(_job build "${FAILED[@]}")"
	assert_success
	assert_output 'registry flake (job 7 "build", step "Run tests", rule caller-step)'
	# Another step failed first, or none did: the anchor does not agree.
	run infra_match_signature "$(_log build "a registry flake")" \
		"$(_job build "Lint=failure" "Run tests=failure")"
	assert_failure
	run infra_match_signature "$(_log build "a registry flake")" "$(_job build "${LOSS[@]}")"
	assert_failure
	# Entries without a step name or without text are dropped, never match-all.
	run infra_match_signature "$(_log build "no step name")" "$(_job build "${FAILED[@]}")"
	assert_failure
}

@test "infra signatures: no job listing, no verdict" {
	local jobs
	# Nothing to judge is inconclusive (2), not "no job agrees" (1).
	for jobs in "" "not json" "null" '[1]' \
		'{"id":7,"name":"build","conclusion":"success"}' \
		'{"id":7,"name":"build","conclusion":"cancelled","steps":[]}' \
		"$(printf '%s\n' "$(_job build "${LOSS[@]}")" '{"id":')"; do
		run infra_match_signature "$(_log build "lost communication with the server")" "$jobs"
		assert_failure 2
		assert_output ""
	done
	run infra_match_signature "$(_log build "lost communication with the server")" \
		'{"id":7,"name":"build","conclusion":"failure"}'
	assert_failure 1
}

@test "infra signatures: a named step must be the one a caller signature anchors to" {
	export INFRA_SIGNATURES=$'Deploy\tregistry flake'
	local job
	job="$(_job build "Set up job=success" "Deploy=failure" "Cleanup=failure")"
	run infra_match_signature "$(_step_log build Cleanup $'Deploy\tregistry flake')" "$job"
	assert_failure 1
	assert_output ""
	run infra_match_signature "$(_step_log build Cleanup "a registry flake")" "$job"
	assert_failure 1
	run infra_match_signature "$(_step_log build Deploy "a registry flake")" "$job"
	assert_success
	assert_output 'registry flake (job 7 "build", step "Deploy", rule caller-step)'
	# gh cannot name the step (a reusable workflow job): the shape decides.
	run infra_match_signature "$(_log build "a registry flake")" "$job"
	assert_success
	# A later step's copy does not hide the anchored step's own line.
	run infra_match_signature "$(printf '%s\n' "$(_step_log build Cleanup "a registry flake")" \
		"$(_step_log build Deploy "a registry flake")")" "$job"
	assert_success
}

@test "infra signatures: a named step must be Set up job for the set-up-job rule" {
	local text="Failed to resolve action download info" job
	job="$(_job build "Set up job=failure" "Cleanup=failure")"
	run infra_match_signature "$(_step_log build Cleanup "$text")" "$job"
	assert_failure 1
	run infra_match_signature "$(_step_log build "Set up job" "$text")" "$job"
	assert_success
}

@test "infra signatures: a named step must be the failed signing step for the cosign pair" {
	local job step
	job="$(_job publish "Sign image=failure" "Cleanup=failure" "Sign artifacts=failure")"
	# Another step, a later signing one included, printed the pair.
	for step in "Cleanup" "Sign artifacts"; do
		run infra_match_signature "$(printf '%s\n' "$(_step_log publish "$step" "$COSIGN_GAVE_UP")" \
			"$(_step_log publish "$step" "$STEP_DIED")")" "$job"
		assert_failure 1
		assert_output ""
	done
	# Both lines must come from the signing step.
	run infra_match_signature "$(printf '%s\n' "$(_step_log publish "Sign image" "$COSIGN_GAVE_UP")" \
		"$(_step_log publish Cleanup "$STEP_DIED")")" "$job"
	assert_failure 1
	run infra_match_signature "$(printf '%s\n' "$(_step_log publish Cleanup "$COSIGN_GAVE_UP")" \
		"$(_step_log publish "Sign image" "$STEP_DIED")")" "$job"
	assert_failure 1
	run infra_match_signature "$(printf '%s\n' "$(_step_log publish "Sign image" "$COSIGN_GAVE_UP")" \
		"$(_step_log publish "Sign image" "$STEP_DIED")" \
		"$(_step_log publish Cleanup "done")")" "$job"
	assert_success
	assert_output 'reading ID token (job 7 "publish", step "Sign image", rule signing-step)'
}

@test "infra signatures: the listing keeps every job whose log --log-failed prints" {
	local listing
	listing="$(jq -nc '{jobs: [("failure", "timed_out", "startup_failure", "action_required",
		"cancelled", "success", "skipped", null) | {conclusion: .}]}')"
	run jq -r "$INFRA_FAILED_JOBS_JQ" <<<"$listing"
	assert_success
	assert_output '{"conclusion":"failure"}
{"conclusion":"timed_out"}
{"conclusion":"startup_failure"}
{"conclusion":"action_required"}'
}

@test "infra signatures: a same-name job that did not conclude failure fails closed" {
	local conclusion other jobs
	for conclusion in timed_out startup_failure action_required; do
		other="$(_job build "Set up job=success" "Run tests=cancelled" |
			jq -c --arg c "$conclusion" '.id = 8 | .conclusion = $c')"
		jobs="$(printf '%s\n' "$(_job build "${LOSS[@]}")" "$other")"
		run infra_match_signature "$(_log build "lost communication with the server")" "$jobs"
		assert_failure 1
		assert_output ""
		# Alone it never qualifies, whatever its steps look like.
		run infra_match_signature "$(_log build "lost communication with the server")" "$other"
		assert_failure 1
	done
}

@test "infra signatures: text only in the job or step column never counts" {
	export INFRA_SIGNATURES="connection reset"
	local line
	# The job name, then the step name, carries the signature; the message does not.
	for line in $'connection reset\tUNKNOWN STEP\tok' \
		$'Handle connection reset\tconnection reset\tok' \
		$'build\tconnection reset\tok' \
		$'build\tconnection reset'; do
		run infra_match_signature "$line" "$(_job "${line%%$'\t'*}" "${LOSS[@]}")"
		assert_failure
		assert_output ""
	done
	# The same job and step names, with the text in the message.
	run infra_match_signature $'Handle connection reset\tconnection reset\tconnection reset' \
		"$(_job "Handle connection reset" "${LOSS[@]}")"
	assert_success
}

@test "infra signatures: a same-name job without a steps array fails closed" {
	local shapeless jobs
	for shapeless in '{"id":8,"name":"build","conclusion":"failure"}' \
		'{"id":8,"name":"build","conclusion":"failure","steps":null}' \
		'{"id":8,"name":"build","conclusion":"failure","steps":"none"}'; do
		jobs="$(printf '%s\n' "$(_job build "${LOSS[@]}")" "$shapeless")"
		run infra_match_signature "$(_log build "lost communication with the server")" "$jobs"
		assert_failure
		assert_output ""
	done
}

@test "infra signatures: one malformed job makes the whole listing inconclusive" {
	local valid bad jobs
	valid="$(_job build)"
	for bad in '{"id":8,"name":"build","conclusion":"failure","steps":[1]}' \
		'{"id":8,"name":"build","conclusion":"failure","steps":[null]}' \
		'{"id":8,"name":"other","conclusion":"failure","steps":["Run tests"]}' \
		'{"id":8,"conclusion":"failure","steps":[]}' \
		'1'; do
		# Either order: the valid job's row must never be read on its own.
		for jobs in "${bad}"$'\n'"${valid}" "${valid}"$'\n'"${bad}"; do
			run infra_match_signature "$(_log build "lost communication with the server")" "$jobs"
			assert_failure 2
			assert_output ""
		done
	done
	# The valid job alone does match, so the sibling is what decided above.
	run infra_match_signature "$(_log build "lost communication with the server")" "$valid"
	assert_success
}

@test "infra signatures: a failed step with an empty name is still a failed step" {
	local job
	job="$(_job build "Set up job=success" "=failure")"
	run infra_match_signature "$(_log build "lost communication with the server")" "$job"
	assert_failure
	assert_output ""
	export INFRA_SIGNATURES="registry flake"
	run infra_match_signature "$(_log build "a registry flake")" "$job"
	assert_failure
}

@test "infra signatures: a whitespace-only caller signature is ignored" {
	local signatures
	for signatures in "   " $'Run tests\t   '; do
		export INFRA_SIGNATURES="$signatures"
		# Three spaces in the message, so a kept entry would match either shape.
		run infra_mentioned_signature "$(_log build "a   gap")"
		assert_failure
		run infra_match_signature "$(_log build "a   gap")" "$(_job build "${LOSS[@]}")"
		assert_failure
		run infra_match_signature "$(_log build "a   gap")" "$(_job build "${FAILED[@]}")"
		assert_failure
	done
}

@test "infra signatures: every signing step name is one lgtm-ci uses" {
	local name
	while IFS= read -r name; do
		run grep -rqE -- "- name: ${name}\$" "${PROJECT_ROOT}/.github/workflows" "${PROJECT_ROOT}/.github/actions"
		assert_success
	done <<<"$INFRA_SIGNING_STEPS"
}

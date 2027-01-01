#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Unit tests for scripts/ci/bootstrap/refuse-untrusted-deploy-trigger.sh (#1739)
#
# The source of the generated "Refuse an untrusted deploy trigger" step in
# reusable-deploy-site-with-reports.yml. tests/bats/integration/test_bundle_workflow_artifacts.bats
# runs the inline copy on the event fixtures, and sync_inline_blocks.py --check
# keeps it equal to this body.

load "../../../helpers/common"

SCRIPT="${PROJECT_ROOT}/scripts/ci/bootstrap/refuse-untrusted-deploy-trigger.sh"
REPO="example-org/site"
REPO_ID="1296269"
FORK="example-fork/site"
FORK_ID="2700159"
HEAD="2222222222222222222222222222222222222222"
OTHER="3333333333333333333333333333333333333333"

# _direct EVENT [COMMIT_SHA]: a run of the caller's own workflow, no payload.
_direct() {
	run env -i PATH="$PATH" EVENT_NAME="$1" REPOSITORY="$REPO" REPOSITORY_ID="$REPO_ID" \
		COMMIT_SHA="${2:-}" bash "$SCRIPT"
}

# _workflow_run HEAD_REPOSITORY HEAD_REPOSITORY_ID RUN_EVENT RUN_HEAD_SHA [COMMIT_SHA]
_workflow_run() {
	run env -i PATH="$PATH" EVENT_NAME=workflow_run REPOSITORY="$REPO" REPOSITORY_ID="$REPO_ID" \
		RUN_HEAD_REPOSITORY="$1" RUN_HEAD_REPOSITORY_ID="$2" RUN_EVENT="$3" \
		RUN_HEAD_SHA="$4" COMMIT_SHA="${5:-}" bash "$SCRIPT"
}

# A refusal is one ::error line and nothing else.
_assert_refused() {
	assert_failure 1
	[ "${#lines[@]}" -eq 1 ]
	assert_output --partial "::error title=deploy trigger refused::"
	assert_output --partial "$1"
}

@test "deploy trigger: push, workflow_dispatch and schedule are accepted" {
	local event
	for event in push workflow_dispatch schedule; do
		_direct "$event"
		assert_success
		assert_output "deploy trigger accepted: ${event} in ${REPO}"
	done
}

@test "deploy trigger: a direct event keeps the caller's own commit-sha, whatever it is" {
	local commit
	for commit in "$OTHER" main v1.2.3; do
		_direct workflow_dispatch "$commit"
		assert_success
		assert_output "deploy trigger accepted: workflow_dispatch in ${REPO}"
	done
}

@test "deploy trigger: a direct event needs no repository id" {
	run env -i PATH="$PATH" EVENT_NAME=push REPOSITORY="$REPO" bash "$SCRIPT"
	assert_success
}

@test "deploy trigger: workflow_run from this repository is accepted for each allowed event" {
	local event
	for event in push workflow_dispatch schedule; do
		_workflow_run "$REPO" "$REPO_ID" "$event" "$HEAD" "$HEAD"
		assert_success
		assert_output "deploy trigger accepted: workflow_run in ${REPO} (triggering run: ${event}, head commit ${HEAD})"
	done
}

@test "deploy trigger: workflow_run without commit-sha is accepted" {
	_workflow_run "$REPO" "$REPO_ID" push "$HEAD"
	assert_success
}

@test "deploy trigger: workflow_run accepts a SHA-256 head commit" {
	local long="${HEAD}${HEAD:0:24}"
	_workflow_run "$REPO" "$REPO_ID" push "$long" "$long"
	assert_success
}

@test "deploy trigger: events off the allow-list are refused" {
	local event
	for event in pull_request pull_request_target release issue_comment merge_group \
		repository_dispatch workflow_call PUSH "push " ""; do
		_direct "$event"
		_assert_refused "is not one this workflow deploys for"
	done
}

@test "deploy trigger: a fork is refused even with the same branch name and an allowed event" {
	local event
	for event in pull_request push workflow_dispatch; do
		_workflow_run "$FORK" "$FORK_ID" "$event" "$OTHER" "$OTHER"
		_assert_refused "head repository '${FORK}' (id '${FORK_ID}') is not this repository '${REPO}'"
	done
}

@test "deploy trigger: the name and the id of the head repository must both match" {
	_workflow_run "$REPO" "$FORK_ID" push "$HEAD" "$HEAD"
	_assert_refused "is not this repository"
	_workflow_run "$FORK" "$REPO_ID" push "$HEAD" "$HEAD"
	_assert_refused "is not this repository"
	# A different spelling of the same name is another name to this check.
	_workflow_run "Example-Org/site" "$REPO_ID" push "$HEAD" "$HEAD"
	_assert_refused "is not this repository"
}

@test "deploy trigger: a missing or malformed head repository is refused" {
	local name
	for name in "" site "/site" "example-org/" "example-org/site/extra" "example org/site" \
		"-org/site" "example-org/si te"; do
		_workflow_run "$name" "$REPO_ID" push "$HEAD" "$HEAD"
		_assert_refused "names no usable head repository"
	done
	local id
	for id in "" 0 01 abc "12 34" -5 1.5 12345678901234567890; do
		_workflow_run "$REPO" "$id" push "$HEAD" "$HEAD"
		_assert_refused "names no usable head repository"
	done
}

@test "deploy trigger: a triggering run started by another event is refused" {
	local event
	for event in pull_request pull_request_target workflow_run merge_group release \
		issue_comment Push ""; do
		_workflow_run "$REPO" "$REPO_ID" "$event" "$HEAD" "$HEAD"
		_assert_refused "only a run started by push, workflow_dispatch or schedule is trusted"
	done
}

@test "deploy trigger: a commit-sha that is not the triggering head commit is refused" {
	local commit
	for commit in "$OTHER" main "${HEAD:0:12}" "${HEAD}0" " ${HEAD}"; do
		_workflow_run "$REPO" "$REPO_ID" push "$HEAD" "$commit"
		_assert_refused "is not the triggering run's head commit '${HEAD}'"
	done
}

@test "deploy trigger: a missing or malformed head commit is refused" {
	local sha
	for sha in "" main "${HEAD:0:39}" "${HEAD}0" "${HEAD/2/g}"; do
		_workflow_run "$REPO" "$REPO_ID" push "$sha" ""
		_assert_refused "head commit"
		assert_output --partial "is missing or malformed"
	done
}

@test "deploy trigger: this repository's own identity must be present and well formed" {
	run env -i PATH="$PATH" EVENT_NAME=push REPOSITORY="" bash "$SCRIPT"
	_assert_refused "this repository's name '' is missing or malformed"
	run env -i PATH="$PATH" EVENT_NAME=push REPOSITORY="site" bash "$SCRIPT"
	_assert_refused "this repository's name 'site' is missing or malformed"
	local id
	for id in "" abc 0; do
		run env -i PATH="$PATH" EVENT_NAME=workflow_run REPOSITORY="$REPO" REPOSITORY_ID="$id" \
			RUN_HEAD_REPOSITORY="$REPO" RUN_HEAD_REPOSITORY_ID="$REPO_ID" RUN_EVENT=push \
			RUN_HEAD_SHA="$HEAD" bash "$SCRIPT"
		_assert_refused "this repository's id '${id}' is missing or malformed"
	done
}

@test "deploy trigger: no variable set at all is refused" {
	run env -i PATH="$PATH" bash "$SCRIPT"
	_assert_refused "is missing or malformed"
}

@test "deploy trigger: a payload value cannot add a line or a workflow command" {
	local forged=$'site\n::warning title=forged::x\r::add-mask::y'
	_workflow_run "$forged" "$REPO_ID" push "$HEAD" "$HEAD"
	_assert_refused "name 'site???warning?title?forged??x???add-mask??y'"
	_workflow_run "$REPO" "$REPO_ID" "$forged" "$HEAD" "$HEAD"
	_assert_refused "event 'site???warning?title?forged??x???add-mask??y'"
	_workflow_run "$REPO" "$REPO_ID" push "$HEAD" "$forged"
	_assert_refused "commit-sha 'site???warning?title?forged??x???add-mask??y'"
	_direct "$forged"
	_assert_refused "the event 'site???warning?title?forged??x???add-mask??y'"
}

@test "deploy trigger: a long payload value is cut to 100 bytes in the message" {
	local long
	long="$(printf 'a%.0s' {1..300})"
	_direct "$long"
	_assert_refused "the event '$(printf 'a%.0s' {1..100})' is not"
	refute_output --partial "$(printf 'a%.0s' {1..101})"
}

@test "deploy trigger: nothing is written to the runner's command files" {
	local file
	for file in GITHUB_OUTPUT GITHUB_ENV GITHUB_PATH GITHUB_STEP_SUMMARY; do
		: >"${BATS_TEST_TMPDIR}/${file}"
	done
	local scenario
	for scenario in push pull_request; do
		run env -i PATH="$PATH" EVENT_NAME="$scenario" REPOSITORY="$REPO" \
			GITHUB_OUTPUT="${BATS_TEST_TMPDIR}/GITHUB_OUTPUT" \
			GITHUB_ENV="${BATS_TEST_TMPDIR}/GITHUB_ENV" \
			GITHUB_PATH="${BATS_TEST_TMPDIR}/GITHUB_PATH" \
			GITHUB_STEP_SUMMARY="${BATS_TEST_TMPDIR}/GITHUB_STEP_SUMMARY" bash "$SCRIPT"
		for file in GITHUB_OUTPUT GITHUB_ENV GITHUB_PATH GITHUB_STEP_SUMMARY; do
			[ ! -s "${BATS_TEST_TMPDIR}/${file}" ]
		done
	done
}

@test "deploy trigger: the body avoids bash 4 only syntax (macOS runners ship bash 3.2)" {
	local body
	body="$(awk '/# lgtm-ci-inline:begin /{on=1; next} /# lgtm-ci-inline:end /{on=0} on' "$SCRIPT")"
	[ -n "$body" ]
	run grep -nE 'declare -A|\$\{[A-Za-z_]+(,,|\^\^|,|\^)\}|mapfile|readarray' <<<"$body"
	assert_failure
}

@test "deploy trigger: an event of the deploy job's own list is accepted, alone or before a workflow_run" {
	export MORE_EVENTS="release create"
	local event
	for event in release create push; do
		run env -i PATH="$PATH" MORE_EVENTS="$MORE_EVENTS" EVENT_NAME="$event" \
			REPOSITORY="$REPO" bash "$SCRIPT"
		assert_success
		run env -i PATH="$PATH" MORE_EVENTS="$MORE_EVENTS" EVENT_NAME=workflow_run \
			REPOSITORY="$REPO" REPOSITORY_ID="$REPO_ID" RUN_HEAD_REPOSITORY="$REPO" \
			RUN_HEAD_REPOSITORY_ID="$REPO_ID" RUN_EVENT="$event" RUN_HEAD_SHA="$HEAD" bash "$SCRIPT"
		assert_success
	done
	for event in pull_request deployment "release create" "" "create "; do
		run env -i PATH="$PATH" MORE_EVENTS="$MORE_EVENTS" EVENT_NAME="$event" \
			REPOSITORY="$REPO" bash "$SCRIPT"
		_assert_refused "it accepts push, workflow_dispatch, schedule, release, create, and workflow_run"
	done
}

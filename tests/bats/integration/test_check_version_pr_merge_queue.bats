#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Tests for scripts/ci/release/check-version-pr-merge-queue.sh (#528)

load "../../helpers/common"
load "../../helpers/mocks"
load "../../helpers/github_env"

setup() {
	setup_temp_dir
	save_path
	setup_github_env
	export LIB_DIR
	export BATS_TEST_TMPDIR
	export PROJECT_ROOT
	export GH_TOKEN="fake-token"
	export REPO="lgtm-hq/lgtm-ci"
	export GITHUB_REPOSITORY="lgtm-hq/lgtm-ci"
}

teardown() {
	restore_path
	teardown_github_env
	teardown_temp_dir
}

run_mq_check() {
	run bash -c "
		export GITHUB_OUTPUT='$GITHUB_OUTPUT'
		export GH_TOKEN='${GH_TOKEN}'
		export REPO='${REPO}'
		export PR_NUMBER='${PR_NUMBER:-}'
		export BRANCH='${BRANCH:-}'
		export PATH='$PATH'
		'$PROJECT_ROOT/scripts/ci/release/check-version-pr-merge-queue.sh' 2>&1
	"
}

@test "check-version-pr-merge-queue: queued PR emits skip signal" {
	export PR_NUMBER="42"
	mock_command_multi "gh" '
		*graphql*) printf "%s\n" "{\"data\":{\"repository\":{\"pullRequest\":{\"number\":42,\"mergeQueueEntry\":{\"position\":1,\"state\":\"QUEUED\"}}}}}";;
		*) exit 1;;
	'

	run_mq_check
	assert_success
	assert_line --partial "queued=true"
	assert_line --partial "skip-branch-update=true"
	assert_line --partial "reason=queued"
	assert_line --partial "pr-number=42"
}

@test "check-version-pr-merge-queue: not-queued PR proceeds" {
	export PR_NUMBER="42"
	mock_command_multi "gh" '
		*graphql*) printf "%s\n" "{\"data\":{\"repository\":{\"pullRequest\":{\"number\":42,\"mergeQueueEntry\":null}}}}";;
		*) exit 1;;
	'

	run_mq_check
	assert_success
	assert_line --partial "queued=false"
	assert_line --partial "skip-branch-update=false"
	assert_line --partial "reason=not-queued"
}

@test "check-version-pr-merge-queue: API error skips update" {
	export PR_NUMBER="42"
	mock_command_multi "gh" '
		*graphql*) exit 1;;
		*) exit 1;;
	'

	run_mq_check
	assert_success
	assert_line --partial "queued=unknown"
	assert_line --partial "skip-branch-update=true"
	assert_line --partial "reason=api-error"
}

@test "check-version-pr-merge-queue: no PR found proceeds" {
	unset PR_NUMBER || true
	export BRANCH="release/v1.2.3"
	mock_command_multi "gh" '
		*pr*list*) printf "%s\n" "";;
		*) exit 1;;
	'

	run_mq_check
	assert_success
	assert_line --partial "queued=false"
	assert_line --partial "skip-branch-update=false"
	assert_line --partial "reason=no-pr"
}

# =============================================================================
# #910 fix round 1 (Sol 8, Opus S2): strict mode for the version-PR workflow
# =============================================================================

queue_reply() {
	mock_command_multi "gh" "
		*graphql*) printf '%s\n' '$1';;
		*) exit 1;;
	"
}

@test "strict: an API error with REQUIRE_READABLE fails red, never a green skip" {
	export PR_NUMBER="42" REQUIRE_READABLE="true"
	mock_command_multi "gh" '
		*graphql*) exit 1;;
		*) exit 1;;
	'
	run_mq_check
	assert_failure
	assert_output --partial "::error title=merge queue unreadable::"
	assert_equal "$(get_github_output failure-reason)" "merge-queue-unreadable"
}

@test "strict: a GraphQL error body with REQUIRE_READABLE fails red" {
	export PR_NUMBER="42" REQUIRE_READABLE="true"
	queue_reply '{"errors":[{"message":"boom"}]}'
	run_mq_check
	assert_failure
	assert_output --partial "::error title=merge queue unreadable::"
}

@test "strict: a queued stale PR with REFUSE_QUEUED fails red" {
	export PR_NUMBER="42" REQUIRE_READABLE="true" REFUSE_QUEUED="true"
	queue_reply '{"data":{"repository":{"pullRequest":{"number":42,"mergeQueueEntry":{"position":1,"state":"QUEUED"}}}}}'
	run_mq_check
	assert_failure
	assert_output --partial "::error title=stale version PR queued::version PR #42"
}

@test "strict: a queued unchanged PR (REFUSE_QUEUED=false) is a green no-op naming it" {
	export PR_NUMBER="42" REQUIRE_READABLE="true" REFUSE_QUEUED="false"
	queue_reply '{"data":{"repository":{"pullRequest":{"number":42,"mergeQueueEntry":{"position":1,"state":"QUEUED"}}}}}'
	run_mq_check
	assert_success
	assert_line --partial "queued=true"
	assert_line --partial "pr-number=42"
}

@test "strict: a missing token with REQUIRE_READABLE fails red" {
	export PR_NUMBER="42" REQUIRE_READABLE="true" GH_TOKEN=""
	run bash -c "
		export GITHUB_OUTPUT='$GITHUB_OUTPUT' PR_NUMBER=42 REQUIRE_READABLE=true REPO='$REPO'
		unset GH_TOKEN GITHUB_TOKEN
		'$PROJECT_ROOT/scripts/ci/release/check-version-pr-merge-queue.sh' 2>&1
	"
	assert_failure
	assert_output --partial "::error title=merge queue unreadable::"
}

# =============================================================================
# #910 fix round 2 (Sol A): strict mode parses the reply fail-closed
# =============================================================================

strict_reply() {
	# $1 = stdout, $2 = exit code
	printf '%s\n' "$1" >"${BATS_TEST_TMPDIR}/gql.out"
	mock_command_multi "gh" "
		*graphql*) cat '${BATS_TEST_TMPDIR}/gql.out'; exit ${2:-0};;
		*) exit 1;;
	"
}

@test "fix round 2 (Sol A): strict mode rejects malformed, missing-field, wrong-type and failed replies" {
	export PR_NUMBER="42" REQUIRE_READABLE="true" REFUSE_QUEUED="true"
	local reply
	for reply in 'nonsense' '{}' '{"data":{"repository":{"pullRequest":null}}}' \
		'{"data":{"repository":null}}' \
		'{"data":{"repository":{"pullRequest":{"number":42}}}}' \
		'{"data":{"repository":{"pullRequest":{"number":42,"mergeQueueEntry":"x"}}}}' \
		'{"data":{"repository":{"pullRequest":{"number":43,"mergeQueueEntry":null}}}}' \
		'{"data":{"repository":{"pullRequest":{"number":42,"mergeQueueEntry":null}}}} {"data":{}}' \
		'{"errors":[],"data":{"repository":{"pullRequest":{"number":42,"mergeQueueEntry":null}}},"x":1} trailing'; do
		strict_reply "$reply" 0
		run_mq_check
		assert_failure
		assert_output --partial "::error title=merge queue unreadable::"
		refute_output --partial "reason=not-queued"
	done
}

@test "fix round 2 (Sol A): strict mode rejects a valid reply when gh exits non-zero" {
	export PR_NUMBER="42" REQUIRE_READABLE="true" REFUSE_QUEUED="true"
	strict_reply '{"data":{"repository":{"pullRequest":{"number":42,"mergeQueueEntry":null}}}}' 1
	run_mq_check
	assert_failure
	assert_output --partial "::error title=merge queue unreadable::"
}

@test "fix round 2 (Sol A): strict mode accepts a well-formed not-queued reply" {
	export PR_NUMBER="42" REQUIRE_READABLE="true" REFUSE_QUEUED="true"
	strict_reply '{"data":{"repository":{"pullRequest":{"number":42,"mergeQueueEntry":null}}}}' 0
	run_mq_check
	assert_success
	assert_line --partial "reason=not-queued"
}

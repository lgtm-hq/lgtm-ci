#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Contract tests for lgtm-ci semantic-pr-title caller workflow

load "../../helpers/common"

WORKFLOW="${PROJECT_ROOT}/.github/workflows/semantic-pr-title.yml"

@test "semantic-pr-title: calls local reusable workflow" {
	run grep -F 'uses: ./.github/workflows/reusable-semantic-pr-title.yml' "$WORKFLOW"
	assert_success
}

@test "semantic-pr-title: grants pull-requests write for failure comments" {
	run grep -E '^[[:space:]]+pull-requests: write$' "$WORKFLOW"
	assert_success
}

@test "semantic-pr-title: lets the reusable resolve its own tooling (#995)" {
	# A local reusable call resolves job.workflow_sha to this commit; passing
	# tooling-ref would only trigger the deprecation warning.
	run grep -F 'tooling-ref:' "$WORKFLOW"
	assert_failure
}

@test "semantic-pr-title: runs the reusable's default egress preset, so its own check exercises it" {
	run grep -E '^[[:space:]]*egress-preset:' "$WORKFLOW"
	assert_failure
}

@test "semantic-pr-title: declares no concurrency group that could cancel runs" {
	# A bot push followed by a PR body edit fires synchronize then edited. The
	# per-PR group with cancel-in-progress cancelled the synchronize run and
	# left a cancelled check on the head commit; cancel-in-progress: false
	# would still cancel a superseded pending run.
	run grep -E '^[[:space:]]*concurrency:' "$WORKFLOW"
	assert_failure 1
}

@test "semantic-pr-title: still runs on every title-affecting event" {
	local event
	for event in opened edited synchronize reopened ready_for_review; do
		run grep -E "^[[:space:]]+types:[[:space:]]*\\[.*\\b${event}\\b.*\\]" "$WORKFLOW"
		assert_success
	done
	run grep -E '^[[:space:]]+merge_group:' "$WORKFLOW"
	assert_success
}

@test "semantic-pr-title: leaves max-length unset so overlapping runs agree" {
	# The length step reads the title from the event payload; only the
	# semantic step re-reads the current title. Without a concurrency group a
	# stale run could post a length failure for an already-fixed title.
	run grep -F 'max-length:' "$WORKFLOW"
	assert_failure 1
}

@test "semantic-pr-title: self-tests the tooling token with the job token (#1451)" {
	run grep -F 'LGTM_CI_TOOLING_TOKEN: ${{ github.token }}' "$WORKFLOW"
	assert_success
}

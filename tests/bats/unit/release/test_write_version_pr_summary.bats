#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Unit tests for scripts/ci/release/write-version-pr-summary.sh

load "../../../helpers/common"
load "../../../helpers/github_env"

SCRIPT="${PROJECT_ROOT}/scripts/ci/release/write-version-pr-summary.sh"

setup() {
	setup_temp_dir
	setup_github_env
}

teardown() {
	teardown_github_env
	teardown_temp_dir
}

@test "write-version-pr-summary.sh: skips when last commit is a release" {
	run env IS_RELEASE=true bash "$SCRIPT"
	assert_success
	run cat "$GITHUB_STEP_SUMMARY"
	assert_output --partial "## Version PR Summary"
	assert_output --partial "Skipped: last commit is a release commit"
}

@test "write-version-pr-summary.sh: skips when version PR already exists" {
	run env IS_RELEASE=false PR_EXISTS=true bash "$SCRIPT"
	assert_success
	run cat "$GITHUB_STEP_SUMMARY"
	assert_output --partial "Skipped: version PR already exists"
}

@test "write-version-pr-summary.sh: skips when no releasable commits" {
	run env IS_RELEASE=false PR_EXISTS=false RELEASE_NEEDED=false bash "$SCRIPT"
	assert_success
	run cat "$GITHUB_STEP_SUMMARY"
	assert_output --partial "Skipped: no releasable commits found"
}

@test "write-version-pr-summary.sh: writes created PR details" {
	run env \
		IS_RELEASE=false \
		PR_EXISTS=false \
		RELEASE_NEEDED=true \
		NEXT_VERSION=1.4.0 \
		BUMP_TYPE=minor \
		PR_URL=https://github.com/org/repo/pull/99 \
		PR_OP=created \
		ECOSYSTEMS=python,npm \
		bash "$SCRIPT"
	assert_success
	run cat "$GITHUB_STEP_SUMMARY"
	assert_output --partial "**Version:** 1.4.0"
	assert_output --partial "**Bump type:** minor"
	assert_output --partial "**PR:** https://github.com/org/repo/pull/99"
	assert_output --partial "**Operation:** created"
	assert_output --partial "**Ecosystems:** python,npm"
}

# =============================================================================
# #910 release-state checks. Golden: with the checks passing (publish, ready)
# the summary is byte-identical to the summary before #910.
# =============================================================================

PASSING_CHECKS=(REVALIDATE_STEP=success PUBLISH_OUTCOME=publish VERIFY_STEP=success VERIFY_RESULT=ready)

@test "golden #910: created PR with passing checks is byte-identical to before" {
	run env "${PASSING_CHECKS[@]}" IS_RELEASE=false PR_EXISTS=false RELEASE_NEEDED=true \
		NEXT_VERSION=1.4.0 BUMP_TYPE=minor PR_URL=https://github.com/org/repo/pull/99 \
		PR_OP=created ECOSYSTEMS=python,npm bash "$SCRIPT"
	assert_success
	printf '%s\n' "## Version PR Summary" "" "- **Version:** 1.4.0" "- **Bump type:** minor" \
		"- **PR:** https://github.com/org/repo/pull/99" "- **Operation:** created" \
		"- **Ecosystems:** python,npm" >"${BATS_TEST_TMPDIR}/golden"
	run cmp "${BATS_TEST_TMPDIR}/golden" "$GITHUB_STEP_SUMMARY"
	assert_success
}

@test "golden #910: each skip path is byte-identical to before" {
	local args
	for args in "IS_RELEASE=true" "PR_EXISTS=true" "RELEASE_NEEDED=false"; do
		: >"$GITHUB_STEP_SUMMARY"
		# shellcheck disable=SC2086 # one VAR=value word per case
		env "${PASSING_CHECKS[@]}" $args bash "$SCRIPT"
		case "$args" in
		IS_RELEASE=true) line="Skipped: last commit is a release commit (loop prevention)" ;;
		PR_EXISTS=true) line="Skipped: version PR already exists" ;;
		*) line="Skipped: no releasable commits found" ;;
		esac
		printf '%s\n' "## Version PR Summary" "" "$line" >"${BATS_TEST_TMPDIR}/golden"
		run cmp "${BATS_TEST_TMPDIR}/golden" "$GITHUB_STEP_SUMMARY"
		assert_success
	done
}

@test "case 14 summary: already tagged before publishing states the reason" {
	run env IS_RELEASE=false PR_EXISTS=false RELEASE_NEEDED=true NEXT_VERSION=1.4.0 \
		PUBLISH_OUTCOME=already-tagged bash "$SCRIPT"
	assert_success
	run cat "$GITHUB_STEP_SUMMARY"
	assert_output --partial "Skipped: version 1.4.0 was tagged on a commit that contains this run's base"
	refute_output --partial "**PR:**"
}

@test "case 15 summary: already released before publishing states the reason" {
	run env IS_RELEASE=false PR_EXISTS=false RELEASE_NEEDED=true NEXT_VERSION=1.4.0 \
		PUBLISH_OUTCOME=already-released bash "$SCRIPT"
	assert_success
	run cat "$GITHUB_STEP_SUMMARY"
	assert_output --partial "Skipped: the release commit for 1.4.0 landed on the default branch"
}

@test "case 16 summary: unchanged own PR is named" {
	run env IS_RELEASE=false PR_EXISTS=false RELEASE_NEEDED=true NEXT_VERSION=1.4.0 \
		BUMP_TYPE=minor PUBLISH_OUTCOME=unchanged PR_NUMBER=42 VERIFY_STEP=success \
		VERIFY_RESULT=ready bash "$SCRIPT"
	assert_success
	run cat "$GITHUB_STEP_SUMMARY"
	assert_output --partial "- **PR:** #42"
	assert_output --partial "- **Operation:** unchanged"
}

@test "case 32 summary: a failed post-publication check is not reported as plain 'created'" {
	run env IS_RELEASE=false PR_EXISTS=false RELEASE_NEEDED=true NEXT_VERSION=1.4.0 \
		BUMP_TYPE=minor PR_URL=https://github.com/org/repo/pull/99 PR_OP=created \
		PUBLISH_OUTCOME=publish VERIFY_STEP=failure bash "$SCRIPT"
	assert_success
	run cat "$GITHUB_STEP_SUMMARY"
	assert_output --partial "- **Operation:** created, then the post-publication check FAILED: not handed to review or auto-merge"
	refute_line "- **Operation:** created"
}

@test "case 21 summary: a failed pre-publication check says nothing was published" {
	run env IS_RELEASE=false PR_EXISTS=false RELEASE_NEEDED=true NEXT_VERSION=1.4.0 \
		BUMP_TYPE=minor REVALIDATE_STEP=failure bash "$SCRIPT"
	assert_success
	run cat "$GITHUB_STEP_SUMMARY"
	assert_output --partial "- **PR:** not created"
	assert_output --partial "- **Pre-publication check:** FAILED (see the error of the step): nothing was published"
}

@test "fix round 1 (Opus S1): a red early step never reads as 'no releasable commits'" {
	run env EARLY_FAILURE=true FAILURE_REASON=default-branch-missing bash "$SCRIPT"
	assert_success
	run cat "$GITHUB_STEP_SUMMARY"
	assert_output --partial "FAILED before publishing: default-branch-missing."
	refute_output --partial "Skipped:"
}

@test "fix round 1 (Opus S1): a failed PR check is named, not 'PR: not created'" {
	run env EARLY_FAILURE=true FAILURE_REASON=pull-request-lookup-failed RELEASE_NEEDED=true \
		NEXT_VERSION=1.4.0 bash "$SCRIPT"
	assert_success
	run cat "$GITHUB_STEP_SUMMARY"
	assert_output --partial "FAILED before publishing: pull-request-lookup-failed."
	refute_output --partial "**PR:**"
}

@test "fix round 1 (decision 7): the revalidation reason is printed" {
	run env RELEASE_NEEDED=true NEXT_VERSION=1.4.0 BUMP_TYPE=minor REVALIDATE_STEP=failure \
		FAILURE_REASON=default-branch-moved bash "$SCRIPT"
	assert_success
	run cat "$GITHUB_STEP_SUMMARY"
	assert_output --partial "- **Pre-publication check:** FAILED (default-branch-moved): nothing was published"
}

@test "fix round 1 (decision 6): a queued unchanged PR is reported as a no-op" {
	run env RELEASE_NEEDED=true NEXT_VERSION=1.4.0 BUMP_TYPE=minor PUBLISH_OUTCOME=unchanged \
		PR_NUMBER=42 QUEUED=true bash "$SCRIPT"
	assert_success
	run cat "$GITHUB_STEP_SUMMARY"
	assert_output --partial "- **PR:** #42"
	assert_output --partial "- **Merge queue:** the PR is queued and already holds these changes; nothing to do"
}

@test "golden #910 fix round 1: with EARLY_FAILURE=false and QUEUED=false the created path is unchanged" {
	run env EARLY_FAILURE=false QUEUED=false FAILURE_REASON= "${PASSING_CHECKS[@]}" IS_RELEASE=false \
		PR_EXISTS=false RELEASE_NEEDED=true NEXT_VERSION=1.4.0 BUMP_TYPE=minor \
		PR_URL=https://github.com/org/repo/pull/99 PR_OP=created ECOSYSTEMS=python,npm bash "$SCRIPT"
	assert_success
	printf '%s\n' "## Version PR Summary" "" "- **Version:** 1.4.0" "- **Bump type:** minor" \
		"- **PR:** https://github.com/org/repo/pull/99" "- **Operation:** created" \
		"- **Ecosystems:** python,npm" >"${BATS_TEST_TMPDIR}/golden"
	run cmp "${BATS_TEST_TMPDIR}/golden" "$GITHUB_STEP_SUMMARY"
	assert_success
}

@test "cases 27 and 28 summary: closing a shipped PR is reported" {
	run env IS_RELEASE=false PR_EXISTS=false RELEASE_NEEDED=true NEXT_VERSION=1.4.0 \
		PR_OP=created VERIFY_STEP=success VERIFY_RESULT=closed-tagged bash "$SCRIPT"
	assert_success
	run cat "$GITHUB_STEP_SUMMARY"
	assert_output --partial "closed the PR: the version was tagged meanwhile"
}

# =============================================================================
# #1870: release window and superseded PR
# =============================================================================

@test "#1870 summary: a run outside the release window says so and names the next step" {
	run env WINDOW_STEP=success WINDOW_PROCEED=false WINDOW_REASON=outside-window bash "$SCRIPT"
	assert_success
	run cat "$GITHUB_STEP_SUMMARY"
	assert_output --partial "Skipped: outside the release window and no version PR is open"
	assert_output --partial "authorized urgent dispatch"
	refute_output --partial "no releasable commits"
}

@test "#1870 summary: the push that lands a release commit reports loop prevention, not the window" {
	# Both hold on that run: the merged version PR is closed, so the window
	# step finds no open PR, and the guard finds the release commit.
	run env WINDOW_STEP=success WINDOW_PROCEED=false WINDOW_REASON=outside-window IS_RELEASE=true bash "$SCRIPT"
	assert_success
	run cat "$GITHUB_STEP_SUMMARY"
	assert_output --partial "Skipped: last commit is a release commit (loop prevention)"
	refute_output --partial "outside the release window"
}

@test "#1870 summary: a refused urgent release is FAILED, never a skip" {
	run env WINDOW_STEP=failure WINDOW_FAILURE_REASON=urgent-release-not-authorized bash "$SCRIPT"
	assert_success
	run cat "$GITHUB_STEP_SUMMARY"
	assert_output --partial "FAILED at the release window: urgent-release-not-authorized"
	assert_output --partial "Nothing was published or changed"
	refute_output --partial "Skipped"
}

@test "#1870 summary: an empty scheduled window reads as no releasable commits" {
	run env WINDOW_STEP=success WINDOW_PROCEED=true WINDOW_REASON=scheduled IS_RELEASE=false \
		RELEASE_NEEDED=false bash "$SCRIPT"
	assert_success
	run cat "$GITHUB_STEP_SUMMARY"
	assert_output --partial "Skipped: no releasable commits found"
}

@test "#1870 summary: a published run names the window reason and the retired PR" {
	run env WINDOW_STEP=success WINDOW_PROCEED=true WINDOW_REASON=urgent IS_RELEASE=false \
		RELEASE_NEEDED=true NEXT_VERSION=1.1.0 BUMP_TYPE=minor PR_OP=created \
		PR_URL=https://github.com/org/repo/pull/43 SUPERSEDED_PR=41 SUPERSEDED_VERSION=1.0.1 bash "$SCRIPT"
	assert_success
	run cat "$GITHUB_STEP_SUMMARY"
	assert_output --partial "- **Release window:** bypassed by an authorized urgent dispatch"
	assert_output --partial "- **Superseded:** retired #41 for 1.0.1 (auto-merge off, closed) before publishing"
	assert_output --partial "- **Version:** 1.1.0"
}

@test "#1870 summary: an open candidate kept current outside the window is reported" {
	run env WINDOW_STEP=success WINDOW_PROCEED=true WINDOW_REASON=open-candidate IS_RELEASE=false \
		RELEASE_NEEDED=true NEXT_VERSION=1.1.0 BUMP_TYPE=minor PR_OP=updated bash "$SCRIPT"
	assert_success
	run cat "$GITHUB_STEP_SUMMARY"
	assert_output --partial "- **Release window:** outside the window; the open version PR was kept current"
}

@test "#1870 summary golden: empty window and supersede values leave the created path byte for byte" {
	run env WINDOW_STEP= WINDOW_PROCEED= WINDOW_REASON= WINDOW_FAILURE_REASON= SUPERSEDED_PR= \
		SUPERSEDED_VERSION= IS_RELEASE=false PR_EXISTS=false RELEASE_NEEDED=true NEXT_VERSION=1.4.0 \
		BUMP_TYPE=minor PR_URL=https://github.com/org/repo/pull/99 PR_OP=created ECOSYSTEMS=python,npm \
		bash "$SCRIPT"
	assert_success
	printf '%s\n' "## Version PR Summary" "" "- **Version:** 1.4.0" "- **Bump type:** minor" \
		"- **PR:** https://github.com/org/repo/pull/99" "- **Operation:** created" \
		"- **Ecosystems:** python,npm" >"${BATS_TEST_TMPDIR}/golden"
	run cmp "${BATS_TEST_TMPDIR}/golden" "$GITHUB_STEP_SUMMARY"
	assert_success
}

@test "#1870 summary: a failed publication is named with its reason and never reads as created" {
	run env WINDOW_STEP=success WINDOW_PROCEED=true WINDOW_REASON=open-candidate IS_RELEASE=false \
		RELEASE_NEEDED=true NEXT_VERSION=1.1.0 BUMP_TYPE=minor REVALIDATE_STEP=success \
		PUBLISH_OUTCOME=publish PUBLISH_STEP=failure FAILURE_REASON=release-branch-moved bash "$SCRIPT"
	assert_success
	run cat "$GITHUB_STEP_SUMMARY"
	assert_output --partial "- **PR:** not created"
	assert_output --partial "- **Operation:** unknown"
	assert_output --partial "- **Publication:** FAILED (release-branch-moved): a release branch that changed after the check was left as it is"
}

@test "#1870 summary: a release tagged before the hook's changes were applied is a failure before publishing" {
	run env EARLY_FAILURE=true FAILURE_REASON=release-baseline-changed IS_RELEASE=false \
		RELEASE_NEEDED=true NEXT_VERSION=1.1.0 bash "$SCRIPT"
	assert_success
	run cat "$GITHUB_STEP_SUMMARY"
	assert_output --partial "FAILED before publishing: release-baseline-changed."
}

@test "#1870 summary golden: an empty publication outcome leaves the created path byte for byte" {
	run env PUBLISH_STEP= IS_RELEASE=false PR_EXISTS=false RELEASE_NEEDED=true NEXT_VERSION=1.4.0 \
		BUMP_TYPE=minor PR_URL=https://github.com/org/repo/pull/99 PR_OP=created ECOSYSTEMS=python,npm \
		bash "$SCRIPT"
	assert_success
	printf '%s\n' "## Version PR Summary" "" "- **Version:** 1.4.0" "- **Bump type:** minor" \
		"- **PR:** https://github.com/org/repo/pull/99" "- **Operation:** created" \
		"- **Ecosystems:** python,npm" >"${BATS_TEST_TMPDIR}/golden"
	run cmp "${BATS_TEST_TMPDIR}/golden" "$GITHUB_STEP_SUMMARY"
	assert_success
}

@test "#2064 summary links the newer run and explains recovery if it is cancelled" {
	run env PUBLISH_OUTCOME=handover HANDOVER_RUN=12346 bash "$SCRIPT"
	assert_success
	run cat "$GITHUB_STEP_SUMMARY"
	assert_output --partial "a newer run takes over"
	assert_output --partial "/actions/runs/12346"
	assert_output --partial "cancelled"
	refute_output --partial "Skipped"
}

@test "#2064 summary: a run without a calculated version never reads as a skip" {
	# Cancelled, or failed in a way the workflow did not pass on.
	run env IS_RELEASE=false RELEASE_NEEDED= bash "$SCRIPT"
	assert_success
	run cat "$GITHUB_STEP_SUMMARY"
	assert_output --partial "No version was calculated"
	assert_output --partial "Nothing was published"
	refute_output --partial "Skipped"
}

@test "#2064 summary: a handover without a run ID still says what to do" {
	run env -u HANDOVER_RUN -u GITHUB_REPOSITORY PUBLISH_OUTCOME=handover bash "$SCRIPT"
	assert_success
	run cat "$GITHUB_STEP_SUMMARY"
	assert_output --partial "a newer run takes over"
	assert_output --partial "Auto-merge is off"
	refute_output --partial "/actions/runs/"
}

@test "#2064 summary: an untagged release commit is named with a link to recovery" {
	run env RELEASE_NEEDED=true NEXT_VERSION=2.0.0 BUMP_TYPE=major PR_OP=created \
		UNTAGGED_RELEASES="cli/v1.1.0 (0123abc)" bash "$SCRIPT"
	assert_success
	run cat "$GITHUB_STEP_SUMMARY"
	assert_output --partial "- **Release without a tag:** cli/v1.1.0 (0123abc)."
	assert_output --partial "docs/contract/release-state.md#release-commit-without-a-tag"
}

@test "#2064 summary: a release commit that still waits for its tag links to recovery" {
	run env IS_RELEASE=true RELEASE_REASON=release-pending bash "$SCRIPT"
	assert_success
	run cat "$GITHUB_STEP_SUMMARY"
	assert_output --partial "Skipped: last commit is a release commit (loop prevention)"
	assert_output --partial "has no tag yet"
	assert_output --partial "docs/contract/release-state.md#release-commit-without-a-tag"
}

@test "#2064 summary: a run cancelled after the version was computed says so" {
	run env RELEASE_NEEDED=true NEXT_VERSION=2.0.0 BUMP_TYPE=major JOB_STATUS=cancelled bash "$SCRIPT"
	assert_success
	run cat "$GITHUB_STEP_SUMMARY"
	assert_output --partial "- **PR:** not known"
	assert_output --partial "the run was CANCELLED: re-run all jobs"
}

@test "#2064 summary: a run that failed after the version was computed says so" {
	run env RELEASE_NEEDED=true NEXT_VERSION=2.0.0 BUMP_TYPE=major JOB_STATUS=failure bash "$SCRIPT"
	assert_success
	run cat "$GITHUB_STEP_SUMMARY"
	assert_output --partial "- **Run:** FAILED after the version was calculated: see the failed step"

	: >"$GITHUB_STEP_SUMMARY"
	run env RELEASE_NEEDED=true NEXT_VERSION=2.0.0 BUMP_TYPE=major JOB_STATUS=failure PUBLISH_STEP=failure bash "$SCRIPT"
	assert_success
	run cat "$GITHUB_STEP_SUMMARY"
	assert_output --partial "- **Publication:** FAILED"
	refute_output --partial "- **Run:** FAILED"
}

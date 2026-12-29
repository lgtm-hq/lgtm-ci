#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Write version PR step summary
#
# Writes a summary explaining what the version PR workflow did:
# created a PR, skipped (and why), or found no releasable commits.
#
# Environment variables:
#   IS_RELEASE     - Whether the last commit was a release commit
#   PR_EXISTS      - Whether an open version PR already exists
#   RELEASE_NEEDED - Whether releasable commits were found (empty: no version
#                    was calculated)
#   NEXT_VERSION   - The computed next version
#   BUMP_TYPE      - The bump type (major, minor, patch)
#   PR_URL         - URL of the created/updated PR
#   PR_OP          - PR operation (created, updated)
#   ECOSYSTEMS     - Comma-separated list of ecosystems updated

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE:-$0}")" && pwd)"
LIB_DIR="$SCRIPT_DIR/../lib"

# shellcheck source=../lib/github.sh
source "$LIB_DIR/github.sh"
# shellcheck source=../lib/release_state.sh
source "$LIB_DIR/release_state.sh"

: "${IS_RELEASE:=false}"
: "${PR_EXISTS:=false}"
: "${RELEASE_NEEDED:=}"
: "${NEXT_VERSION:=}"
: "${BUMP_TYPE:=}"
: "${PR_URL:=}"
: "${PR_OP:=}"
: "${ECOSYSTEMS:=}"
# Release-state checks (#910). Empty values keep the output above unchanged.
#   HANDOVER_RUN    - ID of the newer run taking over on a branch move
#   REVALIDATE_STEP - outcome of the pre-publication check step
#   PUBLISH_OUTCOME - its outcome output (publish, already-tagged,
#                     already-released, unchanged)
#   PR_NUMBER       - PR the run verified (also for an unchanged PR)
#   VERIFY_STEP     - outcome of the post-publication check step
#   VERIFY_RESULT   - its outcome output (ready, closed-tagged,
#                     closed-released)
#   EARLY_FAILURE   - true when a step before publication failed (base,
#                     checkout, guard, PR check, prepared tree, merge queue)
#   FAILURE_REASON  - machine-readable reason of the failed step, if any
#   QUEUED          - true when the unchanged own PR is in the merge queue
#   JOB_STATUS        - job.status when the summary is written
#   RELEASE_REASON    - release-reason output of the release-commit guard
#   UNTAGGED_RELEASES - release commits without a tag the check step found
: "${HANDOVER_RUN:=}"
: "${JOB_STATUS:=}"
: "${RELEASE_REASON:=}"
: "${UNTAGGED_RELEASES:=}"
: "${REVALIDATE_STEP:=}"
: "${PUBLISH_OUTCOME:=}"
: "${PR_NUMBER:=}"
: "${VERIFY_STEP:=}"
: "${VERIFY_RESULT:=}"
: "${EARLY_FAILURE:=false}"
: "${FAILURE_REASON:=}"
: "${QUEUED:=false}"
# Release window and superseded PR (#1870). Empty values keep the output
# above unchanged.
#   WINDOW_STEP           - outcome of the release-window step
#   WINDOW_PROCEED        - its proceed output (false: outside the window)
#   WINDOW_REASON         - its reason output (scheduled, urgent,
#                           open-candidate, outside-window)
#   WINDOW_FAILURE_REASON - its failure-reason output
#   SUPERSEDED_PR         - obsolete version PR the run retired
#   SUPERSEDED_VERSION    - version that PR carried
#   PUBLISH_STEP          - outcome of the supersede caller's publication
#                           step (publish-version-pr.sh)
: "${WINDOW_STEP:=}"
: "${WINDOW_PROCEED:=}"
: "${WINDOW_REASON:=}"
: "${WINDOW_FAILURE_REASON:=}"
: "${SUPERSEDED_PR:=}"
: "${SUPERSEDED_VERSION:=}"
: "${PUBLISH_STEP:=}"

add_github_summary "## Version PR Summary"
add_github_summary ""

if [[ "$WINDOW_STEP" == "failure" ]]; then
	# A refused urgent release or an unreadable window never reads as a skip.
	add_github_summary "FAILED at the release window: ${WINDOW_FAILURE_REASON:-see the failed step}. Nothing was published or changed."
elif [[ "$EARLY_FAILURE" == "true" ]]; then
	# A red run never reads as a skip.
	add_github_summary "FAILED before publishing: ${FAILURE_REASON:-see the failed step}. Nothing was published; the step's error says what to re-run."
elif [[ "$PUBLISH_OUTCOME" == handover || "$VERIFY_RESULT" == handover ]]; then
	follow="Find it in the Actions tab."
	if [[ -n "$HANDOVER_RUN" && -n "${GITHUB_REPOSITORY:-}" ]]; then
		follow="Follow [run $HANDOVER_RUN](${GITHUB_SERVER_URL:-https://github.com}/${GITHUB_REPOSITORY}/actions/runs/${HANDOVER_RUN})."
	fi
	add_github_summary "The default branch moved, so a newer run takes over. $follow"
	add_github_summary "Auto-merge is off. If that run fails or is cancelled, look for a later run that refreshed the version PR before you re-run all jobs."
elif [[ "$IS_RELEASE" == "true" ]]; then
	# Before the window: the push that lands a release commit is also
	# outside the window, and loop prevention is why it did nothing.
	add_github_summary "Skipped: last commit is a release commit (loop prevention)"
	if [[ "$RELEASE_REASON" == "release-pending" ]]; then
		add_github_summary "That commit has no tag yet. If the tag does not follow, see [how to recover]($RS_UNTAGGED_DOC)."
	fi
elif [[ "$WINDOW_PROCEED" == "false" ]]; then
	add_github_summary "Skipped: outside the release window and no version PR is open. The next scheduled window, or an authorized urgent dispatch, creates it."
elif [[ "$PR_EXISTS" == "true" ]]; then
	add_github_summary "Skipped: version PR already exists"
elif [[ "$RELEASE_NEEDED" == "false" ]]; then
	add_github_summary "Skipped: no releasable commits found"
elif [[ "$RELEASE_NEEDED" != "true" ]]; then
	# Cancelled, or failed before the calculation: never a skip (#2064).
	add_github_summary "No version was calculated: see the failed or cancelled step. Nothing was published. Re-run all jobs."
elif [[ "$PUBLISH_OUTCOME" == "already-tagged" ]]; then
	add_github_summary "Skipped: version $NEXT_VERSION was tagged on a commit that contains this run's base (checked before publishing)"
elif [[ "$PUBLISH_OUTCOME" == "already-released" ]]; then
	add_github_summary "Skipped: the release commit for $NEXT_VERSION landed on the default branch after this run's base and contains it (checked before publishing)"
else
	if [[ "$PUBLISH_OUTCOME" == "unchanged" ]]; then
		PR_URL="${PR_URL:-#${PR_NUMBER}}"
		PR_OP="${PR_OP:-unchanged}"
	fi
	if [[ "$VERIFY_STEP" == "failure" ]]; then
		PR_OP="${PR_OP:-unknown}, then the post-publication check FAILED: not handed to review or auto-merge"
	fi
	if [[ "$JOB_STATUS" == "cancelled" ]]; then
		PR_URL="${PR_URL:-not known}"
		PR_OP="${PR_OP:-unknown}, then the run was CANCELLED: re-run all jobs"
	fi
	add_github_summary "- **Version:** $NEXT_VERSION"
	add_github_summary "- **Bump type:** $BUMP_TYPE"
	add_github_summary "- **PR:** ${PR_URL:-not created}"
	add_github_summary "- **Operation:** ${PR_OP:-unknown}"
	if [[ -n "$ECOSYSTEMS" ]]; then
		add_github_summary "- **Ecosystems:** $ECOSYSTEMS"
	fi
	if [[ -n "$UNTAGGED_RELEASES" ]]; then
		add_github_summary "- **Release without a tag:** ${UNTAGGED_RELEASES}. See [how to recover]($RS_UNTAGGED_DOC)."
	fi
	case "$WINDOW_REASON" in
	scheduled) add_github_summary "- **Release window:** scheduled window" ;;
	urgent) add_github_summary "- **Release window:** bypassed by an authorized urgent dispatch" ;;
	open-candidate) add_github_summary "- **Release window:** outside the window; the open version PR was kept current" ;;
	esac
	if [[ -n "$SUPERSEDED_PR" ]]; then
		add_github_summary "- **Superseded:** retired #${SUPERSEDED_PR} for ${SUPERSEDED_VERSION:-a lower version} (auto-merge off, closed) before publishing"
	fi
	if [[ "$REVALIDATE_STEP" == "failure" ]]; then
		add_github_summary "- **Pre-publication check:** FAILED (${FAILURE_REASON:-see the error of the step}): nothing was published"
	elif [[ "$PUBLISH_STEP" == "failure" ]]; then
		add_github_summary "- **Publication:** FAILED (${FAILURE_REASON:-see the error of the step}): a release branch that changed after the check was left as it is"
	elif [[ "$VERIFY_STEP" == "failure" && -n "$FAILURE_REASON" ]]; then
		add_github_summary "- **Failure reason:** ${FAILURE_REASON}"
	elif [[ "$JOB_STATUS" == "failure" && "$VERIFY_STEP" != "failure" ]]; then
		add_github_summary "- **Run:** FAILED after the version was calculated: see the failed step"
	fi
	if [[ "$QUEUED" == "true" ]]; then
		add_github_summary "- **Merge queue:** the PR is queued and already holds these changes; nothing to do"
	fi
	case "$VERIFY_RESULT" in
	closed-tagged) add_github_summary "- **Post-publication check:** closed the PR: the version was tagged meanwhile" ;;
	closed-released) add_github_summary "- **Post-publication check:** closed the PR: the version was released meanwhile" ;;
	merged) add_github_summary "- **Post-publication check:** the PR already merged with these changes" ;;
	esac
fi

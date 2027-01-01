#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Point a retired version PR at the PR that replaced it (#1870)
#
# revalidate-version-pr.sh retired an obsolete version PR before the
# replacement existed, so its closing comment could only name the release
# branch. This step writes the replacement's number into that comment once it
# is published; the pull request gets no second comment (#2241).
#
# The retired PR is read again and must still be the workflow's own (author,
# head branch, base) before the comment is written. A failure here is a
# warning, not a red run: the retirement and the publication both passed
# their own checks, the closing comment already leads to the replacement,
# and failing now would turn auto-merge off on a correct PR.
#
# Required environment variables:
#   SUPERSEDED_PR      - Number of the retired version PR
#   SUPERSEDED_VERSION - Version it carried
#   PR_NUMBER          - Number of the replacement
#   NEXT_VERSION       - Version of the replacement
#   DEFAULT_BRANCH     - Base branch of version PRs
#   RELEASE_AUTHOR     - Login of the release App's bot
#   BRANCH_PREFIX      - release-branch-prefix followed by tag-prefix
#
# Optional environment variables:
#   REPO     - owner/name (default: GITHUB_REPOSITORY)
#   GH_TOKEN - Token for gh
#
# Outputs: linked (true or false)

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE:-$0}")" && pwd)"
LIB_DIR="$SCRIPT_DIR/../lib"

# shellcheck source=../lib/log.sh
source "$LIB_DIR/log.sh"
# shellcheck source=../lib/github.sh
source "$LIB_DIR/github.sh"
# shellcheck source=../lib/release_state.sh
source "$LIB_DIR/release_state.sh"
# shellcheck source=../lib/release_prs.sh
source "$LIB_DIR/release_prs.sh"

: "${SUPERSEDED_PR:=}" "${SUPERSEDED_VERSION:=}" "${PR_NUMBER:=}" "${NEXT_VERSION:=}" "${DEFAULT_BRANCH:=}" "${RELEASE_AUTHOR:=}" "${BRANCH_PREFIX:=}"
REPO="${REPO:-${GITHUB_REPOSITORY:-}}"

# Warn and finish green: see the header for why this never fails the run.
give_up() {
	github_annotation --title "superseded PR not linked" warning \
		"$* The closing comment of #${SUPERSEDED_PR:-?} still names the replacement's branch"
	rs_output "linked" "false"
	exit 0
}

if [[ ! "$SUPERSEDED_PR" =~ ^[1-9][0-9]*$ || ! "$PR_NUMBER" =~ ^[1-9][0-9]*$ ]]; then
	give_up "SUPERSEDED_PR '${SUPERSEDED_PR}' and PR_NUMBER '${PR_NUMBER}' must be pull request numbers."
fi
if ! rs_valid_version "$SUPERSEDED_VERSION" || ! rs_valid_version "$NEXT_VERSION" ||
	[[ -z "$BRANCH_PREFIX" || -z "$DEFAULT_BRANCH" ]]; then
	give_up "the versions, BRANCH_PREFIX and DEFAULT_BRANCH must be set and well-formed."
fi
if [[ "$SUPERSEDED_PR" == "$PR_NUMBER" ]]; then
	give_up "the retired pull request and its replacement have the same number."
fi

# Run a release_prs.sh call for a green step: no failure-reason output, and
# its error annotation becomes a plain log line (the warning says the rest).
quietly() {
	local log rc=0
	log="$(GITHUB_OUTPUT="" "$@" 2>&1 >/dev/null)" || rc=$?
	if [[ -n "$log" ]]; then
		# "::error" without the space: the untitled form ::error:: too.
		printf '%s\n' "${log//::error/error:}" >&2
	fi
	return "$rc"
}

if ! quietly rs_own_pr_detail "$REPO" "$SUPERSEDED_PR" "$RELEASE_AUTHOR" \
	"${BRANCH_PREFIX}${SUPERSEDED_VERSION}" "$DEFAULT_BRANCH"; then
	give_up "pull request #${SUPERSEDED_PR} could not be read as the workflow's own version PR."
fi
# This takes the place of the closing comment, so it says why too. A PR of the same
# version was retired because GitHub missed a push (#2219).
WHY="the changes on \`${DEFAULT_BRANCH}\` need a higher bump than ${SUPERSEDED_VERSION}"
[[ "$NEXT_VERSION" != "$SUPERSEDED_VERSION" ]] || WHY="GitHub missed a push to its branch \`${BRANCH_PREFIX}${NEXT_VERSION}\`"
BODY="Replaced by #${PR_NUMBER}, the version PR for ${NEXT_VERSION}: ${WHY}, so this pull request must not merge. Auto-merge was turned off before it was closed."
# Only the closing comment is edited. When it is not found, no second one is made.
# The file goes at the end in any case; that it cannot be removed is no failure.
TAKEN="$(mktemp)" || give_up "there is no temporary file for the comment on #${SUPERSEDED_PR}."
trap 'rm -f -- "$TAKEN" 2>/dev/null || true' EXIT
quietly env GITHUB_OUTPUT="$TAKEN" GITHUB_REPOSITORY="$REPO" STEP=post MODE=update HISTORY=false \
	MARKER="$RS_CLOSED_MARKER" PR_NUMBER="$SUPERSEDED_PR" BODY_FROM_INPUT="$BODY" bash "$SCRIPT_DIR/../actions/post-pr-comment.sh" || true
grep -qx "action-taken=updated" "$TAKEN" || give_up "the comment on #${SUPERSEDED_PR} could not be written."
log_info "Linked retired version PR #${SUPERSEDED_PR} to its replacement #${PR_NUMBER}"
rs_output "linked" "true"

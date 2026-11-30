#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Turn auto-merge off on the workflow's own version PR when the
# version-pr job fails (#910)
#
# The job's catch-all: it runs only when an earlier step failed and the job
# knew its own PR for this version (publication's number, else
# revalidation's, else the first check's), or publication failed. Revalidation
# and the post-publication check hold auto-merge off on their own red exits;
# this step covers the other failing steps before it (changelog, updaters,
# hook diff, merge queue, publication, review request, enable, summary). It
# runs before the final harden-runner recheck, which must stay the last step:
# a failure of that recheck is not covered. The PR is re-read and must still
# be the workflow's own before anything is written.
#
# Required environment variables:
#   PR_NUMBER      - The own PR (empty: look it up by BRANCH when
#                    BRANCH_PREFIX is set, else nothing to do)
#   BRANCH         - Its release branch
#   DEFAULT_BRANCH - Its base
#   RELEASE_AUTHOR - Login of the release App's bot
#
# Optional environment variables:
#   BRANCH_PREFIX - release-branch-prefix followed by tag-prefix; enables the
#                   lookup by release branch when PR_NUMBER is empty
#   REPO     - owner/name (default: GITHUB_REPOSITORY)
#   GH_TOKEN - Token for gh
#
# Outputs: failure-reason (on failure)

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE:-$0}")" && pwd)"
LIB_DIR="$SCRIPT_DIR/../lib"

# shellcheck source=../lib/log.sh
source "$LIB_DIR/log.sh"
# shellcheck source=../lib/release_state.sh
source "$LIB_DIR/release_state.sh"
# shellcheck source=../lib/release_prs.sh
source "$LIB_DIR/release_prs.sh"

: "${PR_NUMBER:=}"
: "${BRANCH:=}"
: "${DEFAULT_BRANCH:=}"
: "${RELEASE_AUTHOR:=}"
: "${BRANCH_PREFIX:=}"
REPO="${REPO:-${GITHUB_REPOSITORY:-}}"

if [[ -z "$PR_NUMBER" && -n "$BRANCH_PREFIX" ]]; then
	# Publication can fail after it created or updated the PR without
	# returning a number: look the own PR up by this run's release branch,
	# with the same identity rules (author, head repository, base). Only a
	# PR on exactly BRANCH is held; none found means nothing to hold.
	OWN="$(rs_own_version_prs "$REPO" "$DEFAULT_BRANCH" "$RELEASE_AUTHOR" "$BRANCH_PREFIX")" || exit 1
	while read -r number version _; do
		[[ -n "$number" && "${BRANCH_PREFIX}${version}" == "$BRANCH" ]] || continue
		PR_NUMBER="$number"
	done <<<"$OWN"
fi
if [[ -z "$PR_NUMBER" ]]; then
	log_info "No own version PR was identified; nothing to hold"
	exit 0
fi
if [[ ! "$PR_NUMBER" =~ ^[1-9][0-9]*$ ]]; then
	rs_fail "version PR unknown" "PR_NUMBER '${PR_NUMBER}' is not a pull request number"
	exit 1
fi
rs_hold_auto_merge_off "$REPO" "$PR_NUMBER" "$RELEASE_AUTHOR" "$BRANCH" "$DEFAULT_BRANCH" || exit 1

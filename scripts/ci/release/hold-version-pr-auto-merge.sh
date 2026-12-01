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
# With HOLD_ALL_OWN=true it is the hold-auto-merge job's (#910), a separate
# job that runs after a red or cancelled run, when version-pr's own hold may
# never have run (its final recheck failed, it was cancelled or killed, or it
# never started). No PR number or branch is known there: every open own
# version PR (author RELEASE_AUTHOR, head BRANCH_PREFIX<version> in REPO,
# base DEFAULT_BRANCH) is held. A PR found queued before writing is not
# written to; queue entry detected after the write is reported red; nothing
# is dequeued or requeued. An own PR on BRANCH_PREFIX whose suffix is not a
# version is red by name after the valid ones were held. A transient gh
# error (5xx, dropped connection or timeout) or a secondary rate limit,
# classified line by line from gh's own output (rs_gh_failure_kind), gets
# one more attempt, for the list and for each PR's read, write and
# read-back; a refusal, a primary rate limit or a PR that is no longer the
# workflow's own never does.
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
#   HOLD_ALL_OWN  - true: hold every own version PR (needs BRANCH_PREFIX and
#                   DEFAULT_BRANCH, refuses PR_NUMBER and BRANCH); default false
#   REPO     - owner/name (default: GITHUB_REPOSITORY)
#   GH_TOKEN - Token for gh
#   RS_RETRY_DELAY      - seconds before the one retry after a transient
#                         error in HOLD_ALL_OWN mode (default 5)
#   RS_RATE_LIMIT_DELAY - the same after a secondary rate limit (default 60)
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
: "${HOLD_ALL_OWN:=false}"
REPO="${REPO:-${GITHUB_REPOSITORY:-}}"

if [[ "$HOLD_ALL_OWN" != "false" ]]; then
	if [[ "$HOLD_ALL_OWN" != "true" || -n "$PR_NUMBER" || -n "$BRANCH" || -z "$BRANCH_PREFIX" || -z "$DEFAULT_BRANCH" ]]; then
		rs_fail "hold scope unknown" "HOLD_ALL_OWN=true takes BRANCH_PREFIX and DEFAULT_BRANCH, and neither PR_NUMBER nor BRANCH"
		exit 1
	fi
	RS_RETRY_TRANSIENT=1
	STATUS=0
	OWN="$(rs_retry_transient rs_own_version_prs "$REPO" "$DEFAULT_BRANCH" "$RELEASE_AUTHOR" \
		"$BRANCH_PREFIX" list)" || STATUS=$?
	if ((STATUS == 2 || STATUS == 3)); then
		rs_fail "pull request lookup failed" "GitHub failed transiently on both attempts to list the open" \
			"pull requests of ${REPO}; nothing was held"
	fi
	((STATUS == 0)) || exit 1
	if [[ -z "$OWN" ]]; then
		log_info "No own version PR is open; nothing to hold"
		exit 0
	fi
	rs_hold_own_prs_outside_queue "$REPO" "$OWN" "$RELEASE_AUTHOR" "$BRANCH_PREFIX" "$DEFAULT_BRANCH" || exit 1
	exit 0
fi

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

#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Find this workflow's own open version PR (#910)
#
# A version PR is this workflow's own only when all of these hold: the
# author is the release App's bot, the head branch is
# <BRANCH_PREFIX><version> in this repository (not a fork), and the base is
# the default branch. Every entry of the API reply is validated; an API
# error or a malformed entry fails the step and is never read as "no PR".
#
#   no own PR                 -> pr-exists=false, pr-number empty
#   one, for NEXT_VERSION     -> pr-exists=false, pr-number=<n>; the run
#                                refreshes it, or finds it unchanged
#   one, for another version  -> fail: that PR does not hold the commits
#                                since its base, and merging it would ship
#                                them under its smaller version. Close it,
#                                then re-run all jobs. Superseding it is not
#                                done.
#   more than one             -> fail
#
# Conflicts (another version, several) and the token:
#   HOLD_AUTO_MERGE=true - (write token) turn auto-merge off and read it
#                          back as off on every own PR, then fail
#   DEFER_CONFLICTS=true - (read-only token, prepare) do not decide: output
#                          pr-conflict=true and succeed; the version-pr job
#                          decides with the write token
#
# A pull request on the release branch that is not the workflow's own is
# refused before publishing by revalidate-version-pr.sh.
#
# Required environment variables:
#   GH_TOKEN       - Token for gh
#   DEFAULT_BRANCH - Base branch of version PRs
#   RELEASE_AUTHOR - Login of the release App's bot (<app-slug>[bot])
#   BRANCH_PREFIX  - release-branch-prefix followed by tag-prefix
#   NEXT_VERSION   - Version this run computed
#
# Optional environment variables:
#   REPO - owner/name (default: GITHUB_REPOSITORY)
#
# Outputs:
#   pr-exists      - false (kept for the workflow's conditions)
#   pr-number      - number of the own PR for NEXT_VERSION (empty if none)
#   pr-url         - URL of that PR (empty if none)
#   pr-version     - version it carries (empty if none)
#   pr-conflict    - true with DEFER_CONFLICTS when a conflict was deferred
#   failure-reason - on failure, the machine-readable reason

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

REPO="${REPO:-${GITHUB_REPOSITORY:-}}"
: "${DEFAULT_BRANCH:=}"
: "${RELEASE_AUTHOR:=}"
: "${BRANCH_PREFIX:=}"
: "${NEXT_VERSION:=}"
SERVER_URL="${GITHUB_SERVER_URL:-https://github.com}"

if [[ -z "$DEFAULT_BRANCH" || -z "$BRANCH_PREFIX" ]]; then
	rs_fail "version PR lookup misconfigured" "DEFAULT_BRANCH and BRANCH_PREFIX are required"
	exit 1
fi
if ! rs_valid_version "$NEXT_VERSION"; then
	rs_fail "malformed next version" "'${NEXT_VERSION}' is not a release version"
	exit 1
fi

MATCHES="$(rs_own_version_prs "$REPO" "$DEFAULT_BRANCH" "$RELEASE_AUTHOR" "$BRANCH_PREFIX")" || exit 1
COUNT=0
[[ -n "$MATCHES" ]] && COUNT="$(grep -c . <<<"$MATCHES")"

emit() {
	set_github_output "pr-exists" "false"
	set_github_output "pr-number" "$1"
	set_github_output "pr-url" "$2"
	set_github_output "pr-version" "$3"
	echo "pr-exists=false"
	echo "pr-number=$1"
	echo "pr-url=$2"
	echo "pr-version=$3"
}

if ((COUNT == 0)); then
	log_info "No open version PR of ${RELEASE_AUTHOR} into ${DEFAULT_BRANCH}"
	emit "" "" ""
	exit 0
fi

read -r PR_NUMBER PR_VERSION _ <<<"$MATCHES"
PR_URL="${SERVER_URL}/${REPO}/pull/${PR_NUMBER}"
CONFLICT=""
if ((COUNT > 1)); then
	CONFLICT="several"
elif [[ "$PR_VERSION" != "$NEXT_VERSION" ]]; then
	CONFLICT="other-version"
fi

if [[ -n "$CONFLICT" ]]; then
	# prepare holds a read-only token: it passes the conflict on, and the
	# version-pr job (write token, same base) holds and fails (#910).
	if [[ "${DEFER_CONFLICTS:-false}" == "true" ]]; then
		log_warn "Own version PR conflict (${CONFLICT}); deferred to the version-pr job"
		emit "" "" ""
		set_github_output "pr-conflict" "true"
		echo "pr-conflict=true"
		exit 0
	fi
	HELD=""
	if [[ "${HOLD_AUTO_MERGE:-false}" == "true" ]]; then
		rs_hold_own_prs "$REPO" "$MATCHES" "$RELEASE_AUTHOR" "$BRANCH_PREFIX" "$DEFAULT_BRANCH" || exit 1
		HELD="auto-merge was turned off on "
	fi
	if [[ "$CONFLICT" == "several" ]]; then
		NUMBERS="$(cut -d' ' -f1 <<<"$MATCHES" | sed 's/^/#/' | tr '\n' ' ')"
		rs_fail "several version PRs open" "${COUNT} open version PRs of ${RELEASE_AUTHOR} into ${DEFAULT_BRANCH}: ${NUMBERS}-" \
			"${HELD:+${HELD}all of them; }close all but one, then re-run all jobs of this run"
		exit 1
	fi
	rs_fail "other version PR open" "version PR #${PR_NUMBER} (${PR_URL}) for ${PR_VERSION} is open and this run computed ${NEXT_VERSION};" \
		"it does not hold the commits since its base, and merging it would ship them as ${PR_VERSION}:" \
		"${HELD:+${HELD}#${PR_NUMBER}; }close #${PR_NUMBER} and re-run all jobs of this run"
	exit 1
fi
log_info "Open version PR #${PR_NUMBER} is for ${NEXT_VERSION}; it is refreshed if stale"
emit "$PR_NUMBER" "$PR_URL" "$PR_VERSION"

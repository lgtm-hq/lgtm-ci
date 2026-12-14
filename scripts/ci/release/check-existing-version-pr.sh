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
# With BUMP_CHANGE=supersede (#1870) one own PR for a LOWER stable version is
# not a conflict: the run goes on (pr-number empty, obsolete-pr-number and
# obsolete-pr-version set) and revalidate-version-pr.sh retires that PR right
# before it publishes the replacement. A PR for a higher version, or a
# prerelease on either side, is refused as before.
#
# That PR must not merge while its replacement is built, so its merge queue
# state is read here, before anything expensive (the hook job, the changelog,
# the updaters): a PR that is in the queue, or whose queue state cannot be
# read, stops the run red at once ("version PR queued", "merge queue
# unreadable"), because it can merge from the queue whatever its auto-merge
# says and the workflow never removes one from it. With HOLD_AUTO_MERGE=true
# (the write token) its auto-merge is then turned off, read back as off, and
# the queue is read once more. prepare holds a read-only token and the hook
# job runs after it: it cannot turn auto-merge off, so it also stops red
# ("version PR armed") when that PR's auto-merge is on or cannot be read. The
# hook job therefore only ever starts beside an obsolete PR that is neither
# queued nor armed. The red run starts the hold-auto-merge job for a caller
# with auto-merge: true, which turns auto-merge off with its own token;
# "Re-run all jobs" then goes on. What is left is a PR armed or queued by
# someone after this read; the version-pr job holds it before it builds
# anything, and only the caller's branch rule covers the time in between.
# See "Merge-time protection" in docs/reusable-workflows.md.
#
# With WINDOW_REASON=open-candidate (#1870) the run is outside its release
# window and goes on only for the version PRs the window step saw
# (WINDOW_CANDIDATES). When the open own PRs are no longer exactly those,
# the run stops red ("release candidate changed"): it never creates one.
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
#   REPO              - owner/name (default: GITHUB_REPOSITORY)
#   BUMP_CHANGE       - refuse (default) or supersede
#   WINDOW_REASON     - reason output of decide-release-window.sh ("" without
#                       a release window)
#   WINDOW_CANDIDATES - its candidates output
#
# Outputs:
#   pr-exists      - false (kept for the workflow's conditions)
#   pr-number      - number of the own PR for NEXT_VERSION (empty if none)
#   pr-url         - URL of that PR (empty if none)
#   pr-version     - version it carries (empty if none)
#   pr-conflict    - true with DEFER_CONFLICTS when a conflict was deferred
#   obsolete-pr-number, obsolete-pr-version - with BUMP_CHANGE=supersede, the
#                    own PR for a lower version this run will retire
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
: "${BUMP_CHANGE:=refuse}"
: "${WINDOW_REASON:=}"
: "${WINDOW_CANDIDATES:=}"
SERVER_URL="${GITHUB_SERVER_URL:-https://github.com}"

if [[ -z "$DEFAULT_BRANCH" || -z "$BRANCH_PREFIX" ]]; then
	rs_fail "version PR lookup misconfigured" "DEFAULT_BRANCH and BRANCH_PREFIX are required"
	exit 1
fi
if ! rs_valid_version "$NEXT_VERSION"; then
	rs_fail "malformed next version" "'${NEXT_VERSION}' is not a release version"
	exit 1
fi
if [[ "$BUMP_CHANGE" != "refuse" && "$BUMP_CHANGE" != "supersede" ]]; then
	rs_fail "bump-change unknown" "bump-change '${BUMP_CHANGE}' is not supported; use refuse or supersede"
	exit 1
fi

MATCHES="$(rs_own_version_prs "$REPO" "$DEFAULT_BRANCH" "$RELEASE_AUTHOR" "$BRANCH_PREFIX")" || exit 1
COUNT=0
[[ -n "$MATCHES" ]] && COUNT="$(grep -c . <<<"$MATCHES")"

if [[ "$WINDOW_REASON" == "open-candidate" ]]; then
	# Outside the window the run may only keep the PRs it saw current. A PR
	# that took their place is not this run's to refresh or to leave armed.
	if [[ -n "$MATCHES" && "${HOLD_AUTO_MERGE:-false}" == "true" &&
		"$(rs_candidate_ids "$MATCHES")" != "$WINDOW_CANDIDATES" ]]; then
		rs_hold_own_prs "$REPO" "$MATCHES" "$RELEASE_AUTHOR" "$BRANCH_PREFIX" "$DEFAULT_BRANCH" || exit 1
	fi
	rs_require_same_candidates "$WINDOW_CANDIDATES" "$MATCHES" || exit 1
fi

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
	if [[ "$BUMP_CHANGE" == "supersede" ]] && rs_stable_version_higher "$NEXT_VERSION" "$PR_VERSION"; then
		# Not retired here (#1870): the close belongs right before
		# publication, after the live state was read again. But it must not
		# merge under its lower version while this run builds the
		# replacement, so the queue is read before anything is built.
		STOPPED="Nothing was built or published. Remove #${PR_NUMBER} from the merge queue by hand, then re-run all jobs of this run"
		if [[ "${HOLD_AUTO_MERGE:-false}" == "true" ]]; then
			# Queue read, auto-merge off and read back, queue read again.
			if ! rs_hold_one_outside_queue "$REPO" "$PR_NUMBER" "$RELEASE_AUTHOR" \
				"${BRANCH_PREFIX}${PR_VERSION}" "$DEFAULT_BRANCH"; then
				log_error "Obsolete version PR #${PR_NUMBER} for ${PR_VERSION} could not be held outside the merge queue. ${STOPPED}"
				exit 1
			fi
		else
			# Read-only token (prepare): it can stop, it cannot hold. So it
			# stops on everything a hold would have to undo: the hook job
			# runs next, for as long as the caller's hook takes, and a PR
			# that is queued or armed can merge in that time.
			QUEUED="$(rs_pr_queued "$REPO" "$PR_NUMBER")" || exit 1
			if [[ "$QUEUED" != "false" ]]; then
				rs_fail "version PR queued" "obsolete version PR #${PR_NUMBER} for ${PR_VERSION} is in the merge queue and can still merge from it" \
					"under its lower version; this run computed ${NEXT_VERSION}. ${STOPPED}"
				exit 1
			fi
			# Auto-merge, read after the queue: a PR that is neither queued
			# nor armed cannot merge on its own. An unreadable state is red
			# (rs_own_pr_detail), never "off".
			DETAIL="$(rs_own_pr_detail "$REPO" "$PR_NUMBER" "$RELEASE_AUTHOR" \
				"${BRANCH_PREFIX}${PR_VERSION}" "$DEFAULT_BRANCH")" || exit 1
			if [[ "${DETAIL##* }" != "off" ]]; then
				rs_fail "version PR armed" "obsolete version PR #${PR_NUMBER} for ${PR_VERSION} has auto-merge on and could merge under its lower version" \
					"while the version update hook runs; this run computed ${NEXT_VERSION}, and this job's read-only token cannot turn auto-merge off." \
					"Nothing was built or published. Turn auto-merge off on #${PR_NUMBER} (with auto-merge: true the hold-auto-merge job of this red run does it), then re-run all jobs of this run"
				exit 1
			fi
		fi
		log_info "Version PR #${PR_NUMBER} for ${PR_VERSION} is obsolete: this run computed ${NEXT_VERSION}; it is retired before the replacement is published"
		emit "" "" ""
		set_github_output "obsolete-pr-number" "$PR_NUMBER"
		set_github_output "obsolete-pr-version" "$PR_VERSION"
		echo "obsolete-pr-number=$PR_NUMBER"
		echo "obsolete-pr-version=$PR_VERSION"
		exit 0
	fi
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
	NOT_SUPERSEDED=""
	if [[ "$BUMP_CHANGE" == "supersede" ]]; then
		NOT_SUPERSEDED=" (bump-change: supersede retires only a PR for a lower stable version)"
	fi
	rs_fail "other version PR open" "version PR #${PR_NUMBER} (${PR_URL}) for ${PR_VERSION} is open and this run computed ${NEXT_VERSION}${NOT_SUPERSEDED};" \
		"it does not hold the commits since its base, and merging it would ship them as ${PR_VERSION}:" \
		"${HELD:+${HELD}#${PR_NUMBER}; }close #${PR_NUMBER} and re-run all jobs of this run"
	exit 1
fi
log_info "Open version PR #${PR_NUMBER} is for ${NEXT_VERSION}; it is refreshed if stale"
emit "$PR_NUMBER" "$PR_URL" "$PR_VERSION"

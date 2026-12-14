#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Decide whether this run may open a version PR now (#1870)
#
# Only for callers that set release-window: scheduled. The window decides
# when a version PR is CREATED; it never relaxes a check. A run that proceeds
# goes through exactly the steps of a run without a window.
#
#   event schedule                       -> proceed=true  reason=scheduled
#   workflow_dispatch + urgent-release,
#     actor in urgent-release-actors     -> proceed=true  reason=urgent
#   any other event, an own version PR
#     is open                            -> proceed=true  reason=open-candidate
#       (the open PR is refreshed, superseded or refused as usual: a
#        candidate that exists is never left stale until the next window)
#       candidates=<number>:<version>:<head-sha> ... names the pull requests
#       the run goes on for. That permission covers them and nothing else:
#       check-existing-version-pr.sh and revalidate-version-pr.sh stop the
#       run ("release candidate changed") when the open own PRs are no
#       longer exactly these, so a candidate closed or replaced after this
#       step never lets a run create a version PR outside the window.
#   any other event, no own version PR   -> proceed=false reason=outside-window
#       (green no-op: the commits wait for the next window)
#
# Red, with nothing written by this step:
#   urgent-release without release-window, or on an event other than
#   workflow_dispatch; an actor that is not listed; an empty or malformed
#   urgent-release-actors; an unknown release-window; an unreadable PR list.
# For a caller with auto-merge: true the red run then starts the workflow's
# hold-auto-merge job, which turns auto-merge off on every open own version
# PR, as after any red run.
#
# The urgent override is logged: a notice names the actor and the run, and
# the step summary repeats it. The actor is github.triggering_actor, so a
# re-run by someone else is authorized again on its own.
#
# version-pr also receives prepare's decision when the hook path ran
# (PREPARE_RESULT=success with PREPARE_PROCEED, PREPARE_REASON and
# PREPARE_CANDIDATES), and is bound to it:
#   - a no-op there stays a no-op here, because no hook diff was built for
#     this run. An own PR that appeared in between belongs to the run that
#     opened it.
#   - reason=open-candidate there: the open own PRs must still be exactly
#     the ones prepare saw (number, version and head). Then this job goes on
#     with prepare's candidates, not with a list of its own. A candidate that
#     was closed, merged, replaced or moved while the hook ran is red
#     ("release candidate changed"): this job never adopts another pull
#     request and never turns the loss of the candidate into a green no-op
#     or a new pull request.
#   - scheduled or urgent there: this job must reach the same decision.
#   - a decision that is missing, malformed or contradicts itself is red
#     ("release window unreadable").
#
# Required environment variables:
#   RELEASE_WINDOW - "" (no window) or scheduled
#   EVENT_NAME     - github.event_name
#
# Required when RELEASE_WINDOW=scheduled:
#   DEFAULT_BRANCH - Base branch of version PRs
#   BRANCH_PREFIX  - release-branch-prefix followed by tag-prefix
# and, when the event is neither schedule nor an urgent dispatch:
#   RELEASE_AUTHOR - Login of the release App's bot (<app-slug>[bot])
#   GH_TOKEN       - Token for gh
#
# Optional environment variables:
#   URGENT             - true when the caller passed urgent-release (default false)
#   URGENT_ACTORS      - Logins allowed to use it, separated by commas or spaces
#   ACTOR              - github.triggering_actor
#   PREPARE_RESULT     - needs.prepare.result ("" or skipped: prepare did not run)
#   PREPARE_PROCEED    - prepare's proceed output ("" when prepare did not run)
#   PREPARE_REASON     - prepare's reason output
#   PREPARE_CANDIDATES - prepare's candidates output
#   REPO               - owner/name (default: GITHUB_REPOSITORY)
#
# Outputs: proceed, reason, candidates (with reason=open-candidate; in
# version-pr after prepare, prepare's own list), failure-reason (on failure)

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

: "${RELEASE_WINDOW:=}"
: "${EVENT_NAME:=}"
: "${URGENT:=false}"
: "${URGENT_ACTORS:=}"
: "${ACTOR:=}"
: "${PREPARE_PROCEED:=}"
: "${PREPARE_REASON:=}"
: "${PREPARE_CANDIDATES:=}"
: "${PREPARE_RESULT:=}"
: "${DEFAULT_BRANCH:=}"
: "${RELEASE_AUTHOR:=}"
: "${BRANCH_PREFIX:=}"
REPO="${REPO:-${GITHUB_REPOSITORY:-}}"

# A GitHub login, or an App's <slug>[bot]. Underscores: managed-user logins.
readonly LOGIN_RE='^[A-Za-z0-9][A-Za-z0-9_-]*(\[bot\])?$'

emit() {
	set_github_output "proceed" "$1"
	set_github_output "reason" "$2"
	echo "proceed=$1"
	echo "reason=$2"
}

lower() {
	printf '%s' "$1" | tr '[:upper:]' '[:lower:]'
}

case "$RELEASE_WINDOW" in
"" | scheduled) ;;
*)
	rs_fail "release window unknown" "release-window '${RELEASE_WINDOW}' is not supported; use scheduled, or leave it empty"
	exit 1
	;;
esac
if [[ "$URGENT" != "true" && "$URGENT" != "false" ]]; then
	rs_fail "urgent release misconfigured" "urgent-release must be true or false, not '${URGENT}'"
	exit 1
fi
if [[ "$PREPARE_PROCEED" != "" && "$PREPARE_PROCEED" != "true" && "$PREPARE_PROCEED" != "false" ]]; then
	rs_fail "release window unreadable" "the prepare job handed over '${PREPARE_PROCEED}' as its window decision"
	exit 1
fi
if [[ -z "$EVENT_NAME" ]]; then
	rs_fail "release window unreadable" "the event name is empty"
	exit 1
fi
case "$PREPARE_RESULT" in
"" | success | skipped) ;;
*)
	rs_fail "release window unreadable" "the prepare job ended as '${PREPARE_RESULT}'; this job does not decide after it"
	exit 1
	;;
esac
# Whether the prepare job decided before this one (the hook path). Any value
# it handed over counts, so a decision that arrives in part is not read as
# "prepare did not run".
HANDED="false"
if [[ "$PREPARE_RESULT" == "success" || -n "${PREPARE_PROCEED}${PREPARE_REASON}${PREPARE_CANDIDATES}" ]]; then
	HANDED="true"
fi

if [[ -z "$RELEASE_WINDOW" ]]; then
	if [[ "$URGENT" == "true" ]]; then
		rs_fail "urgent release misconfigured" "urgent-release bypasses a release window, and this caller sets none;" \
			"dispatch the workflow without it"
		exit 1
	fi
	emit "true" "window-disabled"
	exit 0
fi

# Before any decision: a run that proceeds reads and writes the release
# state by these two, and an event without them must not get that far.
if [[ -z "$DEFAULT_BRANCH" || -z "$BRANCH_PREFIX" ]]; then
	rs_fail "version PR lookup misconfigured" "DEFAULT_BRANCH and BRANCH_PREFIX are required;" \
		"an empty default branch means the '${EVENT_NAME}' event carries no repository"
	exit 1
fi

if [[ "$HANDED" == "true" ]]; then
	# One entry per pull request: <number>:<version or ->:<head-sha>.
	CANDIDATE_RE='[1-9][0-9]*:[^ :]+:([0-9a-f]{40}|[0-9a-f]{64})'
	CANDIDATES_RE="^${CANDIDATE_RE}( ${CANDIDATE_RE})*$"
	COMPLETE="false"
	case "${PREPARE_RESULT:-success}/${PREPARE_PROCEED}/${PREPARE_REASON}" in
	success/true/scheduled | success/true/urgent | success/false/outside-window)
		if [[ -z "$PREPARE_CANDIDATES" ]]; then
			COMPLETE="true"
		fi
		;;
	success/true/open-candidate)
		if [[ "$PREPARE_CANDIDATES" =~ $CANDIDATES_RE ]]; then
			COMPLETE="true"
		fi
		;;
	esac
	if [[ "$COMPLETE" != "true" ]]; then
		rs_fail "release window unreadable" "the prepare job (result '${PREPARE_RESULT}') handed over proceed='${PREPARE_PROCEED}', reason='${PREPARE_REASON}'," \
			"candidates='${PREPARE_CANDIDATES}': not a window decision this job can be bound to. Nothing was done. Re-run all jobs of this run"
		exit 1
	fi
fi

# Stop unless this job's decision <reason> is the one prepare made.
# Usage: require_prepare_decided <reason>
require_prepare_decided() {
	if [[ "$HANDED" != "true" || "$PREPARE_REASON" == "$1" ]]; then
		return 0
	fi
	rs_fail "release window changed" "the prepare job decided '${PREPARE_REASON}' for this run and this job decides '$1' for event '${EVENT_NAME}'." \
		"Nothing was done. Re-run all jobs of this run"
	exit 1
}

if [[ "$URGENT" == "true" ]]; then
	if [[ "$EVENT_NAME" != "workflow_dispatch" ]]; then
		rs_fail "urgent release refused" "urgent-release is accepted on workflow_dispatch only, not on '${EVENT_NAME}'. Nothing was done"
		exit 1
	fi
	if [[ ! "$ACTOR" =~ $LOGIN_RE ]]; then
		rs_fail "urgent release refused" "the triggering actor '${ACTOR}' is not a login. Nothing was done"
		exit 1
	fi
	read -r -a ALLOWED <<<"${URGENT_ACTORS//[,$'\n'$'\t']/ }"
	if ((${#ALLOWED[@]} == 0)); then
		rs_fail "urgent release not authorized" "urgent-release-actors is empty, so nobody may bypass the release window." \
			"Nothing was done; the next scheduled window runs as usual"
		exit 1
	fi
	AUTHORIZED="false"
	for login in "${ALLOWED[@]}"; do
		if [[ ! "$login" =~ $LOGIN_RE ]]; then
			rs_fail "urgent release misconfigured" "urgent-release-actors holds '${login}', which is not a login. Nothing was done"
			exit 1
		fi
		[[ "$(lower "$login")" == "$(lower "$ACTOR")" ]] && AUTHORIZED="true"
	done
	if [[ "$AUTHORIZED" != "true" ]]; then
		rs_fail "urgent release not authorized" "${ACTOR} is not listed in urgent-release-actors and may not bypass the release window." \
			"Nothing was done; the next scheduled window runs as usual"
		exit 1
	fi
	RUN_URL="${GITHUB_SERVER_URL:-https://github.com}/${REPO}/actions/runs/${GITHUB_RUN_ID:-unknown}"
	github_annotation --title "urgent release" notice \
		"${ACTOR} bypassed the release window (${RUN_URL}); every other release check runs as on a scheduled run"
	add_github_summary "**Urgent release:** \`${ACTOR}\` bypassed the release window in ${RUN_URL}. Only the timing is bypassed."
	require_prepare_decided "urgent"
	emit "true" "urgent"
	exit 0
fi

if [[ "$EVENT_NAME" == "schedule" ]]; then
	require_prepare_decided "scheduled"
	log_info "Scheduled release window: this run may open a version PR"
	emit "true" "scheduled"
	exit 0
fi

# "list": an own PR with an odd head still counts as open, so the checks
# that follow refuse it by name instead of this step reading it as none.
OWN="$(rs_own_version_prs "$REPO" "$DEFAULT_BRANCH" "$RELEASE_AUTHOR" "$BRANCH_PREFIX" list)" || exit 1
CANDIDATES=""
if [[ "$HANDED" != "true" ]]; then
	CANDIDATES="$(rs_candidate_ids "$OWN")"
elif [[ "$PREPARE_REASON" == "open-candidate" ]]; then
	# Bound to what prepare saw (#1870): the hook built its changes for that
	# pull request. Another one that is open now, or none, ends the run here.
	rs_require_same_candidates "$PREPARE_CANDIDATES" "$OWN" || exit 1
	CANDIDATES="$PREPARE_CANDIDATES"
else
	# Stops unless prepare decided this run is outside the window.
	require_prepare_decided "outside-window"
fi
if [[ -n "$CANDIDATES" ]]; then
	NUMBERS="$(cut -d' ' -f1 <<<"$OWN" | sed 's/^/#/' | tr '\n' ' ')"
	log_info "Outside the release window, but version PR ${NUMBERS}is open: it is kept current"
	emit "true" "open-candidate"
	# The run goes on for these pull requests only: the later steps compare
	# the open own PRs with this list and stop when it no longer matches.
	set_github_output "candidates" "$CANDIDATES"
	echo "candidates=$CANDIDATES"
	exit 0
fi
if [[ -n "$OWN" ]]; then
	log_info "A version PR appeared after the prepare job decided this run is outside the release window; the run that opened it keeps it current"
fi
github_annotation --title "outside release window" notice \
	"event '${EVENT_NAME}' is outside the release window and no version PR is open; none was created. The next scheduled window creates it"
emit "false" "outside-window"

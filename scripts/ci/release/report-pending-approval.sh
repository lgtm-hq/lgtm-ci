#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Report runs of one workflow left waiting for an environment
#          approval longer than a threshold, one issue per run attempt (#1763).
#          Called on a schedule by reusable-pending-approval-reporter.yml.
#
# Each tick:
#   1. lists the workflow's runs in the `waiting` state (every page, checked
#      complete against total_count);
#   2. skips the runs already reported, and reads the pending deployments of
#      the others, at most MAX_RUNS per tick in a window that moves on each
#      tick (the caller's run number); a run waiting for a required reviewer
#      of APPROVAL_ENVIRONMENT for THRESHOLD_MINUTES or longer gets one issue,
#      filed once and never commented on while the run keeps waiting;
#   3. checks the run attempt behind each open issue it filed earlier whose
#      run left the waiting listing (again at most MAX_RUNS, in a moving
#      window): concluded green closes the issue; rejected, expired,
#      cancelled, deleted or failed after approval is written into the issue
#      once and the issue stays open for a person.
#
# The review history GitHub keeps for a run spans every attempt and carries
# no attempt or time, so each issue records the environment's approved and
# rejected counts when it is filed; only reviews added after that count for
# its attempt.
#
# State that cannot be read, or reads in an unexpected shape, fails the step
# with an "unreadable" error (lib/github/approval_state.sh); it never reads as
# "nothing waiting".
#
# Environment (validated before any API call; never on a command line):
#   GH_TOKEN               token with actions: read and issues: write
#   GITHUB_REPOSITORY      owner/name of the calling repository
#   WATCH_WORKFLOW         workflow file name, e.g. publish.yml
#   APPROVAL_ENVIRONMENT   environment name, e.g. pypi
#   THRESHOLD_MINUTES      5 to 40320 (28 days); default 60
#   TRACKING_KEY           lower-case key for markers and titles, e.g. publish
#   MAX_RUNS               1 to 100; default 20
#   FAILURE_ISSUE_LABELS   comma-separated labels (existing labels only)
#   GITHUB_RUN_NUMBER      the caller's run number; moves the windows

set -euo pipefail
# Functions that print an answer run inside $(...); without this a failed
# read nested in one would not stop it, and its caller would act on half an
# answer.
shopt -s inherit_errexit
exec </dev/null

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=../lib/log.sh
source "$SCRIPT_DIR/../lib/log.sh"
# shellcheck source=../lib/github/summary.sh
source "$SCRIPT_DIR/../lib/github/summary.sh"
# shellcheck source=../lib/github/comment_sanitize.sh
source "$SCRIPT_DIR/../lib/github/comment_sanitize.sh"
# shellcheck source=../lib/github/issue_labels.sh
source "$SCRIPT_DIR/../lib/github/issue_labels.sh"
# shellcheck source=../lib/github/tracking_issue.sh
source "$SCRIPT_DIR/../lib/github/tracking_issue.sh"
# shellcheck source=../lib/github/approval_state.sh
source "$SCRIPT_DIR/../lib/github/approval_state.sh"
# shellcheck source=../lib/rotating_window.sh
source "$SCRIPT_DIR/../lib/rotating_window.sh"

# GitHub fails a job that waited 30 days for an approval.
readonly EXPIRY_SECONDS=$((30 * 24 * 3600))
readonly BASELINE_PREFIX="lgtm-ci:pending-approval-reviews:"

refuse() {
	echo "::error title=invalid $1::$2"
	exit 1
}

validate_inputs() {
	local LC_ALL=C
	[[ -n "${GH_TOKEN:-}" ]] || refuse token "GH_TOKEN is required"
	[[ "${GITHUB_REPOSITORY:-}" =~ ^[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9._-]+$ ]] ||
		refuse repository "GITHUB_REPOSITORY must be owner/name"
	local workflow_re='^[A-Za-z0-9][A-Za-z0-9._-]{0,123}[.]ya?ml$'
	[[ "${WATCH_WORKFLOW:-}" =~ $workflow_re ]] ||
		refuse workflow "workflow must be a workflow file name such as publish.yml (letters, digits, . _ -; .yml or .yaml; at most 128 characters)"
	local env_re='^[A-Za-z0-9._-]([A-Za-z0-9._ -]{0,253}[A-Za-z0-9._-])?$'
	[[ "${APPROVAL_ENVIRONMENT:-}" =~ $env_re ]] ||
		refuse environment "environment must be 1 to 255 letters, digits, spaces, . _ or -, with no space at either end"
	local threshold="${THRESHOLD_MINUTES:-60}"
	if [[ ! "$threshold" =~ ^[0-9]{1,5}$ ]] || ((10#$threshold < 5 || 10#$threshold > 40320)); then
		refuse threshold-minutes "threshold-minutes must be a whole number from 5 to 40320 (28 days)"
	fi
	THRESHOLD_MINUTES=$((10#$threshold))
	[[ "${TRACKING_KEY:-}" =~ ^[a-z0-9][a-z0-9-]{0,62}$ ]] ||
		refuse tracking-key "tracking-key must be 1 to 63 lower-case letters, digits or -, starting with a letter or digit"
	local max="${MAX_RUNS:-20}"
	if [[ ! "$max" =~ ^[0-9]{1,3}$ ]] || ((10#$max < 1 || 10#$max > 100)); then
		refuse max-runs "max-runs must be a whole number from 1 to 100"
	fi
	MAX_RUNS=$((10#$max))
	local label='[A-Za-z0-9._:/ -]{1,50}'
	FAILURE_ISSUE_LABELS="${FAILURE_ISSUE_LABELS-ci,release,automation}"
	[[ -z "$FAILURE_ISSUE_LABELS" || "$FAILURE_ISSUE_LABELS" =~ ^${label}(,${label}){0,9}$ ]] ||
		refuse failure-issue-labels "failure-issue-labels must be at most 10 comma-separated labels of letters, digits, spaces and . _ : / -"
	SERVER_URL="${GITHUB_SERVER_URL:-https://github.com}"
	[[ "$SERVER_URL" =~ ^https://[A-Za-z0-9.-]+(:[0-9]{1,5})?$ ]] ||
		refuse server-url "GITHUB_SERVER_URL must be an https origin"
	[[ "${GITHUB_RUN_NUMBER:-}" =~ ^[1-9][0-9]{0,9}$ ]] ||
		refuse run-number "GITHUB_RUN_NUMBER must be the caller's run number"
	TICK=$((10#$GITHUB_RUN_NUMBER))
	MARKER_PREFIX="lgtm-ci:pending-approval:${TRACKING_KEY}:"
	NOW="$(date -u +%s)"
}

run_url() { printf '%s/%s/actions/runs/%s' "$SERVER_URL" "$GITHUB_REPOSITORY" "$1"; }

render_waiting_body() {
	local marker="$1" run_id="$2" attempt="$3" since="$4" waited="$5" baseline="$6"
	local ref env reviewers
	ref="$(comment_sanitize code --env RUN_REF)"
	env="$(comment_sanitize code --env APPROVAL_ENVIRONMENT)"
	reviewers="$(comment_sanitize text --env RUN_REVIEWERS)"
	cat <<EOF
<!-- ${marker} -->
<!-- ${BASELINE_PREFIX}${baseline} -->

## Summary

Run [${run_id}]($(run_url "$run_id")) of \`${WATCH_WORKFLOW}\` (attempt ${attempt}, ref ${ref}) has waited ${waited} minutes for an approval of the ${env} environment, longer than the ${THRESHOLD_MINUTES}-minute threshold. Nothing is published from it until a required reviewer approves or rejects the deployment.

- **Waiting since:** ${since}
- **Required reviewers:** ${reviewers:-none listed}

## What a pending approval holds open

GitHub keeps the run waiting for up to 30 days, then fails it. Until then the run, any notifier job in it that \`needs\` the waiting job, and the workflow's concurrency group stay open: a later run in the same group queues behind it.

## Next step

Open the run and approve or reject the deployment to ${env}. This issue is filed once and not updated while the run keeps waiting. It closes itself when this run attempt concludes successfully; a rejection, an expiry, a cancellation, a deletion or a failure is written here and the issue stays open.

---
**Tracking key:** \`${marker}\`
EOF
}

# File the issue for one waiting run attempt over the threshold. The review
# history is read before the pending deployments are read again: a review
# that landed after the first read (an approval or a rejection of this very
# wait) ends the wait, so the second read no longer finds it and nothing is
# filed this tick; a review after the second read is newer than the
# recorded baseline and counts for this attempt. A run re-run in between is
# left for the next tick too.
file_once() {
	local run_id="$1" attempt="$2" ref="$3" started="$4" since="$5" waited="$6"
	local marker="${MARKER_PREFIX}${run_id}:${attempt}" body ref_label reviews baseline
	local recheck latest
	local -a label_args=()
	reviews="$(approval_reviews "$run_id")"
	baseline="$(jq -r '"\(.approved):\(.rejected)"' <<<"$reviews")"
	# Plain assignments, not an if condition, where set -e would not stop an
	# unreadable answer.
	recheck="$(approval_pending_on_environment "$run_id" "$started")"
	latest="$(approval_latest_attempt "$run_id")"
	if [[ "$(jq -r .found <<<"$recheck")" != true ]] || ((latest != attempt)); then
		log_info "Run ${run_id} attempt ${attempt} stopped waiting on ${APPROVAL_ENVIRONMENT} while it was read; it is checked again next tick"
		add_github_summary "- Run ${run_id}: left the wait while it was read"
		return 0
	fi
	ref_label="run ${run_id}"
	if [[ "$ref" =~ ^[A-Za-z0-9][A-Za-z0-9._/+-]{0,99}$ ]]; then
		ref_label="$ref"
	fi
	body="$(mktemp)"
	RUN_REF="${ref:-unknown}" render_waiting_body \
		"$marker" "$run_id" "$attempt" "$since" "$waited" "$baseline" >"$body"
	issue_label_args label_args "$FAILURE_ISSUE_LABELS"
	TRACKING_ISSUE_TITLE="fix(release): ${APPROVAL_ENVIRONMENT} approval pending for ${ref_label} (${TRACKING_KEY})"
	TRACKING_ISSUE_NAME="pending-approval"
	tracking_issue_create "$body" "${label_args[@]}"
	rm -f "$body"
	add_github_summary "- Run ${run_id}: waiting ${waited} min, issue filed"
}

# check_run <id> <attempt> <started>: read one unreported waiting run's
# pending deployment and file its issue once it is over the threshold.
check_run() {
	local id="$1" attempt="$2" started="$3" pending since waited ref
	pending="$(approval_pending_on_environment "$id" "$started")"
	if [[ "$(jq -r .found <<<"$pending")" != true ]]; then
		log_info "Run ${id} is not waiting for a reviewer of ${APPROVAL_ENVIRONMENT} (another environment, a wait timer or another protection rule)"
		return 0
	fi
	since="$(jq -r .since <<<"$pending")"
	waited=$(((NOW - $(jq -rn --arg t "$since" '$t | fromdateiso8601')) / 60))
	if ((waited < THRESHOLD_MINUTES)); then
		log_info "Run ${id} has waited ${waited} of ${THRESHOLD_MINUTES} minutes"
		add_github_summary "- Run ${id}: waiting ${waited} min, under the threshold"
		return 0
	fi
	ref="$(jq -r --argjson id "$id" '.[] | select(.id == $id) | .ref' <<<"$RUNS")"
	RUN_REVIEWERS="$(jq -r '.reviewers | join(", ")' <<<"$pending")" \
		file_once "$id" "$attempt" "$ref" "$started" "$since" "$waited"
}

# describe_unsuccessful <run id> <attempt> <conclusion> <started> <baseline>
# Print one sentence on how a run attempt ended without success, from the
# reviews added to the environment since the issue recorded <baseline>
# ("<approved>:<rejected>").
describe_unsuccessful() {
	local run_id="$1" attempt="$2" conclusion="$3" started="$4" baseline="$5"
	local reviews approved rejected latest note="" env by comment ended
	ended="$(printf '%s' "$conclusion" | comment_sanitize code)"
	reviews="$(approval_reviews "$run_id")"
	approved=$(($(jq -r .approved <<<"$reviews") - 10#${baseline%%:*}))
	rejected=$(($(jq -r .rejected <<<"$reviews") - 10#${baseline##*:}))
	if ((approved < 0 || rejected < 0)); then
		approval_unreadable "the review history of run ${run_id} has fewer reviews than when its issue was filed"
	fi
	env="$(comment_sanitize code --env APPROVAL_ENVIRONMENT)"
	if ((approved + rejected > 0)); then
		latest="$(approval_latest_attempt "$run_id")"
		if ((latest > attempt)); then
			note=" The run has since been re-run as attempt ${latest}, and GitHub's review history does not say which attempt a review belongs to."
		fi
	fi
	if ((rejected > 0)); then
		if [[ -n "$(jq -r .by <<<"$reviews")" ]]; then
			by="$(jq -j .by <<<"$reviews" | comment_sanitize code)"
			comment="$(jq -j .comment <<<"$reviews" | comment_sanitize text)"
			printf 'Rejected: %s rejected the deployment to %s. Comment: %s%s' \
				"$by" "$env" "${comment:-none}" "$note"
		else
			printf "Rejected: a reviewer rejected the deployment to %s; see the run's review history.%s" "$env" "$note"
		fi
	elif ((approved > 0)); then
		printf 'Approved, but the run concluded %s. A release failure notifier wired into the run reports that failure.%s' \
			"$ended" "$note"
	elif [[ "$conclusion" == cancelled ]]; then
		printf 'Cancelled: the run was cancelled before anyone approved the deployment to %s.' "$env"
	elif ((NOW - $(jq -rn --arg t "$started" '$t | fromdateiso8601') >= EXPIRY_SECONDS)); then
		printf "Expired: nobody approved the deployment to %s within GitHub's 30-day limit; the run concluded %s." "$env" "$ended"
	else
		printf 'Ended without approval: the run concluded %s before anyone approved the deployment to %s.' "$ended" "$env"
	fi
}

# retire_issue <number> <marker> <outcome> <run id>
# Write the outcome into TRACKING_ISSUE_BODY once and retire its marker, so later
# ticks leave the issue alone; it stays open for a person. The body goes
# first: when the comment then fails, the outcome is already recorded.
retire_issue() {
	local number="$1" marker="$2" outcome="$3" run_id="$4" body body_file
	body="${TRACKING_ISSUE_BODY//"<!-- ${marker} -->"/"<!-- ${marker/pending-approval:/pending-approval-ended:} -->"}"
	body_file="$(mktemp)"
	printf '%s\n\n## Outcome\n\n%s\n' "$body" "$outcome" >"$body_file"
	if ! gh issue edit "$number" --repo "$GITHUB_REPOSITORY" --body-file "$body_file" >/dev/null; then
		rm -f "$body_file"
		log_error "Could not record the outcome in issue #${number}; it is unchanged"
		exit 2
	fi
	rm -f "$body_file"
	if ! gh issue comment "$number" --repo "$GITHUB_REPOSITORY" \
		--body "${outcome} The issue stays open for a person to follow up (run: $(run_url "$run_id"))." >/dev/null; then
		log_error "Recorded the outcome in the body of issue #${number}, but could not comment on it"
		exit 2
	fi
	log_success "Recorded the outcome of run ${run_id} in issue #${number}"
}

# Close, annotate or leave the open issue of one run attempt.
resolve_issue() {
	local number="$1" run_id="$2" attempt="$3" marker="$4"
	local state status conclusion started outcome
	local baseline_re="<!-- ${BASELINE_PREFIX}([0-9]{1,6}:[0-9]{1,6}) -->"
	state="$(approval_attempt "$run_id" "$attempt")"
	if [[ "$state" != deleted ]]; then
		read -r status conclusion started <<<"$state"
		if [[ "$status" != completed ]]; then
			log_info "Run ${run_id} attempt ${attempt} is ${status}; issue #${number} stays open"
			return 0
		fi
		if [[ "$conclusion" == success ]]; then
			TRACKING_ISSUE_MARKER="<!-- ${marker} -->"
			tracking_issue_close "Issue #${number} is no longer open" \
				"Resolved: run $(run_url "$run_id") attempt ${attempt} was approved and concluded successfully."
			add_github_summary "- Run ${run_id}: concluded successfully, issue #${number} closed"
			return 0
		fi
	fi
	if ! tracking_issue_read_current "$number" "$MARKER_PREFIX" "<!-- ${marker} -->"; then
		add_github_summary "- Issue #${number}: changed since it was listed, left alone"
		return 0
	fi
	if [[ "$state" == deleted ]]; then
		outcome="Deleted: run ${run_id} no longer exists, so how attempt ${attempt} ended cannot be read."
		conclusion=deleted
	elif [[ "$TRACKING_ISSUE_BODY" =~ $baseline_re ]]; then
		outcome="$(describe_unsuccessful "$run_id" "$attempt" "$conclusion" "$started" "${BASH_REMATCH[1]}")"
	else
		approval_unreadable "issue #${number} has lost its review baseline (${BASELINE_PREFIX}); restore that line or close the issue"
	fi
	retire_issue "$number" "$marker" "$outcome" "$run_id"
	add_github_summary "- Run ${run_id}: ${conclusion}, outcome recorded in issue #${number}"
}

# marker_suffix <marker comment>: print "<run>:<attempt>" from
# "<!-- <prefix><run>:<attempt> -->".
marker_suffix() {
	local suffix="${1#"<!-- $MARKER_PREFIX"}"
	printf '%s' "${suffix% -->}"
}

# bound_notice <count> <what>: say that a window of max-runs was taken.
bound_notice() {
	local start
	start="$(rotating_window_start "$TICK" "$MAX_RUNS" "$1")"
	echo "::notice title=run bound reached::$1 $2; this tick checks ${MAX_RUNS} (max-runs) of them from position $((start + 1)), and the next tick moves on, so every one is checked within $((($1 + MAX_RUNS - 1) / MAX_RUNS)) ticks"
	add_github_summary "- $1 $2; checked ${MAX_RUNS} (max-runs) from position $((start + 1))"
}

main() {
	validate_inputs
	local total id attempt started number marker suffix reported_markers checked=0
	local -A listed=() reported=()
	local -a unreported=() unresolved=()
	OPEN_MARKERS="$(tracking_issue_markers "$MARKER_PREFIX")" ||
		approval_unreadable "could not list the open pending-approval issues"
	RUNS="$(approval_waiting_runs "$WATCH_WORKFLOW")"
	total="$(jq length <<<"$RUNS")"
	add_github_summary "## Pending approvals: ${WATCH_WORKFLOW} on ${APPROVAL_ENVIRONMENT}"
	add_github_summary ""
	if ((total > 0)); then
		# Issues of either state updated since the oldest waiting run started:
		# an issue for a waiting attempt was opened after that attempt started.
		reported_markers="$(tracking_issue_markers "$MARKER_PREFIX" "$(jq -r '.[0].started' <<<"$RUNS")")" ||
			approval_unreadable "could not list the pending-approval issues of the waiting runs"
		while read -r number marker; do
			[[ -z "$number" ]] || reported["$(marker_suffix "$marker")"]=1
		done <<<"$reported_markers"
	fi
	# Waiting runs already reported cost nothing: their issue stays as it is
	# while they wait. The others are checked in a rotating window.
	while IFS=$'\t' read -r id attempt started; do
		[[ -n "$id" ]] || continue
		listed["${id}:${attempt}"]=1
		if [[ -n "${reported["${id}:${attempt}"]:-}" ]]; then
			log_info "Run ${id} attempt ${attempt} is already reported; not commenting again"
			add_github_summary "- Run ${id}: already reported"
		else
			unreported+=("${id} ${attempt} ${started}")
		fi
	done < <(jq -r '.[] | [.id, .attempt, .started] | @tsv' <<<"$RUNS")
	((${#unreported[@]} <= MAX_RUNS)) || bound_notice "${#unreported[@]}" "waiting runs are not reported yet"
	while read -r id attempt started; do
		[[ -n "$id" ]] && check_run "$id" "$attempt" "$started"
	done < <(rotating_window "$TICK" "$MAX_RUNS" "${unreported[@]}")
	# Open issues whose run attempt is still in the waiting listing stay as
	# they are; the others are rechecked in a rotating window.
	while read -r number marker; do
		[[ -n "$number" ]] || continue
		suffix="$(marker_suffix "$marker")"
		if [[ ! "$suffix" =~ ^[0-9]{1,20}:[0-9]{1,6}$ ]]; then
			log_warn "Issue #${number} carries an unrecognised marker; left alone"
			continue
		fi
		[[ -n "${listed[$suffix]:-}" ]] || unresolved+=("${number} ${suffix/:/ }")
	done <<<"$OPEN_MARKERS"
	((${#unresolved[@]} <= MAX_RUNS)) || bound_notice "${#unresolved[@]}" "reported runs left the waiting list"
	while read -r number id attempt; do
		[[ -n "$number" ]] || continue
		checked=$((checked + 1))
		resolve_issue "$number" "$id" "$attempt" "${MARKER_PREFIX}${id}:${attempt}"
	done < <(rotating_window "$TICK" "$MAX_RUNS" "${unresolved[@]}")
	add_github_summary "- ${total} waiting runs listed; ${checked} reported runs rechecked"
}

main "$@"

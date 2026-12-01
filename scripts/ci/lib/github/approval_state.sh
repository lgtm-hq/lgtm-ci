#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Read and validate the Actions API state behind an environment
#          approval: waiting runs, pending deployments, run attempts and the
#          review history (#1763). Used by report-pending-approval.sh.
#
# Every reader fails closed: a failed request, an answer that is not exactly
# one JSON document of the documented shape, or a field outside its
# documented values calls approval_unreadable, which prints an error workflow
# command on stderr and exits 1. Nothing is ever read as "nothing waiting".
# All readers need GITHUB_REPOSITORY and a gh with actions: read; the ones
# that filter by environment need APPROVAL_ENVIRONMENT (matched
# case-insensitively, as GitHub matches environment names).

[[ -n "${_LGTM_CI_GITHUB_APPROVAL_STATE_LOADED:-}" ]] && return 0
readonly _LGTM_CI_GITHUB_APPROVAL_STATE_LOADED=1

# An Actions API timestamp: whole seconds, UTC.
readonly APPROVAL_TS_RE='^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$'
# GitHub returns at most this many runs for a status-filtered listing.
readonly APPROVAL_LISTING_CAP=1000

# jq definitions shared by the readers, which all pass $ts and $env. `one`
# takes the slurped input and refuses anything but exactly one document (an
# empty answer included).
# shellcheck disable=SC2016 # jq source: $ names jq variables, not shell ones.
readonly APPROVAL_JQ_DEFS='
	def one: if length == 1 then .[0] else error("not one document") end;
	def int: type == "number" and . == floor and . > 0;
	def ts: type == "string" and test($ts);
	def statuses: ["requested", "in_progress", "completed", "queued", "pending", "waiting"];
	def conclusions: ["action_required", "cancelled", "failure", "neutral",
		"skipped", "stale", "startup_failure", "success", "timed_out"];
	def login: type == "string" and true;
	def slug: type == "string" and test("^[A-Za-z0-9._-]{1,100}$");
	def envname: type == "string" and length <= 255;
	def same_env: ascii_downcase == ($env | ascii_downcase);
'

# approval_unreadable <what>: fail the step; stderr, as callers run in $(...).
approval_unreadable() {
	echo "::error title=unreadable approval state::$1; nothing is reported as waiting or resolved from it" >&2
	exit 1
}

# approval_waiting_runs <workflow file>
# Print the workflow's waiting runs as a JSON array of
# {id, attempt, ref, started}, oldest first. Every page must carry the same
# total_count and a workflow_runs list of runs with a documented status; the
# distinct runs read must number total_count (a run that changed state while
# the pages were read makes the listing incomplete), which may not exceed
# GitHub's cap for a status-filtered listing.
approval_waiting_runs() {
	local workflow="$1" pages
	if ! pages="$(gh api --paginate \
		"repos/${GITHUB_REPOSITORY}/actions/workflows/${workflow}/runs?status=waiting&per_page=100")"; then
		approval_unreadable "could not list the waiting runs of ${workflow}"
	fi
	if ! jq -sce --arg ts "$APPROVAL_TS_RE" --arg env "" --argjson cap "$APPROVAL_LISTING_CAP" "${APPROVAL_JQ_DEFS}"'
		def run: type == "object" and (.id | int) and (.run_attempt | int)
			and (.status | IN(statuses[]))
			and (.head_branch == null or (.head_branch | type == "string"))
			and (.run_started_at | ts);
		def page: type == "object"
			and (.total_count | type == "number" and . == floor and . >= 0)
			and (.workflow_runs | type == "array" and all(.[]; run));
		if all(.[]; page) then
			([.[].total_count] | unique) as $totals
			| ([.[].workflow_runs[]] | unique_by(.id)) as $runs
			# Exactly one total: no page at all (an empty answer) has none.
			| if ($totals | length) != 1 then error("totals differ")
			elif $totals[0] > $cap then error("capped")
			elif ($runs | length) != $totals[0] then error("incomplete")
			else $runs | map(select(.status == "waiting"))
				| sort_by(.run_started_at | fromdateiso8601)
				| map({id, attempt: .run_attempt, ref: (.head_branch // ""),
					started: .run_started_at})
			end
		else error("malformed") end' <<<"$pages" 2>/dev/null; then
		approval_unreadable "the waiting-run listing of ${workflow} is malformed, incomplete or over GitHub's ${APPROVAL_LISTING_CAP}-run limit"
	fi
}

# approval_pending_on_environment <run id> <run started at>
# Print {since, reviewers} for the run's pending deployment to
# APPROVAL_ENVIRONMENT that waits for required reviewers, or null when it
# does not wait on one: a deployment held only by a wait timer or another
# protection rule lists no reviewers, and nobody can approve it. `since` is
# wait_timer_started_at, or the run's start when GitHub gives none (never
# later than the real start of the wait, so the threshold is never missed).
# At most 20 reviewer names are kept.
approval_pending_on_environment() {
	local run_id="$1" started="$2" answer
	if ! answer="$(gh api "repos/${GITHUB_REPOSITORY}/actions/runs/${run_id}/pending_deployments")"; then
		approval_unreadable "could not read the pending deployments of run ${run_id}"
	fi
	if ! jq -sce --arg env "$APPROVAL_ENVIRONMENT" --arg ts "$APPROVAL_TS_RE" --arg started "$started" "${APPROVAL_JQ_DEFS}"'
		def reviewer: type == "object" and (
			(.type == "User" and (.reviewer | type == "object") and (.reviewer.login | login))
			or (.type == "Team" and (.reviewer | type == "object") and (.reviewer.slug | slug)));
		def pending: type == "object" and (.environment.name | envname)
			and (.wait_timer_started_at == null or (.wait_timer_started_at | ts))
			and (.reviewers | type == "array" and all(.[]; reviewer));
		one
		| if type == "array" and all(.[]; pending) then
			[.[] | select((.environment.name | same_env) and (.reviewers | length > 0))]
			| {found: (length > 0)} + (if length == 0 then {} else .[0]
				| {since: (.wait_timer_started_at // $started),
				   reviewers: [.reviewers[] | .reviewer.login // .reviewer.slug][:20]} end)
		else error("malformed") end' <<<"$answer" 2>/dev/null; then
		approval_unreadable "the pending deployments of run ${run_id} are malformed"
	fi
}

# approval_attempt <run id> <attempt>
# Print "<status> <conclusion|none> <run_started_at>" for one run attempt,
# or "deleted" when GitHub answers 404 (the run is gone; the waiting-run
# listing of the same tick proves the token can read the repository's runs).
approval_attempt() {
	local run_id="$1" attempt="$2" answer err status=0
	err="$(mktemp)"
	answer="$(gh api "repos/${GITHUB_REPOSITORY}/actions/runs/${run_id}/attempts/${attempt}" 2>"$err")" ||
		status=$?
	if ((status != 0)); then
		if grep -q 'HTTP 404' "$err"; then
			rm -f "$err"
			echo deleted
			return 0
		fi
		rm -f "$err"
		approval_unreadable "could not read run ${run_id} attempt ${attempt}"
	fi
	rm -f "$err"
	if ! jq -sre --arg ts "$APPROVAL_TS_RE" --arg env "" --argjson id "$run_id" --argjson n "$attempt" "${APPROVAL_JQ_DEFS}"'
		one
		| if type == "object" and .id == $id and .run_attempt == $n
			and (.status | IN(statuses[]))
			and (.run_started_at | ts)
			and (if .status == "completed" then .conclusion | IN(conclusions[])
				else .conclusion == null end)
		then "\(.status) \(.conclusion // "none") \(.run_started_at)"
		else error("malformed") end' <<<"$answer" 2>/dev/null; then
		approval_unreadable "run ${run_id} attempt ${attempt} is malformed"
	fi
}

# approval_latest_attempt <run id>: print the run's latest attempt number.
approval_latest_attempt() {
	local run_id="$1" answer
	if ! answer="$(gh api "repos/${GITHUB_REPOSITORY}/actions/runs/${run_id}")"; then
		approval_unreadable "could not read run ${run_id}"
	fi
	if ! jq -sre --argjson id "$run_id" --arg ts "$APPROVAL_TS_RE" --arg env "" "${APPROVAL_JQ_DEFS}"'
		one
		| if type == "object" and .id == $id and (.run_attempt | int)
		then .run_attempt else error("malformed") end' <<<"$answer" 2>/dev/null; then
		approval_unreadable "run ${run_id} is malformed"
	fi
}

# approval_reviews <run id>
# Print {approved, rejected, by, comment} for APPROVAL_ENVIRONMENT from the
# run's review history: counts of approved and rejected reviews (the history
# spans every attempt and carries no attempt or time), and the reviewer and
# comment of the rejection when the environment has exactly one. Every review
# must carry a documented state, its environments, a reviewer login and a
# comment string (at most 65536 characters).
approval_reviews() {
	local run_id="$1" answer
	if ! answer="$(gh api "repos/${GITHUB_REPOSITORY}/actions/runs/${run_id}/approvals")"; then
		approval_unreadable "could not read the review history of run ${run_id}"
	fi
	if ! jq -sce --arg env "$APPROVAL_ENVIRONMENT" --arg ts "$APPROVAL_TS_RE" "${APPROVAL_JQ_DEFS}"'
		def review: type == "object"
			and (.state | IN("approved", "rejected", "pending"))
			and (.environments | type == "array"
				and all(.[]; type == "object" and (.name | envname)))
			and (.user | type == "object") and (.user.login | login)
			and (.comment | type == "string" and length <= 65536);
		one
		| if type == "array" and all(.[]; review) then
			[.[] | select(any(.environments[]; .name | same_env))]
			| map(select(.state == "rejected")) as $rejected
			| {approved: map(select(.state == "approved")) | length,
			   rejected: ($rejected | length),
			   by: (if ($rejected | length) == 1 then $rejected[0].user.login else "" end),
			   comment: (if ($rejected | length) == 1 then $rejected[0].comment else "" end)}
		else error("malformed") end' <<<"$answer" 2>/dev/null; then
		approval_unreadable "the review history of run ${run_id} is malformed"
	fi
}

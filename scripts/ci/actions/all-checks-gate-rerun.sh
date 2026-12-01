#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Refresh failed gates after a successful later workflow attempt.
# Run only trusted default-branch code; never check out the triggering head.
# The caller must serialize handlers per gate and head SHA, without
# cancelling a running one. The delivery only wakes the handler: which gates
# to refresh is reconciled from the head's runs when it runs, so a waiting
# handler that a newer delivery replaces loses nothing, provided both run
# listings are shown complete. When they cannot be, or a run record is
# malformed, the handler fails red with the reason before any write.
# GATE_WORKFLOW is the gate's workflow file name (for example
# all-checks-gate.yml); GITHUB_WORKFLOW_REF names the companion itself.
set -euo pipefail
exec </dev/null

: "${GITHUB_REPOSITORY:?GITHUB_REPOSITORY is required}"
: "${GITHUB_EVENT_PATH:?GITHUB_EVENT_PATH is required}"
: "${GATE_WORKFLOW?GATE_WORKFLOW is required}"

# A bare workflow file name only: it goes into an API path, so no separator,
# no other extension and nothing a shell or URL would read as syntax.
valid_gate_workflow() {
	local LC_ALL=C name_re='^[A-Za-z0-9][A-Za-z0-9._-]{0,123}[.]ya?ml$'
	[[ "$1" =~ $name_re && ${#1} -le 128 ]]
}
if ! valid_gate_workflow "$GATE_WORKFLOW"; then
	echo "::error title=invalid gate-workflow::gate-workflow must be a workflow file name such as all-checks-gate.yml (letters, digits, . _ -; .yml or .yaml; at most 128 characters)"
	exit 1
fi
gate_path=".github/workflows/${GATE_WORKFLOW}"

# The companion's own workflow file, from <owner>/<repo>/<path>@<ref>.
self_ref="${GITHUB_WORKFLOW_REF:-}"
self_path="${self_ref%%@*}"
if [[ "$self_ref" != *@* || "$self_path" != "${GITHUB_REPOSITORY}/.github/workflows/"?* ]]; then
	echo "::error title=unknown companion workflow::GITHUB_WORKFLOW_REF does not name a workflow of ${GITHUB_REPOSITORY}"
	exit 1
fi
self_path="${self_path#"${GITHUB_REPOSITORY}/"}"

# The fields reconciliation reads, checked apart from any eligibility test:
# `problem` names the first missing or wrong-typed field of a run record.
readonly RUN_SHAPE='
def integer: type == "number" and . == floor;
def problem:
	if type != "object" then "a run is not an object"
	elif (.id | integer and . >= 1) | not then "a run has no positive integer id"
	else "run \(.id): " + (
		if (.path | type == "string" and . != "") | not then "path"
		elif (.head_sha | type == "string" and test("^[0-9a-f]{40}$")) | not then "head_sha"
		elif (.status | type == "string" and . != "") | not then "status"
		elif (.conclusion | type == "string" or . == null) | not then "conclusion"
		elif .status == "completed" and (.conclusion | type != "string") then "conclusion"
		elif (.run_attempt | integer and . >= 1) | not then "run_attempt"
		elif (.updated_at | type == "string" and (try (fromdateiso8601 | true) catch false)) | not then "updated_at"
		else empty end
	) + " is missing or malformed"
	end;'

trigger="$(jq -ce '.workflow_run' "$GITHUB_EVENT_PATH")"
# No refresh loops: the gate and the companion must never trigger it.
if ! jq -e --arg gate "$gate_path" --arg self "$self_path" '(.path | type == "string") and .path != $gate and .path != $self' <<<"$trigger" >/dev/null; then
	echo "::error title=refresh loop refused::the completed workflow is the gate (${gate_path}), this companion (${self_path}) or has no path; remove it from the workflow_run trigger list"
	exit 1
fi
problem="$(jq -r "${RUN_SHAPE}"' [problem] | first // empty' <<<"$trigger")"
if [[ -n "$problem" ]]; then
	echo "::error title=malformed event::workflow_run: ${problem}"
	exit 1
fi
if ! jq -e '.status == "completed" and .conclusion == "success" and .run_attempt > 1' <<<"$trigger" >/dev/null; then
	echo 'Not a successful later check attempt; nothing to refresh'
	exit 0
fi
sha="$(jq -r .head_sha <<<"$trigger")"
trigger_id="$(jq -r .id <<<"$trigger")"

# GitHub answers at most 1,000 runs for a head_sha search, and --paginate
# cannot reach past that, so a listing counts only when every page carries the
# same total below the cap and the de-duplicated runs number exactly that.
# Sets `listed` to the runs, or fails red with the reason; no write happens
# before both listings pass.
list_runs() {
	local what="$1" endpoint="$2" pages result problem
	if ! pages="$(gh api --paginate "$endpoint")"; then
		echo "::error title=run listing failed::could not list ${what}"
		return 1
	fi
	if ! result="$(jq -sc "${RUN_SHAPE}"'
		if length == 0 or any(.[]; type != "object"
			or (.total_count | integer and . >= 0 | not)
			or (.workflow_runs | type != "array"))
		then {error: "a page has no non-negative integer total_count and workflow_runs list"}
		elif ([.[].total_count] | unique | length) != 1
		then {error: "the total changed between pages, \([.[].total_count] | unique)"}
		elif .[0].total_count >= 1000
		then {error: "\(.[0].total_count) runs reported; the API returns at most 1,000 for one search, so the listing cannot be shown complete"}
		else .[0].total_count as $total | [.[].workflow_runs[]]
			| ([.[] | problem] | first) as $problem
			| if $problem != null then {error: $problem}
			elif (unique_by(.id) | length) != $total
			then {error: "\(unique_by(.id) | length) distinct runs retrieved of \($total) reported"}
			else {runs: unique_by(.id)} end
		end' <<<"$pages")"; then
		echo "::error title=run listing unreadable::the ${what} listing is not JSON"
		return 1
	fi
	problem="$(jq -r '.error // empty' <<<"$result")"
	if [[ -n "$problem" ]]; then
		echo "::error title=run listing incomplete or malformed::${what}: ${problem}"
		return 1
	fi
	listed="$(jq -c '.runs' <<<"$result")"
}

# Gates first, through the gate file's own endpoint: a head without a failed
# gate needs nothing else, however busy it is.
list_runs "gate runs" "repos/${GITHUB_REPOSITORY}/actions/workflows/${GATE_WORKFLOW}/runs?head_sha=${sha}&exclude_pull_requests=true&per_page=100" || exit 1
# The workflow file identifies the gate; its display name is the caller's.
gate_ids="$(jq -r --arg sha "$sha" --arg path "$gate_path" '.[] | select(.head_sha == $sha and .path == $path and .status == "completed" and .conclusion == "failure") | .id' <<<"$listed")"
if [[ -z "$gate_ids" ]]; then
	echo "No failed gate on ${sha}; nothing to refresh"
	exit 0
fi

# Reconcile from the head's current runs, not from this delivery alone. A
# newer delivery replaces a handler still waiting in the concurrency group,
# and GitHub does not guarantee start order, so the handler that runs must
# refresh every gate any standing later-attempt success has outdated.
list_runs "runs on the head" "repos/${GITHUB_REPOSITORY}/actions/runs?head_sha=${sha}&exclude_pull_requests=true&per_page=100" || exit 1
# The run that woke this handler is on the head; a listing without it is not
# the head's runs, whatever its count says.
if ! jq -e --argjson id "$trigger_id" 'any(.[]; .id == $id)' <<<"$listed" >/dev/null; then
	echo "::error title=run listing incomplete or malformed::runs on the head: the triggering run ${trigger_id} is not listed"
	exit 1
fi
# The newest success that is the latest attempt of a later-attempt run, on
# this head, from neither the gate nor this companion. A run retried again
# since its success no longer stands; its newer attempt decides.
latest="$(jq -r --arg sha "$sha" --arg gate "$gate_path" --arg self "$self_path" '
	[.[] | select(.head_sha == $sha and .path != $gate and .path != $self
		and .status == "completed" and .conclusion == "success" and .run_attempt > 1)
	| .updated_at | fromdateiso8601] | max // "none"
	' <<<"$listed")"
if [[ "$latest" == none ]]; then
	echo "No successful later attempt stands on ${sha}; nothing to refresh"
	exit 0
fi

# Refresh one gate: 0 when refreshed or not eligible, 1 on failure. It runs
# inside an `if`, where set -e is suspended, so every step checks itself.
refresh_gate() {
	local gate_id="$1" gate verdict attempt fresh verified=false
	# Re-read immediately before writing, rather than trusting the listing.
	if ! gate="$(gh api "repos/${GITHUB_REPOSITORY}/actions/runs/${gate_id}")"; then
		echo "Could not read gate ${gate_id}" >&2
		return 1
	fi
	# The shape is checked first, so the eligibility test below only ever sees
	# a well-formed run and a false answer means "not eligible". Only a gate
	# that failed before the newest standing success is outdated; one that
	# failed after it already judged that success (replay-safe). Any jq error
	# (the answer is not JSON) fails the gate rather than skipping it.
	if ! verdict="$(jq -r --arg sha "$sha" --arg path "$gate_path" --argjson latest "$latest" "${RUN_SHAPE}"'
		([problem] | first) as $problem
		| if $problem != null then "malformed: \($problem)"
		elif .head_sha == $sha and .path == $path
			and .status == "completed" and .conclusion == "failure"
			and (.updated_at | fromdateiso8601) < $latest
		then "eligible" else "skip" end' <<<"$gate")"; then
		echo "Gate ${gate_id} re-read is not JSON" >&2
		return 1
	fi
	case "$verdict" in
	eligible) ;;
	skip) return 0 ;;
	*)
		echo "Gate ${gate_id} re-read: ${verdict#malformed: }" >&2
		return 1
		;;
	esac
	attempt="$(jq -r .run_attempt <<<"$gate")"
	# No automatic POST retry: an ambiguous response may already have applied.
	if ! gh api --method POST "repos/${GITHUB_REPOSITORY}/actions/runs/${gate_id}/rerun-failed-jobs"; then
		echo "Rerun request for gate ${gate_id} failed; not retrying" >&2
		return 1
	fi
	for _ in 1 2 3 4 5; do
		# Only the read is repeated; a failed read counts as not yet verified.
		if fresh="$(gh api "repos/${GITHUB_REPOSITORY}/actions/runs/${gate_id}")" &&
			jq -e --argjson attempt "$attempt" '.run_attempt > $attempt or (.status != "completed" and (.status == "queued" or .status == "in_progress" or .status == "requested" or .status == "pending" or .status == "waiting"))' <<<"$fresh" >/dev/null; then
			verified=true
			break
		fi
		sleep 2
	done
	if [[ "$verified" != true ]]; then
		echo "Could not verify rerun of gate ${gate_id}" >&2
		return 1
	fi
	echo "Re-ran gate ${gate_id} attempt ${attempt}"
}

# Gates are independent: one failure must not leave the others unrefreshed.
failed=()
while read -r gate_id; do
	if ! refresh_gate "$gate_id"; then
		failed+=("$gate_id")
	fi
done <<<"$gate_ids"
if ((${#failed[@]} > 0)); then
	echo "Failed to refresh gate(s): ${failed[*]}" >&2
	exit 1
fi

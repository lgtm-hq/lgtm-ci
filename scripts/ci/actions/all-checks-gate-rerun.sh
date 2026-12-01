#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Refresh failed gates after a successful later workflow attempt.
# Run only trusted default-branch code; never check out the triggering head.
# The caller must serialize handlers per gate and head SHA, without
# cancelling a running one. The delivery only wakes the handler: which gates
# to refresh is reconciled from the head's runs when it runs, so a waiting
# handler that a newer delivery replaces loses nothing.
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

trigger="$(jq -ce '.workflow_run' "$GITHUB_EVENT_PATH")"
# No refresh loops: the gate and the companion must never trigger it.
if ! jq -e --arg gate "$gate_path" --arg self "$self_path" '(.path | type == "string") and .path != $gate and .path != $self' <<<"$trigger" >/dev/null; then
	echo "::error title=refresh loop refused::the completed workflow is the gate (${gate_path}), this companion (${self_path}) or has no path; remove it from the workflow_run trigger list"
	exit 1
fi
if ! jq -e '.status == "completed" and .conclusion == "success" and .run_attempt > 1' <<<"$trigger" >/dev/null; then
	echo 'Not a successful later check attempt; nothing to refresh'
	exit 0
fi
sha="$(jq -r .head_sha <<<"$trigger")"
[[ "$sha" =~ ^[0-9a-f]{40}$ ]] || exit 1

# Reconcile from the head's current runs, not from this delivery alone. A
# newer delivery replaces a handler still waiting in the concurrency group,
# and GitHub does not guarantee start order, so the handler that runs must
# refresh every gate any standing later-attempt success has outdated. Every
# run of the head SHA, all workflows and event lanes, in one paginated read.
runs="$(gh api --paginate "repos/${GITHUB_REPOSITORY}/actions/runs?head_sha=${sha}&exclude_pull_requests=true&per_page=100" --jq '.workflow_runs[]' | jq -s 'unique_by(.id)')"
# The newest success that is the latest attempt of a later-attempt run, on
# this head, from neither the gate nor this companion. A run retried again
# since its success no longer stands; its newer attempt decides.
# A malformed timestamp is a jq error, which fails the handler.
latest="$(jq -r --arg sha "$sha" --arg gate "$gate_path" --arg self "$self_path" '
	[.[] | select(.head_sha == $sha and (.path | type == "string")
		and .path != $gate and .path != $self
		and .status == "completed" and .conclusion == "success"
		and (.run_attempt | type == "number") and .run_attempt > 1)
	| .updated_at | fromdateiso8601] | max // "none"
	' <<<"$runs")"
if [[ "$latest" == none ]]; then
	echo "No successful later attempt stands on ${sha}; nothing to refresh"
	exit 0
fi
# The workflow file identifies the gate; its display name is the caller's.
gate_ids="$(jq -r --arg sha "$sha" --arg path "$gate_path" '.[] | select(.head_sha == $sha and .path == $path) | .id | select(type == "number")' <<<"$runs")"

# Refresh one gate: 0 when refreshed or not eligible, 1 on failure. It runs
# inside an `if`, where set -e is suspended, so every step checks itself.
refresh_gate() {
	local gate_id="$1" gate attempt fresh verified=false
	# Re-read immediately before writing, rather than trusting the listing.
	if ! gate="$(gh api "repos/${GITHUB_REPOSITORY}/actions/runs/${gate_id}")"; then
		echo "Could not read gate ${gate_id}" >&2
		return 1
	fi
	# Only a gate that failed before the newest standing success is outdated;
	# one that failed after it already judged that success (replay-safe).
	if ! jq -e --arg sha "$sha" --arg path "$gate_path" --argjson latest "$latest" '
		.head_sha == $sha and .path == $path
		and .status == "completed" and .conclusion == "failure"
		and (.updated_at | fromdateiso8601) < $latest
		' <<<"$gate" >/dev/null; then
		return 0
	fi
	if ! attempt="$(jq -er '.run_attempt | select(type == "number" and . >= 1)' <<<"$gate")"; then
		echo "Gate ${gate_id} has no valid run_attempt" >&2
		return 1
	fi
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
	[[ -n "$gate_id" ]] || continue
	if ! refresh_gate "$gate_id"; then
		failed+=("$gate_id")
	fi
done <<<"$gate_ids"
if ((${#failed[@]} > 0)); then
	echo "Failed to refresh gate(s): ${failed[*]}" >&2
	exit 1
fi

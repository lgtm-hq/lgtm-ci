#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Report runs of one workflow left waiting for an environment
#          approval (#1763). Called on a schedule by
#          reusable-pending-approval-reporter.yml.
#
# Each tick:
#   1. files one issue per run attempt that has waited THRESHOLD_MINUTES or
#      longer for a required reviewer of APPROVAL_ENVIRONMENT;
#   2. closes an open issue whose attempt concluded successfully, or writes a
#      rejection, expiry, cancellation or failure into it once and leaves it
#      open.
#
# The issue's first line is the whole state:
#   <!-- lgtm-ci:pending-approval:<key> run=N attempt=N approved=N rejected=N since=N -->
# GitHub's review history of a run carries no attempt or time, so the counts
# of reviews at filing are the baseline: only later ones belong to this wait.
#
# State that cannot be read fails the job with an "unreadable" error; it never
# reads as "nothing waiting". One unreadable run does not stop the others.
#
# Environment (validated before any API call):
#   GH_TOKEN               token with actions: read and issues: write
#   GITHUB_REPOSITORY      owner/name of the calling repository
#   WATCH_WORKFLOW         workflow file name, e.g. publish.yml
#   APPROVAL_ENVIRONMENT   environment name, e.g. pypi
#   THRESHOLD_MINUTES      1 to 43200 (30 days)
#   TRACKING_KEY           lower-case key for markers and titles, e.g. publish
#   FAILURE_ISSUE_LABELS   comma-separated labels; missing ones are skipped

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=../lib/log.sh
source "$SCRIPT_DIR/../lib/log.sh"
# shellcheck source=../lib/github/summary.sh
source "$SCRIPT_DIR/../lib/github/summary.sh"
# shellcheck source=../lib/github/comment_sanitize.sh
source "$SCRIPT_DIR/../lib/github/comment_sanitize.sh"

readonly MARKER="lgtm-ci:pending-approval"
# The login GitHub shows for issues opened with GITHUB_TOKEN. Only those
# count, so nobody else can plant a marker.
readonly BOT="github-actions[bot]"
# GitHub fails a job at 30 days; a day of slack covers timestamp skew.
readonly EXPIRED_AFTER_SECONDS=$((29 * 24 * 3600))

refuse() {
	echo "::error title=invalid $1::$2"
	exit 1
}

validate_inputs() {
	local LC_ALL=C
	local workflow_re='^[A-Za-z0-9][A-Za-z0-9._-]{0,123}[.]ya?ml$'
	local env_re='^[A-Za-z0-9._-]+( [A-Za-z0-9._-]+)*$'
	[[ -n "${GH_TOKEN:-}" ]] || refuse token "GH_TOKEN is required"
	[[ "${GITHUB_REPOSITORY:-}" =~ ^[A-Za-z0-9-]+/[A-Za-z0-9._-]+$ ]] ||
		refuse repository "GITHUB_REPOSITORY must be owner/name"
	[[ "${WATCH_WORKFLOW:-}" =~ $workflow_re ]] ||
		refuse workflow "workflow must be a workflow file name such as publish.yml"
	[[ "${APPROVAL_ENVIRONMENT:-}" =~ $env_re && ${#APPROVAL_ENVIRONMENT} -le 255 ]] ||
		refuse environment "environment must be letters, digits, '.', '_', '-' and inner spaces"
	if [[ ! "${THRESHOLD_MINUTES:-}" =~ ^[1-9][0-9]{0,4}$ ]] || ((THRESHOLD_MINUTES > 43200)); then
		refuse threshold-minutes "threshold-minutes must be a whole number from 1 to 43200"
	fi
	[[ "${TRACKING_KEY:-}" =~ ^[a-z0-9][a-z0-9-]{0,62}$ ]] ||
		refuse tracking-key "tracking-key must be 1 to 63 lower-case letters, digits or '-'"
}

# read_api <what> <endpoint> <jq filter>
# Print the filter's result over the array of every response page. A failed
# request or an unexpected shape is an "unreadable" error and returns 1. The
# filter can use must(condition) and $env and $key.
read_api() {
	local what="$1" endpoint="$2" filter="$3" raw
	if raw="$("$SCRIPT_DIR/../lib/github/run-gh" api --paginate "repos/${GITHUB_REPOSITORY}/${endpoint}")" &&
		jq -sce --arg env "$APPROVAL_ENVIRONMENT" --arg key "$TRACKING_KEY" \
			"def must(c): if c then . else error(\"unexpected shape\") end;
			def same_env: ascii_downcase == (\$env | ascii_downcase);
			must(length > 0) | ${filter}" <<<"$raw" 2>/dev/null; then
		return 0
	fi
	echo "::error title=unreadable approval state::could not read ${what};" \
		"nothing is reported or resolved from it" >&2
	return 1
}

# list_issues <query>: this key's marked issues as [{number, body, run, ...}].
list_issues() {
	read_api "the repository's issues" \
		"issues?creator=github-actions%5Bbot%5D&per_page=100&$1" "
		map(must(type == \"array\")) | add
		| map(select(.pull_request == null and .user.login == \"${BOT}\" and .user.type == \"Bot\")
			| {number, body: (.body // \"\")}
			| . + (.body | capture(\"^<!-- ${MARKER}:\" + \$key
				+ \" run=(?<run>[0-9]+) attempt=(?<attempt>[0-9]+) approved=(?<approved>[0-9]+)\"
				+ \" rejected=(?<rejected>[0-9]+) since=(?<since>[0-9]+) -->\")))"
}

# review_counts <run id>: people's approvals and rejections of the environment.
# GitHub lists an elapsed wait timer as an approval by the Actions bot.
review_counts() {
	read_api "the review history of run $1" "actions/runs/$1/approvals" "
		map(must(type == \"array\")) | add
		| map(must((.state | type) == \"string\" and (.environments | type) == \"array\")
			| select(.user.login != \"${BOT}\" and any(.environments[]; .name | same_env)))
		| {approved: map(select(.state == \"approved\")) | length,
		   rejected: map(select(.state == \"rejected\")) | length}"
}

run_url() {
	printf '%s/%s/actions/runs/%s' "${GITHUB_SERVER_URL:-https://github.com}" "$GITHUB_REPOSITORY" "$1"
}

add_labels() {
	local issue="$1" label
	local -a labels
	IFS=',' read -ra labels <<<"${FAILURE_ISSUE_LABELS:-}"
	for label in "${labels[@]+"${labels[@]}"}"; do
		label="$(printf '%s\n' "$label" | sed 's/^[[:space:]]*//;s/[[:space:]]*$//')"
		[[ -n "$label" ]] || continue
		"$SCRIPT_DIR/../lib/github/run-gh" issue edit "$issue" --repo "$GITHUB_REPOSITORY" --add-label "$label" >/dev/null 2>&1 ||
			log_warn "Could not add the label '${label}' to ${issue}"
	done
}

# title_safe <ref>: plain ASCII, so it can go into an issue title as it is.
title_safe() {
	local LC_ALL=C
	[[ "$1" =~ ^[A-Za-z0-9][A-Za-z0-9._/+-]{0,99}$ ]]
}

# report_run <run id> <attempt> <ref>: file the issue if the wait is over the
# threshold. Called with `||`, so errexit is off: every read returns itself.
report_run() {
	local run="$1" attempt="$2" ref="$3" since reviews pending waited title body issue
	# The job's creation is when its wait started; the run's start would count
	# the build before it. Reviews are read before the pending deployments, so
	# one that lands in between ends the wait instead of joining the baseline.
	since="$(read_api "the jobs of run ${run}" \
		"actions/runs/${run}/attempts/${attempt}/jobs?per_page=100" '
		[.[] | .jobs | must(type == "array") | .[] | select(.status == "waiting")
			| .created_at | fromdateiso8601] | {since: min}')" || return 1
	reviews="$(review_counts "$run")" || return 1
	pending="$(read_api "the pending deployments of run ${run}" "actions/runs/${run}/pending_deployments" '
		map(must(type == "array")) | add
		| map(must((.environment.name | type) == "string" and (.reviewers | type) == "array"))
		| {pending: any(.[]; (.environment.name | same_env) and (.reviewers | length) > 0)}')" || return 1
	if [[ "$(jq -r .pending <<<"$pending")" != true ]]; then
		log_info "Run ${run} is not waiting for a reviewer of ${APPROVAL_ENVIRONMENT}"
		return 0
	fi
	since="$(jq -r '.since // empty' <<<"$since")"
	if [[ -z "$since" ]]; then
		echo "::error title=unreadable approval state::run ${run} has a pending deployment but no waiting job" >&2
		return 1
	fi
	waited=$((($(date -u +%s) - since) / 60))
	if ((waited < THRESHOLD_MINUTES)); then
		add_github_summary "- Run ${run}: waiting ${waited} min, under the threshold"
		return 0
	fi
	title="run ${run}"
	! title_safe "$ref" || title="$ref"
	body="<!-- ${MARKER}:${TRACKING_KEY} run=${run} attempt=${attempt}"
	body+=" approved=$(jq -r .approved <<<"$reviews") rejected=$(jq -r .rejected <<<"$reviews")"
	body+=" since=${since} -->

## Summary

Run [${run}]($(run_url "$run")) of \`${WATCH_WORKFLOW}\` (attempt ${attempt}, ref $(RUN_REF="$ref" comment_sanitize code --env RUN_REF)) has waited ${waited} minutes for an approval of the \`${APPROVAL_ENVIRONMENT}\` environment (threshold: ${THRESHOLD_MINUTES} minutes).

## What stays open

Until a reviewer decides, or GitHub fails the job after 30 days, the run stays unfinished: jobs that \`needs\` the waiting job (a release failure notifier included) do not start, and any concurrency group the run holds stays held.

## Next step

Open the run and approve or reject the deployment. This issue closes itself when the attempt concludes successfully; any other ending is written here and the issue stays open."
	if ! issue="$("$SCRIPT_DIR/../lib/github/run-gh" issue create --repo "$GITHUB_REPOSITORY" \
		--title "fix(release): ${APPROVAL_ENVIRONMENT} approval pending for ${title} (${TRACKING_KEY})" \
		--body "$body")"; then
		log_error "Could not file the issue for run ${run}"
		return 1
	fi
	add_labels "$issue"
	log_success "Filed ${issue} for run ${run}"
	add_github_summary "- Run ${run}: waiting ${waited} min, issue filed"
}

# resolve_issue <number> <run> <attempt> <approved> <rejected> <since> <body>
# Close or annotate the issue once its run attempt has concluded.
resolve_issue() {
	local number="$1" run="$2" attempt="$3" approved="$4" rejected="$5" since="$6" body="$7"
	local state conclusion reviews outcome tag posted
	state="$(read_api "run ${run} attempt ${attempt}" "actions/runs/${run}/attempts/${attempt}" '
		.[0] | must((.status | type) == "string" and (.updated_at | type) == "string")
		| must(.status != "completed" or (.conclusion | type == "string" and test("^[a-z_]+$")))
		| {status, conclusion, ended: (.updated_at | fromdateiso8601)}')" || return 1
	[[ "$(jq -r .status <<<"$state")" == completed ]] || return 0
	conclusion="$(jq -r .conclusion <<<"$state")"
	# Success first: the review history spans re-runs, and a later rejection
	# must not keep a green attempt's issue open.
	if [[ "$conclusion" == success ]]; then
		if ! "$SCRIPT_DIR/../lib/github/run-gh" issue close "$number" --repo "$GITHUB_REPOSITORY" --reason completed \
			--comment "Resolved: [run ${run}]($(run_url "$run")) attempt ${attempt} concluded successfully." >/dev/null; then
			log_error "Could not close issue #${number}"
			return 1
		fi
		add_github_summary "- Run ${run}: concluded successfully, issue #${number} closed"
		return 0
	fi
	reviews="$(review_counts "$run")" || return 1
	if (($(jq -r .rejected <<<"$reviews") > rejected)); then
		outcome="Rejected: a reviewer rejected the deployment to \`${APPROVAL_ENVIRONMENT}\`."
	elif (($(jq -r .approved <<<"$reviews") > approved)); then
		outcome="Approved, but the run concluded \`${conclusion}\`."
	elif [[ "$conclusion" == cancelled ]]; then
		outcome="Cancelled: the run was cancelled before anyone approved the deployment to \`${APPROVAL_ENVIRONMENT}\`."
	elif (($(jq -r .ended <<<"$state") - since >= EXPIRED_AFTER_SECONDS)); then
		outcome="Expired: nobody approved the deployment to \`${APPROVAL_ENVIRONMENT}\` within GitHub's 30-day limit."
	else
		outcome="Ended without approval: the run concluded \`${conclusion}\`."
	fi
	# Comment first, as it is what notifies, then retire the marker; the issue
	# stays open for a person. The comment carries its own marker, so a failed
	# edit is retried without posting the outcome again.
	tag="<!-- ${MARKER}-outcome:run=${run} attempt=${attempt} -->"
	posted="$(read_api "the comments of issue #${number}" "issues/${number}/comments?per_page=100" "
		map(must(type == \"array\")) | add
		| {posted: any(.[]; .user.login == \"${BOT}\" and .user.type == \"Bot\"
			and ((.body // \"\") | startswith(\"${tag}\")))}")" || return 1
	if [[ "$(jq -r .posted <<<"$posted")" != true ]] &&
		! "$SCRIPT_DIR/../lib/github/run-gh" issue comment "$number" --repo "$GITHUB_REPOSITORY" --body "${tag}
${outcome} Run: $(run_url "$run")" >/dev/null; then
		log_error "Could not comment the outcome on issue #${number}"
		return 1
	fi
	if ! "$SCRIPT_DIR/../lib/github/run-gh" issue edit "$number" --repo "$GITHUB_REPOSITORY" \
		--body "${body/"${MARKER}:"/"${MARKER}-ended:"}

## Outcome

${outcome}" >/dev/null; then
		log_error "Could not record the outcome in issue #${number}"
		return 1
	fi
	add_github_summary "- Run ${run}: outcome recorded in issue #${number}"
}

main() {
	local open runs closed='[]' since id attempt ref row failed=0
	validate_inputs
	add_github_summary "## Pending approvals: ${WATCH_WORKFLOW} on ${APPROVAL_ENVIRONMENT}"
	open="$(list_issues state=open)" || exit 1
	runs="$(read_api "the waiting runs of ${WATCH_WORKFLOW}" \
		"actions/workflows/${WATCH_WORKFLOW}/runs?status=waiting&per_page=100" '
		[.[] | .workflow_runs | must(type == "array") | .[]
			| must((.id | type) == "number" and (.run_attempt | type) == "number"
				and (.run_started_at | type) == "string")]
		| unique_by(.id)')" || exit 1
	if [[ "$runs" != '[]' ]]; then
		# An issue closed by hand while its run still waits is not filed again.
		since="$(jq -r 'map(.run_started_at) | min' <<<"$runs")"
		closed="$(list_issues "state=closed&since=${since}")" || exit 1
	fi
	add_github_summary "- Waiting runs: $(jq length <<<"$runs")"

	while IFS=$'\t' read -r id attempt ref <&3; do
		if jq -e --arg run "$id" --arg attempt "$attempt" \
			'any(.[]; .run == $run and .attempt == $attempt)' \
			<<<"$(jq -s add <<<"$open $closed")" >/dev/null; then
			add_github_summary "- Run ${id}: already reported"
			continue
		fi
		report_run "$id" "$attempt" "$ref" || failed=1
	done 3< <(jq -r '.[] | [.id, .run_attempt, .head_branch // ""] | @tsv' <<<"$runs")

	while IFS= read -r row <&3; do
		resolve_issue "$(jq -r .number <<<"$row")" "$(jq -r .run <<<"$row")" \
			"$(jq -r .attempt <<<"$row")" "$(jq -r .approved <<<"$row")" \
			"$(jq -r .rejected <<<"$row")" "$(jq -r .since <<<"$row")" \
			"$(jq -r .body <<<"$row")" || failed=1
	done 3< <(jq -c '.[]' <<<"$open")

	exit "$failed"
}

main "$@"

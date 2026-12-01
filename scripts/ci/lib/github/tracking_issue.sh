#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Keep one tracking issue in step with a scheduled check's result.
#
# Shared by the scheduled maintenance checks that open, update and close one
# tracking issue (results-hosts-drift.sh #1498, egress-dns-check.sh #1548),
# and by report-pending-approval.sh (#1763), which keeps one per run.
#
# The tracking issue is the lowest-numbered open issue opened by
# github-actions[bot] whose body carries TRACKING_ISSUE_MARKER. Every page of
# the issues API is read (not the search index, which lags).
#
# Usage:
#   source "$SCRIPT_DIR/../lib/github/tracking_issue.sh"
#   TRACKING_ISSUE_MARKER="<!-- lgtm-ci:my-check -->"
#   TRACKING_ISSUE_TITLE="fix(...): ..."
#   TRACKING_ISSUE_NAME="my check"        # "Opened the <name> tracking issue"
#   TRACKING_ISSUE_CHECK="my check"       # "The <check> wrote no issue body"
#   tracking_issue_close "<log line when there is nothing to close>" "<comment>"
#   tracking_issue_upsert "$body_file" "<subject of the comment on a change>"
#   tracking_issue_markers "<marker prefix>" [<since>]  # "<number> <marker>" lines
#   tracking_issue_create "$body_file" [--label NAME ...]
#
# Every function needs GH_TOKEN and GITHUB_REPOSITORY. A listing or read error
# exits 2 before any write, so a transient API error never opens a duplicate.
# A failed write (create, edit, comment, close) also exits 2: the callers use
# 1 for "the check found a difference", which a failed write must never read
# as (#1644). An update is two requests, edit then comment; when the comment
# fails the body is already replaced, and the log says so.

[[ -n "${_LGTM_CI_GITHUB_TRACKING_ISSUE_LOADED:-}" ]] && return 0
readonly _LGTM_CI_GITHUB_TRACKING_ISSUE_LOADED=1

# shellcheck source=../log.sh
source "$(dirname "${BASH_SOURCE[0]}")/../log.sh"

# The login GitHub shows for issues opened with GITHUB_TOKEN.
readonly TRACKING_ISSUE_AUTHOR="github-actions[bot]"

# jq prefix of every listing filter: one page must be a list of issues with a
# positive integer number, an author login and type, and a string or null
# body, or the listing fails. A malformed page is never read as "no tracker".
readonly TRACKING_ISSUE_PAGE_JQ='if type == "array" and all(.[]; type == "object"
	and (.number | type == "number" and . == floor and . > 0)
	and (.user | type == "object") and (.user.login | type == "string")
	and (.user.type | type == "string")
	and (.body == null or (.body | type == "string")))
	then .[] else error("malformed issue listing") end'

# Print the link to this run, or "(local run)" outside Actions.
tracking_issue_run_url() {
	if [[ -n "${GITHUB_RUN_ID:-}" ]]; then
		echo "${GITHUB_SERVER_URL:-https://github.com}/${GITHUB_REPOSITORY}/actions/runs/${GITHUB_RUN_ID}"
	else
		echo "(local run)"
	fi
}

# Print the number of the open tracking issue, or nothing. Every page of
# open issues is read (`gh api --paginate`, which follows the Link header to
# the last page and fails on any page error), so the tracker cannot fall
# outside a listing limit. Only an issue that GITHUB_TOKEN itself opened
# (TRACKING_ISSUE_AUTHOR, a Bot) counts, so nobody else can plant the marker.
# The lowest matching number wins. Any listing error or malformed page exits
# 2 before a write.
tracking_issue_find() {
	local filter listing number lowest=""
	local marker_shape='^<!-- [a-z0-9:-]+ -->$'
	if [[ ! "${TRACKING_ISSUE_MARKER:-}" =~ $marker_shape ]]; then
		log_error "TRACKING_ISSUE_MARKER is missing or malformed"
		exit 2
	fi
	# The marker (checked above) and author contain no `"` or `\`, so they
	# embed verbatim.
	filter="${TRACKING_ISSUE_PAGE_JQ} | $(printf 'select(.pull_request == null and .user.login == "%s" and .user.type == "Bot" and ((.body // "") | contains("%s"))) | .number' \
		"$TRACKING_ISSUE_AUTHOR" "$TRACKING_ISSUE_MARKER")"
	if ! listing="$(gh api --paginate \
		"repos/${GITHUB_REPOSITORY}/issues?state=open&per_page=100" \
		--jq "$filter")"; then
		log_error "Could not list every open issue in ${GITHUB_REPOSITORY}"
		exit 2
	fi
	while IFS= read -r number; do
		[[ -z "$number" ]] && continue
		if [[ -z "$lowest" ]] || ((number < lowest)); then
			lowest="$number"
		fi
	done <<<"$listing"
	printf '%s' "$lowest"
}

# tracking_issue_markers <marker prefix> [<since>]
# Print "<number> <marker>" for each open issue that GITHUB_TOKEN opened
# (TRACKING_ISSUE_AUTHOR, a Bot) whose body carries a marker
# "<!-- <prefix><suffix> -->", where the suffix is [a-z0-9:-]; the first such
# marker of each body counts. With <since> (an API timestamp such as
# 2026-01-02T03:04:05Z) closed issues count too, of both states only those
# updated at or after it. Every page is read, as in tracking_issue_find, and
# any listing error or malformed page exits 2 before a write.
tracking_issue_markers() {
	local prefix="${1:-}" since="${2-}" filter listing
	local prefix_shape='^[a-z0-9][a-z0-9:-]*:$'
	local since_shape='^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$'
	local query="state=open"
	if [[ ! "$prefix" =~ $prefix_shape ]]; then
		log_error "The tracking-issue marker prefix is missing or malformed"
		exit 2
	fi
	if (($# > 1)); then
		if [[ ! "$since" =~ $since_shape ]]; then
			log_error "The tracking-issue listing start is not an API timestamp"
			exit 2
		fi
		query="state=all&since=${since}"
	fi
	# The prefix (checked above) and author contain no `"`, `\` or regex
	# syntax but `-` and `:`, which are literal outside a bracket expression.
	filter="${TRACKING_ISSUE_PAGE_JQ} | $(printf 'select(.pull_request == null and .user.login == "%s" and .user.type == "Bot") | "\\(.number) " + (((.body // "") | [match("<!-- %s[a-z0-9:-]+ -->").string] | first) // empty)' \
		"$TRACKING_ISSUE_AUTHOR" "$prefix")"
	if ! listing="$(gh api --paginate \
		"repos/${GITHUB_REPOSITORY}/issues?${query}&per_page=100" \
		--jq "$filter")"; then
		log_error "Could not list every issue (${query}) in ${GITHUB_REPOSITORY}"
		exit 2
	fi
	[[ -z "$listing" ]] || printf '%s\n' "$listing"
}

# tracking_issue_create <body file> [gh issue create arguments...]
# Open a tracking issue titled TRACKING_ISSUE_TITLE with the body; extra
# arguments (such as --label pairs from issue_labels.sh) are passed on.
tracking_issue_create() {
	local body_file="$1"
	shift
	if ! gh issue create \
		--repo "$GITHUB_REPOSITORY" \
		--title "$TRACKING_ISSUE_TITLE" \
		--body-file "$body_file" "$@" >/dev/null; then
		log_error "Could not open the ${TRACKING_ISSUE_NAME} tracking issue"
		exit 2
	fi
	log_success "Opened the ${TRACKING_ISSUE_NAME} tracking issue"
}

# tracking_issue_read_current <number> <marker prefix> <marker>
# Read one issue again just before a write to it. Set TRACKING_ISSUE_BODY and
# succeed when the issue is still open, was opened by GITHUB_TOKEN
# (TRACKING_ISSUE_AUTHOR, a Bot), is not a pull request, and the first marker
# of its body with <marker prefix> is still <marker> ("<!-- ... -->"). Return 1
# when any of that changed since it was listed (a person closed it, or edited
# its marker): the caller then writes nothing. A failed read or an answer
# that is not one issue object exits 2.
tracking_issue_read_current() {
	local number="$1" prefix="$2" marker="$3" answer verdict
	if ! answer="$(gh api "repos/${GITHUB_REPOSITORY}/issues/${number}")"; then
		log_error "Could not read issue #${number}"
		exit 2
	fi
	if ! verdict="$(jq -sce --argjson n "$number" --arg author "$TRACKING_ISSUE_AUTHOR" \
		--arg prefix "$prefix" --arg marker "$marker" '
		if length == 1 and (.[0] | type == "object" and .number == $n
			and (.state | IN("open", "closed"))
			and (.user | type == "object") and (.user.login | type == "string")
			and (.user.type | type == "string")
			and (.body | type == "string"))
		then .[0]
			| {current: (.state == "open" and .pull_request == null
				and .user.login == $author and .user.type == "Bot"
				and ([.body | match("<!-- " + $prefix + "[a-z0-9:-]+ -->").string]
					| first) == $marker),
			   body}
		else error("malformed") end' <<<"$answer" 2>/dev/null)"; then
		log_error "Issue #${number} is malformed; nothing was written to it"
		exit 2
	fi
	if [[ "$(jq -r .current <<<"$verdict")" != true ]]; then
		log_warn "Issue #${number} changed since it was listed (closed, or its marker changed); nothing was written to it"
		return 1
	fi
	TRACKING_ISSUE_BODY="$(jq -r .body <<<"$verdict")"
}

# tracking_issue_close <nothing-to-close log line> <closing comment>
# Close the open tracking issue, if any. The run link is appended to the
# comment.
tracking_issue_close() {
	local clean_log="$1" comment="$2"
	local number
	number="$(tracking_issue_find)"
	if [[ -z "$number" ]]; then
		log_info "$clean_log"
		return 0
	fi
	if ! gh issue close "$number" \
		--repo "$GITHUB_REPOSITORY" \
		--reason completed \
		--comment "${comment} Closed by $(tracking_issue_run_url)." >/dev/null; then
		log_error "Could not close tracking issue #${number}"
		exit 2
	fi
	log_success "Closed tracking issue #${number}"
}

# tracking_issue_upsert <body file> <subject>
# Open the tracking issue with the body, or replace the open one's body when
# it differs and comment that "the <subject> changed". An identical body is
# left alone, so an unchanged result never adds noise.
tracking_issue_upsert() {
	local body_file="$1" subject="$2"
	local number current
	# Unset under `set -u` would abort with status 1, which callers read as
	# "the check found a difference".
	if [[ -z "${TRACKING_ISSUE_TITLE:-}" || -z "${TRACKING_ISSUE_NAME:-}" ]]; then
		log_error "TRACKING_ISSUE_TITLE and TRACKING_ISSUE_NAME are required"
		exit 2
	fi
	if [[ ! -s "$body_file" ]]; then
		log_error "The ${TRACKING_ISSUE_CHECK:-check} wrote no issue body; no issue was changed"
		exit 2
	fi
	number="$(tracking_issue_find)"
	if [[ -z "$number" ]]; then
		tracking_issue_create "$body_file"
		return 0
	fi
	if ! current="$(gh issue view "$number" --repo "$GITHUB_REPOSITORY" --json body --jq .body)"; then
		log_error "Could not read tracking issue #${number}"
		exit 2
	fi
	if [[ "$current" == "$(cat "$body_file")" ]]; then
		log_info "Tracking issue #${number} already lists this ${subject}"
		return 0
	fi
	if ! gh issue edit "$number" --repo "$GITHUB_REPOSITORY" --body-file "$body_file" >/dev/null; then
		log_error "Could not update tracking issue #${number}; its body is unchanged"
		exit 2
	fi
	if ! gh issue comment "$number" \
		--repo "$GITHUB_REPOSITORY" \
		--body "The ${subject} changed; the issue body lists it as of $(tracking_issue_run_url)." >/dev/null; then
		log_error "Updated the body of tracking issue #${number}, but could not comment on it"
		exit 2
	fi
	log_success "Updated tracking issue #${number}"
}

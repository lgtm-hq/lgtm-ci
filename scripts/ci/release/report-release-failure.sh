#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Surface workflow failures via step summary and deduplicated issues.
# Originally release-specific; now parameterized so any main-branch workflow
# (via reusable-main-failure-notifier.yml) can use the same mechanism.
#
# Subcommands:
#   write_trigger_summary   — append trigger context to $GITHUB_STEP_SUMMARY
#   notify_failure          — create or comment on a deduplicated GitHub issue
#   notify_release_failure  — release mode: dedup by tag, branch gate bypassed,
#                             publish-channel table in the body
#   close_release_failure   — release mode: comment and close the deduplicated
#                             issue when the tag publishes successfully
#   classify_release_failure — release mode: print success|failure for the
#                             caller's publish channels; a failure files at
#                             once, even when an automatic infra re-run may
#                             follow (reason rerun-may-follow, #1710)
#
# Required environment variables:
#   WORKFLOW_KEY        — Stable workflow key for marker namespacing
#                         (e.g. release-version-pr, docker-publish).
#                         RELEASE_WORKFLOW_KEY is honored as a fallback.
#                         Required by both subcommands.
#   GH_TOKEN            — GitHub token with issues: write (notify_failure only)
#   GITHUB_REPOSITORY   — Target repository (owner/name) (notify_failure only)
#   RELEASE_TAG         — Release mode only: the tag, which must match
#                         RELEASE_TAG_PATTERN below
#
# Optional parameterization (defaults preserve the release wording so existing
# callers and open dedup'd issues keep working):
#   FAILURE_MARKER_PREFIX — dedup marker/tracking-key prefix
#                           (default: release-automation-failure)
#   FAILURE_TITLE_PREFIX  — issue title prefix
#                           (default: "fix(release): release automation failed on")
#   FAILURE_SUMMARY_TEXT  — first body sentence (default: release wording)
#   FAILURE_HEADING_LABEL — step-summary heading label
#                           (default: "Release Automation")

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE:-$0}")" && pwd)"
# shellcheck source=../lib/log.sh
source "$SCRIPT_DIR/../lib/log.sh"
# shellcheck source=../lib/github/summary.sh
source "$SCRIPT_DIR/../lib/github/summary.sh"
# Sourced for the transient-infrastructure signature matcher, which the
# release-mode classifier reuses so "an automatic re-run may still fire" is
# decided by exactly the same signatures the auto-rerun safety net acts on.
# shellcheck source=../lib/infra-signatures.sh
source "$SCRIPT_DIR/../lib/infra-signatures.sh"
# shellcheck source=../lib/github/comment_sanitize.sh
source "$SCRIPT_DIR/../lib/github/comment_sanitize.sh"

usage() {
	cat <<'EOF'
Usage: report-release-failure.sh <subcommand>

Subcommands:
  write_trigger_summary    Write release trigger context to $GITHUB_STEP_SUMMARY
  notify_failure           Create or update a deduplicated GitHub issue on target branch
  notify_release_failure   Release mode: dedup by tag, channel table in the body
  close_release_failure    Release mode: comment and close the issue on success
  classify_release_failure Release mode: print success|failure
EOF
}

release_branch() {
	if [[ "${GITHUB_EVENT_NAME:-}" == "workflow_run" ]]; then
		echo "${UPSTREAM_HEAD_BRANCH:-${GITHUB_REF_NAME:-unknown}}"
	else
		echo "${GITHUB_REF_NAME:-unknown}"
	fi
}

release_sha() {
	if [[ -n "${CHECKOUT_SHA:-}" ]]; then
		echo "$CHECKOUT_SHA"
	elif [[ "${GITHUB_EVENT_NAME:-}" == "workflow_run" && -n "${UPSTREAM_HEAD_SHA:-}" ]]; then
		echo "$UPSTREAM_HEAD_SHA"
	else
		echo "${GITHUB_SHA:-unknown}"
	fi
}

run_url() {
	echo "${GITHUB_SERVER_URL:-https://github.com}/${GITHUB_REPOSITORY:?GITHUB_REPOSITORY is required}/actions/runs/${GITHUB_RUN_ID:?GITHUB_RUN_ID is required}"
}

upstream_run_url() {
	if [[ -n "${UPSTREAM_RUN_URL:-}" ]]; then
		echo "$UPSTREAM_RUN_URL"
	elif [[ -n "${UPSTREAM_RUN_ID:-}" ]]; then
		echo "${GITHUB_SERVER_URL:-https://github.com}/${GITHUB_REPOSITORY:?GITHUB_REPOSITORY is required}/actions/runs/${UPSTREAM_RUN_ID}"
	else
		echo ""
	fi
}

workflow_key() {
	if [[ -n "${WORKFLOW_KEY:-}" ]]; then
		echo "$WORKFLOW_KEY"
	else
		echo "${RELEASE_WORKFLOW_KEY:?WORKFLOW_KEY (or RELEASE_WORKFLOW_KEY) is required}"
	fi
}

marker_prefix() {
	echo "${FAILURE_MARKER_PREFIX:-release-automation-failure}"
}

marker_key() {
	local branch="${1:-$(release_branch)}"
	echo "$(marker_prefix):$(workflow_key):${branch}"
}

issue_marker() {
	local branch="${1:?branch is required}"
	echo "<!-- $(marker_key "$branch") -->"
}

failure_issue_title() {
	local target_branch="${1:?target_branch is required}"
	local prefix="${FAILURE_TITLE_PREFIX:-fix(release): release automation failed on}"
	printf '%s %s (%s)' "$prefix" "$target_branch" "$(workflow_key)"
}

resolve_target_branch() {
	if [[ -n "${FAILURE_TARGET_BRANCH:-}" ]]; then
		echo "$FAILURE_TARGET_BRANCH"
		return
	fi

	local default_branch="main"
	if [[ -n "${GH_TOKEN:-}" ]] && command -v gh >/dev/null 2>&1; then
		default_branch="$("$SCRIPT_DIR/../lib/github/run-gh" repo view "${GITHUB_REPOSITORY:?GITHUB_REPOSITORY is required}" \
			--json defaultBranchRef \
			--jq '.defaultBranchRef.name' 2>/dev/null || echo main)"
	fi
	echo "$default_branch"
}

write_trigger_summary() {
	local branch
	local sha
	local current_run_url
	local upstream_url
	local heading_label="${FAILURE_HEADING_LABEL:-Release Automation}"
	local heading="## ${heading_label} Context"

	if [[ -z "${GITHUB_STEP_SUMMARY:-}" ]]; then
		log_error "GITHUB_STEP_SUMMARY is required"
		exit 1
	fi

	# Validate up front: later uses run in command substitutions, where the
	# :? expansion would kill only the subshell and the script would exit 0.
	workflow_key >/dev/null

	branch="$(release_branch)"
	sha="$(release_sha)"
	current_run_url="$(run_url)"
	upstream_url="$(upstream_run_url)"

	if [[ "${PRIMARY_JOB_FAILED:-false}" == "true" ]]; then
		heading="## ${heading_label} Failure"
	fi

	add_github_summary "$heading"
	add_github_summary ""
	add_github_summary "- **Workflow:** ${GITHUB_WORKFLOW:-unknown}"
	add_github_summary "- **Workflow key:** $(workflow_key)"
	add_github_summary "- **Event:** ${GITHUB_EVENT_NAME:-unknown}"
	add_github_summary "- **Branch:** ${branch}"
	add_github_summary "- **Checkout SHA:** ${sha}"
	add_github_summary "- **Actor:** ${GITHUB_ACTOR:-unknown}"
	add_github_summary "- **Run:** ${current_run_url}"
	# Release mode passes the classify verdict and its reason, so the summary
	# says why the issue was filed and whether a re-run may follow.
	if [[ -n "${FAILURE_VERDICT:-}" ]]; then
		add_github_summary "- **Verdict:** ${FAILURE_VERDICT}${FAILURE_REASON:+ (${FAILURE_REASON})}"
	fi

	if [[ "${GITHUB_EVENT_NAME:-}" == "workflow_run" ]]; then
		add_github_summary ""
		add_github_summary "### Upstream Workflow"
		add_github_summary ""
		add_github_summary "- **Workflow:** ${UPSTREAM_WORKFLOW_NAME:-unknown}"
		add_github_summary "- **Run ID:** ${UPSTREAM_RUN_ID:-unknown}"
		if [[ -n "$upstream_url" ]]; then
			add_github_summary "- **Run:** ${upstream_url}"
		fi
		add_github_summary "- **Conclusion:** ${UPSTREAM_CONCLUSION:-unknown}"
		add_github_summary "- **Head branch:** ${UPSTREAM_HEAD_BRANCH:-unknown}"
		add_github_summary "- **Head SHA:** ${UPSTREAM_HEAD_SHA:-unknown}"
	fi
}

failed_step_summary() {
	if ! command -v gh >/dev/null 2>&1; then
		echo "Failed job and step details unavailable because gh is not installed."
		return
	fi

	local jobs names failed=""
	jobs="$("$SCRIPT_DIR/../lib/github/run-gh" run view "${GITHUB_RUN_ID:?GITHUB_RUN_ID is required}" \
		--repo "${GITHUB_REPOSITORY:?GITHUB_REPOSITORY is required}" \
		--json jobs 2>/dev/null || true)"
	# Job and step names are text the caller wrote, so they pass the shared
	# sanitiser (#1768) as one flat [job, step, job, step, ...] array. Any
	# failure on the way leaves the details out rather than inserting raw names.
	# shellcheck disable=SC2016 # $job and $names are jq variables
	if names="$(jq -c '[.jobs[] | select(.conclusion == "failure") | .name as $job
			| [.steps[]? | select(.conclusion == "failure") | .name]
			| if length > 0 then .[] else "unavailable" end
			| $job, .]' <<<"$jobs" 2>/dev/null)" &&
		names="$(comment_sanitize text --json <<<"$names")"; then
		failed="$(jq -r '. as $names | range(0; length; 2)
			| "- **Job:** " + $names[.] + "\n  **Step:** " + $names[. + 1]' <<<"$names" 2>/dev/null || true)"
	fi

	if [[ -n "$failed" ]]; then
		echo "$failed"
	else
		echo "Failed job and step details unavailable. See the run logs."
	fi
}

render_failure_body() {
	local target_branch="${1:?target_branch is required}"
	local sha
	local current_run_url
	local upstream_url
	local marker
	local tracking_key
	sha="$(release_sha)"
	current_run_url="$(run_url)"
	upstream_url="$(upstream_run_url)"
	marker="$(issue_marker "$target_branch")"
	tracking_key="$(marker_key "$target_branch")"

	cat <<EOF
$marker

## Summary

${FAILURE_SUMMARY_TEXT:-Release automation failed on \`${target_branch}\`. This issue keeps post-merge release failures visible outside the Actions history.}

## Failure Context

- **Workflow:** ${GITHUB_WORKFLOW:-unknown}
- **Workflow key:** $(workflow_key)
- **Event:** ${GITHUB_EVENT_NAME:-unknown}
- **Branch:** ${target_branch}
- **SHA:** ${sha}
- **Actor:** ${GITHUB_ACTOR:-unknown}
- **Run:** ${current_run_url}
EOF

	if [[ "${GITHUB_EVENT_NAME:-}" == "workflow_run" ]]; then
		cat <<EOF

## Upstream Workflow

- **Workflow:** ${UPSTREAM_WORKFLOW_NAME:-unknown}
- **Run ID:** ${UPSTREAM_RUN_ID:-unknown}
EOF
		if [[ -n "$upstream_url" ]]; then
			echo "- **Run:** ${upstream_url}"
		fi
		cat <<EOF
- **Conclusion:** ${UPSTREAM_CONCLUSION:-unknown}
- **Head branch:** ${UPSTREAM_HEAD_BRANCH:-unknown}
- **Head SHA:** ${UPSTREAM_HEAD_SHA:-unknown}
EOF
	fi

	cat <<EOF

## Failed Job or Step

$(failed_step_summary)

## Suggested Next Action

Open the failed run, inspect the failed step logs, and either fix the release automation failure or close this issue with the run URL if the failure was transient.

---
**Tracking key:** \`${tracking_key}\`
EOF
}

# The author of every issue the notifiers file: all of them call gh with
# github.token. `gh` prefixes an App's login with `app/`, which no user login
# can contain.
readonly FAILURE_ISSUE_AUTHOR="app/github-actions"

# Print the number of the listed open issue whose title is exactly $1, else of
# one carrying the exact tracking-key footer for $2 (a retitled issue); print
# nothing otherwise. A search hit alone is never enough: a near match must not
# be commented on or closed (#1712, #1768), and neither must an issue someone
# else opened with the same title or key (#2051). Returns non-zero when the
# listing fails or is not exactly one JSON array. The other arguments select the
# listing.
lookup_open_issue() {
	local title="$1"
	local key="$2"
	shift 2
	local listing
	local gh_stderr

	gh_stderr="$(mktemp)"
	if ! listing="$("$SCRIPT_DIR/../lib/github/run-gh" issue list \
		--repo "${GITHUB_REPOSITORY:?GITHUB_REPOSITORY is required}" \
		--state open \
		--json number,title,body,author \
		"$@" 2>"$gh_stderr")"; then
		log_info "Release failure issue search failed: $(cat "$gh_stderr")"
		rm -f "$gh_stderr"
		return 1
	fi
	rm -f "$gh_stderr"

	# --slurp: without it jq reads concatenated documents one by one.
	jq -r --slurp --arg title "$title" --arg footer "**Tracking key:** \`${key}\`" \
		--arg author "$FAILURE_ISSUE_AUTHOR" '
		if length != 1 or (.[0] | type) != "array"
		then error("issue listing is not exactly one JSON array")
		else .[0] end
		| map(select(.author.is_bot == true and .author.login == $author))
		| (map(select(.title == $title))
			+ map(select((.body // "") | split("\n") | any(rtrimstr("\r") == $footer))))
		| .[0].number // empty' <<<"$listing"
}

# Print the number of the target's open issue, or nothing when there is none.
# Returns 1 when none was found and the tracking-key search failed, so the
# caller cannot tell whether one exists.
find_open_issue() {
	local target="${1:?target is required}"
	local title key number
	local key_search_failed=0
	# For the searches only, so that copies of the title cannot crowd the real
	# issue out of the results. The plain listing returns nothing with it (gh 2.106);
	# lookup_open_issue checks the author either way.
	local -a by_author=(--app "${FAILURE_ISSUE_AUTHOR#app/}")

	title="$(failure_issue_title "$target")"
	key="$(marker_key "$target")"
	if ! number="$(lookup_open_issue "$title" "$key" --limit 50 \
		"${by_author[@]}" --search "\"${title}\" in:title")"; then
		log_info "Title search unavailable; falling back to tracking key"
		number=""
	fi
	# Visible tracking keys are indexed; HTML comment markers may not be.
	if [[ -z "$number" ]] &&
		! number="$(lookup_open_issue "$title" "$key" --limit 50 \
			"${by_author[@]}" --search "\"${key}\"")"; then
		key_search_failed=1
		number=""
	fi
	# The search index lags behind an issue filed minutes ago; the plain
	# listing (newest first) does not use it (#1712).
	if [[ -z "$number" ]]; then
		number="$(lookup_open_issue "$title" "$key" --limit 100)" || number=""
	fi

	if [[ -n "$number" ]]; then
		echo "$number"
		return 0
	fi
	((key_search_failed == 0))
}

find_existing_issue() {
	if ! find_open_issue "$1"; then
		log_error "Could not search for existing release failure issues"
		exit 1
	fi
}

# Resolve the configured issue labels against the repository's label list.
# One listing (`gh label` has no `view` subcommand, so a per-label probe
# never matched and every issue was filed unlabelled) and a case-insensitive
# match, because GitHub label names are; the argument passed on is the
# repository's own spelling. Labels the repository lacks are skipped with a
# log line, never created.
collect_existing_issue_label_args() {
	local -n _label_args=$1
	local default_labels="${FAILURE_ISSUE_LABELS:-bug,ci,release,automation,infrastructure}"
	local label existing wanted canonical applied
	local repo="${GITHUB_REPOSITORY:?GITHUB_REPOSITORY is required}"

	_label_args=()
	if ! existing="$("$SCRIPT_DIR/../lib/github/run-gh" label list --repo "$repo" --json name --limit 500 --jq '.[].name' 2>/dev/null)"; then
		log_info "Could not list issue labels for ${repo}; filing without labels"
		return 0
	fi
	local -a labels
	local -a applied_names=()
	IFS=',' read -ra labels <<<"$default_labels"
	for label in "${labels[@]}"; do
		label="$(printf '%s\n' "$label" | sed 's/^[[:space:]]*//;s/[[:space:]]*$//')"
		if [[ -z "$label" ]]; then
			continue
		fi
		wanted="$(printf '%s' "$label" | tr '[:upper:]' '[:lower:]')"
		canonical="$(printf '%s\n' "$existing" | awk -v wanted="$wanted" 'tolower($0) == wanted { print; exit }')"
		if [[ -n "$canonical" ]]; then
			_label_args+=(--label "$canonical")
			applied_names+=("$canonical")
		else
			log_info "Skipping missing issue label '$label'"
		fi
	done
	if ((${#applied_names[@]} > 0)); then
		applied="$(printf '%s, ' "${applied_names[@]}")"
		log_info "Applying issue labels: ${applied%, }"
	fi
}

comment_on_failure_issue() {
	local issue_number="$1"
	local body_file="$2"
	"$SCRIPT_DIR/../lib/github/run-gh" issue comment "$issue_number" \
		--repo "${GITHUB_REPOSITORY:?GITHUB_REPOSITORY is required}" \
		--body-file "$body_file" >/dev/null
	log_success "Updated release failure issue #${issue_number}"
}

create_failure_issue() {
	local body_file="$1"
	local target_branch="$2"
	local title
	local issue_url
	local label_args=()
	title="$(failure_issue_title "$target_branch")"
	collect_existing_issue_label_args label_args
	if ((${#label_args[@]} > 0)); then
		if ! issue_url="$("$SCRIPT_DIR/../lib/github/run-gh" issue create \
			--repo "${GITHUB_REPOSITORY:?GITHUB_REPOSITORY is required}" \
			--title "$title" \
			--body-file "$body_file" \
			"${label_args[@]}")"; then
			return 1
		fi
	else
		if ! issue_url="$("$SCRIPT_DIR/../lib/github/run-gh" issue create \
			--repo "${GITHUB_REPOSITORY:?GITHUB_REPOSITORY is required}" \
			--title "$title" \
			--body-file "$body_file")"; then
			return 1
		fi
	fi
	log_success "Created release failure issue: ${issue_url}"
}

notify_failure() {
	local branch
	local target_branch
	local body_file
	local existing_issue

	if [[ -z "${GH_TOKEN:-}" ]]; then
		log_error "GH_TOKEN is required"
		exit 1
	fi

	if [[ -z "${GITHUB_REPOSITORY:-}" ]]; then
		log_error "GITHUB_REPOSITORY is required"
		exit 1
	fi

	if ! command -v gh >/dev/null 2>&1; then
		log_error "gh CLI is required to report release automation failures"
		exit 1
	fi

	# Validate up front: later uses run in command substitutions, where the
	# :? expansion would kill only the subshell and the script would exit 0.
	workflow_key >/dev/null

	branch="$(release_branch)"
	target_branch="$(resolve_target_branch)"

	if [[ "$branch" != "$target_branch" ]]; then
		log_info "Release failure notification skipped for branch '$branch' (target: '$target_branch')"
		exit 0
	fi

	_notify_failure_for_target "$target_branch" render_failure_body
}

# Shared create-or-comment flow behind notify_failure and
# notify_release_failure. $1 is the dedup target (branch or tag) already
# validated against the caller's gate; $2 names the body renderer so each
# mode keeps its own issue shape.
_notify_failure_for_target() {
	local target="$1"
	local renderer="$2"
	local body_file
	local existing_issue

	body_file="$(mktemp)"
	trap 'rm -f "$body_file"' EXIT
	"$renderer" "$target" >"$body_file"

	existing_issue="$(find_existing_issue "$target")"
	if [[ -n "$existing_issue" ]]; then
		comment_on_failure_issue "$existing_issue" "$body_file"
	else
		# Brief pause reduces duplicate issues when concurrent runs fail together.
		sleep 2
		existing_issue="$(find_existing_issue "$target")"
		if [[ -n "$existing_issue" ]]; then
			comment_on_failure_issue "$existing_issue" "$body_file"
		elif create_failure_issue "$body_file" "$target"; then
			:
		else
			existing_issue="$(find_existing_issue "$target")"
			if [[ -n "$existing_issue" ]]; then
				comment_on_failure_issue "$existing_issue" "$body_file"
			else
				log_error "Failed to create release failure issue"
				exit 1
			fi
		fi
	fi

	rm -f "$body_file"
	trap - EXIT
}

# =============================================================================
# Release mode (tag publishes) — #964
# =============================================================================
#
# A tag-triggered publish run has no branch to gate on (GITHUB_REF_NAME is the
# tag), so the branch gate of notify_failure would silently swallow every
# failure (report-release-failure.sh returned 0 for any non-branch ref). The
# release mode deduplicates by tag instead, renders the caller's publish
# channels as a table, and pairs file-on-failure with close-on-success under
# the same key.

release_tag() {
	echo "${RELEASE_TAG:?RELEASE_TAG is required}"
}

# The tag reaches the issue title, the body and a quoted search, so only these
# characters pass (#1768): no quote, backtick, @, # or whitespace. Keep it in
# step with the reusable's `tag` input description.
readonly RELEASE_TAG_PATTERN='^[A-Za-z0-9][A-Za-z0-9._+/-]{0,127}$'

require_valid_release_tag() {
	local LC_ALL=C
	if [[ -z "${RELEASE_TAG:-}" ]]; then
		log_error "RELEASE_TAG is required"
		exit 1
	fi
	# The refused value is not echoed into the log.
	if [[ ! "$RELEASE_TAG" =~ $RELEASE_TAG_PATTERN ]]; then
		log_error "RELEASE_TAG refused: it must match ${RELEASE_TAG_PATTERN}; no issue was filed, updated or closed"
		exit 1
	fi
}

# Validations shared by the release-mode issue-writing subcommands.
_require_issue_access() {
	if [[ -z "${GH_TOKEN:-}" ]]; then
		log_error "GH_TOKEN is required"
		exit 1
	fi
	if [[ -z "${GITHUB_REPOSITORY:-}" ]]; then
		log_error "GITHUB_REPOSITORY is required"
		exit 1
	fi
	if ! command -v gh >/dev/null 2>&1; then
		log_error "gh CLI is required to report release automation failures"
		exit 1
	fi
	workflow_key >/dev/null
	require_valid_release_tag
}

# jq filter shared by the channel table and the verdict: normalizes the two
# accepted CHANNELS_JSON shapes to an array of objects, or fails on any other
# shape. It reads slurped input (jq --slurp) and fails unless that is exactly
# one document: `jq -e` judges only the last one, so a failure payload followed
# by a success payload read as success (#2051). Accepted:
#   [{"name":"pypi","result":"failure","url":"https://...","probe":"absent"}]
#   {"pypi":{"result":"failure"},"npm":{"result":"success"}}   (toJson(needs))
# Rejected (jq exits non-zero): null, scalars, arrays with non-object members,
# objects with non-object values such as {"pypi":"failure"}.
CHANNELS_NORMALIZE_JQ='
	(if length == 1 then .[0] else error("channel payload is not exactly one JSON document") end)
	| if type == "array" and all(.[]; type == "object") then .
	elif type == "object" and all(.[]; type == "object") then [to_entries[] | (.value + {name: .key})]
	else error("unrecognized channel payload shape") end
'

# Exits 0 only when stdin is one RFC 8259 document in which no object repeats
# a name. jq alone is not enough: it reads NaN, Infinity and 01, and keeps the
# last of two equal names, so a later "success" hid a "failure" (#2051). A
# lone surrogate in any string, name or value, is refused too: it is not a
# Unicode character, and jq turns each one into U+FFFD, so two different names
# become equal.
CHANNELS_STRICT_PY='
import json
import sys


def reject_constant(name):
    raise ValueError("non-standard constant")


def unique_object(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("repeated object name")
    return obj


document = json.loads(
    sys.stdin.buffer.read().decode("utf-8"),
    parse_constant=reject_constant,
    object_pairs_hook=unique_object,
)
# Writes out every name and value at any depth, unescaped, so the strict
# encode raises on a lone surrogate. A valid pair is already one character.
json.dumps(document, ensure_ascii=False).encode("utf-8")
'

# True when CHANNELS_JSON passes the strict parse above.
channels_json_strict() {
	printf '%s' "$1" | python3 -I -c "$CHANNELS_STRICT_PY" >/dev/null 2>&1
}

# True when CHANNELS_JSON parses strictly and has one of the accepted shapes.
channels_shape_ok() {
	channels_json_strict "$1" &&
		printf '%s' "$1" | jq -e --slurp "$CHANNELS_NORMALIZE_JQ" >/dev/null 2>&1
}

# Rows of the publish-channel table from CHANNELS_JSON.
#
# `toJson(needs)` carries job results and outputs but no job URLs, so a
# channel without a `url` links to the run (which lists every job) rather
# than rendering nothing: the issue must always give a responder a link.
# `probe` is the optional published/not-yet-published check; when a caller
# does not supply one the column renders an em dash rather than a lie.
channel_table_rows() {
	local channels="${CHANNELS_JSON:-[]}"
	if ! channels_json_strict "$channels"; then
		log_warn "CHANNELS_JSON is not valid JSON; the channel table will say so"
		echo "| *(unparseable channel payload)* | | | |"
		return 0
	fi
	if ! channels_shape_ok "$channels"; then
		log_warn "CHANNELS_JSON has an unrecognized shape; the channel table will say so"
		echo "| *(unrecognized channel payload shape; expected an array of objects or toJson(needs))* | | | |"
		return 0
	fi
	# Every field goes through tostring: a caller-built array may carry a
	# number or object where a string is expected, and a jq type error here
	# would abort the render and leave the release failure unfiled. A url
	# that is not a string cannot be linked, so it falls back to the run link.
	jq -r --slurp --arg run_url "$(run_url)" "${CHANNELS_NORMALIZE_JQ}"'
		| .[]
		| [((.name // "unknown") | tostring), ((.result // "unknown") | tostring),
		   (.url | if type == "string" then . else "" end), ((.probe // "") | tostring)]
		| "| " + .[0] + " | " + .[1] + " | "
		  + (if .[2] == "" then "[run](" + $run_url + ")" else "[job](" + .[2] + ")" end)
		  + " | " + (if .[3] == "" then "—" else .[3] end) + " |"
	' <<<"$channels"
}

render_channel_table() {
	echo "| Channel | Result | Job | Probe |"
	echo "| --- | --- | --- | --- |"
	local rows
	rows="$(channel_table_rows)"
	if [[ -z "$rows" ]]; then
		echo "| *(no channels reported)* | | | |"
	else
		printf '%s\n' "$rows"
	fi
}

# One sentence describing why the notifier is filing now, from the classify
# step's `reason` output (FAILURE_REASON). Every filed issue used to claim
# "retries were exhausted", which was false for a first-attempt failure with
# no infra signature and sent responders to the wrong recovery tier.
release_failure_summary_sentence() {
	local tag="$1"
	local attempt="${RUN_ATTEMPT:-unknown}"
	local max_reruns="${MAX_RERUNS:-unknown}"
	case "${FAILURE_REASON:-}" in
	budget-exhausted)
		if [[ "$max_reruns" == "0" ]]; then
			echo "A tag publish for \`${tag}\` failed on attempt ${attempt} with automatic re-runs disabled (max-reruns 0), so no further attempt will fire."
		else
			echo "A tag publish for \`${tag}\` failed on attempt ${attempt} after the automatic re-run budget (max-reruns ${max_reruns}) was exhausted."
		fi
		;;
	no-infra-signature)
		echo "A tag publish for \`${tag}\` failed on attempt ${attempt}; the failed-job logs match no known transient-infrastructure signature, so no automatic re-run will fire."
		;;
	logs-unavailable)
		echo "A tag publish for \`${tag}\` failed on attempt ${attempt}; the failed-job logs could not be classified in time, so this issue is filed now even though an automatic re-run may still be pending."
		;;
	rerun-may-follow)
		echo "A tag publish for \`${tag}\` failed on attempt ${attempt} with a known transient-infrastructure signature, within the automatic re-run budget (max-reruns ${max_reruns}), so an automatic re-run may follow. This issue closes itself when a later attempt publishes every channel, and a later failed attempt updates it."
		;;
	ref-not-rerun)
		echo "A tag publish for \`${tag}\` failed on attempt ${attempt}; the automatic re-run never re-runs a run of this event (#1706), so no further attempt will fire."
		;;
	attempt-invalid)
		echo "A tag publish for \`${tag}\` failed and the run attempt could not be read, so this is treated as the final attempt."
		;;
	channels-invalid)
		echo "A tag publish for \`${tag}\` reported a publish-channel payload the notifier could not parse, so it is filed as a failure to keep the run visible."
		;;
	*)
		echo "A tag publish for \`${tag}\` failed."
		;;
	esac
}

render_release_failure_body() {
	local tag="${1:?tag is required}"
	local sha
	local current_run_url
	local marker
	local tracking_key
	sha="$(release_sha)"
	current_run_url="$(run_url)"
	marker="$(issue_marker "$tag")"
	tracking_key="$(marker_key "$tag")"

	cat <<EOF
$marker

## Summary

$(release_failure_summary_sentence "$tag") This issue keeps the partial release visible with the per-channel state needed to act. Recovery tiers are defined in [docs/release-security-policy.md](https://github.com/lgtm-hq/lgtm-ci/blob/main/docs/release-security-policy.md); the [recovery guide](https://github.com/lgtm-hq/lgtm-ci/blob/main/docs/release-recovery.md) shows how to finish the release.

## Failure Context

- **Workflow:** ${GITHUB_WORKFLOW:-unknown}
- **Workflow key:** $(workflow_key)
- **Event:** ${GITHUB_EVENT_NAME:-unknown}
- **Tag:** ${tag}
- **Run attempt:** ${GITHUB_RUN_ATTEMPT:-unknown}
- **Checkout SHA:** ${sha}
- **Actor:** ${GITHUB_ACTOR:-unknown}
- **Run:** ${current_run_url}

## Publish Channels

$(render_channel_table)

## Failed Job or Step

$(failed_step_summary)

## Suggested Next Action

- **Tier 1 (transient infra):** re-run the failed jobs — the known flake signatures are already covered by the automatic re-run safety net.
- **Tier 2 (resume):** files are missing, the tag never moved, and everything already published matches the attested files. Check the [prerequisites](https://github.com/lgtm-hq/lgtm-ci/blob/main/docs/release-recovery.md#prerequisites), then start your [release recovery workflow](https://github.com/lgtm-hq/lgtm-ci/blob/main/docs/release-recovery.md#running-a-recovery) for this tag, as a dry run first. It publishes only what is missing, from the original files; a missing Docker tag is promoted by hand. A PyPI version that lacks files can be completed too: upload only the missing files, in your own trusted-publishing job, and recovery checks PyPI again afterwards. Never upload a filename that PyPI already has. See [Resuming PyPI](https://github.com/lgtm-hq/lgtm-ci/blob/main/docs/release-recovery.md#resuming-pypi).
- **Tier 3 (new patch version):** when the tag moved, the files must change, a published file differs from the attested file or was never attested, a needed PyPI filename was uploaded and then deleted, or the original files cannot be recovered or verified. A failed prerelease is never recovered: cut a new prerelease.

---
**Tracking key:** \`${tracking_key}\`
EOF
}

notify_release_failure() {
	_require_issue_access
	# Release-mode namespace for the shared dedup machinery: same tracking-key
	# footer and title lookup as the branch mode, keyed by tag instead.
	FAILURE_MARKER_PREFIX="release-failure"
	FAILURE_TITLE_PREFIX="fix(release): tag publish failed:"
	_notify_failure_for_target "$(release_tag)" render_release_failure_body
}

close_release_failure() {
	_require_issue_access
	local tag
	local existing
	tag="$(release_tag)"
	FAILURE_MARKER_PREFIX="release-failure"
	FAILURE_TITLE_PREFIX="fix(release): tag publish failed:"

	# Soft lookups on purpose: the close job runs on a successful release run,
	# and a search API hiccup must not redden a green publish. No open issue is
	# the normal repeat-success case, not an error.
	if ! existing="$(find_open_issue "$tag")"; then
		log_warn "Could not search for the open release-failure issue; leaving it open"
		exit 0
	fi
	if [[ -z "$existing" ]]; then
		log_info "No open release-failure issue for tag '${tag}'; nothing to close"
		exit 0
	fi

	if ! "$SCRIPT_DIR/../lib/github/run-gh" issue close "$existing" \
		--repo "${GITHUB_REPOSITORY:?GITHUB_REPOSITORY is required}" \
		--comment "Resolved: tag \`${tag}\` is fully published (run: $(run_url)). Closing this issue." >/dev/null; then
		log_error "Failed to close release failure issue #${existing}"
		exit 1
	fi
	log_success "Closed release failure issue #${existing} (tag ${tag} fully published)"
}

# True when CHANNELS_JSON reports at least one channel whose result is neither
# success nor skipped. An empty channel list is NOT "all succeeded": a caller
# that wired no channels has told us nothing, and silence is the failure mode
# this notifier exists to prevent.
channels_all_succeeded() {
	local channels="$1"
	printf '%s' "$channels" | jq -e --slurp "${CHANNELS_NORMALIZE_JQ}"'
		| length > 0
		and all(.[]; (((.result // "unknown") | tostring) == "success"
			or ((.result // "unknown") | tostring) == "skipped"))
	' >/dev/null 2>&1
}

# Bounds on the classifier's log fetch, mirroring the auto-rerun safety net
# (scripts/ci/actions/rerun-on-infra-failure.sh): an unbounded
# `gh run view --log-failed` has stalled for a whole job before, and a
# notifier that never writes a verdict is exactly the silent failure this
# mode exists to prevent. Log ingestion can also lag the completion event, so
# an empty fetch is retried until LOG_FETCH_DEADLINE (seconds) runs out.
#   GH_CMD_TIMEOUT        wall-clock bound in seconds on each gh call
#   LOG_FETCH_DEADLINE    wall-clock budget in seconds for the whole fetch loop
#   LOG_FETCH_RETRY_DELAY seconds between empty fetches
#   TIMEOUT_BIN           coreutils timeout binary (default: timeout/gtimeout)
: "${GH_CMD_TIMEOUT:=60}"
: "${LOG_FETCH_DEADLINE:=180}"
: "${LOG_FETCH_RETRY_DELAY:=15}"

_nonnegative_int_or() {
	local value="$1"
	local fallback="$2"
	local name="$3"
	if [[ "$value" =~ ^[0-9]+$ ]]; then
		echo "$value"
	else
		log_warn "${name} '${value}' is not a non-negative integer; using ${fallback}"
		echo "$fallback"
	fi
}

# Zero is not a bound: GNU timeout treats 0 as "no timeout" and a zero
# deadline would never retry, so the command and deadline knobs must be >= 1.
_positive_int_or() {
	local value="$1"
	local fallback="$2"
	local name="$3"
	if [[ "$value" =~ ^[1-9][0-9]*$ ]]; then
		echo "$value"
	else
		log_warn "${name} '${value}' is not a positive integer; using ${fallback}"
		echo "$fallback"
	fi
}

_timeout_bin() {
	local candidate
	if [[ -n "${TIMEOUT_BIN:-}" ]]; then
		command -v "$TIMEOUT_BIN" && return 0
		return 1
	fi
	for candidate in timeout gtimeout; do
		command -v "$candidate" && return 0
	done
	return 1
}

# Best-effort, bounded fetch of this run's failed-job logs. Empty output when
# the logs stay unavailable within the deadline (or when no coreutils timeout
# is on PATH to bound gh): the caller treats that as inconclusive and files,
# because a visible duplicate on the issue costs far less than a silently
# exhausted release.
fetch_infra_signature_logs() {
	local timeout_bin
	local cmd_timeout
	local deadline
	local retry_delay
	local started
	local logs
	if ! timeout_bin="$(_timeout_bin)"; then
		log_warn "coreutils timeout is not on PATH; cannot bound the log fetch, classifying logs as unavailable"
		return 0
	fi
	cmd_timeout="$(_positive_int_or "$GH_CMD_TIMEOUT" 60 GH_CMD_TIMEOUT)"
	deadline="$(_positive_int_or "$LOG_FETCH_DEADLINE" 180 LOG_FETCH_DEADLINE)"
	retry_delay="$(_nonnegative_int_or "$LOG_FETCH_RETRY_DELAY" 15 LOG_FETCH_RETRY_DELAY)"
	started=$SECONDS
	while :; do
		logs="$("$timeout_bin" --kill-after=10s "$cmd_timeout" \
			"$SCRIPT_DIR/../lib/github/run-gh" run view "${GITHUB_RUN_ID:-}" \
			--repo "${GITHUB_REPOSITORY:?GITHUB_REPOSITORY is required}" \
			--log-failed 2>/dev/null </dev/null || true)"
		if [[ -n "$logs" ]]; then
			printf '%s\n' "$logs"
			return 0
		fi
		if ((SECONDS - started + retry_delay + cmd_timeout > deadline)); then
			log_warn "Failed-job logs unavailable after ${deadline}s; classifying logs as unavailable"
			return 0
		fi
		log_info "Failed-job logs not available yet; retrying in ${retry_delay}s"
		sleep "$retry_delay"
	done
}

# Best-effort, bounded read of the failed jobs of attempt $1, which a signature
# is judged against (#1617). Non-zero when the listing cannot be read.
fetch_failed_job_objects() {
	local timeout_bin cmd_timeout
	timeout_bin="$(_timeout_bin)" || return 1
	cmd_timeout="$(_positive_int_or "$GH_CMD_TIMEOUT" 60 GH_CMD_TIMEOUT)"
	"$timeout_bin" --kill-after=10s "$cmd_timeout" "$SCRIPT_DIR/../lib/github/run-gh" api \
		"repos/${GITHUB_REPOSITORY:?GITHUB_REPOSITORY is required}/actions/runs/${GITHUB_RUN_ID:-}/attempts/${1}/jobs" \
		--paginate --jq "$INFRA_FAILED_JOBS_JQ" 2>/dev/null </dev/null
}

# Why rerun_may_be_in_flight last returned false; read by
# classify_release_failure and surfaced as the `reason` output so the filed
# issue can say what actually happened instead of always claiming that the
# retries were exhausted.
RERUN_BLOCK_REASON=""

# True when the auto-rerun safety net can re-run this run at all: its head
# check (#1706, rerun-on-infra-failure.sh) compares only these events, a push
# or workflow_dispatch run on a branch or on a tag (a tag publish included).
# Every other event (a `release` event, for one) is never re-run, so waiting
# for a re-run would leave the failure unreported. Reads the runner's
# GITHUB_EVENT_NAME and GITHUB_REF_TYPE; unknown counts as never re-run.
# This decides the wording only: the notifier files either way (#1710).
rerun_event_compared() {
	case "${GITHUB_EVENT_NAME:-}" in
	pull_request | pull_request_target | merge_group | schedule) return 0 ;;
	push | workflow_dispatch) [[ "${GITHUB_REF_TYPE:-}" == branch || "${GITHUB_REF_TYPE:-}" == tag ]] ;;
	*) return 1 ;;
	esac
}

# True when an automatic re-run may follow this attempt (#1710: the notifier
# files the issue either way and words it from this; it no longer waits):
# the attempt is within the caller's re-run budget AND the failure matches an
# infra signature (the same classifier the auto-rerun safety net acts on, so
# the notifier and the re-runner can never disagree about what counts as
# transient). Anything inconclusive — malformed attempt, empty logs — returns
# false and files, because the cost asymmetry is entirely on the silent side.
rerun_may_be_in_flight() {
	local attempt="$1"
	local max_reruns="$2"
	local logs jobs
	RERUN_BLOCK_REASON=""
	if [[ ! "$attempt" =~ ^[0-9]+$ ]]; then
		RERUN_BLOCK_REASON="attempt-invalid"
		return 1
	fi
	[[ "$max_reruns" =~ ^[0-9]+$ ]] || max_reruns=0
	if ((attempt > max_reruns)); then
		RERUN_BLOCK_REASON="budget-exhausted"
		return 1
	fi
	if ! rerun_event_compared; then
		RERUN_BLOCK_REASON="ref-not-rerun"
		return 1
	fi
	logs="$(fetch_infra_signature_logs)"
	if [[ -z "$logs" ]]; then
		RERUN_BLOCK_REASON="logs-unavailable"
		return 1
	fi
	if ! infra_mentioned_signature "$logs" >/dev/null; then
		RERUN_BLOCK_REASON="no-infra-signature"
		return 1
	fi
	if ! jobs="$(fetch_failed_job_objects "$attempt")"; then
		RERUN_BLOCK_REASON="logs-unavailable"
		return 1
	fi
	local match_status=0
	infra_match_signature "$logs" "$jobs" >/dev/null || match_status=$?
	if ((match_status == 2)); then
		# No job to judge: unclassified, like a listing that could not be read.
		RERUN_BLOCK_REASON="logs-unavailable"
		return 1
	fi
	if ((match_status != 0)); then
		RERUN_BLOCK_REASON="no-infra-signature"
		return 1
	fi
}

# Decide what the release-mode notifier should do for this run and print the
# verdict (also written to $GITHUB_OUTPUT as `verdict=` when set, with a
# `reason=` line explaining a failure verdict):
#   success   — every reported channel succeeded or was skipped: close the issue
#   failure   — file or update the issue; `reason` is one of channels-invalid,
#               attempt-invalid, budget-exhausted, ref-not-rerun,
#               logs-unavailable, no-infra-signature, rerun-may-follow
#
# A failed channel always files at once (#1710). It used to stay quiet
# (`rerunning`) while an automatic re-run might still fix the run, but the
# safety net can decline that re-run after the notifier looked (a moved ref,
# a failed read; #1706), and then nothing reported the failure. Now a failure
# the safety net may re-run files with reason rerun-may-follow; the issue is
# keyed by workflow and tag, not by attempt, so a later attempt that publishes
# every channel closes it and a later failed attempt updates it. MAX_RERUNS
# (default 0) only decides that wording.
classify_release_failure() {
	local channels="${CHANNELS_JSON:-[]}"
	local attempt="${RUN_ATTEMPT:-}"
	local max_reruns="${MAX_RERUNS:-0}"
	local verdict
	local reason=""

	# The reusable's first step with a token: refuse the tag before any API call.
	require_valid_release_tag

	if [[ -n "$attempt" && ! "$attempt" =~ ^[0-9]+$ ]]; then
		log_warn "RUN_ATTEMPT '${attempt}' is not an integer; treating this as the final attempt"
		attempt=""
	fi
	if [[ -n "$max_reruns" && ! "$max_reruns" =~ ^[0-9]+$ ]]; then
		log_warn "MAX_RERUNS '${max_reruns}' is not an integer; defaulting to 0 (no automatic re-run assumed)"
		max_reruns=0
	fi

	if ! channels_shape_ok "$channels"; then
		log_warn "CHANNELS_JSON is not valid JSON or has an unrecognized shape; filing a failure so the run stays visible"
		verdict="failure"
		reason="channels-invalid"
	elif channels_all_succeeded "$channels"; then
		verdict="success"
	elif rerun_may_be_in_flight "$attempt" "$max_reruns"; then
		verdict="failure"
		reason="rerun-may-follow"
		add_github_summary "## Release failure notifier"
		add_github_summary ""
		add_github_summary "Attempt ${attempt:-unknown} is within the automatic re-run budget (max-reruns ${max_reruns}) and the failed-job logs match a known transient-infrastructure signature, so an automatic re-run may follow. The issue is filed now and closes itself when a later attempt publishes every channel."
	else
		verdict="failure"
		reason="$RERUN_BLOCK_REASON"
	fi

	if [[ -n "${GITHUB_OUTPUT:-}" ]]; then
		printf 'verdict=%s\n' "$verdict" >>"${GITHUB_OUTPUT}"
		printf 'reason=%s\n' "$reason" >>"${GITHUB_OUTPUT}"
	fi
	log_info "Release-failure verdict: ${verdict}${reason:+ (${reason})}"
	echo "$verdict"
}

case "${1:-}" in
write_trigger_summary)
	write_trigger_summary
	;;
notify_failure)
	notify_failure
	;;
notify_release_failure)
	notify_release_failure
	;;
close_release_failure)
	close_release_failure
	;;
classify_release_failure)
	classify_release_failure
	;;
--help | -h)
	usage
	;;
"")
	log_error "Subcommand is required"
	usage >&2
	exit 1
	;;
*)
	log_error "Unknown subcommand: $1"
	usage >&2
	exit 1
	;;
esac

#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Compose a sticky PR comment body that links to a build artifact for
#          download, optionally prefixed with a caller-provided build summary.
#
# Environment variables expected:
#   ARTIFACT_NAME - Display name of the uploaded artifact (required)
#   ARTIFACT_URL  - actions/upload-artifact v4 `artifact-url` output. When empty
#                   the script emits a warning and writes an empty body so the
#                   caller can delete-on-empty rather than post a broken link.
#   SUMMARY       - Optional inline markdown summary prepended to the comment
#   SUMMARY_FILE  - Optional path to a markdown file; takes precedence over
#                   SUMMARY when it exists and is non-empty
#   TITLE         - Optional heading text (default: ARTIFACT_NAME)
#   UPSTREAM_RESULT - Optional upstream job result. success -> PASSED,
#                   failure -> FAILED, cancelled/skipped -> skipped marker;
#                   empty (or anything else) -> no status line
#   WORKFLOW_NAME - Optional name for the footer (default: lgtm-ci)
#   COMMENT_OUTPUT - Optional output file. When unset, the body is printed to
#                   stdout (used by unit tests).
#
# Security: all values arrive via the environment and are emitted with printf
# (no eval, no shell interpolation of untrusted data). The artifact name is
# sanitised text, the URL is linked only when it is a plain HTTPS URL, and the
# summary is caller markdown that passes through the sanitiser's markdown
# mode; the title and footer name are sanitised by comment_chrome (#1676,
# docs/comment-sanitize.md).

set -euo pipefail

# shellcheck source=../lib/annotation.sh
source "$(dirname "${BASH_SOURCE[0]}")/../lib/annotation.sh"

# shellcheck source=../lib/github/comment_chrome.sh
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/../lib/github/comment_chrome.sh"

ARTIFACT_NAME="${ARTIFACT_NAME:-}"
ARTIFACT_URL="${ARTIFACT_URL:-}"

emit() {
	if [[ -n "${COMMENT_OUTPUT:-}" ]]; then
		# comment-safe: copies stdin, the body this script built from sanitised parts
		cat >"$COMMENT_OUTPUT"
	else
		cat
	fi
}

# Graceful degrade: without a download URL there is nothing to link. Emit an
# empty body so a delete-on-empty upsert removes any stale comment, and warn.
if [[ -z "$ARTIFACT_URL" ]]; then
	echo "::warning::artifact-url is empty — skipping artifact preview comment (upstream upload may have failed)"
	printf '' | emit
	exit 0
fi

if [[ -z "$ARTIFACT_NAME" ]]; then
	echo "::error::ARTIFACT_NAME is required when ARTIFACT_URL is provided"
	exit 1
fi

# An artifact URL that is not a plain HTTPS URL is not linked: the comment is
# left empty, as for a missing URL.
SAFE_ARTIFACT_URL="$(printf '%s' "$ARTIFACT_URL" | comment_sanitize url)"
if [[ -z "$SAFE_ARTIFACT_URL" ]]; then
	echo "::warning::artifact-url is not a plain HTTPS URL with an ASCII host — skipping artifact preview comment"
	printf '' | emit
	exit 0
fi
ARTIFACT_NAME_TEXT="$(printf '%s' "$ARTIFACT_NAME" | comment_sanitize text)"

# Resolve the optional summary: a non-empty file wins over the inline input.
SUMMARY_TEXT=""
if [[ -n "${SUMMARY_FILE:-}" ]]; then
	if [[ -f "$SUMMARY_FILE" && -s "$SUMMARY_FILE" ]]; then
		SUMMARY_TEXT="$(cat "$SUMMARY_FILE")"
	else
		github_annotation "::warning::summary-file not found or empty: ${SUMMARY_FILE}"
	fi
fi
if [[ -z "$SUMMARY_TEXT" && -n "${SUMMARY:-}" ]]; then
	SUMMARY_TEXT="$SUMMARY" # comment-safe: copy; SUMMARY_TEXT is sanitised below
fi

TITLE="${TITLE:-$ARTIFACT_NAME}" # comment-safe: comment_chrome_heading sanitises TITLE
STATUS_TEXT="$(comment_chrome_result_status "${UPSTREAM_RESULT:-}")"

{
	comment_chrome_heading "$TITLE" "$STATUS_TEXT"
	printf '\n'
	if [[ -n "$SUMMARY_TEXT" ]]; then
		printf '%s\n\n' "$(printf '%s' "$SUMMARY_TEXT" | comment_sanitize markdown)"
	fi
	printf '⬇ **[Download %s](%s)**\n\n' "$ARTIFACT_NAME_TEXT" "$SAFE_ARTIFACT_URL"
	printf '%s\n' "<sub>Downloads a \`.zip\`; requires being signed in to GitHub with access to this repository. This is a reviewer convenience, not a public preview URL.</sub>"
	printf '\n'
	comment_chrome_footer "${WORKFLOW_NAME:-lgtm-ci}"
} | emit

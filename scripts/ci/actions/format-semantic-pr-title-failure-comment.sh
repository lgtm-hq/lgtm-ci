#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Format PR comment body for semantic PR title validation failures
#
# Environment variables:
#   LENGTH_ERROR - Optional length validation error message
#   SEMANTIC_ERROR - Optional semantic validation error message
#   SQUASH_ERROR - Optional squash commit message report (#1797); alone, it
#                  gets its own heading and text
#   SQUASH_STATUS - Why SQUASH_ERROR is set: failed (default; the message does not
#                   pass), config-error (commitlint could not load the config) or
#                   image-error (the lintro image could not be pulled). The last two
#                   are not a verdict on the title, so the text does not blame it.
#   ALLOWED_TYPES - Newline-delimited allowed commit types
#   COMMENT_FILE - Output path for the comment body
#
# The error messages quote the pull request title and go into a sanitised
# code fence; each allowed type is sanitised text (#1676,
# docs/comment-sanitize.md).

set -euo pipefail

# shellcheck source=../lib/github/comment_sanitize.sh
source "$(cd "$(dirname "${BASH_SOURCE:-$0}")" && pwd)/../lib/github/comment_sanitize.sh"

: "${LENGTH_ERROR:=}"
: "${SEMANTIC_ERROR:=}"
: "${SQUASH_ERROR:=}"
: "${SQUASH_STATUS:=failed}"
: "${ALLOWED_TYPES:?ALLOWED_TYPES is required}"
: "${COMMENT_FILE:?COMMENT_FILE is required}"

# combined_error only joins the two messages; it reaches the comment through
# comment_sanitize fence below.
combined_error=""
if [[ -n "${LENGTH_ERROR//[[:space:]]/}" ]]; then
	combined_error="$LENGTH_ERROR" # comment-safe: joined, fenced below
fi
if [[ -n "${SEMANTIC_ERROR//[[:space:]]/}" ]]; then
	if [[ -n "$combined_error" ]]; then
		combined_error="${combined_error}"$'\n\n'"${SEMANTIC_ERROR}" # comment-safe: joined, fenced below
	else
		combined_error="$SEMANTIC_ERROR" # comment-safe: joined, fenced below
	fi
fi

if [[ -z "${combined_error//[[:space:]]/}" && -z "${SQUASH_ERROR//[[:space:]]/}" ]]; then
	echo "::error::At least one of LENGTH_ERROR, SEMANTIC_ERROR or SQUASH_ERROR is required"
	exit 1
fi

# The text for one SQUASH_STATUS: a heading, and a sentence that says what is wrong and
# who can fix it. Only a failed lint is about the title or description; a config that
# does not load or an image that does not pull is not, and must not say it is. All
# static text, so nothing here needs sanitising.
case "$SQUASH_STATUS" in
config-error)
	squash_heading="Squash commit message check could not run"
	squash_text="commitlint could not load this repository's config, so the commit message that
squash-merging this pull request will produce was not checked. This is not a verdict on the
title or the description: the repository's commitlint config or a preset it names needs
fixing (or the check turned off with \`validate-squash-message: false\`)."
	squash_label="Why the check could not run"
	;;
image-error)
	squash_heading="Squash commit message check could not run"
	squash_text="The lintro image that runs commitlint could not be pulled, so the commit message that
squash-merging this pull request will produce was not checked. This is not a verdict on the
title or the description: re-run the check, and if it keeps failing look at the registry or
at the job's egress allow-list (\`egress-preset: github-packages\`)."
	squash_label="Why the check could not run"
	;;
*)
	squash_heading="Squash commit message check failed"
	squash_text="The commit message that squash-merging this pull request will produce does not pass
this repository's commitlint config. It is the pull request title plus \`(#N)\`, and a body when
the repository's squash settings include one (or, for a one-commit pull request that uses the
commit's title, that commit's message), so fix what the details below point at."
	squash_label="Details"
	;;
esac

# Squash commit message verdict (#1797): the commitlint report, or the reason the
# check could not run. It quotes the pull request title and body, so it is fenced.
if [[ -z "${combined_error//[[:space:]]/}" ]]; then
	squash_error_block="$(printf '%s' "$SQUASH_ERROR" | comment_sanitize fence)"
	cat >"$COMMENT_FILE" <<LGTM_COMMENT_BODY
### ${squash_heading}

${squash_text}

**${squash_label}:**

${squash_error_block}
LGTM_COMMENT_BODY
	exit 0
fi

types_block="  - (none configured)"
if [[ -n "${ALLOWED_TYPES//[[:space:]]/}" ]]; then
	mapfile -d '' type_texts < <(printf '%s' "$ALLOWED_TYPES" | sed '/^[[:space:]]*$/d' | tr '\n' '\0' |
		comment_sanitize text --nul)
	printf -v types_block '  - %s\n' "${type_texts[@]}"
	types_block="${types_block%$'\n'}"
fi

error_block="$(printf '%s' "$combined_error" | comment_sanitize fence)"

cat >"$COMMENT_FILE" <<LGTM_COMMENT_BODY
### Semantic PR title check failed

Your PR title must follow the [Conventional Commits](https://www.conventionalcommits.org/) specification.

**Expected format:** \`type(scope): description\`

**Allowed types:**
${types_block}

**Details:**

${error_block}
LGTM_COMMENT_BODY

if [[ -n "${SQUASH_ERROR//[[:space:]]/}" ]]; then
	squash_error_block="$(printf '%s' "$SQUASH_ERROR" | comment_sanitize fence)"
	if [[ "$SQUASH_STATUS" == "failed" ]]; then
		squash_intro="**Squash commit message** (what the merge will commit, checked with this repository's
commitlint config):"
	else
		squash_intro="**Squash commit message not checked** (the check could not run; this is not a verdict on the title):"
	fi
	cat >>"$COMMENT_FILE" <<LGTM_COMMENT_BODY

${squash_intro}

${squash_error_block}
LGTM_COMMENT_BODY
fi

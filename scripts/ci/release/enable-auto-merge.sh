#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Enable auto-merge (squash) on a pull request
#
# Required environment variables:
#   GH_TOKEN  - GitHub token for authentication
#   PR_NUMBER - Pull request number to auto-merge
#
# Optional environment variables:
#   HEAD_SHA  - Head commit the merge must match (--match-head-commit)

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE:-$0}")" && pwd)"
LIB_DIR="$SCRIPT_DIR/../lib"

# shellcheck source=../lib/log.sh
source "$LIB_DIR/log.sh"

: "${PR_NUMBER:?PR_NUMBER is required}"
"$LIB_DIR/github/check-input" pull-request PR_NUMBER "$PR_NUMBER"

# Optional HEAD_SHA (#910): bind the merge to the head commit the
# post-publication check verified; GitHub refuses it when the head differs.
args=(--auto --squash)
if [[ -n "${HEAD_SHA:-}" ]]; then
	if [[ ! "$HEAD_SHA" =~ ^([0-9a-f]{40}|[0-9a-f]{64})$ ]]; then
		log_error "HEAD_SHA '${HEAD_SHA}' is not a commit SHA"
		exit 1
	fi
	args+=(--match-head-commit "$HEAD_SHA")
fi

log_info "Enabling auto-merge (squash) for PR #$PR_NUMBER"
"$LIB_DIR/github/run-gh" pr merge "$PR_NUMBER" "${args[@]}"
log_success "Auto-merge enabled for PR #$PR_NUMBER"

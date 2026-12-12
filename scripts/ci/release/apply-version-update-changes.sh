#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Apply the diff produced by the unprivileged version-update-hook
# job to the privileged job's workspace (#849).
#
# The diff is untrusted data: caller code produced it in a job with no
# secrets, and this is the only point where its content reaches a job that
# holds the App installation token. It is scope-checked, then dry-run with
# `git apply --check`, and only then applied to the working tree. Nothing
# from the artifact is executed.
#
# Environment variables:
#   DIFF_PATH             - Path to version-update.diff from the hook-changes artifact
#   NEXT_VERSION          - Optional; version this job computed
#   EXPECTED_NEXT_VERSION - Optional; version the prepare job handed the hook.
#                           When both are set and differ (a tag landed between
#                           the jobs), the diff was built for another release
#                           and is refused.
#   HOOK_RESULT           - Optional; result of the version-update-hook job
#                           in this run attempt. Anything but success is
#                           refused before the diff is read (#910).
#   HOOK_ALLOWED_PATHS, HOOK_MAX_DIFF_BYTES, HOOK_MAX_DIFF_FILES
#                         - Optional; the caller's path list and caps (#1753),
#                           enforced by check-version-update-diff-scope.sh,
#                           which inherits them, before `git apply --check`.

set -euo pipefail

# shellcheck source=../lib/annotation.sh
source "$(dirname "${BASH_SOURCE[0]}")/../lib/annotation.sh"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LIB_DIR="$SCRIPT_DIR/../lib"

# shellcheck source=../lib/log.sh
source "$LIB_DIR/log.sh"

: "${DIFF_PATH:?DIFF_PATH is required}"

# #910: with HOOK_RESULT set (the version-update-hook job's result in this
# run attempt), only a diff that job built in this attempt is applied. A
# skipped or failed hook means any diff on disk came from an earlier attempt,
# possibly built on another base.
if [[ -n "${HOOK_RESULT:-}" && "$HOOK_RESULT" != "success" ]]; then
	github_annotation "::error title=hook not run in this attempt::the version-update-hook job did not succeed in this run attempt (${HOOK_RESULT}); a diff from an earlier attempt is not applied. Re-run all jobs of this run" >&2
	exit 1
fi

if [[ ! -f "$DIFF_PATH" ]]; then
	log_error "version-update diff not found: ${DIFF_PATH} (did the version-update-hook job upload it?)"
	exit 1
fi

git rev-parse --is-inside-work-tree >/dev/null

if [[ -n "${NEXT_VERSION:-}" && -n "${EXPECTED_NEXT_VERSION:-}" && "$NEXT_VERSION" != "$EXPECTED_NEXT_VERSION" ]]; then
	log_error "version drift: the hook ran for ${EXPECTED_NEXT_VERSION} but this job resolved ${NEXT_VERSION}; refusing to apply"
	exit 1
fi

if [[ ! -s "$DIFF_PATH" ]]; then
	log_info "version-update-script made no changes; nothing to apply"
	exit 0
fi

DIFF_PATH="$DIFF_PATH" "$SCRIPT_DIR/check-version-update-diff-scope.sh"

if ! git apply --check --binary -- "$DIFF_PATH"; then
	log_error "version-update diff does not apply cleanly to this workspace"
	exit 1
fi

# --intent-to-add registers files the hook created so change detection and
# the PR commit see them; without it they stay untracked (`??`) and are
# ignored by check-version-files-changed.sh.
git apply --binary --intent-to-add -- "$DIFF_PATH"
log_info "Applied version-update-script changes:"
git apply --stat -- "$DIFF_PATH" | tail -20 >&2

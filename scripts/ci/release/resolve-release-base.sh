#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Choose the commit a version-PR run computes on (#910)
#
# The base is the live default-branch tip read fresh from origin, not the
# event commit: a re-run of an old run ("Re-run all jobs"), or a run whose
# push was overtaken, computes on the newest tip by itself. Tags are mirrored
# from origin in the same fetch (local tags are added, moved or pruned to
# match origin; nothing is written to origin), and a shallow repository is
# deepened, so the version is computed against the tags and history that
# exist now.
#
# With EXPECTED_BASE set (version-pr bound to the base prepare chose, so the
# hook's diff applies to the commit it was built on), that commit is the base
# and base-moved reports whether the tip has moved since. "Revalidate before
# publishing" decides what a move means; this job never recomputes.
#
# Network only: the work tree is not touched here. checkout-release-base.sh
# checks the base out in a step that holds no token.
#
# Required environment variables:
#   DEFAULT_BRANCH - Default branch of the repository
#
# Optional environment variables:
#   EXPECTED_BASE  - Base SHA chosen by an earlier job
#   GH_TOKEN       - Token for fetching a private repository
#
# Outputs:
#   base-sha       - Commit to compute on
#   live-tip       - Default-branch tip read from origin
#   base-moved     - true when EXPECTED_BASE is set and the tip differs
#   failure-reason - on failure, the machine-readable reason

set -euo pipefail

# shellcheck source=../lib/annotation.sh
source "$(dirname "${BASH_SOURCE[0]}")/../lib/annotation.sh"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE:-$0}")" && pwd)"
LIB_DIR="$SCRIPT_DIR/../lib"

# shellcheck source=../lib/log.sh
source "$LIB_DIR/log.sh"
# shellcheck source=../lib/github.sh
source "$LIB_DIR/github.sh"
# shellcheck source=../lib/release_state.sh
source "$LIB_DIR/release_state.sh"

: "${DEFAULT_BRANCH:=}"
: "${EXPECTED_BASE:=}"

if ! event_sha="$(rs_local_git rev-parse --verify HEAD 2>&1)"; then
	rs_fail "release base unreadable" "the checkout has no HEAD: ${event_sha}"
	exit 1
fi
tip="$(rs_fetch_tip "$DEFAULT_BRANCH")" || exit 1

base="$tip"
moved="false"
if [[ -n "$EXPECTED_BASE" ]]; then
	if ! rs_valid_sha "$EXPECTED_BASE"; then
		rs_fail "release base unreadable" "the base handed over by the prepare job is not a commit SHA: '${EXPECTED_BASE}'"
		exit 1
	fi
	base="$EXPECTED_BASE"
	if ! rs_local_git cat-file -e "${base}^{commit}" 2>/dev/null; then
		if ! fetch_log="$(rs_git fetch --quiet --no-tags origin "$base" 2>&1)"; then
			rs_fail "remote unreadable" "could not fetch the release base ${base}: ${fetch_log}"
			exit 1
		fi
		if ! rs_local_git cat-file -e "${base}^{commit}" 2>/dev/null; then
			rs_fail "release base unreadable" "the release base ${base} is not a commit"
			exit 1
		fi
	fi
	if [[ "$tip" != "$base" ]]; then
		moved="true"
		log_warn "${DEFAULT_BRANCH} moved from ${base} to ${tip} after the base was chosen"
	fi
elif [[ "$tip" != "$event_sha" ]]; then
	github_annotation "::notice title=release base::computing on the live ${DEFAULT_BRANCH} tip ${tip}, not the event commit ${event_sha}"
fi

log_info "Release base: ${base}"
set_github_output "base-sha" "$base"
set_github_output "live-tip" "$tip"
set_github_output "base-moved" "$moved"
echo "base-sha=${base}"
echo "live-tip=${tip}"
echo "base-moved=${moved}"

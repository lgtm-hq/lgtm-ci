#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Check out the release base in a step that holds no token (#910)
#
# The workflow gives this step no token variable, so nothing it starts (a
# hook, a filter) can read one from its own or its parents' environment.
# On top of that git runs without global or system config, with hooks and
# fsmonitor off, and the step refuses when any filter driver is configured
# in the repository config, so no configured program runs during checkout.
#
# Required environment variables:
#   BASE_SHA - Commit to check out (from resolve-release-base.sh)
#
# Outputs:
#   failure-reason - on failure, the machine-readable reason

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE:-$0}")" && pwd)"
LIB_DIR="$SCRIPT_DIR/../lib"

# shellcheck source=../lib/log.sh
source "$LIB_DIR/log.sh"
# shellcheck source=../lib/release_state.sh
source "$LIB_DIR/release_state.sh"

: "${BASE_SHA:=}"

if ! rs_valid_sha "$BASE_SHA"; then
	rs_fail "release base unreadable" "BASE_SHA '${BASE_SHA}' is not a commit SHA"
	exit 1
fi
rs_refuse_git_filters || exit 1
if ! out="$(rs_local_git checkout --quiet --detach --no-recurse-submodules "$BASE_SHA" 2>&1)"; then
	rs_fail "release base checkout failed" "could not check out ${BASE_SHA}: ${out}"
	exit 1
fi
if [[ "$(rs_local_git rev-parse --verify HEAD)" != "$BASE_SHA" ]]; then
	rs_fail "release base mismatch" "HEAD is not ${BASE_SHA} after the checkout"
	exit 1
fi
log_info "Checked out release base ${BASE_SHA}"

#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Record the tag a version-PR run computes from (#1870)
#
# Only for callers that set release-window or bump-change: supersede. The
# changelog and the "what is released already" checks of a run start at the
# newest stable <tag-prefix>X.Y.Z tag reachable from the release base. The
# automatic version (bump: auto-from-commits) does not: calculate-version.sh
# starts at the newest stable tag named vX.Y.Z or bare X.Y.Z, whatever the
# tag prefix is. This step reads both, the second with the calculation's own
# selection, and requires them to be the same tag at the same commit (or
# both absent). That one tag and the commit it peels to are the release
# baseline ("none" when there is no tag), recorded right before the version
# is computed and without a fetch in between, so the record is the tag state
# the computation used.
#
# When the two differ the step is red ("release baseline unsupported") and
# nothing is computed: a prefix other than v beside v or bare tags, or the
# default prefix v in a repository whose only version tags are bare. It is
# never assumed that the prefix makes them the same tag. With bump: explicit
# no tag enters the version, and the baseline is the tag family's alone.
#
# revalidate-version-pr.sh reads the tags again right before publishing and
# refuses when the baseline is no longer this one: a release that was tagged
# while this run prepared its files (the version PR merged before, its tag
# arrived now) would otherwise be published a second time inside this run's
# changelog, with every guard reading the new, shorter range as clean.
#
# With EXPECTED_BASELINE (the baseline prepare recorded; the hook path) a
# different baseline fails here, before anything is built: the hook's changes
# were made for the other one.
#
# No network and no token: it reads the tags "Resolve release base" mirrored
# and the checked-out base.
#
# Optional environment variables:
#   TAG_PREFIX        - Tag prefix (default: v)
#   BUMP_MODE         - The caller's bump input: auto-from-commits (default)
#                       or explicit
#   EXPECTED_BASELINE - Baseline recorded by an earlier job ("" for none
#                       handed over)
#
# Outputs: baseline ("<tag>@<commit>" or "none"), failure-reason (on failure)

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE:-$0}")" && pwd)"
LIB_DIR="$SCRIPT_DIR/../lib"

# shellcheck source=../lib/log.sh
source "$LIB_DIR/log.sh"
# shellcheck source=../lib/github.sh
source "$LIB_DIR/github.sh"
# shellcheck source=../lib/release_state.sh
source "$LIB_DIR/release_state.sh"

TAG_PREFIX="${TAG_PREFIX-v}"
: "${BUMP_MODE:=auto-from-commits}"
: "${EXPECTED_BASELINE:=}"

if [[ -n "$EXPECTED_BASELINE" ]] && ! rs_valid_baseline "$EXPECTED_BASELINE"; then
	rs_fail "release baseline unreadable" "the prepare job handed over '${EXPECTED_BASELINE}' as its release baseline"
	exit 1
fi
rs_require_full_history || exit 1
BASELINE="$(rs_run_baseline HEAD "$TAG_PREFIX" "$BUMP_MODE")" || exit 1

if [[ -n "$EXPECTED_BASELINE" && "$BASELINE" != "$EXPECTED_BASELINE" ]]; then
	rs_fail "release baseline changed" "the newest ${TAG_PREFIX} release tag was ${EXPECTED_BASELINE} when the prepare job computed the version and is ${BASELINE} now;" \
		"the version update hook built its changes for the former. Nothing was published." \
		"Re-run all jobs of this run (not only the failed jobs): it recomputes from the current tag"
	exit 1
fi

log_info "Release baseline: ${BASELINE}"
set_github_output "baseline" "$BASELINE"
echo "baseline=${BASELINE}"

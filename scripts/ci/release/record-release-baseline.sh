#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Record the tag a version-PR run computes from (#1870)
#
# For every caller (#2219). The changelog and the "what is released already" checks of
# a run start at the newest stable <tag-prefix>X.Y.Z tag reachable from the release
# base. The automatic version (bump: auto-from-commits) does not: calculate-version.sh
# starts at the newest stable tag named vX.Y.Z or bare X.Y.Z, whatever the tag prefix
# is. This step reads both, the second with the calculation's own selection, each with
# the commit it peels to ("none" when there is no tag), right before the version is
# computed and without a fetch in between, so the record is the tag state the
# computation used. With bump: explicit no tag enters the version, and only the first
# is read.
#
# With ONE_TAG=true (release-window or bump-change: supersede) they must be the same
# tag at the same commit, or both absent. When they differ the step is red ("release
# baseline unsupported") and nothing is computed: a prefix other than v beside v or bare
# tags, or the default prefix v in a repository whose only version tags are bare. With
# ONE_TAG=false two different tags are fine, and each is compared with itself later.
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
#   ONE_TAG           - true (default) or false, see above
#   EXPECTED_BASELINE, EXPECTED_CALCULATION - both as an earlier job recorded
#                       them ("" for none handed over)
#
# Outputs: baseline and calculation ("<tag>@<commit>" or "none"; calculation is
# "none" with bump: explicit, and never empty: the workflow tells older tooling by that), failure-reason (on failure)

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
: "${EXPECTED_CALCULATION:=}"
: "${ONE_TAG:=true}"

if [[ -n "$EXPECTED_BASELINE" ]] && ! rs_valid_baseline "$EXPECTED_BASELINE"; then
	rs_fail "release baseline unreadable" "the prepare job handed over '${EXPECTED_BASELINE}' as its release baseline"
	exit 1
fi
rs_require_full_history || exit 1
if [[ "$ONE_TAG" == "true" ]]; then
	BASELINE="$(rs_run_baseline HEAD "$TAG_PREFIX" "$BUMP_MODE")" || exit 1
else
	BASELINE="$(rs_release_baseline HEAD "$TAG_PREFIX")" || exit 1
fi
CALCULATION="none"
if [[ "$BUMP_MODE" == "auto-from-commits" ]]; then
	CALCULATION="$(rs_calculation_baseline HEAD)" || exit 1
fi

WHAT="newest ${TAG_PREFIX} release tag" WAS="$EXPECTED_BASELINE" NOW="$BASELINE"
if [[ -z "$WAS" || "$WAS" == "$NOW" ]]; then
	WHAT="tag the version starts at" WAS="$EXPECTED_CALCULATION" NOW="$CALCULATION"
fi
if [[ -n "$WAS" && "$WAS" != "$NOW" ]]; then
	rs_fail "release baseline changed" "the ${WHAT} was ${WAS} when the prepare job computed the version and is ${NOW} now;" \
		"the version update hook built its changes for the former. Nothing was published." \
		"Re-run all jobs of this run (not only the failed jobs): it recomputes from the current tag"
	exit 1
fi

log_info "Release baseline: ${BASELINE}"
rs_output "baseline" "$BASELINE"
rs_output "calculation" "$CALCULATION"

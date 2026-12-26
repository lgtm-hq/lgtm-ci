#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Update major version floating tag to point to latest release
#
# The floating tag does not move, and the script succeeds, when a release tag of
# the same major (locally, or on origin with PUSH=true) supersedes TAG:
#   - a stable TAG: a newer stable release, as on a re-run of an older one.
#     Prereleases never hold it back.
#   - a prerelease TAG: any stable release, or a newer prerelease.
# Precedence is SemVer 2.0.0. The push is leased on the floating tag it read, so
# a concurrent update is re-checked, not overwritten.
#
# Required environment variables:
#   TAG - Full semver tag (e.g., v1.2.3)
#
# Optional environment variables:
#   TAG_PREFIX - Prefix for tag name (default: v)
#   PUSH - Whether to push the tag (default: false)
#   PUSH_MAX_ATTEMPTS - Push attempts before giving up (default: 3)
#   PUSH_RETRY_DELAY - Base seconds between push attempts (default: 5)

set -euo pipefail

# Source libraries
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE:-$0}")" && pwd)"
LIB_DIR="$SCRIPT_DIR/../lib"

# shellcheck source=../lib/log.sh
source "$LIB_DIR/log.sh"
# shellcheck source=../lib/github.sh
source "$LIB_DIR/github.sh"
# shellcheck source=../lib/release.sh
source "$LIB_DIR/release.sh"
# shellcheck source=../lib/annotation.sh
source "$LIB_DIR/annotation.sh"

: "${TAG:?TAG is required}"
: "${TAG_PREFIX:=v}"
: "${PUSH:=false}"
: "${PUSH_MAX_ATTEMPTS:=3}"
: "${PUSH_RETRY_DELAY:=5}"

# Extract version from tag
CLEAN_VERSION="${TAG#"$TAG_PREFIX"}"

if ! parse_version "$CLEAN_VERSION"; then
	log_error "Invalid semver tag: $TAG"
	exit 1
fi

FLOATING_TAG="${TAG_PREFIX}${MAJOR}"

# What precedes the version in TAG, shared by the release tags compared with it.
RELEASE_PREFIX="${TAG%"${CLEAN_VERSION#v}"}"

is_prerelease() {
	local core="${1%%+*}"
	[[ "$core" == *-* ]]
}

is_newer() {
	local status=0
	compare_versions "$1" "$2" || status=$?
	((status == 1))
}

# Print the highest release tag of MAJOR that keeps the floating tag from moving
# to TAG, or nothing. Reads tag names on stdin.
blocking_release() {
	local name version blocker="" blocker_version=""
	while IFS= read -r name; do
		[[ "$name" == "$RELEASE_PREFIX"* ]] || continue
		version="${name#"$RELEASE_PREFIX"}"
		[[ "$version" == "${MAJOR}."* ]] || continue
		# Strict SemVer only: v1.03.0 is not a release.
		validate_semver "$version" || continue
		if is_prerelease "$version"; then
			# A prerelease never holds back a stable release.
			if ! is_prerelease "$CLEAN_VERSION"; then continue; fi
			if ! is_newer "$version" "$CLEAN_VERSION"; then continue; fi
		elif ! is_prerelease "$CLEAN_VERSION"; then
			# Any stable release holds back a prerelease, whatever its version;
			# a stable TAG is held back only by a newer one.
			if ! is_newer "$version" "$CLEAN_VERSION"; then continue; fi
		fi
		if [[ -z "$blocker" ]] || is_newer "$version" "$blocker_version"; then
			blocker="$name"
			blocker_version="$version"
		fi
	done
	printf '%s' "$blocker"
}

# One check-then-write pass. Returns 1 when origin could not be read or written.
# It runs as an "until" condition, where errexit is off: fail explicitly.
update_floating_tag() {
	local remote_refs="" local_names remote_names blocker reason
	local target_commit remote_object remote_commit

	# One snapshot holds both the release tags and the floating tag to lease.
	if [[ "$PUSH" == "true" ]]; then
		remote_refs=$(git ls-remote --tags origin) || return 1
	fi
	local_names=$(git for-each-ref --format='%(refname:strip=2)' refs/tags) || exit 1
	remote_names=$(awk '{sub("^refs/tags/", "", $2); sub(/\^\{\}$/, "", $2); print $2}' \
		<<<"$remote_refs") || exit 1

	blocker=$(blocking_release <<<"${local_names}"$'\n'"${remote_names}") || exit 1
	if [[ -n "$blocker" ]]; then
		reason="the stable release $blocker outranks a prerelease"
		! is_newer "${blocker#"$RELEASE_PREFIX"}" "$CLEAN_VERSION" ||
			reason="the newer release $blocker exists"
		github_annotation --title "floating tag not moved" notice \
			"$FLOATING_TAG is not moved to $TAG: $reason"
		return 0
	fi

	# Force-update the floating tag locally
	git tag -fa "$FLOATING_TAG" "${TAG}^{}" -m "Release ${FLOATING_TAG} (latest: ${TAG})" || exit 1
	log_success "Updated local tag: $FLOATING_TAG -> $TAG"
	[[ "$PUSH" == "true" ]] || return 0

	# Reruns must converge: skip the push when the remote floating tag
	# already dereferences to the target commit.
	target_commit=$(git rev-parse "${FLOATING_TAG}^{}") || exit 1
	remote_object=$(awk -v ref="refs/tags/${FLOATING_TAG}" '$2 == ref {print $1}' \
		<<<"$remote_refs") || exit 1
	remote_commit=$(awk -v ref="refs/tags/${FLOATING_TAG}^{}" '$2 == ref {print $1}' \
		<<<"$remote_refs") || exit 1
	if [[ "${remote_commit:-$remote_object}" == "$target_commit" ]]; then
		log_info "Remote floating tag $FLOATING_TAG already points at $target_commit; skipping push"
		return 0
	fi

	log_info "Pushing floating tag to origin..."
	# An empty expected object means the tag must not exist yet. A plain
	# --force would override the lease.
	git push --force-with-lease="refs/tags/${FLOATING_TAG}:${remote_object}" \
		origin "refs/tags/${FLOATING_TAG}" || return 1
	log_success "Pushed floating tag: $FLOATING_TAG"
}

log_info "Updating floating tag: $FLOATING_TAG -> $TAG"

# Configure git user for CI
if [[ -n "${GITHUB_ACTIONS:-}" ]]; then
	configure_git_ci_user
fi

# GitHub occasionally rejects ref updates transiently (e.g.
# "remote: fatal error in commit_refs"); retry before failing.
ATTEMPT=1
until update_floating_tag; do
	if ((ATTEMPT >= PUSH_MAX_ATTEMPTS)); then
		log_error "Failed to update floating tag $FLOATING_TAG after $PUSH_MAX_ATTEMPTS attempts"
		exit 1
	fi
	log_warning "Update failed (attempt $ATTEMPT/$PUSH_MAX_ATTEMPTS); retrying in $((ATTEMPT * PUSH_RETRY_DELAY))s..."
	sleep $((ATTEMPT * PUSH_RETRY_DELAY))
	ATTEMPT=$((ATTEMPT + 1))
done

# Output for GitHub Actions
set_github_output "floating-tag" "$FLOATING_TAG"
set_github_output "source-tag" "$TAG"

echo "floating-tag=$FLOATING_TAG"
echo "source-tag=$TAG"

#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Update major version floating tag to point to latest release
#
# The floating tag never moves backwards: when a newer stable release tag of the
# same major exists (locally, or on origin with PUSH=true), as on a re-run of an
# older release, nothing is moved and the script succeeds. The push is leased on
# the floating tag it read, so a concurrent update is re-checked, not overwritten.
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

# Print the highest stable release tag of MAJOR that is newer than TAG, or
# nothing. Reads tag names on stdin.
newer_release() {
	local name version status newest="" newest_version="$CLEAN_VERSION"
	while IFS= read -r name; do
		[[ "$name" == "$RELEASE_PREFIX"* ]] || continue
		version="${name#"$RELEASE_PREFIX"}"
		# Stable releases only (build metadata allowed), never a prerelease.
		[[ "$version" =~ ^${MAJOR}\.[0-9]+\.[0-9]+(\+[0-9A-Za-z.-]+)?$ ]] || continue
		status=0
		compare_versions "$version" "$newest_version" || status=$?
		if ((status == 1)); then
			newest="$name"
			newest_version="$version"
		fi
	done
	printf '%s' "$newest"
}

# One check-then-write pass. Returns 1 when origin could not be read or written.
# It runs as an "until" condition, where errexit is off: fail explicitly.
update_floating_tag() {
	local remote_refs="" local_names remote_names newer
	local target_commit remote_object remote_commit

	# One snapshot holds both the release tags and the floating tag to lease.
	if [[ "$PUSH" == "true" ]]; then
		remote_refs=$(git ls-remote --tags origin) || return 1
	fi
	local_names=$(git for-each-ref --format='%(refname:strip=2)' refs/tags) || exit 1
	remote_names=$(awk '{sub("^refs/tags/", "", $2); sub(/\^\{\}$/, "", $2); print $2}' \
		<<<"$remote_refs") || exit 1

	newer=$(newer_release <<<"${local_names}"$'\n'"${remote_names}") || exit 1
	if [[ -n "$newer" ]]; then
		github_annotation --title "floating tag not moved" notice \
			"$FLOATING_TAG is not moved to $TAG: the newer release $newer exists"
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

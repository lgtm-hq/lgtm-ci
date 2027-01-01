#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Create a git tag for release
#
# Required environment variables:
#   VERSION - Version to tag (with or without v prefix)
#
# Optional environment variables:
#   TAG_PREFIX - Prefix for tag (default: v)
#   MESSAGE - Tag message (default: auto-generated from changelog)
#   PUSH - Whether to push the tag (default: false)
#   FROM_REF - Reference for changelog generation (default: latest stable TAG_PREFIX tag)
#   VERSION_SOURCE - How VERSION was resolved: commit (default) or cargo
#   VERSION_FILE - Cargo manifest path when VERSION_SOURCE is cargo
#
# Outputs: tag-name, tag-sha, commit-sha, version, already-released
#
# A tag on an ancestor of HEAD is already released (#910) when both the tag
# commit and HEAD resolve to VERSION: nothing is tagged or pushed,
# already-released is true and commit-sha is the tag's commit. Any other existing
# tag off HEAD fails. Ancestry needs full history (fetch-depth: 0).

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
require_release_history
# shellcheck source=../lib/annotation.sh
source "$LIB_DIR/annotation.sh"
# shellcheck source=../lib/release/existing_tag.sh
source "$LIB_DIR/release/existing_tag.sh"

: "${VERSION:?VERSION is required}"
: "${TAG_PREFIX:=v}"
: "${MESSAGE:=}"
: "${PUSH:=false}"
: "${FROM_REF:=}"
: "${LGTM_CI_VERSION_SOURCE=${VERSION_SOURCE:-commit}}"
: "${LGTM_CI_VERSION_FILE=${VERSION_FILE:-Cargo.toml}}"

# Clean version (remove v prefix if present, we'll add TAG_PREFIX)
CLEAN_VERSION="${VERSION#v}"
TAG_NAME="${TAG_PREFIX}${CLEAN_VERSION}"

set_tag_outputs() {
	local tag_sha="$1" commit_sha="$2" already_released="$3"
	set_github_output "tag-name" "$TAG_NAME"
	set_github_output "tag-sha" "$tag_sha"
	set_github_output "commit-sha" "$commit_sha"
	set_github_output "version" "$CLEAN_VERSION"
	set_github_output "already-released" "$already_released"

	echo "tag-name=$TAG_NAME"
	echo "tag-sha=$tag_sha"
	echo "commit-sha=$commit_sha"
	echo "already-released=$already_released"
}

# Report an ancestor's tag as already released, or exit 1 when either commit
# is not proven to release VERSION.
skip_if_already_released() {
	local tag_commit="$1" head_commit="$2" tag_version head_version message
	tag_version=$(version_at_commit "$tag_commit") || tag_version="unresolved"
	head_version=$(version_at_commit "$head_commit") || head_version="unresolved"
	if [[ "$tag_version" != "$CLEAN_VERSION" || "$head_version" != "$CLEAN_VERSION" ]]; then
		log_error "Tag $TAG_NAME already exists at $tag_commit but HEAD is $head_commit, and the versions differ:" \
			"$tag_version at the tag commit, $head_version at HEAD, $CLEAN_VERSION requested"
		exit 1
	fi

	message="$TAG_NAME was already released from $tag_commit, an ancestor of HEAD $head_commit"
	github_annotation --title "already released" notice "$message; skipping"
	add_github_summary "## Release Tag Skipped"
	add_github_summary ""
	add_github_summary "Skipped: already released. $message."
	add_github_summary "If its GitHub release or floating tag is missing, re-run the workflow run of the tagged commit."
	set_tag_outputs "$(git rev-parse "refs/tags/$TAG_NAME")" "$tag_commit" "true"
}

log_info "Creating tag: $TAG_NAME"

# A tag that already exists at HEAD is a rerun of a partially failed release
# job, not a collision — skip creation so the job can converge (idempotent).
TAG_EXISTS=false
classify_existing_tag "$TAG_NAME" || exit 1
case "$EXISTING_TAG_STATE" in
at-head)
	log_info "Tag $TAG_NAME already exists at $EXISTING_TAG_COMMIT; skipping creation"
	TAG_EXISTS=true
	;;
ancestor)
	skip_if_already_released "$EXISTING_TAG_COMMIT" "$EXISTING_TAG_HEAD"
	exit 0
	;;
esac

if [[ "$TAG_EXISTS" != "true" ]]; then
	# Get from_ref if not specified: the latest STABLE tag, not the nearest.
	# This runs on the version-PR merge commit before the tag exists, so a
	# bare `git describe` resolves to any checkpoint prerelease on main and
	# the annotated tag message would carry only the commits since it (#1012).
	if [[ -z "$FROM_REF" ]]; then
		FROM_REF=$(latest_stable_tag HEAD "$TAG_PREFIX")
	fi

	# Generate message if not provided
	if [[ -z "$MESSAGE" ]]; then
		log_info "Generating changelog for tag message..."
		CHANGELOG=$(generate_changelog "$FROM_REF" "HEAD" "$CLEAN_VERSION" "full")
		MESSAGE="Release ${TAG_NAME}"$'\n\n'"${CHANGELOG}"
	fi

	# Configure git user for CI
	if [[ -n "${GITHUB_ACTIONS:-}" ]]; then
		configure_git_ci_user
	fi

	# Create annotated tag
	git tag -a "$TAG_NAME" -m "$MESSAGE"
	log_success "Created tag: $TAG_NAME"
fi

# Get tag SHA
TAG_SHA=$(git rev-parse "$TAG_NAME")
COMMIT_SHA=$(git rev-parse HEAD)

# Push if requested
if [[ "$PUSH" == "true" ]]; then
	log_info "Pushing tag to origin..."
	git push origin "$TAG_NAME"
	log_success "Pushed tag: $TAG_NAME"
fi

# Output for GitHub Actions
set_tag_outputs "$TAG_SHA" "$COMMIT_SHA" "false"

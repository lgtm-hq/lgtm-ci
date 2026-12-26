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
# The sourced libraries reassign SCRIPT_DIR.
RELEASE_SCRIPT_DIR="$SCRIPT_DIR"

# shellcheck source=../lib/log.sh
source "$LIB_DIR/log.sh"
# shellcheck source=../lib/github.sh
source "$LIB_DIR/github.sh"
# shellcheck source=../lib/release.sh
source "$LIB_DIR/release.sh"
# shellcheck source=../lib/annotation.sh
source "$LIB_DIR/annotation.sh"
# shellcheck source=../lib/cargo/version.sh
source "$LIB_DIR/cargo/version.sh"

: "${VERSION:?VERSION is required}"
: "${TAG_PREFIX:=v}"
: "${MESSAGE:=}"
: "${PUSH:=false}"
: "${FROM_REF:=}"
: "${VERSION_SOURCE:=commit}"
: "${VERSION_FILE:=Cargo.toml}"

# Clean version (remove v prefix if present, we'll add TAG_PREFIX)
CLEAN_VERSION="${VERSION#v}"
TAG_NAME="${TAG_PREFIX}${CLEAN_VERSION}"

# Print the version VERSION_SOURCE resolves at a commit, or fail.
version_at_commit() {
	local commit="$1" subject manifest resolved rest status=0
	case "$VERSION_SOURCE" in
	cargo)
		manifest=$(mktemp)
		git show "${commit}:${VERSION_FILE}" >"$manifest" &&
			resolved=$(parse_cargo_version "$manifest") || status=1
		rm -f "$manifest"
		((status == 0)) || return 1
		;;
	commit)
		subject=$(git log -1 --format='%s' "$commit") || return 1
		# The resolver reads HEAD when the message is empty.
		[[ -n "$subject" ]] || return 1
		resolved=$(env -u GITHUB_OUTPUT COMMIT_MESSAGE="$subject" \
			"$RELEASE_SCRIPT_DIR/extract-version-from-commit.sh" | sed -n 's/^version=//p') || return 1
		# The resolver truncates a longer version (1.2.3-rc.1, 1.2.3.1, 1.2.3rc1),
		# so the match must end the subject or be followed by whitespace.
		rest="${subject#"chore(release): version ${resolved}"}"
		[[ "$rest" != "$subject" ]] ||
			rest="${subject#"chore(release): prepare v${resolved}"}"
		[[ -z "$rest" || "$rest" == [[:space:]]* ]] || return 1
		;;
	*) return 1 ;;
	esac
	[[ -n "$resolved" ]] && printf '%s\n' "$resolved"
}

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

# Exit 0 when the existing tag is an ancestor release of VERSION, else exit 1.
skip_if_already_released() {
	local tag_commit="$1" head_commit="$2" tag_version head_version message status=0
	local exists="Tag $TAG_NAME already exists at $tag_commit but HEAD is $head_commit"

	git merge-base --is-ancestor "$tag_commit" "$head_commit" || status=$?
	if ((status != 0)); then
		# A shallow clone answers 1 for a real ancestor beyond its boundary.
		if ((status == 1)) && [[ "$(git rev-parse --is-shallow-repository)" != "true" ]]; then
			log_error "$exists, and the tag commit is not an ancestor of HEAD"
		else
			log_error "$exists, and ancestry cannot be determined (git merge-base" \
				"exit $status; shallow clone or missing history, use fetch-depth: 0)"
		fi
		exit 1
	fi
	tag_version=$(version_at_commit "$tag_commit") || tag_version="unresolved"
	head_version=$(version_at_commit "$head_commit") || head_version="unresolved"
	if [[ "$tag_version" != "$CLEAN_VERSION" || "$head_version" != "$CLEAN_VERSION" ]]; then
		log_error "$exists, and the versions differ:" \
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
	exit 0
}

log_info "Creating tag: $TAG_NAME"

# A tag that already exists at HEAD is a rerun of a partially failed release
# job, not a collision — skip creation so the job can converge (idempotent).
TAG_EXISTS=false
if git rev-parse --verify --quiet "refs/tags/$TAG_NAME" >/dev/null 2>&1; then
	if ! EXISTING_COMMIT=$(git rev-parse --verify --quiet "refs/tags/${TAG_NAME}^{commit}"); then
		log_error "Tag $TAG_NAME already exists but does not point to a commit"
		exit 1
	fi
	HEAD_COMMIT=$(git rev-parse HEAD)
	if [[ "$EXISTING_COMMIT" == "$HEAD_COMMIT" ]]; then
		log_info "Tag $TAG_NAME already exists at $EXISTING_COMMIT; skipping creation"
		TAG_EXISTS=true
	else
		skip_if_already_released "$EXISTING_COMMIT" "$HEAD_COMMIT"
	fi
fi

if [[ "$TAG_EXISTS" != "true" ]]; then
	# Get from_ref if not specified: the latest STABLE tag, not the nearest.
	# This runs on the version-PR merge commit before the tag exists, so a
	# bare `git describe` resolves to any checkpoint prerelease on main and
	# the annotated tag message would carry only the commits since it (#1012).
	if [[ -z "$FROM_REF" ]]; then
		FROM_REF=$(latest_stable_tag HEAD "$TAG_PREFIX") || true
		FROM_REF="${FROM_REF:-}"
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

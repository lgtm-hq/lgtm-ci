#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Where a release tag that already exists sits relative to HEAD, and
# which version a commit releases
#
# Shared by create-tag.sh and check-version-unchanged.sh (#910, #2064).
# Ancestry needs the full history (fetch-depth: 0).
#
# Environment variables read by the functions:
#   VERSION_SOURCE - How a commit's version is resolved: commit or cargo; for
#                    any other value no commit has a version
#   VERSION_FILE   - Cargo manifest path when VERSION_SOURCE is cargo
#
# Usage (after lib/log.sh):
#   source "$LIB_DIR/release/existing_tag.sh"
#   classify_existing_tag "v1.2.3" || exit 1

[[ -n "${_RELEASE_EXISTING_TAG_LOADED:-}" ]] && return 0
readonly _RELEASE_EXISTING_TAG_LOADED=1

_EXISTING_TAG_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
readonly _EXISTING_TAG_DIR

# shellcheck source=../cargo/version.sh
source "$_EXISTING_TAG_DIR/../cargo/version.sh"

# Print the version VERSION_SOURCE resolves at a commit, or fail.
# Usage: version_at_commit <commit>
version_at_commit() {
	local commit="$1" subject manifest resolved status=0
	case "${LGTM_CI_VERSION_SOURCE-${VERSION_SOURCE-}}" in
	cargo)
		manifest=$(mktemp)
		git show "${commit}:${LGTM_CI_VERSION_FILE-${VERSION_FILE-}}" >"$manifest" &&
			resolved=$(parse_cargo_version "$manifest") || status=1
		rm -f "$manifest"
		((status == 0)) || return 1
		;;
	commit)
		subject=$(git log -1 --format='%s' "$commit") || return 1
		# The resolver reads HEAD when the message is empty.
		[[ -n "$subject" ]] || return 1
		resolved=$(env -u GITHUB_OUTPUT COMMIT_MESSAGE="$subject" \
			"$_EXISTING_TAG_DIR/../../release/extract-version-from-commit.sh" | sed -n 's/^version=//p') || return 1
		;;
	*) return 1 ;;
	esac
	[[ -n "$resolved" ]] && printf '%s\n' "$resolved"
}

# Set EXISTING_TAG_STATE to absent, at-head or ancestor, and
# EXISTING_TAG_COMMIT and EXISTING_TAG_HEAD to the two commits. Return 1 with
# the reason in the log when the tag is anywhere else or cannot be read.
# Usage: classify_existing_tag <tag>
classify_existing_tag() {
	local tag="$1" exists status=0
	EXISTING_TAG_STATE="absent" EXISTING_TAG_COMMIT="" EXISTING_TAG_HEAD=""
	git show-ref --verify --quiet "refs/tags/$tag" || status=$?
	((status == 1)) && return 0
	if ((status != 0)); then
		log_error "Could not read tag $tag (git show-ref exit $status)"
		return 1
	fi

	if ! EXISTING_TAG_COMMIT=$(git rev-parse --verify --quiet "refs/tags/${tag}^{commit}"); then
		log_error "Tag $tag already exists but does not point to a commit"
		return 1
	fi
	EXISTING_TAG_HEAD=$(git rev-parse HEAD) || return 1
	if [[ "$EXISTING_TAG_COMMIT" == "$EXISTING_TAG_HEAD" ]]; then
		EXISTING_TAG_STATE="at-head"
		return 0
	fi

	exists="Tag $tag already exists at $EXISTING_TAG_COMMIT but HEAD is $EXISTING_TAG_HEAD"
	git merge-base --is-ancestor "$EXISTING_TAG_COMMIT" "$EXISTING_TAG_HEAD" || status=$?
	if ((status != 0)); then
		# A shallow clone answers 1 for a real ancestor beyond its boundary.
		if ((status == 1)) && [[ "$(git rev-parse --is-shallow-repository)" != "true" ]]; then
			log_error "$exists, and the tag commit is not an ancestor of HEAD"
		else
			log_error "$exists, and ancestry cannot be determined (git merge-base" \
				"exit $status; shallow clone or missing history, use fetch-depth: 0)"
		fi
		return 1
	fi
	# Read by the sourcing scripts.
	# shellcheck disable=SC2034
	EXISTING_TAG_STATE="ancestor"
}

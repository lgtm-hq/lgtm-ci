#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Git helper utilities for CI scripts
#
# Usage:
#   source "$(dirname "${BASH_SOURCE:-$0}")/git.sh"
#   branch=$(get_current_branch)

# Prevent multiple sourcing
[[ -n "${_LGTM_CI_GIT_LOADED:-}" ]] && return 0
readonly _LGTM_CI_GIT_LOADED=1

# =============================================================================
# Git helper functions
# =============================================================================

# Get the root directory of the git repository
get_git_root() {
	git rev-parse --show-toplevel 2>/dev/null
}

# Get the current branch name
get_current_branch() {
	git rev-parse --abbrev-ref HEAD 2>/dev/null
}

# Get the full commit SHA
get_commit_sha() {
	git rev-parse HEAD 2>/dev/null
}

# Get the short commit SHA (exactly 7 characters)
get_short_sha() {
	git rev-parse --short=7 HEAD 2>/dev/null
}

# Check if we're in a git repository
is_git_repo() {
	git rev-parse --git-dir >/dev/null 2>&1
}

# Check if the working directory is clean
# Returns false if not in a git repo or if there are uncommitted changes
is_git_clean() {
	# First check if we're in a git repo
	if ! git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
		return 1 # Not in a repo = not clean
	fi
	# Run git status and check both exit code and output
	local status_output
	if ! status_output=$(git status --porcelain 2>/dev/null); then
		return 1 # git status failed = not clean
	fi
	[[ -z "$status_output" ]]
}

# Get the remote URL for origin
get_git_remote_url() {
	git remote get-url origin 2>/dev/null
}

# Get the most recent reachable tag from HEAD matching a pattern
# Note: Returns the tag closest to HEAD in commit history, not necessarily
# the highest version number. Use get_latest_reachable_tag for highest semver
# among reachable tags, or get_tags for all tags version-sorted.
get_latest_tag() {
	local pattern="${1:-v*}"
	git describe --tags --match "$pattern" --abbrev=0 2>/dev/null
}

# Get list of tags matching a pattern
get_tags() {
	local pattern="${1:-v*}"
	git tag -l "$pattern" --sort=-v:refname 2>/dev/null
}

# Workflow entry points need a decision based on readable history. Sourced
# libraries retain the empty result for an unknown ref (#2148).
require_release_history() { _release_strict=true; }

# Keep git's stdout on fd 3 and capture stderr separately, even in a pipeline.
_release_git() {
	local from="$1" to="$2" reason ref missing=false hint=""
	shift 2
	reason=$(git "$@" 2>&1 >&3) && return 0
	for ref in "$from" "$to"; do
		[[ -z "$ref" ]] || git rev-parse --quiet --verify "$ref^{commit}" >/dev/null 2>&1 || missing=true
	done
	[[ ${_release_strict:-false} == true || $missing != true || $2 == -1 ]] || return 0
	if [[ $(git rev-parse --is-shallow-repository 2>/dev/null) == true ]] || { $missing && git rev-parse --git-dir >/dev/null 2>&1; }; then
		hint=" Check the refs and checkout history (fetch-depth: 0)."
	fi
	# Keep the line with the cause, not a warning before it, and strip
	# addresses, local paths and runner commands.
	[[ "$reason" != *fatal:* ]] || reason="fatal:${reason#*fatal:}"
	printf '[ERROR] Could not read the commits with git %s (%s). %s%s\n' "$1" "${from:+${from}..}$to" "${reason%%$'\n'*}" "$hint" |
		LC_ALL=C sed -E -e 's|[^[:space:]]*://[^[:space:]]*|[URL]|g' \
			-e 's|[^[:space:]]+@[^[:space:]]+|[address]|g' -e 's| [[:punct:]]?/[^[:space:]]*| [path]|g' \
			-e 's/::/: :/g; s/##\[/# [/g; s/[[:cntrl:]]/ /g' >&2
	return 1
} 3>&1

# Get the highest STABLE semver among tags reachable from HEAD matching a
# pattern. Prerelease and checkpoint tags (v1.2.3a1, v1.2.3rc1, v1.2.3-rc.1)
# and floating tags (v1) are skipped: git's version sort ranks v1.2.3a1 above
# v1.2.2, so without the end-anchored filter a checkpoint prerelease became
# the "previous version" the release pipeline bumped from.
get_latest_reachable_tag() {
	local pattern="${1:-v*}"
	# The glob's literal prefix (everything before the first wildcard) anchors
	# the stable filter at both ends, so neither a stable-looking suffix
	# (v1.2.3-rc.1.2.3) nor another prefix (foo-9.9.9 under "v*") passes.
	local prefix="${pattern%%[*?[]*}"
	local prefix_re
	prefix_re="$(printf '%s' "$prefix" | sed -e 's/[][\\.^$*+?(){}|/]/\\&/g')"
	latest_stable_tag HEAD "$prefix_re" "$pattern"
}

# Get the highest stable semver tag reachable from a ref (default HEAD),
# optionally requiring a tag prefix (default: optional "v"). Same filter as
# get_latest_reachable_tag; this is the single lookup the release scripts use
# to find the version they bump from and the range they summarize.
# Usage: latest_stable_tag [merged-ref] [prefix]
latest_stable_tag() {
	local merged="${1:-HEAD}"
	local prefix="${2-v?}"
	local tags tag re="^${prefix}[0-9]+\.[0-9]+\.[0-9]+$"
	tags=$(_release_git "" "$merged" tag --merged "$merged" --sort=-v:refname --list "${3:-*}") || return 1
	while IFS= read -r tag; do
		if [[ "$tag" =~ $re ]]; then
			printf '%s\n' "$tag"
			return 0
		fi
	done <<<"$tags"
}

# Check if a tag exists
tag_exists() {
	local tag="$1"
	[[ -n "$tag" ]] || return 1
	git rev-parse "refs/tags/$tag" >/dev/null 2>&1
}

# =============================================================================
# Export functions
# =============================================================================
export -f get_git_root get_current_branch get_commit_sha get_short_sha
export -f is_git_repo is_git_clean get_git_remote_url
export -f get_latest_tag get_tags get_latest_reachable_tag latest_stable_tag tag_exists _release_git

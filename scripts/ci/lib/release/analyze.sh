#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Commit analysis for release automation
#
# Analyzes git commits to determine version bumps and group changes.

# Guard against multiple sourcing
[[ -n "${_RELEASE_ANALYZE_LOADED:-}" ]] && return 0
readonly _RELEASE_ANALYZE_LOADED=1

# Source dependencies
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE:-$0}")" && pwd)"
# shellcheck source=./conventional.sh
source "$SCRIPT_DIR/conventional.sh"

# shellcheck source=../git.sh
source "$SCRIPT_DIR/../git.sh"

# Ask git to resolve both ends as commits. A tree is not an empty history. The
# machine's display settings (color.ui, log.decorate) must not change the lines.
_release_commits() {
	local start="$1^{commit}"
	_release_git "$1" "$2" log --oneline --no-color --no-decorate --no-show-signature --end-of-options "${1:+$start..}$2^{commit}" --
}

# Analyze commits between two refs to determine version bump
# Usage: analyze_commits_for_bump "v1.0.0" "HEAD"
# Returns: major, minor, patch, or none
# Note: Returns "none" for invalid refs when sourced as a library.
analyze_commits_for_bump() {
	local from_ref="${1:-}" to_ref="${2:-HEAD}"

	local has_breaking=false has_feat=false has_fix=false

	local commits
	commits=$(_release_commits "$from_ref" "$to_ref") || return 1

	# Analyze each commit
	while IFS= read -r commit_line; do
		[[ -z "$commit_line" ]] && continue

		local sha="${commit_line%% *}"
		local subject="${commit_line#* }"

		# Check for breaking changes (full commit message)
		local full_message
		full_message=$(_release_git "" "$sha" log -1 --no-show-signature --format='%B' "$sha" --) || return 1

		if is_breaking_change "$full_message"; then
			has_breaking=true
			continue
		fi

		# Parse conventional commit
		if parse_conventional_commit "$subject"; then
			if [[ -n "$CC_BREAKING" ]]; then
				has_breaking=true
				continue
			fi

			local type_bump
			type_bump=$(get_bump_for_type "$CC_TYPE")
			if [[ "$type_bump" == "minor" ]]; then
				has_feat=true
			elif [[ "$type_bump" == "patch" ]]; then
				has_fix=true
			fi
		fi
	done <<<"$commits"

	# Determine final bump
	if $has_breaking; then
		echo "major"
	elif $has_feat; then
		echo "minor"
	elif $has_fix; then
		echo "patch"
	else
		echo "none"
	fi
}

# ASCII Unit Separator for safe field delimiting (avoids | in commit messages)
readonly FIELD_SEP=$'\x1F'

# Get commits grouped by type
# Usage: get_commits_by_type "v1.0.0" "HEAD"
# Output: Sections separated by markers for changelog generation
# Fields are delimited by ASCII unit separator (0x1F) to handle | in descriptions
# Note: Empty sections will have only the marker with no commits between them
# Note: Returns empty sections for invalid refs when sourced as a library.
get_commits_by_type() {
	local from_ref="${1:-}" to_ref="${2:-HEAD}"

	local commits
	commits=$(_release_commits "$from_ref" "$to_ref") || return 1

	# Arrays for different types
	local -a breaking_commits=() feat_commits=() fix_commits=() docs_commits=() other_commits=()

	while IFS= read -r commit_line; do
		[[ -z "$commit_line" ]] && continue

		local sha="${commit_line%% *}"
		local subject="${commit_line#* }"

		# Get full commit for breaking change detection
		local full_message
		full_message=$(_release_git "" "$sha" log -1 --no-show-signature --format='%B' "$sha" --) || return 1

		local is_breaking=false
		if is_breaking_change "$full_message"; then
			is_breaking=true
		fi

		if parse_conventional_commit "$subject"; then
			# Use unit separator to safely handle | in descriptions
			local entry="${sha}${FIELD_SEP}${CC_TYPE}${FIELD_SEP}${CC_SCOPE}${FIELD_SEP}${CC_DESCRIPTION}"

			if $is_breaking || [[ -n "$CC_BREAKING" ]]; then
				breaking_commits+=("$entry")
				continue
			fi

			case "$CC_TYPE" in
			feat | feature)
				feat_commits+=("$entry")
				;;
			fix | bugfix | hotfix)
				fix_commits+=("$entry")
				;;
			docs | documentation)
				docs_commits+=("$entry")
				;;
			*)
				other_commits+=("$entry")
				;;
			esac
		else
			# Non-conventional commit - still check for breaking changes
			if $is_breaking; then
				breaking_commits+=("${sha}${FIELD_SEP}breaking${FIELD_SEP}${FIELD_SEP}${subject}")
			else
				other_commits+=("${sha}${FIELD_SEP}other${FIELD_SEP}${FIELD_SEP}${subject}")
			fi
		fi
	done <<<"$commits"

	# Output as simple format (one commit per line, sections separated by markers)
	# Use length check to avoid unbound variable with set -u on empty arrays
	echo "### BREAKING"
	if [[ ${#breaking_commits[@]} -gt 0 ]]; then printf '%s\n' "${breaking_commits[@]}"; fi
	echo "### FEATURES"
	if [[ ${#feat_commits[@]} -gt 0 ]]; then printf '%s\n' "${feat_commits[@]}"; fi
	echo "### FIXES"
	if [[ ${#fix_commits[@]} -gt 0 ]]; then printf '%s\n' "${fix_commits[@]}"; fi
	echo "### DOCS"
	if [[ ${#docs_commits[@]} -gt 0 ]]; then printf '%s\n' "${docs_commits[@]}"; fi
	echo "### OTHER"
	if [[ ${#other_commits[@]} -gt 0 ]]; then printf '%s\n' "${other_commits[@]}"; fi
}

# Count commits by type between refs
# Usage: count_commits_by_type "v1.0.0" "HEAD"
# Note: Returns all zeros for invalid refs when sourced as a library.
count_commits_by_type() {
	local from_ref="${1:-}" to_ref="${2:-HEAD}"

	local commits
	commits=$(_release_commits "$from_ref" "$to_ref") || return 1

	local breaking=0 feat=0 fix=0 docs=0 other=0

	while IFS= read -r commit_line; do
		[[ -z "$commit_line" ]] && continue

		local sha="${commit_line%% *}"
		local subject="${commit_line#* }"

		local full_message
		full_message=$(_release_git "" "$sha" log -1 --no-show-signature --format='%B' "$sha" --) || return 1

		if is_breaking_change "$full_message"; then
			breaking=$((breaking + 1))
			continue
		fi

		if parse_conventional_commit "$subject"; then
			case "$CC_TYPE" in
			feat | feature) feat=$((feat + 1)) ;;
			fix | bugfix | hotfix) fix=$((fix + 1)) ;;
			docs | documentation) docs=$((docs + 1)) ;;
			*) other=$((other + 1)) ;;
			esac
		else
			other=$((other + 1))
		fi
	done <<<"$commits"

	echo "breaking=$breaking"
	echo "features=$feat"
	echo "fixes=$fix"
	echo "docs=$docs"
	echo "other=$other"
}

# Check if there are releasable commits
# Usage: has_releasable_commits "v1.0.0" "HEAD"
has_releasable_commits() {
	local from_ref="${1:-}" to_ref="${2:-HEAD}"

	local bump
	bump=$(analyze_commits_for_bump "$from_ref" "$to_ref") || return 2

	[[ "$bump" != "none" ]]
}

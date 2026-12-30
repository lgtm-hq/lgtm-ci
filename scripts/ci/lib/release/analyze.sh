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

# Inspect the actual read, including inside command substitutions (#2148).
release_git_log() {
	git log "$@" 2>/dev/null || {
		echo "Could not read the commits with git log. Check that the checkout has the full history (fetch-depth: 0)." >&2
		return 1
	}
}

# Analyze commits between two refs to determine version bump
# Usage: analyze_commits_for_bump "v1.0.0" "HEAD"
# Returns: major, minor, patch, or none
analyze_commits_for_bump() {
	local from_ref="${1:-}"
	local to_ref="${2:-HEAD}"

	local has_breaking=false
	local has_feat=false
	local has_fix=false

	local commits
	commits=$(release_git_log --oneline "${from_ref:+${from_ref}..}${to_ref}" --) || return 1

	# Analyze each commit
	while IFS= read -r commit_line; do
		[[ -z "$commit_line" ]] && continue

		local sha="${commit_line%% *}"
		local subject="${commit_line#* }"

		# Check for breaking changes (full commit message)
		local full_message
		full_message=$(release_git_log -1 --format='%B' "$sha" --) || return 1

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
get_commits_by_type() {
	local from_ref="${1:-}"
	local to_ref="${2:-HEAD}"

	local commits
	commits=$(release_git_log --oneline "${from_ref:+${from_ref}..}${to_ref}" --) || return 1

	# Arrays for different types
	local -a breaking_commits=()
	local -a feat_commits=()
	local -a fix_commits=()
	local -a docs_commits=()
	local -a other_commits=()

	while IFS= read -r commit_line; do
		[[ -z "$commit_line" ]] && continue

		local sha="${commit_line%% *}"
		local subject="${commit_line#* }"

		# Get full commit for breaking change detection
		local full_message
		full_message=$(release_git_log -1 --format='%B' "$sha" --) || return 1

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
count_commits_by_type() {
	local from_ref="${1:-}"
	local to_ref="${2:-HEAD}"

	local commits
	commits=$(release_git_log --oneline "${from_ref:+${from_ref}..}${to_ref}" --) || return 1

	local breaking=0
	local feat=0
	local fix=0
	local docs=0
	local other=0

	while IFS= read -r commit_line; do
		[[ -z "$commit_line" ]] && continue

		local sha="${commit_line%% *}"
		local subject="${commit_line#* }"

		local full_message
		full_message=$(release_git_log -1 --format='%B' "$sha" --) || return 1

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
	local from_ref="${1:-}"
	local to_ref="${2:-HEAD}"

	local bump
	bump=$(analyze_commits_for_bump "$from_ref" "$to_ref") || return 2

	[[ "$bump" != "none" ]]
}

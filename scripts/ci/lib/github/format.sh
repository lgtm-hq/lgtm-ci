#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Formatting helpers for GitHub PR summaries and reports
#
# Usage:
#   source "$(dirname "${BASH_SOURCE:-$0}")/format.sh"
#   formatted=$(format_score_with_color 95)

# Prevent multiple sourcing
[[ -n "${_LGTM_CI_GITHUB_FORMAT_LOADED:-}" ]] && return 0
readonly _LGTM_CI_GITHUB_FORMAT_LOADED=1

# =============================================================================
# GitHub Pages URL helpers
# =============================================================================

# Construct GitHub Pages URL for a given path
# Usage: get_github_pages_url "playwright" -> https://owner.github.io/repo/playwright/
# Usage: get_github_pages_url "lighthouse" "lgtm-hq/turbo-themes"
get_github_pages_url() {
	local path="${1:-}"
	local repo="${2:-${GITHUB_REPOSITORY:-}}"

	if [[ -z "$repo" ]]; then
		echo ""
		return 1
	fi

	local repo_owner="${repo%%/*}"
	local repo_name="${repo#*/}"

	if [[ -z "$repo_owner" || -z "$repo_name" ]]; then
		echo ""
		return 1
	fi

	# Normalize owner to lowercase for GitHub Pages domain
	local repo_owner_lower
	repo_owner_lower=$(echo "$repo_owner" | tr '[:upper:]' '[:lower:]')
	local repo_name_lower
	repo_name_lower=$(echo "$repo_name" | tr '[:upper:]' '[:lower:]')

	# Handle user pages repos (repo name equals owner.github.io)
	# Use lowercase repo name in URL path for consistency with subdomain
	local base_url
	if [[ "$repo_name_lower" == "${repo_owner_lower}.github.io" ]]; then
		base_url="https://${repo_owner_lower}.github.io"
	else
		base_url="https://${repo_owner_lower}.github.io/${repo_name_lower}"
	fi

	if [[ -n "$path" ]]; then
		echo "${base_url}/${path}/"
	else
		echo "${base_url}/"
	fi
}

# Derive wget --cut-dirs from a GitHub Pages site root URL
# Usage: get_github_pages_wget_cut_dirs "https://owner.github.io/repo/"
get_github_pages_wget_cut_dirs() {
	local site_url="$1"

	if [[ -z "$site_url" ]]; then
		echo ""
		return 1
	fi

	local without_scheme="${site_url#*://}"
	if [[ "$without_scheme" == "$site_url" ]]; then
		echo ""
		return 1
	fi

	local path="${without_scheme#*/}"
	path="${path#/}"
	path="${path%/}"

	if [[ -z "$path" ]]; then
		echo 0
		return 0
	fi

	local -a segments=()
	IFS='/' read -r -a segments <<<"$path"
	echo "${#segments[@]}"
}

# =============================================================================
# Score formatting helpers for PR summaries and reports
# =============================================================================

# Get score emoji based on threshold
# Usage: score_emoji 85 80 -> "🟢" (score meets threshold)
# Returns: 🟢 if >= threshold, 🟡 if within 10 points, 🔴 otherwise
# Note: Handles fractional values by truncating to integers
score_emoji() {
	local score="$1"
	local threshold="${2:-80}"

	# Validate score is non-empty and numeric
	if [[ -z "$score" ]] || ! [[ "$score" =~ ^-?[0-9]+\.?[0-9]*$ ]]; then
		echo "⚪"
		return
	fi

	# Validate threshold is numeric, default to 80 if invalid
	if [[ -z "$threshold" ]] || ! [[ "$threshold" =~ ^-?[0-9]+\.?[0-9]*$ ]]; then
		threshold=80
	fi

	# Truncate to integers for bash comparison (handles fractional values)
	score="${score%.*}"
	threshold="${threshold%.*}"
	# Plain decimal for the comparisons below: Bash reads a zero-padded
	# number such as 085 as octal and stops on it (#1775).
	if [[ "$score" =~ ^(-?)0+([0-9]+)$ ]]; then
		score="${BASH_REMATCH[1]}${BASH_REMATCH[2]}"
	fi
	if [[ "$threshold" =~ ^(-?)0+([0-9]+)$ ]]; then
		threshold="${BASH_REMATCH[1]}${BASH_REMATCH[2]}"
	fi
	local warn=$((threshold - 10))
	((warn < 0)) && warn=0

	if [[ $score -ge $threshold ]]; then
		echo "🟢"
	elif [[ $score -ge $warn ]]; then
		echo "🟡"
	else
		echo "🔴"
	fi
}

# Format a numeric score with color-coded emoji indicator
# Usage: format_score_with_color 95 -> "🟢 95"
# Usage: format_score_with_color 75 80 -> "🟡 75" (within 10 of threshold)
# Thresholds: 🟢 >= threshold, 🟡 >= threshold-10, 🔴 < threshold-10
# Note: Uses same dynamic threshold semantics as score_emoji for consistency
format_score_with_color() {
	local score="$1"
	local threshold="${2:-80}"

	if [[ "$score" == "N/A" || -z "$score" ]]; then
		echo "⚪ N/A"
		return
	fi

	# Validate score is numeric (integer or float, like score_emoji)
	if ! [[ "$score" =~ ^-?[0-9]+\.?[0-9]*$ ]]; then
		echo "⚪ N/A"
		return
	fi

	# Validate threshold is numeric, default to 80 if invalid
	if [[ -z "$threshold" ]] || ! [[ "$threshold" =~ ^-?[0-9]+\.?[0-9]*$ ]]; then
		threshold=80
	fi

	# Preserve original for display, truncate for comparison
	local display_score="$score"
	score="${score%.*}"
	threshold="${threshold%.*}"
	local warn=$((threshold - 10))
	((warn < 0)) && warn=0

	if [[ "$score" -ge "$threshold" ]]; then
		echo "🟢 $display_score"
	elif [[ "$score" -ge "$warn" ]]; then
		echo "🟡 $display_score"
	else
		echo "🔴 $display_score"
	fi
}

# Format a percentage with color-coded emoji indicator
# Usage: format_percentage_with_color 95.5 -> "🟢 95.5%"
# Thresholds: 🟢 >= threshold, 🟡 >= threshold-10, 🔴 < threshold-10
# Note: Uses awk for float comparisons (POSIX-compatible, no bc dependency)
# Note: Uses same dynamic threshold semantics as score_emoji for consistency
format_percentage_with_color() {
	local pct="$1"
	local threshold="${2:-80}"

	# Handle N/A or empty
	if [[ "$pct" == "N/A" || -z "$pct" ]]; then
		echo "⚪ N/A"
		return
	fi

	# Validate inputs - pct must be numeric (integer or float)
	if ! [[ "$pct" =~ ^-?[0-9]+\.?[0-9]*$ ]]; then
		echo "⚪ N/A"
		return
	fi

	# Validate threshold is numeric
	if ! [[ "$threshold" =~ ^-?[0-9]+\.?[0-9]*$ ]]; then
		threshold=80
	fi

	# Use awk -v to safely pass variables (POSIX-compatible, no shell injection)
	# Dynamic thresholds: green >= threshold, yellow >= threshold-10, red otherwise
	if awk -v pct="$pct" -v threshold="$threshold" 'BEGIN { exit !(pct + 0 >= threshold + 0) }' 2>/dev/null; then
		echo "🟢 ${pct}%"
	elif awk -v pct="$pct" -v threshold="$threshold" 'BEGIN { exit !(pct + 0 >= (threshold - 10) + 0) }' 2>/dev/null; then
		echo "🟡 ${pct}%"
	else
		echo "🔴 ${pct}%"
	fi
}

# Format a GitHub Actions run URL when repository metadata is available.
# Usage: get_github_actions_run_url
get_github_actions_run_url() {
	local repo="${GITHUB_REPOSITORY:-}"
	local run_id="${GITHUB_RUN_ID:-}"
	local server_url="${GITHUB_SERVER_URL:-https://github.com}"

	if [[ -z "$repo" || -z "$run_id" ]]; then
		echo ""
		return 1
	fi

	echo "${server_url}/${repo}/actions/runs/${run_id}"
}

# Format a commit metadata line for PR summaries and reports.
# Usage: format_github_commit_line
format_github_commit_line() {
	local sha="${GITHUB_SHA:-}"
	local repo="${GITHUB_REPOSITORY:-}"
	local server_url="${GITHUB_SERVER_URL:-https://github.com}"

	if [[ -z "$sha" ]]; then
		echo "- **Commit:** unknown"
	elif [[ -n "$repo" ]]; then
		echo "- **Commit:** [${sha}](${server_url}/${repo}/commit/${sha})"
	else
		echo "- **Commit:** ${sha}"
	fi
}

# =============================================================================
# Export functions
# =============================================================================
export -f get_github_pages_url get_github_pages_wget_cut_dirs score_emoji format_score_with_color format_percentage_with_color
export -f get_github_actions_run_url format_github_commit_line

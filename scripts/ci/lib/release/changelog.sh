#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Changelog generation utilities for release automation
#
# Generates changelogs from conventional commits in various formats.

# Guard against multiple sourcing
[[ -n "${_RELEASE_CHANGELOG_LOADED:-}" ]] && return 0
readonly _RELEASE_CHANGELOG_LOADED=1

# Source dependencies
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE:-$0}")" && pwd)"
# shellcheck source=./analyze.sh
source "$SCRIPT_DIR/analyze.sh"

# Column budget for wrapping generated changelog list items. Defaults to the
# strictest consumer gate (markdownlint MD013 / prettier printWidth = 88) so
# generated CHANGELOG.md lines pass consumer lint without a formatting pass.
: "${CHANGELOG_LINE_LENGTH:=88}"

# Wrap a markdown list item to <= CHANGELOG_LINE_LENGTH columns.
#
# Uses greedy word wrapping with a two-space continuation indent, producing
# output byte-identical to prettier's `proseWrap: always` and accepted by
# markdownlint MD013. Words break only on existing whitespace; a single token
# longer than the limit (e.g. a URL or SHA) overflows onto its own line, which
# MD013 tolerates rather than being split.
#
# Usage: wrap_changelog_line "- **scope**: long description (abc1234)"
wrap_changelog_line() {
	local line="${1:-}"
	local width="${CHANGELOG_LINE_LENGTH:-88}"
	local indent="  "

	local flattened="${line//$'\n'/ }"
	local -a words=()
	read -ra words <<<"$flattened"

	local out="" current="" word
	for word in "${words[@]}"; do
		if [[ -z "$current" ]]; then
			current="$word"
		elif ((${#current} + 1 + ${#word} <= width)); then
			current+=" $word"
		else
			out+="${current}"$'\n'
			current="${indent}${word}"
		fi
	done

	printf '%s' "${out}${current}"
}

# Escape tag openers in prose. Skip Markdown escapes in pairs, preserve
# complete inline links with angle-bracketed destinations, and scan inside
# escaped HTML tags so nested angle brackets in quoted attributes are escaped
# too. Bare URLs containing placeholders still need code spans since GFM can
# absorb the backslash.
escape_changelog_html() {
	awk '
		{
			while (match($0, /\\<!--|\\[\\`<[]|`+|\[[^][`<]*\]\([[:space:]]*<[^<>]*>([[:space:]]+("[^"]*"|\047[^\047]*\047))?[[:space:]]*\)|<[!?]|<\/?[A-Za-z][A-Za-z0-9-]*([[:space:]]+("[^"]*"|\047[^\047]*\047|[^<>"\047])*)?\/?>/)) {
				printf "%s", substr($0, 1, RSTART - 1)
				token = substr($0, RSTART, RLENGTH)
				$0 = substr($0, RSTART + RLENGTH)
				if (token == "\\<!--") {
					# markdownlint reads even backslash-escaped comment directives.
					token = "&lt;!--"
				} else if (token == "<!" || token == "<?") {
					# Both punctuation marks can also start email autolinks.
					if ($0 !~ /^[^<>[:space:]@]*@[A-Za-z0-9.-]+>/)
						token = "&lt;" substr(token, 2)
				} else if (token ~ /^</) {
					printf "\\<"
					$0 = substr(token, 2) $0
					continue
				} else if (token ~ /^`/) {
					# Only a run of exactly the same length closes a code span.
					# An unmatched opener is literal and protects nothing.
					if (match($0, "[^`]" token "([^`]|$)")) {
						end = RSTART + length(token)
						token = token substr($0, 1, end)
						$0 = substr($0, end + 1)
					}
				}
				printf "%s", token
			}
			printf "%s", $0
		}
	' <<<"${1//$'\n'/ }"
}

# Format a single commit entry for changelog
# Usage: format_commit_entry "abc1234" "feat" "auth" "add login" "full"
format_commit_entry() {
	local sha="${1:-}"
	local type="${2:-}"
	local scope="${3:-}"
	local description="${4:-}"
	local format="${5:-full}"

	local short_sha="${sha:0:7}"
	local entry

	case "$format" in
	full)
		if [[ -n "$scope" ]]; then
			entry="- **${scope}**: ${description} (${short_sha})"
		else
			entry="- ${description} (${short_sha})"
		fi
		;;
	simple)
		entry="- ${description}"
		;;
	with-type)
		if [[ -n "$scope" ]]; then
			entry="- ${type}(${scope}): ${description}"
		else
			entry="- ${type}: ${description}"
		fi
		;;
	*)
		entry="- ${description} (${short_sha})"
		;;
	esac

	if [[ "$entry" == *'<'* ]]; then
		entry=$(escape_changelog_html "$entry")
	fi
	wrap_changelog_line "$entry"
}

# Generate changelog section from commits
# Usage: generate_changelog_section "Features" "feat_commits_data"
# Note: commits_data uses ASCII unit separator (0x1F) between fields
generate_changelog_section() {
	local title="${1:-}"
	local commits_data="${2:-}"
	local format="${3:-full}"

	[[ -z "$commits_data" ]] && return

	local has_content=false
	local output=""

	# Use unit separator (from analyze.sh) to safely handle | in descriptions
	while IFS=$'\x1F' read -r sha type scope description; do
		[[ -z "$sha" ]] && continue
		has_content=true
		output+="$(format_commit_entry "$sha" "$type" "$scope" "$description" "$format")"$'\n'
	done <<<"$commits_data"

	if $has_content; then
		echo "### ${title}"
		echo ""
		echo -n "$output"
		echo ""
	fi
}

# Generate full changelog between two refs
# Usage: generate_changelog "v1.0.0" "HEAD" "1.1.0"
generate_changelog() {
	local from_ref="${1:-}"
	local to_ref="${2:-HEAD}"
	local version="${3:-}"
	local format="${4:-full}"

	local date
	date=$(date +%Y-%m-%d)

	# Header
	if [[ -n "$version" ]]; then
		echo "## [${version}] - ${date}"
	else
		echo "## Unreleased"
	fi
	echo ""

	# Get commits grouped by type
	local commits_output
	commits_output=$(get_commits_by_type "$from_ref" "$to_ref") || return 1

	# Parse sections
	local current_section=""
	local breaking_commits=""
	local feat_commits=""
	local fix_commits=""
	local docs_commits=""
	local other_commits=""

	while IFS= read -r line; do
		case "$line" in
		"### BREAKING")
			current_section="breaking"
			;;
		"### FEATURES")
			current_section="features"
			;;
		"### FIXES")
			current_section="fixes"
			;;
		"### DOCS")
			current_section="docs"
			;;
		"### OTHER")
			current_section="other"
			;;
		*)
			[[ -z "$line" ]] && continue
			case "$current_section" in
			breaking) breaking_commits+="${line}"$'\n' ;;
			features) feat_commits+="${line}"$'\n' ;;
			fixes) fix_commits+="${line}"$'\n' ;;
			docs) docs_commits+="${line}"$'\n' ;;
			other) other_commits+="${line}"$'\n' ;;
			esac
			;;
		esac
	done <<<"$commits_output"

	local changed_commits=""
	changed_commits+="$breaking_commits"
	changed_commits+="$docs_commits"
	if [[ "$format" == "full" ]]; then
		changed_commits+="$other_commits"
	fi

	# Keep a Changelog standard section headings
	generate_changelog_section "Added" "$feat_commits" "$format"
	generate_changelog_section "Changed" "$changed_commits" "$format"
	generate_changelog_section "Fixed" "$fix_commits" "$format"
}

# Generate release notes (more concise than changelog)
# Usage: generate_release_notes "v1.0.0" "HEAD" "1.1.0"
generate_release_notes() {
	local from_ref="${1:-}"
	local to_ref="${2:-HEAD}"
	local version="${3:-}"

	# Counts - parse key=value output safely
	local counts
	counts=$(count_commits_by_type "$from_ref" "$to_ref") || return 1

	local breaking=0 features=0 fixes=0 docs=0 other=0
	while IFS='=' read -r key value; do
		case "$key" in
		breaking) breaking="$value" ;;
		features) features="$value" ;;
		fixes) fixes="$value" ;;
		docs) docs="$value" ;;
		other) other="$value" ;;
		esac
	done <<<"$counts"

	# Summary line
	local summary_parts=()
	((breaking > 0)) && summary_parts+=("${breaking} breaking change(s)")
	((features > 0)) && summary_parts+=("${features} feature(s)")
	((fixes > 0)) && summary_parts+=("${fixes} fix(es)")
	((docs > 0)) && summary_parts+=("${docs} documentation update(s)")

	if [[ ${#summary_parts[@]} -gt 0 ]]; then
		echo "This release includes: $(
			IFS=', '
			echo "${summary_parts[*]}"
		)"
		echo ""
	fi

	# Generate changelog content
	generate_changelog "$from_ref" "$to_ref" "$version" "simple"
}

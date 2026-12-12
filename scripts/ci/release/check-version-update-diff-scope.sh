#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Reject a version-update-hook diff that reaches outside the caller
# repository's ordinary files (#849).
#
# The diff is produced by caller code in an unprivileged job and applied by
# the privileged job, so it is untrusted input. This check runs in both: in
# the hook job as an early, readable failure for honest hooks; in the
# privileged job as the enforcement point (the hook job can rewrite anything
# in its own runner, including this script).
#
# Rejected paths (matched case-insensitively: macOS runners have
# case-insensitive filesystems, so `.GitHub/` lands in `.github/`):
#   - absolute paths and any `..` component (repository escape)
#   - .github/**            (workflows, composite actions, CODEOWNERS: a
#                            version PR never needs them and the App token
#                            may auto-merge the PR)
#   - .lgtm-ci-tooling/**   (the tooling checkout is not caller content)
#   - .git/**
# Rejected entries: symlinks (mode 120000) and gitlinks (160000), which
# would let the PR point at content outside the diff.
#
# Caller-declared limits (#1753), each applied only when its variable is
# non-empty; unset or empty keeps the check exactly as it was before #1753:
#   - HOOK_ALLOWED_PATHS: every touched path (both sides of a rename or copy,
#     deleted files included) must be one of these exact paths, compared
#     byte for byte; a directory or a different case does not match. The
#     rules above still apply to a listed path. A list needs both caps, and a
#     supplied list with no entry (only blank lines) is unreadable. With a
#     list, a touched path holding a control byte is refused (declared paths
#     never hold one).
#   - HOOK_MAX_DIFF_BYTES: the patch file may not be larger (checked before
#     the patch is parsed).
#   - HOOK_MAX_DIFF_FILES: the number of distinct touched paths may not be
#     larger; a rename counts its source and its destination.
#   - With either cap, a binary hunk (any line that starts with `GIT binary
#     patch` or `Binary files `, whatever follows) and a copy (`copy from`)
#     are refused before the patch is parsed: a binary literal is
#     compressed and a copy carries no bytes, so either lets a small patch
#     write far more than the byte cap. What is left (text hunks, renames,
#     deletions, mode changes) adds only the `+` lines the patch carries, so
#     the byte cap bounds what the hook adds. Minified bundles and source
#     maps are text.
# A cap that is not an integer in range (1..16777216 bytes, 1..500 files) is
# unreadable and fails the check.
#
# Environment variables:
#   DIFF_PATH           - Path to the unified diff (may be empty)
#   HOOK_ALLOWED_PATHS  - Optional; exact repository-relative paths, one per line
#   HOOK_MAX_DIFF_BYTES - Optional; byte cap on the patch
#   HOOK_MAX_DIFF_FILES - Optional; cap on the number of touched paths
#
# Exit: 0 when the diff is empty or in scope; 1 otherwise.

set -euo pipefail

# shellcheck source=../lib/annotation.sh
source "$(dirname "${BASH_SOURCE[0]}")/../lib/annotation.sh"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LIB_DIR="$SCRIPT_DIR/../lib"

# shellcheck source=../lib/log.sh
source "$LIB_DIR/log.sh"

: "${DIFF_PATH:?DIFF_PATH is required}"

if [[ ! -f "$DIFF_PATH" ]]; then
	log_error "diff not found: ${DIFF_PATH}"
	exit 1
fi

# A set cap must be a plain integer within its hard maximum; anything else
# is unreadable, never "no limit".
read_cap() {
	local name="$1" value="$2" max="$3"
	if [[ ! "$value" =~ ^[1-9][0-9]{0,7}$ ]] || ((value > max)); then
		github_annotation --title "$name unreadable" error "'${value}' is not an integer from 1 to ${max}; refusing to apply" >&2
		exit 1
	fi
}
max_bytes="${HOOK_MAX_DIFF_BYTES:-}"
max_files="${HOOK_MAX_DIFF_FILES:-}"
[[ -z "$max_bytes" ]] || read_cap hook-max-diff-bytes "$max_bytes" 16777216
[[ -z "$max_files" ]] || read_cap hook-max-diff-files "$max_files" 500

# The path list is keyed on whether it was supplied, not on how many entries
# it parses to: a supplied list that declares nothing is unreadable, never
# "no list" (fix round 1).
list_supplied=false
declare -A allowed=()
if [[ -n "${HOOK_ALLOWED_PATHS:-}" ]]; then
	list_supplied=true
	while IFS= read -r entry; do
		[[ -n "$entry" ]] && allowed["$entry"]=1
	done <<<"$HOOK_ALLOWED_PATHS"
	if ((${#allowed[@]} == 0)); then
		github_annotation "::error title=hook-allowed-paths unreadable::the list is supplied but has no entries; refusing to apply" >&2
		exit 1
	fi
	if [[ -z "$max_bytes" || -z "$max_files" ]]; then
		github_annotation "::error title=hook caps unreadable::a path list needs hook-max-diff-bytes and hook-max-diff-files; refusing to apply" >&2
		exit 1
	fi
fi

if [[ ! -s "$DIFF_PATH" ]]; then
	log_info "version-update diff is empty; nothing to check"
	exit 0
fi

if [[ -n "$max_bytes" ]]; then
	size="$(wc -c <"$DIFF_PATH" | tr -d ' ')"
	if ((size > max_bytes)); then
		github_annotation "::error title=version-update diff too large::${size} bytes, over hook-max-diff-bytes (${max_bytes}); refusing to apply" >&2
		exit 1
	fi
fi
# A prefix match: git also accepts the marker with trailing bytes (space,
# tab, carriage return), so an exact-line match could be stepped around.
if [[ -n "$max_bytes$max_files" ]] &&
	grep -Eq '^(GIT binary patch|Binary files )' "$DIFF_PATH"; then
	github_annotation "::error title=version-update diff refused::binary hunks are not accepted with the hook caps: their written size is not bounded by the patch size" >&2
	exit 1
fi
if [[ -n "$max_bytes$max_files" ]] && grep -q '^copy from ' "$DIFF_PATH"; then
	github_annotation "::error title=version-update diff refused::copies are not accepted with the hook caps: a copy writes a whole file the patch does not carry" >&2
	exit 1
fi

# Collect every path the diff touches. `--numstat -z` emits raw (unquoted)
# names; a rename contributes both the old and the new path. git refuses to
# parse a malformed patch here, which is also a rejection.
numstat="$(mktemp)"
trap 'rm -f "$numstat"' EXIT
if ! git apply --numstat -z -- "$DIFF_PATH" >"$numstat"; then
	log_error "git could not parse ${DIFF_PATH}; refusing to apply"
	exit 1
fi

paths=()
while IFS= read -r -d '' field; do
	# numstat -z records are "added<TAB>deleted<TAB>path\0" or, for renames,
	# "added<TAB>deleted<TAB>\0old\0new\0". Strip the counts and keep names.
	if [[ "$field" == *$'\t'* ]]; then
		field="${field#*$'\t'}"
		field="${field#*$'\t'}"
	fi
	[[ -n "$field" ]] && paths+=("$field")
done <"$numstat"

# Decode one of git's C-quoted path names: `\"...\"` with `\\`, `\"`, the
# C escapes a b f n r t v, and `\ooo` octal bytes (core.quotePath), into the
# global `decoded`. No command substitution: it would drop a decoded newline
# (fix round 1), so "out\nside.txt" would be checked as "outside.txt" while
# the real name is the one applied.
decoded=""
decode_c_quoted() {
	local quoted="$1" out="" i ch next byte
	quoted="${quoted#\"}"
	quoted="${quoted%\"}"
	for ((i = 0; i < ${#quoted}; i++)); do
		ch="${quoted:i:1}"
		if [[ "$ch" != "\\" ]]; then
			out+="$ch"
			continue
		fi
		next="${quoted:i+1:1}"
		case "$next" in
		[0-7])
			# Three octal digits, one raw byte (UTF-8 sequences arrive as
			# consecutive escapes and reassemble byte by byte). Only \001 to
			# \377 with exactly three digits: a bash variable cannot hold the
			# NUL of \000, so "CHANGELOG\000.md" would be checked as
			# "CHANGELOG.md" while git cuts the name at the NUL and moves
			# "CHANGELOG". git never writes \000 or a short or out-of-range
			# escape, so refusing them affects no legitimate diff, for any
			# caller.
			if [[ ! "${quoted:i+1:3}" =~ ^[0-3][0-7][0-7]$ || "${quoted:i+1:3}" == 000 ]]; then
				log_error "unreadable path: escape \\${quoted:i+1:3} in quoted path ${1}"
				return 1
			fi
			# shellcheck disable=SC2059 # the escape is the format on purpose
			printf -v byte "\\${quoted:i+1:3}"
			out+="$byte"
			i=$((i + 3))
			;;
		a | b | f | n | r | t | v)
			# shellcheck disable=SC2059
			printf -v byte "\\${next}"
			out+="$byte"
			i=$((i + 1))
			;;
		"\\" | '"')
			out+="$next"
			i=$((i + 1))
			;;
		*)
			log_error "unknown escape \\${next} in quoted path ${1}"
			return 1
			;;
		esac
	done
	decoded="$out"
}

# `--numstat` prints only the destination of a rename/copy, so the source
# is read from the headers: it is a touched path too (moving a workflow
# file out of .github/workflows/ deletes it there). git C-quotes names with
# unusual bytes; decode them so the comparison sees the real path.
while IFS= read -r source; do
	source="${source#rename from }"
	source="${source#copy from }"
	if [[ "$source" == \"* ]]; then
		decode_c_quoted "$source" || exit 1
		source="$decoded"
	fi
	[[ -n "$source" ]] && paths+=("$source")
done < <(grep -E '^(rename|copy) from ' "$DIFF_PATH" || true)

if [[ "${#paths[@]}" -eq 0 ]]; then
	log_error "could not list the paths touched by ${DIFF_PATH}"
	exit 1
fi

declare -A distinct=()
for path in "${paths[@]}"; do
	distinct["$path"]=1
done
if [[ -n "$max_files" ]] && ((${#distinct[@]} > max_files)); then
	github_annotation "::error title=version-update diff too large::${#distinct[@]} files, over hook-max-diff-files (${max_files}); refusing to apply" >&2
	exit 1
fi

# True when the path holds an ASCII control byte.
has_control_byte() {
	local LC_ALL=C
	[[ "$1" =~ [$'\001'-$'\037'$'\177'] ]]
}

violations=0
if [[ "$list_supplied" == true ]]; then
	for path in "${paths[@]}"; do
		if has_control_byte "$path"; then
			github_annotation "::error title=version-update-script out of scope::$(printf '%q' "$path") - a path with a control character is never in hook-allowed-paths" >&2
			violations=$((violations + 1))
		elif [[ -z "${allowed["$path"]:-}" ]]; then
			github_annotation "::error title=version-update-script out of scope::$path - not in hook-allowed-paths" >&2
			violations=$((violations + 1))
		fi
	done
fi

shopt -s nocasematch
for path in "${paths[@]}"; do
	reason=""
	case "$path" in
	/*) reason="absolute path" ;;
	.. | ../* | */.. | */../*) reason="escapes the repository" ;;
	.github | .github/*) reason=".github/ is out of scope for a version-update hook" ;;
	.lgtm-ci-tooling | .lgtm-ci-tooling/*) reason="lgtm-ci tooling checkout is not caller content" ;;
	.git | .git/*) reason="git metadata" ;;
	esac
	if [[ -n "$reason" ]]; then
		github_annotation "::error title=version-update-script out of scope::$path - $reason" >&2
		violations=$((violations + 1))
	fi
done
shopt -u nocasematch

# Symlinks and submodule pointers are entries, not content; refuse them.
while IFS= read -r mode_line; do
	github_annotation "::error title=version-update-script out of scope::$mode_line - symlinks and gitlinks are not allowed in a version-update diff" >&2
	violations=$((violations + 1))
done < <(grep -E '^(new file mode|new mode|old mode|index [0-9a-f.]+ ) ?(120000|160000)$' "$DIFF_PATH" || true)

if [[ "$violations" -gt 0 ]]; then
	log_error "version-update-script diff touches ${violations} out-of-scope path(s); refusing to apply"
	exit 1
fi

log_info "version-update diff in scope (${#paths[@]} path(s))"

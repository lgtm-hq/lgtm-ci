#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Validate GitHub Actions SHA pinning with Renovate version comments
#
# Environment variables:
#   INPUT_ENFORCE              - Fail when a pin is wrong or could not be checked (true/false)
#   INPUT_ALLOW_TAG_EXCEPTIONS - Comma-separated action names allowed to use tag refs
#   INPUT_SCAN_PATHS           - Space-separated paths to scan for workflow files
#   INPUT_VERIFY_TAGS          - Verify Renovate version comments match pinned SHAs
#   INPUT_AUDIT_TRANSITIVE     - Warn on mutable tag refs in nested composite actions
#   GH_TOKEN                   - GitHub token consumed by gh for API resolution
#                                (required when INPUT_VERIFY_TAGS or
#                                INPUT_AUDIT_TRANSITIVE is true)
#
# Every place becomes one finding. report_action_pins.py counts them, writes the log, the
# page and the outputs, and decides (#2240). Exit codes: 0 and 1 after a scan, 2 when the
# check is set up wrong or could not read what it has to check.

set -euo pipefail

: "${INPUT_ENFORCE=true}"
: "${INPUT_ALLOW_TAG_EXCEPTIONS:=}"
: "${INPUT_SCAN_PATHS:=.github/workflows .github/actions}"
: "${INPUT_VERIFY_TAGS=false}"
: "${INPUT_AUDIT_TRANSITIVE=false}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE:-$0}")" && pwd)"
# shellcheck source=../lib/actions.sh
source "$SCRIPT_DIR/../lib/actions.sh"

# End a check that is not able to judge; what it has not seen must not look right.
stop() {
	log_error "$1"
	exit 2
}

# A misspelled switch must not turn a check off without a word.
for switch in INPUT_ENFORCE INPUT_VERIFY_TAGS INPUT_AUDIT_TRANSITIVE; do
	if [[ "${!switch}" != true && "${!switch}" != false ]]; then
		stop "${switch} must be true or false, not '${!switch}'"
	fi
done
export INPUT_ENFORCE INPUT_VERIFY_TAGS

readonly VERSION_COMMENT_PATTERN='#[[:space:]]*(v[0-9]+(\.[0-9]+)*([-.][a-zA-Z0-9.]+)*)'
readonly LGTM_CI_REPOSITORY_PATTERN='repository:[[:space:]]*['\''"]?lgtm-hq/lgtm-ci['\''"]?'
readonly LGTM_CI_REPO_SLUG='lgtm-hq/lgtm-ci'

# =============================================================================
# Parse allowed tag exceptions (exact action names)
# =============================================================================
TAG_EXCEPTIONS=()
if [[ -n "$INPUT_ALLOW_TAG_EXCEPTIONS" ]]; then
	IFS=',' read -ra TAG_EXCEPTIONS <<<"$INPUT_ALLOW_TAG_EXCEPTIONS"
fi

for i in "${!TAG_EXCEPTIONS[@]}"; do
	TAG_EXCEPTIONS[i]="$(echo "${TAG_EXCEPTIONS[i]}" | sed 's/^[[:space:]]*//;s/[[:space:]]*$//')"
done

# =============================================================================
# Validation helpers
# =============================================================================
is_valid_sha() {
	local ref="$1"
	[[ "$ref" =~ ^[0-9a-fA-F]{40}$ ]]
}

readonly LGTM_CI_HARDEN_RUNNER_ACTION='lgtm-hq/lgtm-ci/.github/actions/harden-runner'
readonly LGTM_CI_HARDEN_RUNNER_COMMENT_PATTERN='# lgtm-ci harden-runner'

has_renovate_version_comment() {
	local line="$1"
	[[ "$line" =~ $VERSION_COMMENT_PATTERN ]]
}

has_lgtm_ci_harden_runner_pin_comment() {
	local line="$1"
	[[ "$line" =~ $LGTM_CI_HARDEN_RUNNER_COMMENT_PATTERN ]]
}

has_acceptable_pin_comment() {
	local action_name="$1"
	local line="$2"

	if has_renovate_version_comment "$line"; then
		return 0
	fi

	if [[ "$action_name" == "$LGTM_CI_HARDEN_RUNNER_ACTION" ]] &&
		has_lgtm_ci_harden_runner_pin_comment "$line"; then
		return 0
	fi

	return 1
}

is_tag_exception() {
	local action_name="$1"
	local exception

	if [[ ${#TAG_EXCEPTIONS[@]} -eq 0 ]]; then
		return 1
	fi

	for exception in "${TAG_EXCEPTIONS[@]}"; do
		if [[ -z "$exception" ]]; then
			continue
		fi
		if [[ "$action_name" == "$exception" ]]; then
			return 0
		fi
	done
	return 1
}

contains_template_expression() {
	local value="$1"
	# shellcheck disable=SC2016
	[[ "$value" == *'${{'* ]]
}

extract_literal_ref() {
	local line="$1"
	local key="$2"
	local value=""
	local field_pattern="^[[:space:]]*${key}:[[:space:]]*(.*)$"

	if [[ ! "$line" =~ $field_pattern ]]; then
		return 1
	fi

	value="${BASH_REMATCH[1]}"
	value="${value%%#*}"
	value="${value%"${value##*[![:space:]]}"}"
	value="${value#\"}"
	value="${value%\"}"
	value="${value#\'}"
	value="${value%\'}"

	if contains_template_expression "$value"; then
		return 1
	fi

	if ! is_valid_sha "$value"; then
		return 1
	fi

	printf '%s' "$value"
}

normalize_sha() {
	local sha="$1"
	printf '%s' "$sha" | tr '[:upper:]' '[:lower:]'
}

parse_action_repo() {
	local action_name="$1" org repo subpath="" remainder
	org="${action_name%%/*}"
	remainder="${action_name#*/}"
	repo="${remainder%%/*}"
	[[ "$remainder" != */* ]] || subpath="${remainder#*/}"
	printf '%s %s %s' "$org" "$repo" "$subpath"
}

cache_get() {
	local key="$1" i
	for i in "${!TAG_SHA_CACHE_KEYS[@]}"; do
		if [[ "${TAG_SHA_CACHE_KEYS[i]}" == "$key" ]]; then
			printf '%s' "${TAG_SHA_CACHE_VALUES[i]}"
			return 0
		fi
	done
	return 1
}

cache_set() {
	TAG_SHA_CACHE_KEYS+=("$1")
	TAG_SHA_CACHE_VALUES+=("$2")
}

# =============================================================================
# Scan workflow files
# =============================================================================
TAG_SHA_CACHE_KEYS=()
TAG_SHA_CACHE_VALUES=()

# SHA|TAG|ACTION for each version comment, and its place at the same index; SHA||ACTION for
# each manifest. A place can hold any character, so it is never part of a question.
PIN_VERIFY_QUEUE=()
PIN_PLACES=()
TRANSITIVE_AUDIT_QUEUE=()
# The findings that are not about a queued version.
others=0
work_folder="$(mktemp -d)"
trap 'rm -rf -- "$work_folder"' EXIT
: >"$work_folder/findings"

# Record what was found at one place (report/pins.py).
# Usage: found <kind> <where> <pin> <version> <said>
found() {
	[[ "$1" != local && "$1" != audit ]] || others=$((others + 1))
	printf '%s\0' "$@" >>"$work_folder/findings"
}

record_offender() {
	found local "$1:$2" "$3" "" "$4"
}

queue_pin_verification() {
	local file="$1"
	local line_number="$2"
	local action_name="$3"
	local pinned_sha="$4"
	local line="$5"

	# The last version of a line counts.
	[[ "$line" =~ .*$VERSION_COMMENT_PATTERN ]] || stop "could not read the version in ${file}:${line_number}"
	PIN_VERIFY_QUEUE+=("${pinned_sha}|${BASH_REMATCH[1]}|${action_name}")
	PIN_PLACES+=("${file}:${line_number}")
}

queue_transitive_audit() {
	local action_name="$1"
	local pinned_sha="$2"
	local entry="${pinned_sha}||${action_name}"

	[[ " ${TRANSITIVE_AUDIT_QUEUE[*]-} " != *" ${entry} "* ]] || return 0
	TRANSITIVE_AUDIT_QUEUE+=("$entry")
}

# Fill the cache with the answers for both queues, asked with few requests (#2231): a
# commit, the file with a manifest, or "!CODE SENTENCE" when there is none (#2240). Whatever
# has no entry then was not answered either. A lookup that did not end well has no answers at
# all, and its errors are not shown: they can quote anything.
look_up_queues() {
	local key value
	printf '%s\n' "$@" >"$work_folder/questions"
	if ! python3 -I "$SCRIPT_DIR/../lib/action_lookup.py" "$work_folder" \
		<"$work_folder/questions" >"$work_folder/answers" 2>/dev/null; then
		log_warn "The lookup of the actions ended early"
		return
	fi
	while IFS=$'\t' read -r key value; do
		[[ "$key" != note ]] || log_info "$value"
		cache_set "$key" "$value"
	done <"$work_folder/answers"
}

# Set REPLY to the answer for a key: a commit, or the file with a manifest. Without one
# return 1, with the reason in REPLY and its code in CODE.
# Usage: answer_for <commit|manifest> <key>
answer_for() {
	REPLY="$(cache_get "$2")" || REPLY=""
	case "$1:$REPLY" in
	commit:*) ! is_valid_sha "$REPLY" || return 0 ;;
	"manifest:$work_folder"/[0-9]*) return 0 ;;
	esac
	[[ "$REPLY" == "!"*" "* ]] || REPLY="!lookup it was not looked up; see the lines above"
	CODE="${REPLY%% *}"
	REPLY="${REPLY#* }"
	return 1
}

verify_queued_pins() {
	local i action_name pinned_sha tag org repo _subpath kind

	for i in "${!PIN_VERIFY_QUEUE[@]}"; do
		IFS='|' read -r pinned_sha tag action_name <<<"${PIN_VERIFY_QUEUE[i]}"
		read -r org repo _subpath <<<"$(parse_action_repo "$action_name")"

		if ! answer_for commit "${org}/${repo}@${tag}"; then
			kind=open
			[[ "$CODE" != "!outside" ]] || kind=outside
		elif [[ "$(normalize_sha "$pinned_sha")" == "$REPLY" ]]; then
			kind=match
		else
			kind=wrong
		fi
		found "$kind" "${PIN_PLACES[i]}" "${action_name}@${pinned_sha}" "$tag" "$REPLY"
	done
}

is_reusable_workflow_ref() {
	local subpath="$1"

	[[ "$subpath" == *".github/workflows/"* ]] ||
		[[ "$subpath" == *.yml ]] ||
		[[ "$subpath" == *.yaml ]]
}

# Set REPLY to the action of a `uses:` line, or return 1 when there is none to judge.
#
# `$/` self-repository refs are pinned by construction: GitHub resolves them
# to the repository and SHA of the file that contains them (#1075). A `$/`
# value carrying an `@ref` or a `..` segment is not that form and falls
# through to the normal checks.
uses_ref() {
	[[ "$1" =~ ^[[:space:]]*-?[[:space:]]*uses:[[:space:]]*(.*)$ ]] || return 1
	REPLY="${BASH_REMATCH[1]%%#*}"
	REPLY="${REPLY%"${REPLY##*[![:space:]]}"}"
	REPLY="${REPLY#[\"\']}"
	REPLY="${REPLY%[\"\']}"
	[[ -n "$REPLY" && "$REPLY" != ./* && "$REPLY" != docker://* ]] || return 1
	[[ "$REPLY" != '$/'* || "$REPLY" == *@* || "$REPLY" == *..* ]] || return 1
	! contains_template_expression "$REPLY"
}

audit_nested_uses_line() {
	local parent_action="$1"
	local nested_line="$2"
	local action_ref action_name version_ref

	uses_ref "$nested_line" || return 0
	action_ref="$REPLY"

	if [[ "$action_ref" != *@* ]]; then
		found audit "" "$parent_action" "" "nested ${action_ref} (no version specified)"
		return 0
	fi

	action_name="${action_ref%@*}"
	version_ref="${action_ref##*@}"

	if is_valid_sha "$version_ref"; then
		return 0
	fi

	if is_tag_exception "$action_name"; then
		return 0
	fi

	found audit "" "$parent_action" "" "nested ${action_ref} uses mutable tag ref (upstream tag deletion risk)"
}

audit_transitive_dependencies() {
	local entry action_name pinned_sha org repo subpath action_yaml line_number line

	for entry in "${TRANSITIVE_AUDIT_QUEUE[@]}"; do
		IFS='|' read -r pinned_sha _ action_name <<<"$entry"
		read -r org repo subpath <<<"$(parse_action_repo "$action_name")"

		if is_reusable_workflow_ref "$subpath"; then
			continue
		fi

		if ! answer_for manifest "${org}/${repo}@${pinned_sha}:${subpath}"; then
			found audit "" "${action_name}@${pinned_sha}" "" \
				"could not fetch composite action manifest for transitive audit: ${REPLY}"
			continue
		fi
		action_yaml="$(<"$REPLY")"

		if ! grep -qE 'using:[[:space:]]*("composite"|'\''composite'\''|composite)' <<<"$action_yaml"; then
			continue
		fi

		line_number=0
		while IFS= read -r line || [[ -n "$line" ]]; do
			line_number=$((line_number + 1))
			audit_nested_uses_line "${action_name}@${pinned_sha}" "$line"
		done <<<"$action_yaml"
	done
}

log_info "Scanning for action pinning policy violations..."
log_info "Scan paths: $INPUT_SCAN_PATHS"
if [[ ${#TAG_EXCEPTIONS[@]} -gt 0 ]]; then
	log_info "Tag pin exceptions: ${TAG_EXCEPTIONS[*]}"
fi

yaml_files=()
# The real paths, with // around each: no real path holds that.
seen=""
read -ra scan_paths <<<"$INPUT_SCAN_PATHS"
for scan_path in "${scan_paths[@]}"; do
	if [[ ! -d "$scan_path" ]]; then
		log_warn "Scan path does not exist: $scan_path"
		continue
	fi
	find "$scan_path" -type f \( -name "*.yml" -o -name "*.yaml" \) -print0 >"$work_folder/files" 2>/dev/null ||
		stop "could not list every file in ${scan_path}"
	while IFS= read -r -d '' file; do
		# A folder that is named twice, or lies in another one, is read once. The x keeps
		# a line break at the end of a name.
		place="$(CDPATH='' cd -- "${file%/*}" && pwd -P && printf x)" || stop "could not open a folder in ${scan_path}"
		place="//${place%$'\n'x}/${file##*/}//"
		[[ "$seen" != *"$place"* ]] || continue
		seen+="$place"
		yaml_files+=("$file")
	done <"$work_folder/files"
done

log_info "Found ${#yaml_files[@]} workflow file(s) to scan"

scan_uses_line() {
	local file="$1" line_number="$2" line="$3"
	REPLY_TOOLING_REPO=""
	uses_ref "$line" || return 0
	local action_ref="$REPLY" action_name version_ref
	if [[ "$action_ref" != *@* ]]; then
		record_offender "$file" "$line_number" "$action_ref" "no version specified"
		return 0
	fi
	action_name="${action_ref%@*}"
	version_ref="${action_ref##*@}"
	if [[ "$action_name" == */*/.github/* ]]; then
		local _org="${action_name%%/*}" _rem="${action_name#*/}"
		REPLY_TOOLING_REPO="${_org}/${_rem%%/*}"
	fi
	if is_valid_sha "$version_ref"; then
		if ! has_acceptable_pin_comment "$action_name" "$line"; then
			local hint="# vX.Y.Z"
			[[ "$action_name" != "$LGTM_CI_HARDEN_RUNNER_ACTION" ]] || hint="# vX.Y.Z\" or \"# lgtm-ci harden-runner"
			record_offender "$file" "$line_number" \
				"$action_ref" "SHA pin missing version comment; add \"${hint}\""
		else
			if [[ "$INPUT_VERIFY_TAGS" == "true" ]] && has_renovate_version_comment "$line"; then
				queue_pin_verification "$file" "$line_number" "$action_name" "$version_ref" "$line"
			fi
			[[ "$INPUT_AUDIT_TRANSITIVE" != "true" ]] || queue_transitive_audit "$action_name" "$version_ref"
		fi
		return 0
	fi
	if is_tag_exception "$action_name"; then return 0; fi
	record_offender "$file" "$line_number" \
		"$action_ref" "tag pin not allowed; pin to SHA with \"# vX.Y.Z\" comment"
}

scan_literal_sha_field() {
	local file="$1" line_number="$2" line="$3" field_name="$4" target_repo="${5:-$LGTM_CI_REPO_SLUG}" sha_ref
	sha_ref="$(extract_literal_ref "$line" "$field_name")" || return 0
	if has_renovate_version_comment "$line"; then
		[[ "$INPUT_VERIFY_TAGS" != "true" ]] || queue_pin_verification "$file" "$line_number" "$target_repo" "$sha_ref" "$line"
		return 0
	fi
	record_offender "$file" "$line_number" \
		"${field_name}: ${sha_ref}" "SHA pin missing Renovate version comment; add \"# vX.Y.Z\""
}

flush_tooling_refs() {
	local file="$1" target_repo="${2:-$LGTM_CI_REPO_SLUG}" entry
	for entry in ${PENDING_TOOLING_REFS[@]+"${PENDING_TOOLING_REFS[@]}"}; do
		scan_literal_sha_field "$file" "${entry%%|*}" "${entry#*|}" "tooling-ref" "$target_repo"
	done
	PENDING_TOOLING_REFS=()
}

scan_file() {
	local file="$1" line_number=0 in_lgtm_ci_checkout=false tooling_repo="" REPLY_TOOLING_REPO="" in_jobs=false job_indent=""
	local -a PENDING_TOOLING_REFS=()
	# shellcheck disable=SC2094
	while IFS= read -r line || [[ -n "$line" ]]; do
		line_number=$((line_number + 1))
		local _reset=0
		if [[ "$line" =~ ^jobs:[[:space:]]*$ ]]; then
			in_jobs=true job_indent="" _reset=1
		elif [[ "$line" =~ ^[a-zA-Z_][a-zA-Z0-9_-]*: ]]; then
			in_jobs=false job_indent="" _reset=1
		elif [[ "$in_jobs" == true && "$line" =~ ^([[:space:]]+)[a-zA-Z_][a-zA-Z0-9_-]*:[[:space:]]*($|[[:space:]]*#) && (-z "$job_indent" || "${BASH_REMATCH[1]}" == "$job_indent") ]]; then
			job_indent="${BASH_REMATCH[1]}" _reset=1
		elif [[ "$line" =~ ^[[:space:]]*-[[:space:]]+[a-zA-Z_][a-zA-Z0-9_-]*:[[:space:]]* ]]; then
			_reset=1
		fi
		if ((_reset)); then
			flush_tooling_refs "$file" "$tooling_repo"
			in_lgtm_ci_checkout=false tooling_repo=""
		fi
		[[ ! "$line" =~ $LGTM_CI_REPOSITORY_PATTERN ]] || in_lgtm_ci_checkout=true
		scan_uses_line "$file" "$line_number" "$line"
		[[ -z "$REPLY_TOOLING_REPO" ]] || tooling_repo="$REPLY_TOOLING_REPO"
		! extract_literal_ref "$line" "tooling-ref" >/dev/null || PENDING_TOOLING_REFS+=("${line_number}|${line}")
		[[ "$in_lgtm_ci_checkout" != true ]] || scan_literal_sha_field "$file" "$line_number" "$line" "ref" "$LGTM_CI_REPO_SLUG"
	done <"$file"
	flush_tooling_refs "$file" "$tooling_repo"
}

for file in ${yaml_files[@]+"${yaml_files[@]}"}; do
	scan_file "$file"
done

if ((${#PIN_VERIFY_QUEUE[@]} + ${#TRANSITIVE_AUDIT_QUEUE[@]} > 0)); then
	look_up_queues ${PIN_VERIFY_QUEUE[@]+"${PIN_VERIFY_QUEUE[@]}"} ${TRANSITIVE_AUDIT_QUEUE[@]+"${TRANSITIVE_AUDIT_QUEUE[@]}"}
fi

if [[ "$INPUT_VERIFY_TAGS" == "true" && ${#PIN_VERIFY_QUEUE[@]} -gt 0 ]]; then
	log_info "Verifying ${#PIN_VERIFY_QUEUE[@]} Renovate version comment(s) against pinned SHAs..."
	verify_queued_pins
fi

if [[ "$INPUT_AUDIT_TRANSITIVE" == "true" && ${#TRANSITIVE_AUDIT_QUEUE[@]} -gt 0 ]]; then
	log_info "Auditing transitive action references in ${#TRANSITIVE_AUDIT_QUEUE[@]} composite action(s)..."
	audit_transitive_dependencies
fi

python3 -I "$SCRIPT_DIR/report_action_pins.py" "$work_folder/findings" "${#yaml_files[@]}" "${#PIN_VERIFY_QUEUE[@]}" "$others"

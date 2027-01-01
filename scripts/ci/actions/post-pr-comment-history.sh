#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Compose a post-pr-comment body that keeps earlier runs in a
# collapsible "Previous runs" archive under the latest result (#1346)
#
# Pure: no network. The existing comment body (empty when there is none) is
# read on stdin, the composed body is written to stdout.
#
# Environment variables:
#   NEW_BODY_FILE   - File holding the new result body (required)
#   MARKER_TAG      - Marker line that opens the comment (required)
#   HISTORY_LIMIT   - Earlier runs kept (default 3; 0 = unlimited within the cap;
#                     at most nine digits)
#   HISTORY_SUMMARY - Optional one-line text shown on this run's archived entry
#   HISTORY_ENTRIES - "preview" keeps of each earlier run one line made from its
#                     entry sentinel alone, nothing it wrote (default full; #2241)
#   HISTORY_FIELDS  - Optional comment-fields stamp (#1677): base64 that
#                     comment_fields.py wrote; the archived entry of this run
#                     shows its fields compactly
#   LGTM_CI_HISTORY_NOW - Timestamp to stamp (default: current time, ISO 8601 UTC)
#   HEAD_SHA        - Commit the result is for
#   RUN_ID          - Workflow run id (the ordering and replacement key)
#   RUN_ATTEMPT     - Workflow run attempt
#   RUN_NUMBER      - Workflow run number (display only)
#   RUN_URL         - URL of this run (…/actions/runs/<RUN_ID>); links for
#                     archived runs are derived from it
#   HISTORY_MAX_BYTES - Byte budget for the whole body (default 60000), never
#                     above GitHub's limit of 262,144 bytes (#1705)
#   HISTORY_LATEST_ONLY - "true" writes the marker, stamp and latest result
#                     alone: no archive and no size note (the poster's last
#                     step before it replaces a result, #1705)
#
# Every size here is in bytes, whatever the caller's locale (LC_ALL=C below).
# A body over 65,536 bytes is also measured as the poster sends it: jq
# replaces invalid UTF-8 with U+FFFD, which can make it longer than its bytes,
# so archive entries are trimmed against that size too.
#
# Layout of a composed body (only the lgtm-ci:history:* sentinels are parsed):
#
#   <marker>
#   <!-- lgtm-ci:history:latest sha=… run=… attempt=… number=… at=…[ summary=…][ fields=…] -->
#   <latest body>
#
#   ---
#
#   <details><summary>🕘 Previous runs (<count>)</summary>
#
#   <!-- lgtm-ci:history:start -->
#   <!-- lgtm-ci:history:entry sha=… run=… attempt=… number=… at=… -->
#   <details><summary>Run #… · <sha> · <at> · <link>[ · <fields>][ · <summary>]</summary>
#   …
#   </details>
#   <!-- lgtm-ci:history:end -->
#
#   > ✂️ <k> older runs not listed (size limit)
#
#   </details>
#
# The optional summary= field of the latest stamp carries HISTORY_SUMMARY
# (base64) so the entry rendered when that result is archived can show it.
# The optional fields= field carries HISTORY_FIELDS the same way; the entry
# line is rendered from it by comment_fields.py, which sanitises it again.
# Both are base64, so a caller's text can never become a stamp or sentinel.

set -euo pipefail

# shellcheck source=../lib/annotation.sh
source "$(dirname "${BASH_SOURCE[0]}")/../lib/annotation.sh"

# This runs on macOS's bash 3.2 too (#2241): no mapfile, associative array or
# negative index, and an array that can be empty is expanded as ${a[@]+"${a[@]}"},
# which set -u calls unbound there otherwise.
# Byte semantics for every length below; multibyte text passes through as bytes.
export LC_ALL=C
# Bash 5.2 expands & in ${var//pattern/replacement} to the match; the HTML
# escaping below needs a literal &.
shopt -u patsub_replacement 2>/dev/null || true
# A test on a whole body uses `case` or its length, never [[ ]] (#1726): a
# shell trace prints the operands of [[ ]] unquoted, so a body with newlines
# spills over many trace lines, which a coverage run copies into its log.

: "${NEW_BODY_FILE:?NEW_BODY_FILE is required}"
: "${MARKER_TAG:?MARKER_TAG is required}"
HISTORY_LIMIT="${HISTORY_LIMIT:-3}"
HISTORY_SUMMARY="${HISTORY_SUMMARY:-}"
HISTORY_FIELDS="${HISTORY_FIELDS:-}"
[[ "$HISTORY_FIELDS" =~ ^[A-Za-z0-9+/=]*$ && ${#HISTORY_FIELDS} -le 4096 ]] || HISTORY_FIELDS=""
LGTM_CI_HISTORY_MAX_BYTES="${LGTM_CI_HISTORY_MAX_BYTES=${HISTORY_MAX_BYTES:-60000}}"
# GitHub's limit on a comment body: 262,144 bytes of UTF-8 (#1705). The budget
# never goes above it, whatever HISTORY_MAX_BYTES says.
COMMENT_MAX_BYTES=262144
# The poster sends a body up to this size as a gh field, whose decoded size
# stays under the limit even for invalid UTF-8; a larger one is jq-encoded.
COMMENT_FIELD_MAX_BYTES=65536
HISTORY_LATEST_ONLY="${HISTORY_LATEST_ONLY:-false}"
HEAD_SHA="${HEAD_SHA:-unknown}"
RUN_ID="${RUN_ID:-0}"
RUN_ATTEMPT="${RUN_ATTEMPT:-1}"
RUN_NUMBER="${RUN_NUMBER:-0}"
RUN_URL="${RUN_URL:-}"

for pair in "HISTORY_LIMIT=$HISTORY_LIMIT" "HISTORY_MAX_BYTES=$LGTM_CI_HISTORY_MAX_BYTES" \
	"RUN_ID=$RUN_ID" "RUN_ATTEMPT=$RUN_ATTEMPT" "RUN_NUMBER=$RUN_NUMBER"; do
	if [[ ! "${pair#*=}" =~ ^[0-9]+$ || "$pair" =~ ^HISTORY_LIMIT=.{10} ]]; then
		github_annotation "::error::post-pr-comment-history: ${pair%%=*} must be a non-negative integer${BASH_REMATCH[0]:+ of at most nine digits}, got '${pair#*=}'" >&2
		exit 1
	fi
done
# Compared as text first, so no value can overflow the arithmetic.
LGTM_CI_HISTORY_MAX_BYTES="${LGTM_CI_HISTORY_MAX_BYTES#"${LGTM_CI_HISTORY_MAX_BYTES%%[!0]*}"}"
LGTM_CI_HISTORY_MAX_BYTES="${LGTM_CI_HISTORY_MAX_BYTES:-0}"
if ((${#LGTM_CI_HISTORY_MAX_BYTES} > ${#COMMENT_MAX_BYTES})) || ((LGTM_CI_HISTORY_MAX_BYTES > COMMENT_MAX_BYTES)); then
	LGTM_CI_HISTORY_MAX_BYTES=$COMMENT_MAX_BYTES
fi
if [[ "$HISTORY_LATEST_ONLY" != "true" && "$HISTORY_LATEST_ONLY" != "false" ]]; then
	github_annotation "::error::post-pr-comment-history: HISTORY_LATEST_ONLY must be true or false, got '${HISTORY_LATEST_ONLY}'" >&2
	exit 1
fi
if [[ ! -f "$NEW_BODY_FILE" ]]; then
	github_annotation "::error::post-pr-comment-history: NEW_BODY_FILE not found: ${NEW_BODY_FILE}" >&2
	exit 1
fi
# Sentinel fields are space-delimited; a value with whitespace would not parse back.
[[ -n "$HEAD_SHA" && "$HEAD_SHA" =~ ^[^[:space:]]+$ ]] || HEAD_SHA="unknown"
LGTM_CI_HISTORY_NOW="${LGTM_CI_HISTORY_NOW:-$(date -u +%Y-%m-%dT%H:%M:%SZ)}"
[[ "$LGTM_CI_HISTORY_NOW" =~ ^[^[:space:]]+$ ]] || LGTM_CI_HISTORY_NOW="unknown"

SENTINEL="<!-- lgtm-ci:history"
START_LINE="${SENTINEL}:start -->"
END_LINE="${SENTINEL}:end -->"
# The run metadata is fixed; the optional key=value tokens after it
# (summary=, fields=) are read one by one, so a malformed or unknown token is
# dropped on its own and never costs the run its identity (#1677).
LATEST_RE='^<!-- lgtm-ci:history:latest sha=([^ ]+) run=([0-9]+) attempt=([0-9]+) number=([0-9]+) at=([^ ]+)(( [a-z]+=[^ ]*)*) -->$'
# Largest fields= value read back; comment_fields_history.py writes at most 1,024.
FIELDS_READ_MAX=4096
ENTRY_RE='^<!-- lgtm-ci:history:entry sha=([^ ]+) run=([0-9]+) attempt=([0-9]+) number=([0-9]+) at=([^ ]+) -->$'
ARCHIVE_RE='^<details><summary>🕘 Previous runs \([0-9]+\)</summary>$'

# Break every <!-- lgtm-ci: occurrence in a body (#1674): the namespace is
# reserved for the marker line and the sentinels this script writes, so a body
# can neither forge archive structure nor carry another publisher's marker.
# Line endings go first: CRLF and a lone CR both become LF (how GitHub renders
# them), exactly as the parser below reads the existing comment, so a CR can
# neither hide the namespace here nor become structure on the next run.
neutralise() {
	local text="${1//$'\r\n'/$'\n'}"
	text="${text//$'\r'/$'\n'}"
	printf '%s' "${text//"<!-- lgtm-ci:"/< !-- lgtm-ci:}"
}

# An archived block as parsed: keep its own entry sentinel (first line) and
# neutralise the rest, so a raw marker an older release archived does not
# survive re-composing. Clean blocks come out byte for byte.
neutralise_block() {
	local block="$1"
	case "$block" in
	*$'\n'*) printf '%s\n%s' "${block%%$'\n'*}" "$(neutralise "${block#*$'\n'}")" ;;
	*) printf '%s' "$block" ;;
	esac
}

# Strip trailing newlines and blank lines.
trim_trailing() {
	local text="$1" low=0 high mid
	# Text that does not end in whitespace is returned at once.
	if ((${#text} == 0)) || [[ "${text: -1}" == [![:space:]] ]]; then
		printf '%s' "$text"
		return
	fi
	# Otherwise the cut is found by halving: the shortest prefix whose rest
	# is all whitespace. (${text%"${text##*[![:space:]]}"}, which gives the
	# same result, rescans the text for each candidate and takes minutes on
	# a long whitespace run.)
	high=${#text}
	while ((low < high)); do
		mid=$(((low + high) / 2))
		case "${text:mid}" in
		*[![:space:]]*) low=$((mid + 1)) ;;
		*) high=$mid ;;
		esac
	done
	printf '%s' "${text:0:low}"
}

drop_last_line() {
	case "$1" in
	*$'\n'*) printf '%s' "${1%$'\n'*}" ;;
	esac
}

html_escape() {
	local text="$1"
	text="${text//&/&amp;}"
	text="${text//</&lt;}"
	text="${text//>/&gt;}"
	printf '%s' "$text"
}

# One display line, at most 200 characters (counted by jq, so multibyte
# characters are not split).
clean_summary() {
	jq -Rrs 'gsub("[\r\n\t]+"; " ") | gsub("^ +| +$"; "") | .[0:200]' <<<"$1"
}

encode_summary() {
	[[ -n "$1" ]] || return 0
	jq -Rsj '@base64' < <(printf '%s' "$1")
}

decode_summary() {
	[[ -n "$1" ]] || return 0
	jq -Rsj '@base64d' < <(printf '%s' "$1") 2>/dev/null || true
}

stamp_line() { # sha run attempt number at summary_b64 [fields_b64]
	local line="${SENTINEL}:latest sha=$1 run=$2 attempt=$3 number=$4 at=$5"
	[[ -n "$6" ]] && line+=" summary=$6"
	[[ -n "${7:-}" ]] && line+=" fields=$7"
	printf '%s -->' "$line"
}

# The compact fields line of an archived run, from its fields= stamp; empty
# when there is none or it does not decode.
fields_line() {
	[[ -n "$1" ]] || return 0
	# shellcheck source=../lib/github/comment_fields.sh
	source "$(dirname "${BASH_SOURCE[0]}")/../lib/github/comment_fields.sh"
	FIELDS_STAMP_B64="$1" comment_fields history --env FIELDS_STAMP_B64 2>/dev/null || true
}

RUNS_BASE=""
if [[ -n "$RUN_URL" ]]; then
	RUNS_BASE="${RUN_URL%/"$RUN_ID"}"
	RUNS_BASE="${RUNS_BASE%/}"
fi

# Render one archived entry: sentinel line, then a <details> block.
render_entry() { # sha run attempt number at summary body [fields_b64]
	local sha="$1" run="$2" attempt="$3" number="$4" at="$5" summary="$6" body="$7"
	local fields="${8:-}" title fields_text
	if [[ "$run" == "0" ]]; then
		title="earlier run (unstamped)"
	else
		title="Run #${number} · ${sha:0:7} · ${at}"
		# A step that knew neither number nor commit says neither.
		[[ "$number $sha" != "0 unknown" ]] || title="Run · ${at}"
		if [[ -n "$RUNS_BASE" ]]; then
			title+=" · <a href=\"${RUNS_BASE}/${run}/attempts/${attempt}\">workflow run</a>"
		fi
		if ((10#$attempt > 1)); then
			title+=" · attempt ${attempt}"
		fi
		# Sanitised by comment_fields.py (html mode: no raw <, no live
		# mention, reference or link), so it is not HTML-escaped again.
		fields_text="$(fields_line "$fields")"
		if [[ -n "$fields_text" ]]; then
			title+=" · ${fields_text}"
		fi
		if [[ -n "$summary" ]]; then
			title+=" · $(html_escape "$summary")"
		fi
	fi
	printf '%s:entry sha=%s run=%s attempt=%s number=%s at=%s -->\n' \
		"$SENTINEL" "$sha" "$run" "$attempt" "$number" "$at"
	printf '<details><summary>%s</summary>\n\n%s\n\n</details>' \
		"$title" "$(trim_trailing "$(neutralise "$body")")"
}

# -----------------------------------------------------------------------------
# Incoming result
# -----------------------------------------------------------------------------
new_body="$(cat "$NEW_BODY_FILE")"
new_body="$(trim_trailing "$(neutralise "$new_body")")"
new_summary="$(clean_summary "$HISTORY_SUMMARY")"
RUN_ID=$((10#$RUN_ID))
RUN_ATTEMPT=$((10#$RUN_ATTEMPT))
RUN_NUMBER=$((10#$RUN_NUMBER))

# -----------------------------------------------------------------------------
# Parse the existing comment
# -----------------------------------------------------------------------------
existing="$(
	cat
	printf x
)"
existing="${existing%x}"
existing="${existing//$'\r\n'/$'\n'}"
existing="${existing//$'\r'/$'\n'}"

# Archive entries: parallel arrays indexed by insertion order. Entries added
# by this run are inserted first so they win ties on replacement.
E_RUN=()
E_ATTEMPT=()
E_BLOCK=()

add_entry() { # run attempt block
	E_RUN+=("$1")
	E_ATTEMPT+=("$2")
	E_BLOCK+=("$3")
}

has_latest=false
L_SHA="" L_RUN=0 L_ATTEMPT=0 L_NUMBER=0 L_AT="" L_SUMMARY_B64="" L_FIELDS_B64="" L_BODY=""
unstamped_body=""
parsed_blocks=()
parsed_runs=()
parsed_attempts=()

# Whether the existing comment has any text: what trim_trailing leaves of it
# is not empty exactly when it holds a byte that is not whitespace.
existing_has_text=false
case "$existing" in
*[![:space:]]*) existing_has_text=true ;;
esac
if [[ "$existing_has_text" == "true" ]]; then
	lines=()
	while IFS= read -r line; do
		lines+=("$line")
	done <<<"$existing"
	i=0
	n=${#lines[@]}
	if [[ "${lines[0]}" == "$MARKER_TAG" ]]; then
		i=1
	fi
	if ((i < n)) && [[ "${lines[i]}" =~ $LATEST_RE ]]; then
		has_latest=true
		L_SHA="${BASH_REMATCH[1]}"
		L_RUN=$((10#${BASH_REMATCH[2]}))
		L_ATTEMPT=$((10#${BASH_REMATCH[3]}))
		L_NUMBER=$((10#${BASH_REMATCH[4]}))
		L_AT="${BASH_REMATCH[5]}"
		read -r -a stamp_tokens <<<"${BASH_REMATCH[6]:-}"
		for token in ${stamp_tokens[@]+"${stamp_tokens[@]}"}; do
			case "$token" in
			summary=*) L_SUMMARY_B64="${token#summary=}" ;;
			fields=*) L_FIELDS_B64="${token#fields=}" ;;
			esac
		done
		[[ "$L_SUMMARY_B64" =~ ^[A-Za-z0-9+/=]+$ ]] || L_SUMMARY_B64=""
		if [[ ! "$L_FIELDS_B64" =~ ^[A-Za-z0-9+/=]+$ ]] || ((${#L_FIELDS_B64} > FIELDS_READ_MAX)); then
			L_FIELDS_B64=""
		fi
		i=$((i + 1))
		latest_lines=()
		while ((i < n)) && [[ "${lines[i]}" != "$START_LINE" ]]; do
			latest_lines+=("${lines[i]}")
			i=$((i + 1))
		done
		if ((${#latest_lines[@]} > 0)); then
			L_BODY="$(printf '%s\n' "${latest_lines[@]}")"
		fi
		L_BODY="$(trim_trailing "$L_BODY")"
		if ((i < n)); then
			# Drop the archive wrapper the composer wrote before the start
			# sentinel: the <details> opener, blank lines, ---.
			if [[ "${L_BODY##*$'\n'}" =~ $ARCHIVE_RE ]]; then
				L_BODY="$(trim_trailing "$(drop_last_line "$L_BODY")")"
				if [[ "${L_BODY##*$'\n'}" == "---" ]]; then
					L_BODY="$(trim_trailing "$(drop_last_line "$L_BODY")")"
				fi
			fi
			i=$((i + 1))
			current=-1
			while ((i < n)) && [[ "${lines[i]}" != "$END_LINE" ]]; do
				if [[ "${lines[i]}" =~ $ENTRY_RE ]]; then
					current=${#parsed_blocks[@]}
					parsed_runs+=("$((10#${BASH_REMATCH[2]}))")
					parsed_attempts+=("$((10#${BASH_REMATCH[3]}))")
					parsed_blocks+=("${lines[i]}")
				elif ((current >= 0)); then
					parsed_blocks[current]+=$'\n'"${lines[i]}"
				fi
				i=$((i + 1))
			done
		fi
	else
		# Posted before history was enabled: archive the whole body once.
		unstamped_body="$(printf '%s\n' "${lines[@]:i}")"
	fi
fi

# -----------------------------------------------------------------------------
# Decide the latest result and what gets archived
# -----------------------------------------------------------------------------
new_summary_b64="$(encode_summary "$new_summary")"
OUT_STAMP=""
OUT_BODY=""
OUT_RUN=0

promote_incoming() {
	OUT_STAMP="$(stamp_line "$HEAD_SHA" "$RUN_ID" "$RUN_ATTEMPT" "$RUN_NUMBER" "$LGTM_CI_HISTORY_NOW" \
		"$new_summary_b64" "$HISTORY_FIELDS")"
	OUT_BODY="$new_body"
	OUT_RUN=$RUN_ID
}

if [[ "$has_latest" == "true" ]]; then
	if ((L_RUN > RUN_ID)); then
		# An older run finished last: keep the newer latest, archive this one.
		OUT_STAMP="$(stamp_line "$L_SHA" "$L_RUN" "$L_ATTEMPT" "$L_NUMBER" "$L_AT" \
			"$L_SUMMARY_B64" "$L_FIELDS_B64")"
		OUT_BODY="$(neutralise "$L_BODY")"
		OUT_RUN=$L_RUN
		add_entry "$RUN_ID" "$RUN_ATTEMPT" "$(render_entry "$HEAD_SHA" "$RUN_ID" "$RUN_ATTEMPT" \
			"$RUN_NUMBER" "$LGTM_CI_HISTORY_NOW" "$new_summary" "$new_body" "$HISTORY_FIELDS")"
	elif ((L_RUN == RUN_ID && L_ATTEMPT > RUN_ATTEMPT)); then
		# A stale attempt of the run already shown: nothing to add.
		OUT_STAMP="$(stamp_line "$L_SHA" "$L_RUN" "$L_ATTEMPT" "$L_NUMBER" "$L_AT" \
			"$L_SUMMARY_B64" "$L_FIELDS_B64")"
		OUT_BODY="$(neutralise "$L_BODY")"
		OUT_RUN=$L_RUN
	else
		promote_incoming
		if ((L_RUN != RUN_ID)); then
			add_entry "$L_RUN" "$L_ATTEMPT" "$(render_entry "$L_SHA" "$L_RUN" "$L_ATTEMPT" \
				"$L_NUMBER" "$L_AT" "$(decode_summary "$L_SUMMARY_B64")" "$L_BODY" \
				"$L_FIELDS_B64")"
		fi
	fi
else
	promote_incoming
	case "$unstamped_body" in
	*[![:space:]]*) add_entry 0 0 "$(render_entry unknown 0 0 0 unknown "" "$unstamped_body")" ;;
	esac
fi

for idx in ${parsed_blocks[@]+"${!parsed_blocks[@]}"}; do
	add_entry "${parsed_runs[idx]}" "${parsed_attempts[idx]}" \
		"$(trim_trailing "$(neutralise_block "${parsed_blocks[idx]}")")"
done

# -----------------------------------------------------------------------------
# Replace by run id, order by run id descending (run=0 last), apply the limit
# -----------------------------------------------------------------------------
# The latest section already shows its own run. Another run keeps its highest
# attempt, which comes first; every unstamped body (run=0) stays.
ordered=()
last=-1
while IFS=$'\t' read -r run _attempt idx; do
	if ((run == 0 || (run != OUT_RUN && run != last))); then
		ordered+=("$idx")
	fi
	last=$run
done < <(
	for idx in ${E_RUN[@]+"${!E_RUN[@]}"}; do
		printf '%s\t%s\t%s\n' "${E_RUN[idx]}" "${E_ATTEMPT[idx]}" "$idx"
	done | sort -t $'\t' -k1,1nr -k2,2nr -k3,3n
)

if ((10#$HISTORY_LIMIT > 0 && ${#ordered[@]} > 10#$HISTORY_LIMIT)); then
	ordered=("${ordered[@]:0:10#$HISTORY_LIMIT}")
fi
# Of an earlier preview only the numbers of its sentinel, in letters that are no
# Markdown. What it wrote is HTML, and a list item would read that as Markdown.
if [[ "${HISTORY_ENTRIES:-full}" == "preview" ]]; then
	for idx in ${E_BLOCK[@]+"${!E_BLOCK[@]}"}; do
		E_BLOCK[idx]="$(sed -nE -e p -e 's/^.* sha=([0-9A-Za-z]{1,7})[^ ]* .* number=([0-9]+) at=([0-9A-Za-z:-]+) -->$/- Run \2 · \1 · \3 · preview/' -e 's/^- Run 0 .*/- Earlier run · preview/' -e '/^- /p' <<<"${E_BLOCK[idx]%%$'\n'*}")"
	done
fi

# -----------------------------------------------------------------------------
# Compose under the byte budget
# -----------------------------------------------------------------------------
compose() { # dropped_count entry_index...
	local dropped="$1"
	shift
	local out="${MARKER_TAG}"$'\n'"${OUT_STAMP}"$'\n'"${OUT_BODY}"
	if (($# == 0 && dropped == 0)); then
		printf '%s' "$out"
		return
	fi
	out+=$'\n\n---\n\n'"<details><summary>🕘 Previous runs ($#)</summary>"$'\n\n'"${START_LINE}"
	local idx
	for idx in "$@"; do
		out+=$'\n'"${E_BLOCK[idx]}"$'\n'
	done
	out+=$'\n'"${END_LINE}"$'\n'
	if ((dropped > 0)); then
		out+=$'\n'"> ✂️ ${dropped} older runs not listed (size limit)"$'\n'
	fi
	out+=$'\n</details>'
	printf '%s' "$out"
}

if [[ "$HISTORY_LATEST_ONLY" == "true" ]]; then
	printf '%s\n' "$(compose 0)"
	exit 0
fi

MEASURE_FILE="$(mktemp)"
trap 'rm -f "$MEASURE_FILE"' EXIT

# Whether TEXT is within GitHub's limit as the poster sends it (#1705): its
# bytes are, and when it goes jq-encoded (over COMMENT_FIELD_MAX_BYTES) its
# encoded body is too. A size that cannot be measured does not fit.
within_limit() {
	local text="$1" encoded
	((${#text} <= COMMENT_MAX_BYTES)) || return 1
	((${#text} > COMMENT_FIELD_MAX_BYTES)) || return 0
	printf '%s' "$text" >"$MEASURE_FILE" || return 1
	encoded="$(jq -nj --rawfile body "$MEASURE_FILE" '$body | utf8bytelength' 2>/dev/null)" || return 1
	[[ "$encoded" =~ ^[0-9]+$ ]] && ((encoded <= COMMENT_MAX_BYTES))
}

# Whether TEXT fits the archive budget and GitHub's limit.
fits() {
	((${#1} <= LGTM_CI_HISTORY_MAX_BYTES)) && within_limit "$1"
}

# The bytes jq's encoding adds to TEXT (invalid UTF-8 grows into U+FFFD);
# nothing when it cannot be measured.
# Usage: encoding_growth TEXT
encoding_growth() {
	local encoded
	printf '%s' "$1" >"$MEASURE_FILE" || return 1
	encoded="$(jq -nj --rawfile body "$MEASURE_FILE" '$body | utf8bytelength' 2>/dev/null)" || return 1
	[[ "$encoded" =~ ^[0-9]+$ ]] || return 1
	printf '%s' "$((encoded - ${#1}))"
}

# Candidates are sized from the lengths of their parts, so the loop below
# does not rebuild the whole body (the latest result included) for each
# archive entry. Each part's encoding growth is measured once, when a
# candidate is large enough to be sent encoded. Those growths only estimate
# the whole: jq's replacement of malformed UTF-8 depends on where the bytes
# fall in its read buffer, so a part measured alone can grow a few bytes more
# or less than inside the body. An estimate that is too low is caught by the
# measurement of the composed body below; one that is too high could drop an
# entry that fits, so a rejection is final only when it is exact (decided on
# raw sizes, or with no growth in any part) and is otherwise confirmed by one
# measurement of the whole candidate (see the loop).
BASE_BYTES=$((${#MARKER_TAG} + 1 + ${#OUT_STAMP} + 1 + ${#OUT_BODY}))
BASE_GROWTH=""
declare -a E_GROWTH=()

# Usage: compose_size DROPPED ENTRY_INDEX...; sets COMPOSE_SIZE to the bytes
# `compose DROPPED ENTRY_INDEX...` writes.
compose_size() {
	local dropped="$1" frame idx
	shift
	COMPOSE_SIZE=$BASE_BYTES
	if (($# == 0 && dropped == 0)); then
		return 0
	fi
	frame=$'\n\n---\n\n'"<details><summary>🕘 Previous runs ($#)</summary>"$'\n\n'"${START_LINE}"$'\n'"${END_LINE}"$'\n'
	if ((dropped > 0)); then
		frame+=$'\n'"> ✂️ ${dropped} older runs not listed (size limit)"$'\n'
	fi
	frame+=$'\n</details>'
	COMPOSE_SIZE=$((COMPOSE_SIZE + ${#frame}))
	for idx in "$@"; do
		COMPOSE_SIZE=$((COMPOSE_SIZE + 2 + ${#E_BLOCK[idx]}))
	done
}

# Whether `compose DROPPED ENTRY_INDEX...` fits, from compose_size and each
# part's encoding growth. Sets CANDIDATE_EXACT to false when a rejection
# rests on an estimate (a part grows when encoded, or a growth cannot be
# measured), so the caller can confirm it on the whole candidate.
# Usage: candidate_fits DROPPED ENTRY_INDEX...
candidate_fits() {
	local growth idx
	CANDIDATE_EXACT=true
	compose_size "$@"
	((COMPOSE_SIZE <= LGTM_CI_HISTORY_MAX_BYTES && COMPOSE_SIZE <= COMMENT_MAX_BYTES)) || return 1
	((COMPOSE_SIZE > COMMENT_FIELD_MAX_BYTES)) || return 0
	if [[ -z "$BASE_GROWTH" ]]; then
		BASE_GROWTH="$(encoding_growth "${MARKER_TAG}"$'\n'"${OUT_STAMP}"$'\n'"${OUT_BODY}")" || {
			CANDIDATE_EXACT=false
			return 1
		}
	fi
	growth=$BASE_GROWTH
	((BASE_GROWTH == 0)) || CANDIDATE_EXACT=false
	shift
	for idx in "$@"; do
		if [[ -z "${E_GROWTH[idx]:-}" ]]; then
			E_GROWTH[idx]="$(encoding_growth "${E_BLOCK[idx]}")" || {
				CANDIDATE_EXACT=false
				return 1
			}
		fi
		((E_GROWTH[idx] == 0)) || CANDIDATE_EXACT=false
		growth=$((growth + E_GROWTH[idx]))
	done
	((COMPOSE_SIZE + growth <= COMMENT_MAX_BYTES))
}

# Keep a contiguous newest-first prefix: the first entry that does not fit
# is dropped with every older one, so the note counts exactly the oldest tail.
kept=()
dropped=0
for idx in ${ordered[@]+"${ordered[@]}"}; do
	if ((dropped == 0)); then
		# An estimate's rejection is confirmed on the whole candidate. The
		# first rejection ends the search, so this measures at most once.
		if candidate_fits 0 ${kept[@]+"${kept[@]}"} "$idx" ||
			{ [[ "$CANDIDATE_EXACT" != "true" ]] && fits "$(compose 0 ${kept[@]+"${kept[@]}"} "$idx")"; }; then
			kept+=("$idx")
			continue
		fi
	fi
	dropped=$((dropped + 1))
done

body="$(compose "$dropped" ${kept[@]+"${kept[@]}"})"
# The note and count can grow the body after the last fit check.
while ((${#kept[@]} > 0)) && ! fits "$body"; do
	unset "kept[${#kept[@]}-1]"
	dropped=$((dropped + 1))
	body="$(compose "$dropped" ${kept[@]+"${kept[@]}"})"
done

# With no entry kept, the archive is only the size note. When the body is
# still over GitHub's limit, the archive goes entirely (#1705): the poster
# replaces a body over the limit, and a result must never be replaced for
# the note's sake. Under the limit nothing changes.
if ((${#kept[@]} == 0 && dropped > 0)) && ! within_limit "$body"; then
	body="$(compose 0)"
	echo "post-pr-comment: the earlier runs do not fit beside this result and are left out" >&2
fi

printf '%s\n' "$body"

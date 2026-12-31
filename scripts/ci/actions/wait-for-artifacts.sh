#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Collect the artifacts of this run that hold results: wait until they are
#          listed, say which there are, and download each by its id (#803, #2123).
#
# A name is no proof of one artifact: GitHub takes a second upload with a name that
# is there, and "actions/download-artifact" then takes one of the two without a word.
# Its ids do not rise with time either. So nothing is chosen here. RESULTS_LIST gets
# every artifact that fits, and of a name that is there twice none is downloaded.
#
# GitHub's artifact listing is eventually consistent: a matrix leg whose upload
# reported success can be missing from the run's artifact list for tens of
# seconds afterwards, and an artifact that *is* listed can still 404 on
# download for several minutes. A one-shot download then fails the aggregate with
# "Expected N matrix summaries, found N-1" on a run whose legs all passed.
#
# This script polls the listing until it shows at least EXPECTED_COUNT names that
# fit, or the wait budget expires. The retry is deliberately narrow:
#
#   - retried:     listing under-counts; a list that changes while its pages are read,
#                  or after the download; a name that is there twice after a re-run,
#                  because a result that was just replaced can still be listed; HTTP
#                  404 on a concrete artifact id during download; a listing or
#                  download that answers a transient server error (HTTP 500, 502, 503
#                  or 504, #1606), or whose connection breaks (called HTTP 000, #1562)
#   - not retried: a timed-out call; any other listing/download error (401, 403,
#                  other 4xx, anything unrecognised); integrity failures (digest
#                  mismatch, bad or unsafe zip)
#
# One clock covers listing and all downloads. Only a listed download that
# answers 404 may retry past 90 seconds (#1995). A 404 and a 5xx on the
# same artifact still share one backoff schedule.
#
# Nothing is judged here: the report and the required check read the list and the
# downloaded set, and what is missing or there twice makes them red (#1058). After an
# error this script goes on with the other artifacts, so their jobs keep their rows,
# and exits 1 at the end.
#
# Usage:
#   wait-for-artifacts.sh EXPECTED_COUNT PATTERN
#
#   EXPECTED_COUNT  Positive integer: names that must fit. Empty: any number, or that
#                   of the matrix.
#   PATTERN         A caller's own glob, with *, ?, [abc], {a,b} and, at its end,
#                   !(a|b), such as "python-results-*" (#1091). Any other syntax is
#                   refused: the download action would read it in another way. Or, with MATRIX_KEY or LITERAL, a
#                   name: each * in it is a value of the matrix, and everything else
#                   is what it is, also a bracket.
#
# Environment:
#   GITHUB_REPOSITORY   (required) owner/repo
#   GITHUB_RUN_ID       (required) run whose artifacts are listed
#   GH_TOKEN            (required) token with actions:read
#   DOWNLOAD_DIR        (optional) When set, download every matched artifact
#                       and extract it to DOWNLOAD_DIR/<artifact-name>/, the
#                       layout actions/download-artifact uses with
#                       merge-multiple: false. When unset, only the listing is
#                       awaited.
#   RESULTS_LIST        (optional) File that gets what fits as JSON: an array with
#                       the id and the name of each artifact. It is not written when
#                       the listing failed.
#   MATRIX_JSON         (optional) The matrix: {"include":[{KEY: value}, ...]}, or an
#                       array of values for each key
#   MATRIX_KEY          (optional) Its keys, with commas between them, one for each *
#                       of PATTERN. Only these exact names are taken, and a permanent
#                       under-count names the missing ones.
#   LITERAL             (optional) true: PATTERN is a name, also without a matrix
#   MISSING_LEVEL       (optional) error (default) or warning: how to say that names are
#                       missing. The job that failed and left none has its own error,
#                       and the external canary retries a run only by that one.
#   WAIT_BUDGET_SECONDS (optional) Total retry window (default and maximum:
#                       300). Listing and server errors stop at 90 seconds
#                       or the supplied limit, whichever comes first.
#   BACKOFF_SCHEDULE    (optional) Space-separated sleep seconds between polls;
#                       the last value repeats (default: "2 4 8 16 30").
#   GH_CMD_TIMEOUT      (optional) Wall-clock bound in seconds on each `gh`
#                       call (default: 30), so a stalled fetch cannot burn the
#                       job budget (#743 / #749 / #776).
#   TIMEOUT_BIN         (optional) `timeout` binary (GNU coreutils, or the BSD
#                       one newer macOS releases ship); auto-resolved
#                       from `timeout` then `gtimeout` when unset, and with
#                       neither on PATH the calls are bounded by a perl
#                       watchdog with the same semantics (lib/bounded-run.sh).
#   GITHUB_OUTPUT       (optional) Receives `polls`, `artifact-count` and
#                       `elapsed-seconds` when set.

set -euo pipefail

# shellcheck source=../lib/annotation.sh
source "$(dirname "${BASH_SOURCE[0]}")/../lib/annotation.sh"

EXPECTED_COUNT="${1?usage: wait-for-artifacts.sh EXPECTED_COUNT PATTERN}"
PATTERN="${2:?usage: wait-for-artifacts.sh EXPECTED_COUNT PATTERN}"

: "${GITHUB_REPOSITORY:?GITHUB_REPOSITORY is required}"
: "${GITHUB_RUN_ID:?GITHUB_RUN_ID is required}"
: "${GH_TOKEN:?GH_TOKEN is required}"
: "${DOWNLOAD_DIR:=}"
: "${MATRIX_JSON:=}"
: "${MATRIX_KEY:=}"
: "${RESULTS_LIST:=}"
: "${LITERAL:=false}"
: "${MISSING_LEVEL:=error}"
: "${GITHUB_RUN_ATTEMPT:=1}"
: "${WAIT_BUDGET_SECONDS:=300}"
: "${BACKOFF_SCHEDULE:=2 4 8 16 30}"
: "${GH_CMD_TIMEOUT:=30}"

if [[ -n "$EXPECTED_COUNT" && ! "$EXPECTED_COUNT" =~ ^(0|[1-9][0-9]*)$ ]]; then
	github_annotation "::error::EXPECTED_COUNT must be a whole number or empty (got '${EXPECTED_COUNT}')"
	exit 1
fi
if [[ "$MISSING_LEVEL" != error && "$MISSING_LEVEL" != warning ]]; then
	github_annotation "::error::MISSING_LEVEL must be error or warning (got '${MISSING_LEVEL}')"
	exit 1
fi
if [[ ! "$WAIT_BUDGET_SECONDS" =~ ^(0|[1-9][0-9]*)$ ]]; then
	github_annotation "::error::WAIT_BUDGET_SECONDS must be a non-negative integer without leading zeros (got '${WAIT_BUDGET_SECONDS}')"
	exit 1
fi
# Check the length first so an oversized input cannot overflow arithmetic.
if ((${#WAIT_BUDGET_SECONDS} > 3 || WAIT_BUDGET_SECONDS > 300)); then
	github_annotation "::notice::WAIT_BUDGET_SECONDS is limited to 300 so the aggregate job can finish (got '${WAIT_BUDGET_SECONDS}'); listing and server errors stop at 90"
	WAIT_BUDGET_SECONDS=300
fi
short_budget=$WAIT_BUDGET_SECONDS
if ((short_budget > 90)); then
	short_budget=90
fi
if [[ ! "$GH_CMD_TIMEOUT" =~ ^[1-9][0-9]*$ ]]; then
	github_annotation "::error::GH_CMD_TIMEOUT must be a positive integer (got '${GH_CMD_TIMEOUT}')"
	exit 1
fi
read -r -a BACKOFF <<<"${BACKOFF_SCHEDULE:-}"
if [[ ${#BACKOFF[@]} -eq 0 ]]; then
	echo "::error::BACKOFF_SCHEDULE must list at least one delay"
	exit 1
fi
for delay in "${BACKOFF[@]}"; do
	if [[ ! "$delay" =~ ^[1-9][0-9]*$ ]]; then
		github_annotation "::error::BACKOFF_SCHEDULE entries must be positive integers (got '${delay}')"
		exit 1
	fi
done

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE:-$0}")" && pwd)"
# shellcheck source=../lib/bounded-run.sh
source "$SCRIPT_DIR/../lib/bounded-run.sh"

# Every `gh` call runs under a hard bound; a missing one would silently
# restore unbounded calls, so fail loudly instead (#743). Auto-resolved because
# `runner-image` is a caller input: ubuntu ships `timeout`, a macOS host with
# Homebrew coreutils `gtimeout`, and the hosted macOS images neither, where
# the bound is lib/bounded-run.sh's perl watchdog (#1729).
bounded_run_resolve || exit 1

# shellcheck source=../lib/actions.sh
source "$SCRIPT_DIR/../lib/actions.sh"
# shellcheck source=../lib/github/host.sh
source "$SCRIPT_DIR/../lib/github/host.sh"
if [[ "$BOUNDED_RUN_MODE" == perl ]]; then
	log_info "No coreutils timeout on PATH; gh calls are bounded by the perl watchdog in lib/bounded-run.sh"
fi

readonly ARTIFACTS_ENDPOINT="repos/${GITHUB_REPOSITORY}/actions/runs/${GITHUB_RUN_ID}/artifacts"

# Scratch space for captured stderr and in-flight archives; removed on every
# exit path so an aborted download cannot leave zips behind.
WORK_DIR="$(mktemp -d "${TMPDIR:-/tmp}/wait-for-artifacts.XXXXXX")"
trap 'rm -rf "$WORK_DIR"' EXIT
STDERR_FILE="${WORK_DIR}/stderr"
: >"$STDERR_FILE"

# SIGTERM first, then SIGKILL for a `gh` that ignores it, so a wedged request
# can never outlive the bound. Exit 124 or 137 means the bound fired.
gh_bounded() {
	bounded_run "$GH_CMD_TIMEOUT" 10 gh "$@" </dev/null
}

# The exact names, one per line, when PATTERN is a name: each * is the value of one
# matrix key, in the order of MATRIX_KEY. A matrix that does not parse, or a key that
# it does not have, is a mistake of the workflow: fail rather than take fewer names.
expected_names() {
	if [[ -z "$MATRIX_KEY" ]]; then
		[[ "$PATTERN" != *"*"* ]] || {
			echo "PATTERN '${PATTERN}' is a name, but it has a '*' and no MATRIX_KEY" >&2
			return 1
		}
		printf '%s\n' "$PATTERN"
		return
	fi
	[[ -n "$MATRIX_JSON" ]] || return 0
	jq -r --arg keys "$MATRIX_KEY" --arg pattern "$PATTERN" '
		def wrong(why): error("MATRIX_JSON, MATRIX_KEY and PATTERN: " + why);
		. as $matrix
		| ($keys | split(",") | map(gsub("^\\s+|\\s+$"; ""))) as $keys
		| ($pattern | split("*")) as $parts
		| if ($parts | length) != ($keys | length) + 1 then wrong("one * for each key") else . end
		| (if type != "object" then wrong("the matrix is no object")
			elif has("include") then .include
			else reduce $keys[] as $key ([{}];
				[.[] as $row | ($matrix[$key] // wrong("no key " + $key))[] as $value
				| $row + {($key): $value}])
			end)
		| if type != "array" or any(type != "object") then wrong("include must list objects") else .[] end
		| . as $row
		| [$keys[] | $row[.] // wrong("a job without " + .) | tostring] as $values
		| reduce range($values | length) as $at ($parts[0]; . + $values[$at] + $parts[$at + 1])
	' <<<"$MATRIX_JSON"
}

# PATTERN as a regular expression. Fails on everything beyond the few forms that are
# translated here, such as {1..3} or a "!" in front: the download action knows more.
as_regex() {
	local plain='[^][{}()|$\\,]' rest="$PATTERN" dots='(?!\.)'
	local list="\\{(($plain)*(,($plain)*)+)\\}"
	while [[ "$rest" =~ $list ]]; do # a list in a list: from the inside out
		rest="${rest/"${BASH_REMATCH[0]}"/x}"
	done
	local known="^($plain|\\[[!^]?[A-Za-z0-9._-]+\\])*(!\\([A-Za-z0-9._|*-]+\\))?\$"
	[[ "$PATTERN" != [#!]* && "$rest" =~ $known ]] || return 1
	# A name with a dot in front has to be asked for by one.
	[[ ! "$PATTERN" =~ (^|[{,])\. ]] || dots=""
	jq -rn --arg dots "$dots" --arg pattern "$PATTERN" '"^" + $dots + ($pattern
		| gsub("(?<c>[.+^])"; "\\" + .c) | gsub("\\[(!|\\\\\\^)"; "[^")
		| gsub("\\*"; ".*") | gsub("\\?"; ".") | sub("!\\((?<no>.*)\\)$"; "(?!(?:" + .no + ")$).*")
		| gsub("\\{"; "(?:") | gsub("\\}"; ")") | gsub(","; "|")) + "$"'
}

# Lines of "<id>\t<name>\t<digest>" for every artifact of the run that is asked for,
# also when several have one name. Exits CHANGING when an upload shifted the pages while
# they were read: then an artifact is missing, or there twice. Any other exit status is
# that of the listing call, which the caller treats as an unrelated error.
readonly CHANGING=65
list_matching() {
	local listing
	# `--paginate` so a run with >100 artifacts (large sibling fan-outs) cannot
	# hide a leg on a later page; `--slurp` folds the pages into one array.
	listing="$(gh_bounded api -X GET --paginate --slurp "${ARTIFACTS_ENDPOINT}?per_page=100" \
		2>"$STDERR_FILE")" || return $?
	jq -r --argjson changing "$CHANGING" --arg regex "$REGEX" \
		'$ARGS.positional as $names | (map(.artifacts[]) | unique_by(.id)) as $every
		| if (map(.total_count) | unique) != [$every | length] then "" | halt_error($changing) else $every end
		| map(select(.expired != true and (.name | if $regex == "" then IN($names[]) else test($regex) end)))
		| sort_by(.name, .id)[] | "\(.id)\t\(.name)\t\(.digest // "")"' \
		--args ${EXPECTED_NAMES[@]+"${EXPECTED_NAMES[@]}"} <<<"$listing"
}

# sha256 of a file as "sha256:<hex>", matching the listing's `digest` field.
# ubuntu has sha256sum; macOS only shasum.
file_digest() {
	local file="$1" hex
	if command -v sha256sum >/dev/null 2>&1; then
		hex="$(sha256sum "$file" | cut -d' ' -f1)"
	else
		hex="$(shasum -a 256 "$file" | cut -d' ' -f1)"
	fi
	printf 'sha256:%s' "$hex"
}

join_names() {
	(($# > 0)) || return 0
	printf '%s' "$1"
	shift
	(($# > 0)) && printf ', %s' "$@"
	return 0
}

# Print a retryable status from the last `gh` call (500, 502, 503 or 504,
# plus 404 on downloads only). Reject mixed 404 and server diagnostics.
# `gh api` reports an HTTP error as one line: `gh: HTTP 503` when the body
# carries no message (the zip endpoint, seen in #1606), or
# `gh: <message> (HTTP 503)` when it does. Only a whole line of exactly that
# shape counts, so "503" inside an artifact id, a name or a URL, or a
# different code such as `HTTP 5030`, never does. The whole diagnostic must
# agree: any other `gh:` line (a 401 or 403 next to the 503, or an error
# this script does not know) makes the failure non-transient, so it is
# never retried and never reported as a server error. A connection that breaks
# has no status: it is 000, as curl calls it, and treated as a server error. One
# that is refused is not: that is how blocked egress looks.
retryable_answer() {
	local phase="$1" line code answer=""
	while IFS= read -r line || [[ -n "$line" ]]; do
		line="${line%"${line##*[![:space:]]}"}"
		if [[ "$line" =~ ^gh:\ HTTP\ (404|50[0234])$ ]] ||
			[[ "$line" =~ ^gh:\ .*\ \(HTTP\ (404|50[0234])\)$ ]]; then
			code="${BASH_REMATCH[1]}"
			if [[ "$code" == 404 ]]; then
				[[ "$phase" == download && (-z "$answer" || "$answer" == 404) ]] || return 1
			elif [[ "$answer" == 404 ]]; then
				return 1
			fi
			[[ -n "$answer" ]] || answer="$code"
		elif [[ "$line" == gh:* ]]; then
			return 1
		elif [[ "$line" =~ (connection\ reset\ by\ peer|unexpected\ EOF|(i/o|handshake)\ timeout)$ ]]; then
			[[ "$answer" != 404 ]] || return 1
			[[ -n "$answer" ]] || answer=000
		fi
	done <"$STDERR_FILE"
	[[ -n "$answer" ]] || return 1
	printf '%s' "$answer"
}

# Summarise the answers given as arguments (status codes, in the order seen)
# as "HTTP 404 x1, HTTP 503 x2", in first-seen order.
answers_seen() {
	local code seen=() parts=() count other
	for code in "$@"; do
		[[ " ${seen[*]-} " == *" ${code} "* ]] || seen+=("$code")
	done
	for code in ${seen[@]+"${seen[@]}"}; do
		count=0
		for other in "$@"; do
			[[ "$other" == "$code" ]] && count=$((count + 1))
		done
		parts+=("HTTP ${code} x${count}")
	done
	join_names ${parts[@]+"${parts[@]}"}
}

# The sleep before the next poll: the scheduled backoff, clamped to whatever
# budget remains so the final wait uses it all rather than giving up early.
# Returns 1 once the budget is spent.
next_delay() {
	local attempt="$1" elapsed="$2" budget="$3" idx delay remaining
	remaining=$((budget - elapsed))
	if ((remaining <= 0)); then
		return 1
	fi
	idx=$((attempt - 1))
	if ((idx >= ${#BACKOFF[@]})); then
		idx=$((${#BACKOFF[@]} - 1))
	fi
	delay="${BACKOFF[$idx]}"
	if ((delay > remaining)); then
		delay=$remaining
	fi
	printf '%s' "$delay"
}

# Budget accounting uses the larger of wall-clock time and the sum of
# scheduled sleeps, so a stubbed `sleep` still exhausts the budget
# deterministically while slow API calls still count against it in CI.
slept=0
elapsed() {
	if ((SECONDS > slept)); then
		printf '%s' "$SECONDS"
	else
		printf '%s' "$slept"
	fi
}

# Wait for the next try and say why, or fail when the budget is spent.
pause() {
	local attempt="$1" budget="$2" why="$3" now delay
	now="$(elapsed)"
	delay="$(next_delay "$attempt" "$now" "$budget")" || return 1
	log_info "${why} retrying in ${delay}s ($((budget - now))s of budget left)"
	sleep "$delay"
	slept=$((slept + delay))
}

# Expected names are resolved once. The parser's exit status must reach this shell,
# so a partial list can never pass as whole.
EXPECTED_NAMES=()
REGEX="" # empty: only the exact names
if [[ -n "$MATRIX_KEY" || "$LITERAL" == true ]]; then
	if ! expected_output="$(expected_names 2>"$STDERR_FILE")"; then
		github_annotation "::error::The names of the artifacts are not known: $(tr '\n' ' ' <"$STDERR_FILE")"
		exit 1
	fi
	while IFS= read -r expected; do
		[[ -z "$expected" ]] || EXPECTED_NAMES+=("$expected")
	done <<<"$expected_output"
	: "${EXPECTED_COUNT:=${#EXPECTED_NAMES[@]}}"
	if ((${#EXPECTED_NAMES[@]} != EXPECTED_COUNT)); then
		github_annotation "::error::EXPECTED_COUNT is ${EXPECTED_COUNT} but the matrix has ${#EXPECTED_NAMES[@]} names ($(join_names ${EXPECTED_NAMES[@]+"${EXPECTED_NAMES[@]}"}))"
		exit 1
	fi
else
	if ! REGEX="$(as_regex)"; then
		github_annotation "::error::The pattern '${PATTERN}' has more than *, ?, [abc], {a,b} and, at its end, !(a|b), so it could be read in two ways. Write the names as a plain list, such as {api,ui1,ui2}-results-*"
		exit 1
	fi
fi
: "${EXPECTED_COUNT:=0}"

is_twice() {
	local other
	for other in ${twice[@]+"${twice[@]}"}; do
		[[ "$1" != "$other" ]] || return 0
	done
	return 1
}

# The zip endpoint answers 302 to blob storage; the CLI follows it and
# streams the archive to stdout. The `>` redirection truncates the archive
# file on every attempt, so a retry never appends to a partial body or to the
# error page a failed attempt wrote.
download_one() {
	local id="$1" zip="$2"
	gh_bounded api -X GET "repos/${GITHUB_REPOSITORY}/actions/artifacts/${id}/zip" \
		>"$zip" 2>"$STDERR_FILE"
}

# Download one artifact into the folder of its name; say why when it cannot be had.
fetch() {
	local id="$1" name="$2" digest="$3"
	local dest="${DOWNLOAD_DIR}/${name}" zip="${WORK_DIR}/artifact-${id}.zip"
	local attempt=0 answers=() answer budget reason now status actual entries details
	while :; do
		attempt=$((attempt + 1))
		download_attempts=$((download_attempts + 1))
		status=0
		download_one "$id" "$zip" || status=$?
		if ((status == 0)); then
			break
		fi
		if ((status == 124 || status == 137)); then
			github_annotation "::error::Download of artifact ${name} (id ${id}) timed out after ${GH_CMD_TIMEOUT}s (exit ${status}); not retrying — only HTTP 404 on a listed id and transient server errors are retried"
			return 1
		fi
		# Two answers are retried. A 404 on an id the listing just
		# returned is the known consistency lag (#803, third occurrence);
		# HTTP 500/502/503/504 is a transient server error (#1606).
		# Anything else is a real error and fails at once, and so does a
		# diagnostic that mixes one of them with another `gh:` error line.
		if ! answer="$(retryable_answer download)"; then
			github_annotation "::error::Download of artifact ${name} (id ${id}) failed (exit ${status}): $(request_detail <"$STDERR_FILE")"
			return 1
		fi
		if [[ "$answer" == 404 ]]; then
			budget=$WAIT_BUDGET_SECONDS
			reason="is listed but not yet downloadable (HTTP 404)"
		else
			budget=$short_budget
			reason="download answered HTTP ${answer} (transient server error)"
		fi
		answers+=("$answer")
		# Drop whatever the failed attempt wrote; the next attempt starts
		# from an empty file, and the integrity checks below only ever see
		# the archive of the attempt that succeeded.
		rm -f "$zip"
		if pause "$attempt" "$budget" "Artifact ${name} (id ${id}) ${reason};"; then
			continue
		fi
		now="$(elapsed)"
		if ((answer == 404)); then
			github_annotation "::error::Artifact ${name} (id ${id}) was uploaded but still not downloadable after ${now} seconds (HTTP 404, ${attempt} download attempts, #803). Answers seen: $(answers_seen "${answers[@]}")"
		else
			# The external canary has no signature for this message yet
			# (#1611 adds one once the message is seen in a real run).
			# A later signature must match this text exactly.
			github_annotation "::error::Download of artifact ${name} (id ${id}) still answered HTTP ${answer} after ${attempt} attempts over ${now}s (answers seen: $(answers_seen "${answers[@]}")); a transient GitHub server error outlasted the wait budget (#1606)"
		fi
		return 1
	done
	# Integrity, not lag or a server error: none of these checks is
	# retried, whatever happened before the download succeeded. The
	# listing's digest is the sha256 of the archive as uploaded (what
	# actions/download-artifact verifies too); absent on pre-v4 artifacts,
	# so only checked when set.
	if [[ -n "$digest" ]]; then
		actual="$(file_digest "$zip")"
		if [[ "$actual" != "$digest" ]]; then
			github_annotation "::error::Artifact ${name} (id ${id}) digest mismatch: listing says ${digest}, download is ${actual}; not retrying"
			return 1
		fi
	fi
	# Entry paths that escape the destination (`../` components or an
	# absolute path) are an integrity failure too: unzip 6.0 strips a
	# leading `/` but not `..`.
	if ! entries="$(unzip -Z1 "$zip" 2>/dev/null)"; then
		github_annotation "::error::Artifact ${name} (id ${id}) downloaded but is not a valid zip; not retrying"
		return 1
	fi
	if grep -Eq '(^|/)\.\.(/|$)|^/' <<<"$entries"; then
		github_annotation "::error::Artifact ${name} (id ${id}) contains entries that escape the destination directory; not retrying"
		return 1
	fi
	# Symlink entries could point outside the destination and be written
	# through by a later entry; result summaries never need them.
	# Captured first rather than piped into `grep -q`: under pipefail an
	# early grep exit can SIGPIPE unzip and turn a match into "no match".
	details="$(unzip -Z "$zip" 2>/dev/null || true)"
	if grep -Eq '^l' <<<"$details"; then
		github_annotation "::error::Artifact ${name} (id ${id}) contains symlink entries; not retrying"
		return 1
	fi
	rm -rf "$dest"
	mkdir -p "$dest"
	if ! unzip -oq "$zip" -d "$dest"; then
		rm -rf "$dest" # half an artifact is none
		github_annotation "::error::Artifact ${name} (id ${id}) downloaded but is not a valid zip; not retrying"
		return 1
	fi
	rm -f "$zip"
	log_info "Downloaded ${name} (id ${id}) to ${dest}${digest:+ (digest verified)}"
}

# Download every artifact of "matched", instead of what an earlier round took.
download_all() {
	local downloaded=0 id name digest
	while IFS=$'\t' read -r _ name _; do
		[[ -z "$name" ]] || rm -rf "${DOWNLOAD_DIR:?}/${name}"
	done <<<"${taken#-}"
	failed=false
	download_attempts=0
	mkdir -p "$DOWNLOAD_DIR"
	while IFS=$'\t' read -r id name digest; do
		if [[ -z "$id" ]] || is_twice "$name"; then
			continue
		fi
		if fetch "$id" "$name" "$digest"; then
			downloaded=$((downloaded + 1))
		else
			failed=true
		fi
	done <<<"$matched"
	log_success "Downloaded ${downloaded} artifact(s) to ${DOWNLOAD_DIR} in ${download_attempts} request(s)"
}

log_info "Waiting for ${EXPECTED_COUNT} artifact(s) matching '${PATTERN}' on run ${GITHUB_RUN_ID} (budget ${short_budget}s, backoff ${BACKOFF[*]}s)"

[[ -z "$RESULTS_LIST" ]] || rm -f "$RESULTS_LIST"
polls=0
matched=""
listing_answers=()
failed=false
taken=- # the lines of "matched" that were downloaded
while :; do
	polls=$((polls + 1))
	status=0
	matched="$(list_matching)" || status=$?
	if ((status != 0)); then
		if ((status == 124 || status == 137)); then
			github_annotation "::error::Artifact listing timed out after ${GH_CMD_TIMEOUT}s (poll ${polls}, exit ${status}); not retrying — only under-counts and transient server errors are retried"
		elif ((status == CHANGING)); then
			if pause "$polls" "$short_budget" "Poll ${polls}: the list changed while it was read;"; then
				continue
			fi
			github_annotation "::error::The list of this run's artifacts kept changing while it was read (${polls} polls over $(elapsed)s), so nobody knows which results there are. Run this job again when the jobs that upload have ended."
		elif grep -q 'HTTP 403' "$STDERR_FILE"; then
			github_annotation "::error::Artifact listing was forbidden (poll ${polls}): $(request_detail <"$STDERR_FILE"). The job that calls this reusable workflow must have 'actions: read' under 'permissions:', beside what it has (#803, #2123)."
		elif answer="$(retryable_answer listing)"; then
			# A transient server error on the listing waits like an
			# under-count, within the same budget (#1606).
			listing_answers+=("$answer")
			if pause "$polls" "$short_budget" "Poll ${polls}: artifact listing answered HTTP ${answer} (transient server error);"; then
				continue
			fi
			github_annotation "::error::Artifact listing still answered HTTP ${answer} after ${polls} polls over $(elapsed)s (answers seen: $(answers_seen "${listing_answers[@]}")); a transient GitHub server error outlasted the wait budget (#1606)"
		else
			github_annotation "::error::Artifact listing failed (poll ${polls}, exit ${status}): $(request_detail <"$STDERR_FILE")"
		fi
		exit 1
	fi

	found_names=()
	twice=()
	while IFS=$'\t' read -r _ name _; do
		[[ -n "$name" ]] || continue
		# Artifact names are used as directory names below. GitHub rejects
		# path separators at upload time; refuse them here too so a listing
		# can never steer a download outside DOWNLOAD_DIR.
		if [[ "$name" == */* || "$name" == *\\* || "$name" == . || "$name" == .. ]]; then
			github_annotation "::error::Artifact name '${name}' is not a safe directory name; refusing to download"
			exit 1
		fi
		# Sorted by name, so the same name comes right after its first.
		if ((${#found_names[@]} > 0)) && [[ "$name" == "${found_names[${#found_names[@]} - 1]}" ]]; then
			twice+=("$name")
		else
			found_names+=("$name")
		fi
	done <<<"$matched"
	count=${#found_names[@]}
	found_list="none"
	if ((count > 0)); then
		found_list="$(join_names "${found_names[@]}")"
	fi

	# In the first attempt nothing was replaced, so two of a name are two uploads.
	settled=true
	if ((${#twice[@]} > 0 && GITHUB_RUN_ATTEMPT > 1)); then
		settled=false
	fi
	if ((count < EXPECTED_COUNT)) || [[ "$settled" == false ]]; then
		if pause "$polls" "$short_budget" "Poll ${polls}: found ${count}/${EXPECTED_COUNT} artifacts matching '${PATTERN}' (${found_list}); listing may lag uploads,"; then
			continue
		fi
	fi
	# This is what the last round took, so nothing came or went meanwhile.
	[[ "$matched" != "$taken" ]] || break
	if [[ "$taken" != - ]]; then
		if (($(elapsed) >= short_budget)); then
			github_annotation "::error::The artifacts of this run kept changing while they were downloaded (${polls} polls over $(elapsed)s), so nobody knows which results there are. Run this job again when the jobs that upload have ended."
			exit 1
		fi
		log_info "Poll ${polls}: the list changed since the download, which starts again"
	fi
	if ((count >= EXPECTED_COUNT)); then
		log_success "Found ${count}/${EXPECTED_COUNT} artifacts matching '${PATTERN}' on poll ${polls} after $(elapsed)s: ${found_list}"
	fi
	[[ -n "$DOWNLOAD_DIR" ]] || break
	download_all
	taken="$matched"
done
if ((count < EXPECTED_COUNT)); then
	missing=()
	for expected in ${EXPECTED_NAMES[@]+"${EXPECTED_NAMES[@]}"}; do
		present=false
		for name in ${found_names[@]+"${found_names[@]}"}; do
			if [[ "$name" == "$expected" ]]; then
				present=true
				break
			fi
		done
		[[ "$present" == true ]] || missing+=("$expected")
	done

	detail="found: ${found_list}"
	if ((${#missing[@]} > 0)); then
		detail="missing: $(join_names "${missing[@]}"); ${detail}"
	fi
	github_annotation "::${MISSING_LEVEL}::Expected ${EXPECTED_COUNT} artifacts matching '${PATTERN}', found ${count} after ${polls} polls over $(elapsed)s (${detail}). A leg that never uploaded stays missing; an upload that succeeded but is still unlisted after the budget is a GitHub incident (#803)."
	failed=true
fi
if ((${#twice[@]} > 0)); then
	log_info "There is more than one result with this name, so none is taken: $(join_names "${twice[@]}")"
fi

if [[ -n "$RESULTS_LIST" ]]; then
	jq -Rn '[inputs | select(. != "") | split("\t") | {id: (.[0] | tonumber), name: .[1]}]' \
		<<<"$matched" >"$RESULTS_LIST"
fi

if [[ -n "${GITHUB_OUTPUT:-}" ]]; then
	set_github_output "polls" "$polls"
	set_github_output "artifact-count" "$count"
	set_github_output "elapsed-seconds" "$(elapsed)"
fi
[[ "$failed" == false ]]

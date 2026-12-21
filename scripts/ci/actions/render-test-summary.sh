#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Pure renderer (#1080): results.v1 document(s) -> PR test-summary comment.
#
# The publisher hands this script the results.json artifacts it downloaded
# (one per runner leg) and nothing else about the tests. Several legs are
# folded through aggregate-results.sh first. The markdown itself comes from
# generate-test-summary.sh, so a comment rendered from results.json is
# byte-identical to one rendered from the pre-contract job outputs for the
# same counts.
#
# Environment:
#   RESULTS_FILE        One results.v1 document to render; or
#   RESULTS_DIR         Directory holding one or more <...>/results.json legs;
#   JUNIT_DIR           Directory holding one sub-directory per downloaded
#                       JUnit artifact (#1686): each becomes one results.v1
#                       leg from the files matching JUNIT_PATH (default
#                       **/*.xml) and the legs are rendered as RESULTS_DIR
#                       legs are. JUNIT_DIR with RESULTS_DIR or RESULTS_FILE
#                       is an error. COVERAGE_PERCENT still applies (a JUnit
#                       report carries no coverage).
#                       With none of the three set the legacy TESTS_* /
#                       COVERAGE_PERCENT environment is rendered as before,
#                       unless all six count inputs (TESTS_PASSED, _FAILED,
#                       _TOTAL, _SKIPPED, _XFAILED, _XPASSED) are empty: no
#                       counts were given, which renders as
#                       TEST_COUNTS_UNAVAILABLE does (#1787). A given 0 is a
#                       measured zero and renders as one
#   JUNIT_SENTINEL      (optional) Name of the sentinel artifact the download
#                       matched beside the caller's (#1959): its directory is
#                       left out of the legs, the sentinel alone means no
#                       artifact matched, and any layout other than one
#                       directory per artifact fails
#   JUNIT_ARTIFACT      (optional) The junit-artifact input: set with an empty
#                       JUNIT_DIR it fails, as the download directory was not
#                       created (#1787)
#   EXPECTED_COUNT      (optional) Number of legs RESULTS_DIR (or JUNIT_DIR
#                       artifacts) must contain
#   RESULTS_ARTIFACT_PATTERN, GITHUB_RUN_ID, GITHUB_RUN_ATTEMPT, GITHUB_SHA
#                       Identity of the expected results artifact and the run
#                       and commit it should come from (#1787). When RESULTS_DIR
#                       is absent or empty (no artifact matched), a JOB_RESULT
#                       of failure, cancelled or skipped renders a summary that
#                       says the results are unavailable, keeps that result and
#                       shows no counts; any other JOB_RESULT (success included)
#                       fails, naming the artifact, run and commit. A directory
#                       with the wrong number of legs or a malformed leg still
#                       fails whatever the result. The comment links only a
#                       numeric run id and a hexadecimal commit; others are
#                       dropped. RESULTS_ARTIFACT_PATTERN with no RESULTS_DIR,
#                       RESULTS_FILE or JUNIT_DIR fails instead of rendering
#                       the legacy TESTS_* inputs
#   TEST_COUNTS_UNAVAILABLE  "true": the caller has no test counts for this
#                       run (#1787). With none of RESULTS_FILE, RESULTS_DIR or
#                       JUNIT_DIR set, the summary keeps JOB_RESULT and says
#                       the counts are unavailable instead of rendering the
#                       TESTS_* inputs, so no total or zero-count history is
#                       shown; with any of them set it is an error
#   RESULTS_STATE_FILE  (optional) Where compose-coverage-summary.sh reads
#                       whether the test summary must be shown above a rich
#                       coverage table (#1787): this script writes state=ok,
#                       none (no counts given), unavailable (no results
#                       artifact) or error (a document without real counts);
#                       generate-test-summary.sh appends the verdict from the
#                       counts it validates and renders
#   TESTS_TOTAL_EXCLUDES_SKIPPED  "true": the total is passed + failed
#                       (the Rust reusable's historical total), so no Other
#                       row shows; the comment's Total row is still the sum
#                       of its rows, skipped included (#1684, #1831)
#   Document status "error" is passed on as RESULTS_PARSE_STATUS=error, which
#   omits the counts table (#1371). A document "incomplete" reason (#1531) is
#   passed on as RESULTS_INCOMPLETE. counts.xfailed and counts.xpassed
#   (#1685) are passed on as TESTS_XFAILED and TESTS_XPASSED (empty when the
#   document has none), and the document's expected_failures object as the
#   file RESULTS_EXPECTED_FAILURES_FILE (a file: the list can be larger than
#   one environment variable may hold). The document's unexpected_passes
#   object (#1831) is passed on the same way, as the file
#   RESULTS_UNEXPECTED_PASSES_FILE; a document without it renders the count
#   only.
#   An unreadable JUnit artifact (#1853): the reader's reason (what is wrong
#   and, for a teardown pytest.skip(), its likely cause and the test ids)
#   reaches the job log as a warning, GITHUB_STEP_SUMMARY when set, and the
#   comment as RESULTS_UNREADABLE_REASON (first reason plus a count). None of
#   it is written into results.v1.
#   TEST_SUITE_NAME, COVERAGE_ENABLED, COVERAGE_THRESHOLD,
#   COVERAGE_THRESHOLD_LINES, COVERAGE_THRESHOLD_BRANCHES,
#   COVERAGE_THRESHOLD_FUNCTIONS, COVERAGE_THRESHOLD_STATEMENTS, JOB_RESULT,
#   COMMENT_OUTPUT, GITHUB_*  Passed through to generate-test-summary.sh

set -euo pipefail

# shellcheck source=../lib/annotation.sh
source "$(dirname "${BASH_SOURCE[0]}")/../lib/annotation.sh"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE:-$0}")" && pwd)"
# shellcheck source=../lib/testing/results.sh
source "$SCRIPT_DIR/../lib/testing/results.sh"
# shellcheck source=../lib/testing/parse/junit.sh
source "$SCRIPT_DIR/../lib/testing/parse/junit.sh"
# shellcheck source=../lib/github/comment_sanitize.sh
source "$SCRIPT_DIR/../lib/github/comment_sanitize.sh"

: "${RESULTS_FILE:=}"
: "${RESULTS_DIR:=}"
: "${JUNIT_DIR:=}"
: "${JUNIT_PATH:=}"
: "${EXPECTED_COUNT:=}"
[[ -z "$JUNIT_PATH" ]] && JUNIT_PATH='**/*.xml'
# Only this script's own reading of a JUnit artifact may set it (#1853): a
# value an earlier step left in the environment must not reach the comment.
unset RESULTS_UNREADABLE_REASON
# Likewise a document's status and exit code (#1787): only a document this
# script read may set them.
unset RESULTS_DOCUMENT_STATUS RESULTS_EXIT_CODE

# Keep to a safe character set (#1787): the values reach the job log as
# workflow-command text and the comment as text. Prints "unknown" when empty.
_shown() {
	local value="${1//[^A-Za-z0-9._ +@=\/\*\?\[\]\{\},-]/?}"
	printf '%s' "${value:-unknown}"
}

# The checked run id, commit and result every no-counts summary uses: empty
# (run, commit) or "unknown" (result) when malformed, so a bad value drops the
# build link instead of reaching the comment.
_identity() {
	run_id="${GITHUB_RUN_ID:-}"
	[[ "$run_id" =~ ^[0-9]{1,20}$ ]] || run_id=""
	commit="${GITHUB_SHA:-}"
	[[ "$commit" =~ ^[0-9a-f]{7,64}$ ]] || commit=""
	result="${JOB_RESULT:-}"
	[[ "$result" =~ ^[a-z_]{1,32}$ ]] || result="unknown"
}

# Render a summary with no counts and no coverage percentage that keeps the
# job result (#1787): nothing from the caller's simple inputs or an earlier
# step may stand in for the missing counts. $1 is the results state, $2 the
# reason shown.
_render_without_counts() {
	unset RESULTS_EXPECTED_FAILURES_FILE RESULTS_UNEXPECTED_PASSES_FILE
	_results_state "$1"
	TESTS_PASSED=0 TESTS_FAILED=0 TESTS_SKIPPED=0 TESTS_TOTAL=0 TESTS_XFAILED="" TESTS_XPASSED="" \
		COVERAGE_PERCENT="" RESULTS_INCOMPLETE="" RESULTS_PARSE_STATUS="ok" \
		RESULTS_UNAVAILABLE="$2" JOB_RESULT="$result" \
		GITHUB_RUN_ID="$run_id" GITHUB_SHA="$commit" \
		bash "$SCRIPT_DIR/generate-test-summary.sh"
	exit 0
}

# The caller declared that it has no test counts (#1787): keep its result,
# whatever it is, and say so instead of rendering the default zero counts.
render_no_counts() {
	local why
	_identity
	case "$result" in
	success) why="the test job passed" ;;
	failure) why="the test job failed" ;;
	cancelled) why="the test job was cancelled" ;;
	skipped) why="the test job did not run" ;;
	*) why="the test job's result is ${result}" ;;
	esac
	github_annotation "::notice title=test counts unavailable::${why} and the caller passed no" \
		"test counts; the summary keeps the ${result} result and shows no counts" >&2
	_render_without_counts none "${why} and it reported no test counts"
}

# The results state for the publisher (#1787); see the header. A file of its
# own, so the step's outputs stay as they were; the generator appends the
# verdict.
_results_state() {
	[[ -z "${RESULTS_STATE_FILE:-}" ]] || printf 'state=%s\n' "$1" >"$RESULTS_STATE_FILE"
}

if [[ "${TEST_COUNTS_UNAVAILABLE:-}" == "true" && (-n "$RESULTS_FILE" || -n "$RESULTS_DIR" || -n "$JUNIT_DIR") ]]; then
	echo "::error title=conflicting test summary sources::test-counts-unavailable cannot be" \
		"set together with results-artifact-pattern or junit-artifact" >&2
	exit 1
fi

# A JUnit source names reports to count (#1787): without the fresh download
# directory, nothing may be read from the checkout instead.
if [[ -n "${JUNIT_ARTIFACT:-}" && -z "$JUNIT_DIR" ]]; then
	echo "::error title=JUnit directory missing::junit-artifact is set but JUNIT_DIR is" \
		"empty: the JUnit download directory was not created" >&2
	exit 1
fi

if [[ -n "$JUNIT_DIR" && (-n "$RESULTS_DIR" || -n "$RESULTS_FILE") ]]; then
	echo "::error title=conflicting test summary sources::junit-artifact and" \
		"results-artifact-pattern cannot both be set: pass one of them" >&2
	exit 1
fi

if [[ -z "$RESULTS_FILE" && -z "$RESULTS_DIR" && -z "$JUNIT_DIR" ]]; then
	# A results pattern names documents to render (#1787): without a directory
	# to read them from, the caller's simple inputs must not stand in.
	if [[ -n "${RESULTS_ARTIFACT_PATTERN:-}" ]]; then
		echo "::error title=results directory missing::results-artifact-pattern is set" \
			"but RESULTS_DIR is empty: the results download directory was not created" >&2
		exit 1
	fi
	# No counts given at all (#1787): the publisher's count inputs default to
	# empty, so this is checked before anything reads them as numbers. A given
	# 0 is a measured zero.
	if [[ "${TEST_COUNTS_UNAVAILABLE:-}" == "true" ||
		(-z "${TESTS_PASSED:-}${TESTS_FAILED:-}${TESTS_TOTAL:-}" &&
		-z "${TESTS_SKIPPED:-}${TESTS_XFAILED:-}${TESTS_XPASSED:-}") ]]; then
		render_no_counts
	fi
	# Legacy direct callers of reusable-publish-test-summary.yml still pass
	# counts as inputs; render those unchanged. The inputs carry no list, so
	# a RESULTS_EXPECTED_FAILURES_FILE an earlier step left in the
	# environment (GITHUB_ENV) must not reach the generator (#1702), nor
	# may a RESULTS_UNEXPECTED_PASSES_FILE (#1831).
	unset RESULTS_EXPECTED_FAILURES_FILE RESULTS_UNEXPECTED_PASSES_FILE
	_results_state ok
	exec bash "$SCRIPT_DIR/generate-test-summary.sh"
fi

work_dir="$(mktemp -d)"
trap 'rm -rf "$work_dir"' EXIT

# No results artifact was downloaded (#1787). A test job that failed, was
# cancelled or never ran gets a summary that keeps its result and shows no
# counts; any other result means evidence that should exist is missing, so
# the job fails by artifact, run and commit instead of posting anything.
render_unavailable() {
	local artifact run attempt sha why where
	artifact="$(_shown "${RESULTS_ARTIFACT_PATTERN:-}")"
	[[ -z "${RESULTS_ARTIFACT_PATTERN:-}" ]] && artifact="results.json under $(_shown "$RESULTS_DIR")"
	# The generator links the run and the commit from GITHUB_RUN_ID and
	# GITHUB_SHA, so it gets the checked copies _identity sets.
	_identity
	run="${run_id:-unknown}"
	sha="${commit:-unknown}"
	attempt="${GITHUB_RUN_ATTEMPT:-}"
	[[ "$attempt" =~ ^[0-9]{1,10}$ ]] || attempt="unknown"
	where="run ${run} (attempt ${attempt}) at commit ${sha} has no artifact matching ${artifact}"
	case "$result" in
	failure) why="the test job failed" ;;
	cancelled) why="the test job was cancelled" ;;
	skipped) why="the test job did not run" ;;
	*)
		github_annotation "::error title=test results missing::the test job's result is ${result} but" \
			"${where}; a test job that did not fail must publish its results, so no summary is posted" >&2
		exit 1
		;;
	esac
	github_annotation "::warning title=test results unavailable::${why} and ${where};" \
		"the summary keeps the ${result} result and shows no counts" >&2
	_render_without_counts unavailable "${why} and ${where}"
}

# Why a JUnit artifact was refused (#1853), for the job summary and the comment.
# The reasons come in-process from junit.sh, never from results.v1. Job summary:
# one line per unreadable artifact, at most MAX_SUMMARY_REASONS. Comment: the
# first reason and a count of the others, as RESULTS_UNREADABLE_REASON. The job
# log already holds each reason as a warning. Untrusted text, so it goes through
# the shared sanitiser.
MAX_SUMMARY_REASONS=10
publish_unreadable_reasons() {
	local total="${#unreadable_reasons[@]}" shown_count line safe_line index
	RESULTS_UNREADABLE_REASON=""
	((total > 0)) || return 0
	RESULTS_UNREADABLE_REASON="${unreadable_reasons[0]}"
	if ((total > 1)); then
		RESULTS_UNREADABLE_REASON+="; and $((total - 1)) more unreadable artifact(s)"
	fi
	export RESULTS_UNREADABLE_REASON
	[[ -n "${GITHUB_STEP_SUMMARY:-}" ]] || return 0
	shown_count=$((total < MAX_SUMMARY_REASONS ? total : MAX_SUMMARY_REASONS))
	for ((index = 0; index < shown_count; index++)); do
		line="${unreadable_reasons[index]}"
		safe_line="$(printf '%s' "$line" | comment_sanitize text)" || return 1
		printf '⚠️ JUnit report unreadable: %s\n\n' "$safe_line" >>"$GITHUB_STEP_SUMMARY" || return 1
	done
	if ((total > shown_count)); then
		printf '⚠️ And %d more unreadable JUnit artifact(s), see the job log.\n\n' \
			"$((total - shown_count))" >>"$GITHUB_STEP_SUMMARY" || return 1
	fi
}

# A publisher sentinel artifact's directory (#1959; prepare-junit-download.sh):
# a name of the sentinel shape holding only the marker file, a regular file
# whose contents are exactly that name and a newline. A broad junit-artifact
# such as "*" also matches the sentinels other publishes in the same run
# uploaded; those are left out like this publish's own. A directory that only
# looks like one stays a leg, so a caller's artifact is never dropped unseen.
readonly JUNIT_SENTINEL_FILE="lgtm-ci-junit-sentinel"
readonly JUNIT_SENTINEL_SHAPE="^${JUNIT_SENTINEL_FILE}-[0-9]{1,20}-[0-9]{1,10}-[0-9a-f]{32}\$"
is_junit_sentinel_dir() {
	local dir="$1" name="${1##*/}" marker="${1}/${JUNIT_SENTINEL_FILE}" size
	[[ "$name" =~ $JUNIT_SENTINEL_SHAPE ]] || return 1
	[[ -d "$dir" && ! -L "$dir" && -f "$marker" && ! -L "$marker" ]] || return 1
	[[ "$(find "$dir" -mindepth 1 -maxdepth 1 | wc -l | tr -d ' ')" == 1 ]] || return 1
	size="$(wc -c <"$marker" | tr -d ' ')" || return 1
	((size == ${#name} + 1)) || return 1
	# Compare bytes: command substitution would drop NUL bytes and the
	# trailing newline, so a lookalike marker could pass.
	printf '%s\n' "$name" | cmp -s - "$marker"
}

# The download matched the sentinel artifact as well as the caller's (#1959;
# prepare-junit-download.sh): then JUNIT_DIR holds one directory per artifact,
# the sentinel's among them. The sentinel alone means the caller's pattern
# matched nothing, and download-artifact extracted its one file into
# JUNIT_DIR. Any other layout fails rather than guessing the leg names.
junit_sentinel_layout() {
	local sentinel_file="$JUNIT_SENTINEL_FILE" stray
	if [[ ! "$JUNIT_SENTINEL" =~ $JUNIT_SENTINEL_SHAPE ]]; then
		echo "::error title=JUnit download unreadable::JUNIT_SENTINEL is malformed" >&2
		exit 1
	fi
	if [[ -f "${JUNIT_DIR}/${sentinel_file}" && ! -L "${JUNIT_DIR}/${sentinel_file}" &&
		"$(find "$JUNIT_DIR" -mindepth 1 -maxdepth 1 | wc -l | tr -d ' ')" == 1 ]]; then
		echo "::error title=JUnit artifact missing::no artifact matched junit-artifact" >&2
		exit 1
	fi
	stray="$(find "$JUNIT_DIR" -mindepth 1 -maxdepth 1 ! -type d -print -quit)"
	if ! is_junit_sentinel_dir "${JUNIT_DIR}/${JUNIT_SENTINEL}" || [[ -n "$stray" ]]; then
		echo "::error title=JUnit download unreadable::the download is not one directory" \
			"per artifact, so no leg can be named after its artifact" >&2
		exit 1
	fi
}

# JUnit artifacts (#1686): one results.v1 leg per artifact, then the
# RESULTS_DIR path below. A missing or empty artifact fails the job by name.
junit_coverage=""
leg_exit_code=""
if [[ -n "$JUNIT_DIR" ]]; then
	junit_coverage="${COVERAGE_PERCENT:-}"
	if [[ ! -d "$JUNIT_DIR" ]]; then
		echo "::error title=JUnit artifact missing::no artifact matched junit-artifact" >&2
		exit 1
	fi
	if [[ -n "${JUNIT_SENTINEL:-}" ]]; then
		junit_sentinel_layout
	fi
	# Every genuine publisher sentinel is left out, this publish's and any
	# other publish's in the same run that the caller's pattern matched.
	artifacts=()
	while IFS= read -r artifact; do
		if [[ -n "${JUNIT_SENTINEL:-}" ]] && is_junit_sentinel_dir "$artifact"; then
			continue
		fi
		artifacts+=("$artifact")
	done < <(find "$JUNIT_DIR" -mindepth 1 -maxdepth 1 -type d | LC_ALL=C sort)
	if ((${#artifacts[@]} == 0)); then
		echo "::error title=JUnit artifact missing::no artifact matched junit-artifact" >&2
		exit 1
	fi
	leg_index=0
	# "<artifact>: <reason>" of each unreadable leg, from junit.sh (#1853).
	unreadable_reasons=()
	for artifact in "${artifacts[@]}"; do
		leg_index=$((leg_index + 1))
		# Zero-padded: aggregate-results.sh sorts the legs by path, so 10
		# must not come before 2 (the expected failures follow artifact order).
		leg_dir="$(printf '%s/junit-legs/%06d' "$work_dir" "$leg_index")"
		mkdir -p "$leg_dir"
		leg_status=0
		MATRIX_KEY=artifact MATRIX_VALUE="${artifact##*/}" \
			junit_artifact_results_v1 "$artifact" "$JUNIT_PATH" "${work_dir}/junit-reader.json" \
			>"${leg_dir}/results.json" || leg_status=$?
		if [[ -n "${JUNIT_UNREADABLE_REASON:-}" ]]; then
			unreadable_reasons+=("$JUNIT_UNREADABLE_REASON")
		fi
		if ((leg_status == 3)); then
			# Job log only. Characters outside a safe set become "?", so a
			# name cannot end the line and start a workflow command.
			shown_name="${artifact##*/}"
			shown_name="${shown_name//[^A-Za-z0-9._ +@=-]/?}"
			shown_path="${JUNIT_PATH//[^A-Za-z0-9._ +@=\/\*\{\},-]/?}"
			github_annotation "::error title=JUnit report missing::artifact ${shown_name} has no file" \
				"matching junit-path ${shown_path}" >&2
			exit 1
		elif ((leg_status == 4)); then
			# The reader's own fixed text.
			github_annotation "::error title=invalid junit-path::$(jq -r '.reason' "${work_dir}/junit-reader.json")" >&2
			exit 1
		elif ((leg_status != 0)); then
			echo "::error::render-test-summary: could not read the JUnit artifacts" >&2
			exit 1
		fi
	done
	RESULTS_DIR="${work_dir}/junit-legs"
	publish_unreadable_reasons ||
		github_annotation "::warning title=JUnit job summary unavailable::Could not sanitize or write the JUnit job summary. Continuing with the comment." >&2
fi

if [[ -z "$RESULTS_FILE" ]]; then
	# Absent or empty: the download matched no artifact (#1787). A JUnit
	# directory never gets here empty; its block above fails first. Only a
	# directory that is missing, or one find read and found empty, counts as
	# no artifact: anything else that is not a directory, or a probe that
	# fails, stops here rather than reading as missing results.
	if [[ ! -e "$RESULTS_DIR" && ! -L "$RESULTS_DIR" ]]; then
		render_unavailable
	fi
	if [[ -L "$RESULTS_DIR" || ! -d "$RESULTS_DIR" ]]; then
		github_annotation "::error title=results directory unreadable::$(_shown "$RESULTS_DIR")" \
			"is not a directory or is a symbolic link" >&2
		exit 1
	fi
	probe_status=0
	first_entry="$(find "$RESULTS_DIR" -mindepth 1 -print -quit)" || probe_status=$?
	if ((probe_status != 0)); then
		github_annotation "::error title=results directory unreadable::could not list" \
			"$(_shown "$RESULTS_DIR") (find exited ${probe_status}), so no summary is posted" >&2
		exit 1
	fi
	if [[ -z "$first_entry" ]]; then
		render_unavailable
	fi
	leg_count="$(find "$RESULTS_DIR" -type f -name 'results.json' | wc -l | tr -d ' ')"
	if [[ -n "$EXPECTED_COUNT" && "$leg_count" != "$EXPECTED_COUNT" ]]; then
		github_annotation "::error::render-test-summary: expected ${EXPECTED_COUNT} results.json legs under ${RESULTS_DIR}, found ${leg_count}" >&2
		exit 1
	fi
	# aggregate-results.sh validates every leg and writes the merged document.
	GITHUB_OUTPUT="${work_dir}/outputs" AGGREGATE_OUTPUT="${work_dir}/results.json" \
		RESULTS_DIR="$RESULTS_DIR" MATRIX_JSON="" \
		bash "$SCRIPT_DIR/aggregate-results.sh" >/dev/null
	RESULTS_FILE="${work_dir}/results.json"
	# The merged document carries no exit code (#1787): the first nonzero one
	# among the legs, which aggregate-results.sh has validated.
	leg_exit_code="$(find "$RESULTS_DIR" -type f -name 'results.json' -print0 | LC_ALL=C sort -z |
		xargs -0 jq -rs '[.[] | .exit_code // 0 | select(. != 0)] | first // ""')"
else
	results_v1_validate "$RESULTS_FILE"
fi

IFS=$'\t' read -r TESTS_PASSED TESTS_FAILED TESTS_SKIPPED TESTS_TOTAL COVERAGE_PERCENT RESULTS_STATUS < <(
	jq -r '[.counts.passed, .counts.failed, .counts.skipped, .counts.total,
		(.coverage.lines // "-"), .status] | @tsv' "$RESULTS_FILE"
)
# "-" marks an absent coverage: bash collapses adjacent tab separators.
[[ "$COVERAGE_PERCENT" == "-" ]] && COVERAGE_PERCENT=""
# A JUnit report has no coverage; the caller's coverage-percent stays (#1686).
[[ -n "$junit_coverage" ]] && COVERAGE_PERCENT="$junit_coverage"
# Expected failures and unexpected passes (#1685): "-" when absent, which the
# generator reads as none, so a document without them renders as before.
IFS=$'\t' read -r TESTS_XFAILED TESTS_XPASSED < <(
	jq -r '[(.counts.xfailed // "-"), (.counts.xpassed // "-")] | @tsv' "$RESULTS_FILE"
)
[[ "$TESTS_XFAILED" == "-" ]] && TESTS_XFAILED=""
[[ "$TESTS_XPASSED" == "-" ]] && TESTS_XPASSED=""
RESULTS_EXPECTED_FAILURES_FILE=""
if jq -e 'has("expected_failures")' "$RESULTS_FILE" >/dev/null; then
	RESULTS_EXPECTED_FAILURES_FILE="${work_dir}/expected-failures.json"
	jq -c '.expected_failures' "$RESULTS_FILE" >"$RESULTS_EXPECTED_FAILURES_FILE"
fi
RESULTS_UNEXPECTED_PASSES_FILE=""
if jq -e 'has("unexpected_passes")' "$RESULTS_FILE" >/dev/null; then
	RESULTS_UNEXPECTED_PASSES_FILE="${work_dir}/unexpected-passes.json"
	jq -c '.unexpected_passes' "$RESULTS_FILE" >"$RESULTS_UNEXPECTED_PASSES_FILE"
fi
export TESTS_XFAILED TESTS_XPASSED RESULTS_EXPECTED_FAILURES_FILE RESULTS_UNEXPECTED_PASSES_FILE
# Rust has always reported passed + failed as its total; counts.total in the
# document stays inclusive.
if [[ "${TESTS_TOTAL_EXCLUDES_SKIPPED:-}" == "true" ]]; then
	TESTS_TOTAL=$((TESTS_PASSED + TESTS_FAILED))
fi
# The document status is authoritative when the caller gave no job result:
# a failed or error leg must not render as PASSED because its failed count
# happens to be zero.
if [[ -z "${JOB_RESULT:-}" || "${JOB_RESULT}" == "unknown" ]]; then
	case "$RESULTS_STATUS" in
	passed) JOB_RESULT="success" ;;
	failed | error) JOB_RESULT="failure" ;;
	esac
	export JOB_RESULT
fi
# A cut-short run (#1531) renders as incomplete, with no totals or percentage.
RESULTS_INCOMPLETE="$(jq -r '.incomplete // ""' "$RESULTS_FILE")"
export RESULTS_INCOMPLETE
# An errored document (missing or invalid native report) carries no real counts.
if [[ "$RESULTS_STATUS" == "error" ]]; then
	RESULTS_PARSE_STATUS="error"
	_results_state error
else
	RESULTS_PARSE_STATUS="ok"
	_results_state ok
fi
# The document's own conclusion (#1787): a failed run with no failed test is
# shown as such, and fails the verdict.
RESULTS_DOCUMENT_STATUS="$RESULTS_STATUS"
RESULTS_EXIT_CODE="${leg_exit_code:-$(jq -r '.exit_code // ""' "$RESULTS_FILE")}"
export RESULTS_DOCUMENT_STATUS RESULTS_EXIT_CODE
export RESULTS_PARSE_STATUS
export TESTS_PASSED TESTS_FAILED TESTS_SKIPPED TESTS_TOTAL COVERAGE_PERCENT

# Not exec: the EXIT trap removes work_dir after the generator ran.
bash "$SCRIPT_DIR/generate-test-summary.sh"

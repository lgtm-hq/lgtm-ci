#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Aggregate coverage from multiple sources and formats
#
# Required environment variables:
#   STEP - Which step to run: detect, merge, convert, summary
#
# Optional environment variables:
#   COVERAGE_FILES - Glob pattern or comma-separated list of coverage files
#   INPUT_FORMAT - Input format: auto, istanbul, coverage-py, lcov (default: auto)
#   OUTPUT_FORMAT - Output format: json, lcov, cobertura; empty keeps the input
#                   format (default: empty). A requested format with no
#                   converter exits 2 (#1078).
#   MERGE_STRATEGY - How to merge: union, intersection (default: union)
#   OUTPUT_FILE - Output file path (default: merged-coverage.<json|lcov|xml>)
#   WORKING_DIRECTORY - Directory to run in
#   COVERAGE_FORMAT - summary step: the format of COVERAGE_FILE, as the merge
#                     step's merged-format output gives it (json, istanbul,
#                     lcov, cobertura; coverage-py is accepted too). Empty or
#                     auto detects it from the file (default: auto) (#1776).
#
# Exit codes:
#   1 - invalid input (no files, mixed formats, unreadable content, tool failure)
#   2 - unsupported coverage conversion: <src> -> <dst>

set -euo pipefail

# shellcheck source=../lib/annotation.sh
source "$(dirname "${BASH_SOURCE[0]}")/../lib/annotation.sh"

# Exit code for a requested output format this script cannot produce
readonly EXIT_UNSUPPORTED_CONVERSION=2

# Default merged-file name for a format
merged_output_name() {
	case "${1:-}" in
	lcov) echo "merged-coverage.lcov" ;;
	cobertura) echo "merged-coverage.xml" ;;
	*) echo "merged-coverage.json" ;;
	esac
}

# Render coverage.py data (COVERAGE_FILE, or the default .coverage) straight
# to the requested OUTPUT_FORMAT when the CLI can produce it, so a request
# for lcov or cobertura does not detour through JSON. Sets MERGED_FORMAT.
# Usage: render_coverage_py_data <output-path>
render_coverage_py_data() {
	local out="$1" render_format="${OUTPUT_FORMAT:-}"
	if [[ -z "$render_format" ]]; then
		[[ "$INPUT_FORMAT" == "cobertura" ]] && render_format="cobertura" || render_format="json"
	fi
	case "$render_format" in
	lcov)
		coverage lcov -o "$out"
		MERGED_FORMAT="lcov"
		;;
	cobertura)
		coverage xml -o "$out"
		MERGED_FORMAT="cobertura"
		;;
	*)
		coverage json -o "$out"
		MERGED_FORMAT="json"
		;;
	esac
}

# Fail by name when no converter exists for src -> dst
require_conversion_supported() {
	local src="${1:-}" dst="${2:-}"
	if ! coverage_conversion_supported "$src" "$dst"; then
		github_annotation "::error::unsupported coverage conversion: $src -> $dst"
		log_error "No converter implements $src -> $dst; leave OUTPUT_FORMAT empty to keep the input format"
		exit "$EXIT_UNSUPPORTED_CONVERSION"
	fi
}

# A report whose line coverage is not a number (#1692): the merge gives no
# percentage from it, says so and fails, so neither the threshold check nor
# the badge reads one.
# Usage: refuse_unreadable_coverage DESCRIPTION
refuse_unreadable_coverage() {
	github_annotation "::error::The coverage report's line coverage is not a number: $1"
	set_github_output "coverage-percent" "${COVERAGE_INVALID:-invalid}"
	exit 1
}

: "${STEP:?STEP is required}"

# Source common action libraries
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE:-$0}")" && pwd)"
# shellcheck source=../lib/actions.sh
source "$SCRIPT_DIR/../lib/actions.sh"
# shellcheck source=../lib/testing.sh
source "$SCRIPT_DIR/../lib/testing.sh"
# COVERAGE_SUMMARY_NOT_STAGED, the reserved marker name (#1775).
# shellcheck source=../lib/testing/coverage/metrics.sh
source "$SCRIPT_DIR/../lib/testing/coverage/metrics.sh"

case "$STEP" in
detect)
	: "${WORKING_DIRECTORY:=.}"

	cd "$WORKING_DIRECTORY"

	# Find all coverage files
	coverage_files=()

	# Look for common coverage file patterns
	while IFS= read -r -d '' file; do
		coverage_files+=("$file")
	done < <(find . -maxdepth 3 \( \
		-name "coverage.json" -o \
		-name "coverage.xml" -o \
		-name "coverage.lcov" -o \
		-name "lcov.info" -o \
		-name "coverage-summary.json" -o \
		-name ".coverage" \
		\) -print0 2>/dev/null || true)

	if [[ ${#coverage_files[@]} -eq 0 ]]; then
		log_warn "No coverage files found"
		set_github_output "files-found" "0"
		set_github_output "coverage-files" ""
		exit 0
	fi

	log_info "Found ${#coverage_files[@]} coverage file(s):"
	for file in "${coverage_files[@]}"; do
		# Guard against detect_coverage_format returning non-zero
		format=$(detect_coverage_format "$file" 2>/dev/null) || format="unknown"
		log_info "  - $file ($format)"
	done

	# Join files with newlines for output
	files_list=$(printf "%s\n" "${coverage_files[@]}")

	set_github_output "files-found" "${#coverage_files[@]}"
	set_github_output_multiline "coverage-files" "$files_list"
	;;

merge)
	: "${COVERAGE_FILES:=}"
	: "${INPUT_FORMAT:=auto}"
	: "${OUTPUT_FORMAT:=}"
	: "${MERGE_STRATEGY:=union}"
	: "${OUTPUT_FILE:=}"
	: "${WORKING_DIRECTORY:=.}"

	# Validate OUTPUT_FORMAT early so a typo fails before any merging work;
	# empty means "same as the input format" (#1078)
	case "$OUTPUT_FORMAT" in
	"" | json | lcov | cobertura) ;;
	*)
		log_error "Invalid OUTPUT_FORMAT: $OUTPUT_FORMAT (must be json, lcov, cobertura, or empty for same-as-input)"
		exit 1
		;;
	esac

	# Validate MERGE_STRATEGY (only 'union' is currently implemented)
	case "$MERGE_STRATEGY" in
	union) ;;
	intersection)
		log_error "MERGE_STRATEGY 'intersection' is not yet implemented"
		log_error "Please use 'union' (the default) or contribute an implementation"
		exit 1
		;;
	*)
		log_error "Invalid MERGE_STRATEGY: $MERGE_STRATEGY (must be 'union')"
		exit 1
		;;
	esac

	cd "$WORKING_DIRECTORY"

	# Parse coverage files (comma-separated or newline-separated)
	# Supports glob patterns that will be expanded
	patterns=()
	if [[ "$COVERAGE_FILES" == *","* ]]; then
		# Comma-separated
		IFS=',' read -ra patterns <<<"$COVERAGE_FILES"
	else
		# Newline-separated
		mapfile -t patterns <<<"$COVERAGE_FILES"
	fi

	# Expand glob patterns and filter to existing files
	existing_files=()
	for pattern in "${patterns[@]}"; do
		# Trim whitespace
		pattern="${pattern#"${pattern%%[![:space:]]*}"}"
		pattern="${pattern%"${pattern##*[![:space:]]}"}"
		[[ -z "$pattern" ]] && continue

		# Expand glob pattern (nullglob-safe)
		shopt -s nullglob
		# shellcheck disable=SC2206
		expanded=($pattern)
		shopt -u nullglob

		if [[ ${#expanded[@]} -eq 0 ]]; then
			# No matches for pattern - check if it's a literal file
			if [[ -f "$pattern" ]]; then
				existing_files+=("$pattern")
			else
				log_warn "No files matched pattern: $pattern"
			fi
		else
			for file in "${expanded[@]}"; do
				if [[ -f "$file" ]]; then
					existing_files+=("$file")
				fi
			done
		fi
	done

	# A coverage artifact can hold the marker a job stages when it has no
	# summary to show (#1775), and a glob such as coverage-artifacts/* then
	# matches it. It is no report: drop it by its exact reserved name before
	# any file is detected or merged. Every other file is still held to the
	# checks below, and a list with nothing else left has no coverage.
	coverage_only=()
	for file in "${existing_files[@]}"; do
		if [[ "${file##*/}" == "$COVERAGE_SUMMARY_NOT_STAGED" ]]; then
			log_info "Skipping ${file}: a marker for a coverage summary that was not staged"
			continue
		fi
		coverage_only+=("$file")
	done
	existing_files=("${coverage_only[@]+"${coverage_only[@]}"}")

	if [[ ${#existing_files[@]} -eq 0 ]]; then
		log_error "No valid coverage files found"
		exit 1
	fi

	log_info "Merging ${#existing_files[@]} coverage files..."

	# Determine input format from files if auto
	if [[ "$INPUT_FORMAT" == "auto" ]]; then
		INPUT_FORMAT=$(detect_coverage_format "${existing_files[0]}") || {
			log_error "Cannot detect coverage format: ${existing_files[0]}"
			exit 1
		}

		# Validate all files have the same format
		for file in "${existing_files[@]:1}"; do
			file_format=$(detect_coverage_format "$file") || {
				log_error "Cannot detect coverage format: $file"
				exit 1
			}
			if [[ "$file_format" != "$INPUT_FORMAT" ]]; then
				log_error "Mixed coverage formats detected:"
				log_error "  - ${existing_files[0]}: $INPUT_FORMAT"
				log_error "  - $file: $file_format"
				log_error "Please specify INPUT_FORMAT explicitly or supply consistent files"
				exit 1
			fi
		done
	fi

	# Detection trusts the extension; check the content matches before any of
	# it is merged, so a mislabeled file fails by name instead of yielding an
	# empty report (#1078). An lcov/istanbul/json label is a claim about the
	# content and is checked as such; the coverage-py/cobertura label covers
	# coverage.xml, JSON reports and .coverage data files alike (the merge
	# below re-detects which), so those are checked against what they
	# detect as.
	for file in "${existing_files[@]}"; do
		case "$INPUT_FORMAT" in
		coverage-py | cobertura)
			file_format=$(detect_coverage_format "$file" 2>/dev/null) || file_format="$INPUT_FORMAT"
			;;
		*)
			file_format="$INPUT_FORMAT"
			;;
		esac
		if ! validate_coverage_file "$file" "$file_format"; then
			log_error "Coverage file is not valid $file_format: $file"
			exit 1
		fi
		# The merge rebuilds totals (lcov -a, or the fallback from DA lines),
		# which would hide a malformed input; read each report first (#1692).
		# coverage.py data files are SQLite, rendered and read after merging;
		# a format the readers do not know is left to the checks below. Each
		# is read as the format declared for it (as the convert step does).
		if ! is_coverage_py_data_file "$file" &&
			[[ "$(extract_coverage_percent "$file" "$file_format" 2>/dev/null)" == "${COVERAGE_INVALID:-invalid}" ]]; then
			refuse_unreadable_coverage "$file"
		fi
	done

	# Refuse an output nothing can produce before any merge work, so the
	# exit-2 contract holds even when the merge itself would fail first (for
	# example full LCOV without the lcov binary). Only formats whose merge
	# result is fixed are checked here; coverage-py/cobertura inputs can
	# merge to json or xml, so they are checked on the merged result below.
	if [[ -n "$OUTPUT_FORMAT" ]]; then
		case "$INPUT_FORMAT" in
		lcov) require_conversion_supported "lcov" "$OUTPUT_FORMAT" ;;
		istanbul | json) require_conversion_supported "istanbul" "$OUTPUT_FORMAT" ;;
		esac
	fi

	# Create temp file for merging in input format
	temp_merged=$(mktemp)
	trap 'rm -f "$temp_merged"' EXIT

	# Track the actual format of the merged temp file (may differ from INPUT_FORMAT)
	MERGED_FORMAT="$INPUT_FORMAT"

	# Merge based on input format
	case "$INPUT_FORMAT" in
	lcov)
		merge_lcov_files "$temp_merged" "${existing_files[@]}"
		MERGED_FORMAT="lcov"
		;;
	istanbul | json)
		# Only per-file Istanbul reports go to the map merge (#1776), under
		# either label. A coverage-summary.json holds percentages, not the
		# counts a merge adds up, and nyc would read its "total" as a source
		# file; under the json label the same holds for coverage.py JSON and
		# {"coverage": n}. One such report is passed through unchanged;
		# several cannot be merged. A report with a "total" is never a
		# per-file report, whatever rows stand beside it.
		single_layout=""
		not_maps=()
		for file in "${existing_files[@]}"; do
			layout=$(coverage_json_layout "$file") || layout="unparsable"
			if [[ "$layout" != istanbul-map ]]; then
				not_maps+=("$file")
				single_layout="$layout"
			fi
		done
		if ((${#not_maps[@]} == 0)); then
			merge_istanbul_files "$temp_merged" "${existing_files[@]}"
			MERGED_FORMAT="istanbul"
		elif ((${#existing_files[@]} == 1)); then
			cp "${existing_files[0]}" "$temp_merged"
			# A summary is an Istanbul report; any other JSON keeps the json
			# label, which the readers resolve by the report's shape.
			if [[ "$single_layout" == istanbul-summary ]]; then
				MERGED_FORMAT="istanbul"
			else
				MERGED_FORMAT="json"
			fi
		else
			log_error "Cannot merge ${#existing_files[@]} JSON coverage reports: ${not_maps[*]}"
			log_error "A report of percentages (an Istanbul coverage-summary.json, coverage.py JSON) has no per-file data to merge"
			log_error "Supply one such report, or per-file Istanbul reports (coverage-final.json)"
			exit 1
		fi
		;;
	coverage-py | cobertura)
		# Check if files are .coverage binary data files (for coverage combine)
		all_binary=true
		for file in "${existing_files[@]}"; do
			# Data files are SQLite; a ".coverage.json" report is not one
			if ! is_coverage_py_data_file "$file"; then
				all_binary=false
				break
			fi
		done

		if [[ ${#existing_files[@]} -eq 1 ]] && is_coverage_py_data_file "${existing_files[0]}"; then
			# A lone .coverage data file is SQLite; render it to a report so the
			# output is never binary data under a .json name (#1078)
			if ! command -v coverage &>/dev/null; then
				log_error "Cannot read coverage.py data file without the coverage CLI: ${existing_files[0]}"
				log_error "Install coverage, or produce a JSON/XML report in the test job instead"
				exit 1
			fi
			COVERAGE_FILE="${existing_files[0]}" render_coverage_py_data "$temp_merged"
		elif [[ ${#existing_files[@]} -eq 1 ]]; then
			cp "${existing_files[0]}" "$temp_merged"
			# Detect actual format of the copied report; only report formats
			# the rest of the pipeline reads may leave this branch. A
			# coverage.py JSON report keeps the json label it has always
			# merged to (the readers resolve json by the report's shape).
			MERGED_FORMAT=$(detect_coverage_format "$temp_merged" 2>/dev/null) || MERGED_FORMAT="$INPUT_FORMAT"
			[[ "$MERGED_FORMAT" == coverage-py ]] && MERGED_FORMAT="json"
			case "$MERGED_FORMAT" in
			json | istanbul | cobertura) ;;
			*)
				log_error "Cannot use a $MERGED_FORMAT file under the $INPUT_FORMAT label: ${existing_files[0]}"
				exit 1
				;;
			esac
		elif [[ "$all_binary" == "true" ]] && command -v coverage &>/dev/null; then
			# Only use coverage combine for actual .coverage binary files
			# Use --keep to preserve original files for debugging/re-runs
			coverage combine --keep "${existing_files[@]}"
			# Combined data lands in the default .coverage; render it the same
			# way a lone data file is rendered
			render_coverage_py_data "$temp_merged"
		else
			# Files are XML/JSON reports, not binary - can't use coverage combine
			log_error "Cannot merge ${#existing_files[@]} coverage-py/cobertura files"
			log_error "Files are XML/JSON reports, not .coverage binary data"
			log_error "To merge these files, convert to LCOV format first or use a single file"
			log_error "Rejected files: ${existing_files[*]}"
			exit 1
		fi
		;;
	*)
		log_error "Unsupported input format for merging: $INPUT_FORMAT"
		exit 1
		;;
	esac

	# Empty OUTPUT_FORMAT keeps whatever the merge produced (#1078)
	if [[ -z "$OUTPUT_FORMAT" ]]; then
		OUTPUT_FORMAT="$MERGED_FORMAT"
	fi

	# Determine output file if not specified
	if [[ -z "$OUTPUT_FILE" ]]; then
		OUTPUT_FILE=$(merged_output_name "$OUTPUT_FORMAT")
	fi

	# Convert to output format if different from merged format
	if [[ "$MERGED_FORMAT" != "$OUTPUT_FORMAT" ]]; then
		# Fail by name when no converter exists; a runtime failure of an
		# implemented converter (missing tool) stays exit 1 below
		require_conversion_supported "$MERGED_FORMAT" "$OUTPUT_FORMAT"

		log_info "Converting from $MERGED_FORMAT to $OUTPUT_FORMAT..."
		# Convert into a scratch file and move it into place only on success,
		# so a failed conversion never leaves a partial or stale OUTPUT_FILE
		temp_converted="${temp_merged}.converted"
		if convert_coverage "$temp_merged" "$temp_converted" "$MERGED_FORMAT" "$OUTPUT_FORMAT"; then
			# A converter that cannot read this report layout may still exit 0
			# with a header-only file; hold it to the same content check as
			# an input before it becomes the report
			if ! validate_coverage_file "$temp_converted" "$OUTPUT_FORMAT"; then
				rm -f "$temp_converted"
				log_error "Conversion produced no usable $OUTPUT_FORMAT report from $MERGED_FORMAT input"
				exit 1
			fi
			mv "$temp_converted" "$OUTPUT_FILE"
			log_info "Conversion successful"
		else
			rm -f "$temp_converted"
			log_error "Conversion failed: cannot convert from $MERGED_FORMAT to $OUTPUT_FORMAT"
			log_error "Merged file was: $temp_merged"
			log_error "This would produce an incorrectly labeled output file"
			exit 1
		fi
	else
		cp "$temp_merged" "$OUTPUT_FILE"
	fi

	if [[ -f "$OUTPUT_FILE" ]]; then
		log_success "Merged coverage written to: $OUTPUT_FILE"
		set_github_output "merged-coverage-file" "$OUTPUT_FILE"
		set_github_output "merged-format" "$OUTPUT_FORMAT"

		# Extract coverage percentage; an unreadable one is never a percentage
		# (#1692): the step fails before the threshold check or the badge.
		# The file is read as the format this step reports for it (#1776),
		# not detected again from a name the caller may have chosen.
		if ! coverage_percent=$(extract_coverage_percent "$OUTPUT_FILE" "$OUTPUT_FORMAT"); then
			refuse_unreadable_coverage "the merged report $OUTPUT_FILE"
		fi
		set_github_output "coverage-percent" "$coverage_percent"
		log_info "Combined coverage: ${coverage_percent}%"

		# Valid LCOV with no measured lines is 0% by arithmetic; say so rather
		# than let it pass as a quiet green (#1078)
		if [[ "$OUTPUT_FORMAT" == "lcov" ]]; then
			read -r lines_found _ < <(_lcov_read_metrics "$OUTPUT_FILE")
			if [[ "$lines_found" == 0 ]]; then
				echo "::warning::merged LCOV has no lines found (LF total 0); coverage is 0%"
				log_warn "No instrumented lines in: ${existing_files[*]}"
			fi
		fi
	else
		log_error "Failed to create merged coverage file"
		exit 1
	fi
	;;

convert)
	: "${INPUT_FILE:=}"
	: "${INPUT_FORMAT:=auto}"
	: "${OUTPUT_FORMAT:=lcov}"
	: "${OUTPUT_FILE:=}"

	if [[ -z "$INPUT_FILE" ]] || [[ ! -f "$INPUT_FILE" ]]; then
		log_error "Input file not found: $INPUT_FILE"
		exit 1
	fi

	# Determine output file if not specified
	if [[ -z "$OUTPUT_FILE" ]]; then
		case "$OUTPUT_FORMAT" in
		json) OUTPUT_FILE="coverage.json" ;;
		lcov) OUTPUT_FILE="coverage.lcov" ;;
		cobertura) OUTPUT_FILE="coverage.xml" ;;
		*) OUTPUT_FILE="coverage.out" ;;
		esac
	fi

	if [[ "$INPUT_FORMAT" == "auto" ]]; then
		INPUT_FORMAT=$(detect_coverage_format "$INPUT_FILE") || {
			log_error "Cannot detect coverage format: $INPUT_FILE"
			exit 1
		}
		# A detected coverage.py JSON report is a JSON report: it converts
		# under the json label the merge step gives it, whatever its
		# whitespace, so json output is a validated copy (#1776). A SQLite
		# data file and a declared coverage-py keep the coverage-py
		# conversions.
		if [[ "$INPUT_FORMAT" == coverage-py ]] && ! is_coverage_py_data_file "$INPUT_FILE"; then
			INPUT_FORMAT="json"
		fi
	fi
	require_conversion_supported "$INPUT_FORMAT" "$OUTPUT_FORMAT"

	# The converters drop data they do not use, which would hide a malformed
	# total; the input must be readable as a whole first (#1692), read as the
	# format the caller declared. A coverage.py data file is SQLite, not a
	# report: the coverage CLI reads it, and its output is checked below.
	readable_status=0
	if ! is_coverage_py_data_file "$INPUT_FILE"; then
		coverage_report_readable "$INPUT_FILE" "$INPUT_FORMAT" >/dev/null || readable_status=$?
	fi
	if ((readable_status == 1)); then
		log_error "The coverage report is unreadable: $INPUT_FILE"
		exit 1
	fi

	log_info "Converting $INPUT_FILE to $OUTPUT_FORMAT..."

	# Same scratch-and-validate discipline as the merge step: never publish a
	# header-only file a converter exited 0 with, and never clobber
	# OUTPUT_FILE on failure
	temp_converted=$(mktemp)
	trap 'rm -f "$temp_converted"' EXIT
	if ! convert_coverage "$INPUT_FILE" "$temp_converted" "$INPUT_FORMAT" "$OUTPUT_FORMAT"; then
		log_error "Failed to convert coverage"
		exit 1
	fi
	if ! validate_coverage_file "$temp_converted" "$OUTPUT_FORMAT"; then
		log_error "Conversion produced no usable $OUTPUT_FORMAT report from $INPUT_FORMAT input"
		exit 1
	fi
	# What every later reader will make of the converted file (#1692), read
	# as the declared output format; "json" is the input's JSON report copied
	# under that label, so it is read as the input's format.
	output_reader="$OUTPUT_FORMAT"
	[[ "$OUTPUT_FORMAT" == json ]] && output_reader="$INPUT_FORMAT"
	readable_status=0
	coverage_report_readable "$temp_converted" "$output_reader" >/dev/null || readable_status=$?
	if ((readable_status == 1)); then
		log_error "Conversion produced an unreadable $OUTPUT_FORMAT report from $INPUT_FORMAT input"
		exit 1
	fi
	mv "$temp_converted" "$OUTPUT_FILE"
	log_success "Converted coverage written to: $OUTPUT_FILE"
	set_github_output "converted-file" "$OUTPUT_FILE"
	;;

summary)
	: "${COVERAGE_FILE:=}"
	: "${COVERAGE_PERCENT:=}"
	# The merge step's merged-format: the summary reads the file as the merge
	# did (#1776). Empty or auto (a direct call) detects the format.
	: "${COVERAGE_FORMAT:=auto}"
	case "$COVERAGE_FORMAT" in
	auto | json | istanbul | coverage-py | cobertura | lcov) ;;
	*)
		log_error "Invalid COVERAGE_FORMAT: $COVERAGE_FORMAT (must be json, istanbul, coverage-py, cobertura, lcov, or auto)"
		exit 1
		;;
	esac

	add_github_summary "## Coverage Summary"
	add_github_summary ""

	# Initialize coverage variables before extraction
	COVERAGE_LINES=""
	COVERAGE_BRANCHES=""
	COVERAGE_FUNCTIONS=""
	COVERAGE_STATEMENTS=""

	if [[ -n "$COVERAGE_FILE" ]] && [[ -f "$COVERAGE_FILE" ]]; then
		# Extract detailed metrics. A report no reader can read (a format
		# without one, or an Istanbul report with neither a summary nor
		# per-file totals) has no percentage: unreadable, never the 0 the
		# values start from (#1776).
		COVERAGE_READER=""
		if ! extract_coverage_details "$COVERAGE_FILE" "$COVERAGE_FORMAT" || [[ -z "$COVERAGE_READER" ]]; then
			COVERAGE_LINES="${COVERAGE_INVALID:-invalid}"
		fi

		add_github_summary "| Metric | Coverage |"
		add_github_summary "|--------|----------|"

		# A metric the file does not measure renders as n/a, not 0% (#1078);
		# istanbul's "Unknown" (an empty coverage map) is not measured either.
		# Lines is always measured, so a 0 there is a real 0%; for the other
		# rows a bare "0" is extract_coverage_details' initial value for a
		# metric the format never set, and is hidden as before. An Istanbul
		# summary states all four metrics, so its 0 is a real 0% on every
		# row (#1776).
		summary_zero="false"
		[[ "$COVERAGE_READER" == istanbul-summary ]] && summary_zero="true"
		add_summary_metric() {
			local label="$1" value="$2" show_zero="${3:-false}"
			if [[ "$value" == "${COVERAGE_NOT_MEASURED:-n/a}" || "$value" == "${COVERAGE_UNKNOWN:-Unknown}" ]]; then
				add_github_summary "| $label | ${COVERAGE_NOT_MEASURED:-n/a} |"
			elif [[ "$value" == "${COVERAGE_INVALID:-invalid}" ]]; then
				# A value the file holds but not as a number (#1692).
				github_annotation "::warning::The coverage report's ${label} value is not a number"
				add_github_summary "| $label | ⚠️ unreadable |"
			elif [[ -n "$value" ]] && { [[ "$value" != "0" ]] || [[ "$show_zero" == "true" ]]; }; then
				add_github_summary "| $label | ${value}% |"
			fi
		}
		add_summary_metric "Lines" "$COVERAGE_LINES" true
		# coverage.py now reports n/a for unmeasured branches, so its zero
		# is also a real 0% (#1719). Functions and statements still default to 0.
		branch_zero="$summary_zero"
		[[ "$COVERAGE_READER" == coverage-py ]] && branch_zero="true"
		add_summary_metric "Branches" "$COVERAGE_BRANCHES" "$branch_zero"
		add_summary_metric "Functions" "$COVERAGE_FUNCTIONS" "$summary_zero"
		add_summary_metric "Statements" "$COVERAGE_STATEMENTS" "$summary_zero"

		set_github_output "lines-coverage" "$COVERAGE_LINES"
		set_github_output "branches-coverage" "$COVERAGE_BRANCHES"
		set_github_output "functions-coverage" "$COVERAGE_FUNCTIONS"
	elif [[ -n "$COVERAGE_PERCENT" ]]; then
		add_github_summary "**Overall Coverage:** ${COVERAGE_PERCENT}%"
	else
		add_github_summary "> No coverage data available."
	fi

	add_github_summary ""
	;;

*)
	die_unknown_step "$STEP"
	;;
esac

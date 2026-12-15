#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Test runner and coverage format detection utilities
#
# Usage:
#   source "$(dirname "${BASH_SOURCE:-$0}")/detect.sh"
#   runner=$(detect_test_runner)

# Prevent multiple sourcing
[[ -n "${_LGTM_CI_TESTING_DETECT_LOADED:-}" ]] && return 0
readonly _LGTM_CI_TESTING_DETECT_LOADED=1

# =============================================================================
# Test runner detection
# =============================================================================

# Detect the appropriate test runner based on project files
# Usage: detect_test_runner [directory]
# Output: pytest|vitest|playwright|unknown
detect_test_runner() {
	local dir="${1:-.}"

	# Check for Python test indicators
	if [[ -f "$dir/pytest.ini" ]]; then
		echo "pytest"
		return 0
	fi
	if [[ -f "$dir/pyproject.toml" ]] && grep -q '\[tool\.pytest' "$dir/pyproject.toml" 2>/dev/null; then
		echo "pytest"
		return 0
	fi
	# Check for tests directory with Python files (independent of pyproject.toml/setup.py)
	if [[ -d "$dir/tests" ]] && find "$dir/tests" \( -name "test_*.py" -o -name "*_test.py" \) 2>/dev/null | head -1 | grep -q .; then
		echo "pytest"
		return 0
	fi

	# Check for Playwright indicators
	if [[ -f "$dir/playwright.config.ts" ]] || [[ -f "$dir/playwright.config.js" ]]; then
		echo "playwright"
		return 0
	fi

	# Check for Vitest indicators
	if [[ -f "$dir/vitest.config.ts" ]] || [[ -f "$dir/vitest.config.js" ]] || [[ -f "$dir/vitest.config.mts" ]]; then
		echo "vitest"
		return 0
	fi

	# Check for vitest in package.json
	if [[ -f "$dir/package.json" ]]; then
		if grep -q '"vitest"' "$dir/package.json" 2>/dev/null; then
			echo "vitest"
			return 0
		fi
		# Check for playwright in dependencies
		if grep -q '"@playwright/test"' "$dir/package.json" 2>/dev/null; then
			echo "playwright"
			return 0
		fi
	fi

	echo "unknown"
	return 1
}

# Detect all available test runners in a project
# Usage: detect_all_runners [directory]
# Output: space-separated list of runners
detect_all_runners() {
	local dir="${1:-.}"
	local runners=""

	# Check for pytest
	if [[ -f "$dir/pytest.ini" ]]; then
		runners="pytest"
	elif [[ -f "$dir/pyproject.toml" ]] && grep -q '\[tool\.pytest' "$dir/pyproject.toml" 2>/dev/null; then
		runners="pytest"
	elif [[ -d "$dir/tests" ]] && find "$dir/tests" \( -name "test_*.py" -o -name "*_test.py" \) 2>/dev/null | head -1 | grep -q .; then
		runners="pytest"
	fi

	# Check for vitest
	if [[ -f "$dir/vitest.config.ts" ]] || [[ -f "$dir/vitest.config.js" ]] || [[ -f "$dir/vitest.config.mts" ]]; then
		runners="${runners:+$runners }vitest"
	elif [[ -f "$dir/package.json" ]] && grep -q '"vitest"' "$dir/package.json" 2>/dev/null; then
		runners="${runners:+$runners }vitest"
	fi

	# Check for playwright
	if [[ -f "$dir/playwright.config.ts" ]] || [[ -f "$dir/playwright.config.js" ]]; then
		runners="${runners:+$runners }playwright"
	elif [[ -f "$dir/package.json" ]] && grep -q '"@playwright/test"' "$dir/package.json" 2>/dev/null; then
		runners="${runners:+$runners }playwright"
	fi

	echo "$runners"
}

# =============================================================================
# Coverage format detection
# =============================================================================

# Internal: does any of the first N lines match an ERE? One awk process, so
# a huge line cannot SIGPIPE a head|grep pipeline under pipefail (#1078).
# Usage: _head_matches "file" 20 'regex'
_head_matches() {
	awk -v max="$2" -v re="$3" 'NR > max { exit } $0 ~ re { found = 1; exit } END { exit !found }' "$1" 2>/dev/null
}

# Classify a JSON coverage report by its shape: the one place the JSON
# layouts are told apart (#1776). detect_coverage_format, the readers in
# coverage/extract.sh and the merge step all ask here, so a report is never
# one layout to the merge and another to the summary.
# Usage: coverage_json_layout "coverage-summary.json"
# Output: one of
#   istanbul-summary  Istanbul's json-summary reporter (Vitest's
#                     coverage-summary.json): a "total" object in which at
#                     least one of lines, statements, functions and branches
#                     is an object with a "pct". The readers require all four.
#   coverage-py       coverage.py's JSON report: a "totals" object, or a
#                     "meta" object with a "version".
#   istanbul-map      a per-file Istanbul report: an entry with a
#                     "statementMap" or a "path" (coverage-final.json) or with
#                     per-file "lines" totals, and no "total" key.
#   generic           {"coverage": n}.
#   none              one JSON document that is none of these: not a
#                     coverage report.
# A "total" key is the summary reporter's aggregate. A report that has one
# is a summary or nothing: when the aggregate is empty or malformed, the
# per-file rows beside it are not read as a per-file report in its place.
#   unparsable        not one JSON document (empty, truncated, two documents,
#                     not JSON), or no jq to read it.
# Returns: 0, or 1 with "unparsable" for a missing file.
coverage_json_layout() {
	local file="${1:-}" layout=""
	if [[ ! -f "$file" ]]; then
		echo "unparsable"
		return 1
	fi
	# Slurped, so an empty file and a second document are seen as such.
	if command -v jq >/dev/null 2>&1; then
		layout=$(jq -r -s '
			def metric: type == "object" and has("pct");
			if length != 1 then "unparsable"
			else .[0]
				| if type != "object" then "none"
				elif (.total | type) == "object"
					and (.total | [.lines?, .statements?, .functions?, .branches?] | any(metric))
				then "istanbul-summary"
				elif (.totals | type) == "object"
					or ((.meta | type) == "object" and (.meta | has("version")))
				then "coverage-py"
				elif (has("total") | not)
					and any(.[]; type == "object"
						and (has("statementMap") or has("lines") or (.path? | type) == "string"))
				then "istanbul-map"
				elif has("coverage") then "generic"
				else "none" end
			end' "$file" 2>/dev/null) || layout=""
	fi
	echo "${layout:-unparsable}"
}

# Internal: the format label of a JSON report, from its layout.
# Usage: _detect_json_format "coverage.json"
# Output: coverage-py|istanbul|json
_detect_json_format() {
	local file="$1"
	case "$(coverage_json_layout "$file")" in
	coverage-py) echo "coverage-py" ;;
	istanbul-summary | istanbul-map) echo "istanbul" ;;
	unparsable)
		# No jq, or not one JSON document: the first lines decide, as they
		# did before the layouts were read by shape. No reader accepts such a
		# file; the label only names what it looks like.
		# Use grep -E with POSIX character classes for portability (BSD/macOS)
		if _head_matches "$file" 5 '"meta"[[:space:]]*:[[:space:]]*\\{.*"version"'; then
			echo "coverage-py"
		elif _head_matches "$file" 20 '"path"[[:space:]]*:[[:space:]]*"|"statementMap"[[:space:]]*:'; then
			echo "istanbul"
		else
			echo "json"
		fi
		;;
	*) echo "json" ;;
	esac
}

# Detect coverage format from file extension or content
# Usage: detect_coverage_format "coverage.xml"
# Output: cobertura|clover|xml|coverage-py|istanbul|json|lcov|html|unknown
#         A JSON report is coverage-py or istanbul by its shape
#         (coverage_json_layout): an Istanbul coverage-summary.json and a
#         per-file coverage-final.json are both istanbul. json is left for
#         {"coverage": n} and for JSON that is no coverage report.
detect_coverage_format() {
	local file="${1:-}"

	if [[ ! -f "$file" ]]; then
		echo "unknown"
		return 1
	fi

	# Check for Python .coverage* binary files first (before extension-based detection)
	local basename
	basename=$(basename "$file")
	if [[ "$basename" == .coverage* ]]; then
		echo "coverage-py"
		return 0
	fi

	# Check by extension first
	case "${file##*.}" in
	xml)
		# Determine if cobertura or clover format
		# Use grep -E with POSIX alternation for portability (BSD/macOS)
		if _head_matches "$file" 20 '<coverage.*line-rate|<coverage.*lines-valid|<package.*name='; then
			echo "cobertura"
		elif _head_matches "$file" 20 '<coverage.*clover'; then
			echo "clover"
		else
			echo "xml"
		fi
		return 0
		;;
	json)
		# coverage.py, an Istanbul summary or per-file map, or plain json
		_detect_json_format "$file"
		return 0
		;;
	lcov | info)
		echo "lcov"
		return 0
		;;
	html)
		echo "html"
		return 0
		;;
	esac

	# Check content for format detection
	local first_line
	first_line=$(head -1 "$file")

	if [[ "$first_line" == "TN:"* ]] || [[ "$first_line" == "SF:"* ]]; then
		echo "lcov"
		return 0
	fi

	if [[ "$first_line" == "<?xml"* ]] || [[ "$first_line" == "<coverage"* ]]; then
		if grep -qE 'line-rate|lines-valid' "$file" 2>/dev/null; then
			echo "cobertura"
		elif grep -qE '<coverage.*clover' "$file" 2>/dev/null; then
			echo "clover"
		else
			echo "xml"
		fi
		return 0
	fi

	if [[ "$first_line" == "{"* ]]; then
		# The same layouts as under a .json name
		_detect_json_format "$file"
		return 0
	fi

	echo "unknown"
	return 1
}

# Check whether a file is a coverage.py data file (SQLite), as opposed to a
# JSON/XML report it generated. The name is not enough: detect_coverage_format
# labels both ".coverage" and a ".coverage.json" report "coverage-py".
# Usage: is_coverage_py_data_file ".coverage"
is_coverage_py_data_file() {
	local file="${1:-}"
	[[ -f "$file" ]] || return 1
	[[ "$(head -c 15 "$file" 2>/dev/null)" == "SQLite format 3" ]]
}

# Check that a coverage file's content matches the format it was detected as.
# detect_coverage_format trusts the extension, so a `.info` full of garbage
# still reads as lcov; this is the content check callers run before trusting
# a detected format (#1078).
# Usage: validate_coverage_file "coverage.info" "lcov"
# Returns: 0 when the content is plausible for the format, 1 with a reason on
#          stderr otherwise. Formats without a cheap content check pass.
validate_coverage_file() {
	local file="${1:-}"
	local format="${2:-}"

	if [[ ! -f "$file" ]]; then
		echo "coverage file not found: $file" >&2
		return 1
	fi

	case "$format" in
	lcov)
		# A record starts with TN: or SF:; at least one SF/end_of_record pair
		# must exist, or there is nothing to measure.
		local first_line
		first_line=$(grep -m1 -v '^[[:space:]]*$' "$file" || true)
		if [[ ! "$first_line" =~ ^(TN|SF): ]]; then
			echo "invalid lcov: first record must start with TN: or SF: (got '${first_line:0:40}') - $file" >&2
			return 1
		fi
		if ! grep -q '^SF:' "$file" || ! grep -q '^end_of_record' "$file"; then
			echo "invalid lcov: no SF:/end_of_record records - $file" >&2
			return 1
		fi
		# Every producer writes line records (DA) and totals (LF/LH); a file
		# with neither is truncated, not a 0% report
		if ! grep -qE '^(DA|LF):' "$file"; then
			echo "invalid lcov: no DA:/LF: line records - $file" >&2
			return 1
		fi
		;;
	json | istanbul | coverage-py)
		# Only the coverage-py label covers the SQLite data file; a json or
		# istanbul label is a claim that the content is a JSON report
		[[ "$format" == "coverage-py" ]] && is_coverage_py_data_file "$file" && return 0
		# Must parse, and must look like one of the report layouts the
		# extractors read: coverage.py (.totals), istanbul summary (.total),
		# istanbul per-file entries (.statementMap/.lines) or generic
		# {"coverage": n}. Unrelated JSON would otherwise read as 0%.
		local layout
		layout=$(coverage_json_layout "$file") || layout="unparsable"
		if [[ "$layout" == none || "$layout" == unparsable ]] || ! jq -e '
			type == "object" and (
				(.totals | type == "object")
				or (.total | type == "object")
				or (.coverage | type == "number")
				or ([.[] | objects | has("statementMap") or has("lines")] | any)
			)' "$file" >/dev/null 2>&1; then
			# A "total" that is no summary aggregate (empty, or without a
			# percentage) is named: the per-file rows beside it are not read in
			# its place (#1776).
			if [[ "$layout" == none ]] && jq -e 'has("total")' "$file" >/dev/null 2>&1; then
				echo "invalid json: \"total\" is not an Istanbul summary total (no lines, statements, functions or branches percentage) - $file" >&2
			else
				echo "invalid json: not a parsable coverage report (expected .totals, .total, .coverage or per-file entries) - $file" >&2
			fi
			return 1
		fi
		# An istanbul label claims an Istanbul report: a summary (.total) or
		# per-file entries. A coverage.py or {"coverage": n} report under it
		# is neither, and must not be read as a per-file report without
		# totals, which is 0% (#1776).
		if [[ "$format" == "istanbul" && "$layout" != istanbul-summary && "$layout" != istanbul-map ]]; then
			echo "invalid istanbul: not an Istanbul report (expected .total or per-file entries) - $file" >&2
			return 1
		fi
		;;
	cobertura | clover | xml)
		# Cheap shape check only: a <coverage> element within the first 20
		# lines (minified output keeps it on the XML declaration's line). One
		# awk process, so no head|grep pipe to SIGPIPE under pipefail.
		if ! _head_matches "$file" 20 '<coverage[[:space:]>]'; then
			echo "invalid xml: no <coverage> root element - $file" >&2
			return 1
		fi
		;;
	esac

	return 0
}

# Detect if a coverage file is from Python (coverage.py) or JavaScript (istanbul/v8)
# Usage: detect_coverage_source "coverage.json"
# Output: python|javascript|php|java|unknown
detect_coverage_source() {
	local file="${1:-}"

	if [[ ! -f "$file" ]]; then
		echo "unknown"
		return 1
	fi

	local format
	format=$(detect_coverage_format "$file")

	case "$format" in
	coverage-py)
		# Binary .coverage files are always Python - no grep needed
		echo "python"
		return 0
		;;
	cobertura)
		# Check for Python-specific patterns (use ERE for portability)
		if grep -qE '\.py("|$)' "$file" 2>/dev/null; then
			echo "python"
			return 0
		fi
		;;
	clover)
		# Clover can be from PHP (PHPUnit) or Java - check file extensions
		if grep -qE '\.php("|$)' "$file" 2>/dev/null; then
			echo "php"
			return 0
		elif grep -qE '\.java("|$)' "$file" 2>/dev/null; then
			echo "java"
			return 0
		fi
		;;
	istanbul)
		echo "javascript"
		return 0
		;;
	lcov)
		# Check file extensions in the lcov report
		if grep -E '^SF:.*\.(ts|tsx|js|jsx|mjs|cjs)$' "$file" 2>/dev/null | head -1 | grep -q .; then
			echo "javascript"
		elif grep -E '^SF:.*\.py$' "$file" 2>/dev/null | head -1 | grep -q .; then
			echo "python"
		else
			echo "unknown"
		fi
		return 0
		;;
	esac

	echo "unknown"
	return 1
}

# =============================================================================
# Export functions
# =============================================================================
export -f detect_test_runner detect_all_runners
export -f _head_matches coverage_json_layout _detect_json_format detect_coverage_format
export -f is_coverage_py_data_file validate_coverage_file detect_coverage_source

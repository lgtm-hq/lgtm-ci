#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Coverage extraction utilities
#
# Usage:
#   source "$(dirname "${BASH_SOURCE:-$0}")/extract.sh"
#   percent=$(extract_coverage_percent "coverage.json")

# Prevent multiple sourcing
[[ -n "${_LGTM_CI_TESTING_COVERAGE_EXTRACT_LOADED:-}" ]] && return 0
readonly _LGTM_CI_TESTING_COVERAGE_EXTRACT_LOADED=1

# Get directory of this script for sourcing dependencies
_LGTM_CI_TESTING_COV_EXTRACT_DIR="$(cd "$(dirname "${BASH_SOURCE:-$0}")/.." && pwd)"

# Source detect.sh for format detection (required dependency)
# shellcheck source=../detect.sh
if [[ -f "$_LGTM_CI_TESTING_COV_EXTRACT_DIR/detect.sh" ]]; then
	source "$_LGTM_CI_TESTING_COV_EXTRACT_DIR/detect.sh"
else
	echo "Error: Required dependency detect.sh not found at $_LGTM_CI_TESTING_COV_EXTRACT_DIR/detect.sh" >&2
	return 1
fi

# Value extract_coverage_details assigns to a metric the coverage file does not
# measure (for example branches in line-only LCOV). Consumers must treat it as
# "unknown", not as 0%.
readonly COVERAGE_NOT_MEASURED="n/a"

# Value extract_coverage_details assigns to a metric the coverage file holds
# in a form that is not a number (#1692): an LCOV count such as BRF:oops or
# LH:1junk, a Cobertura rate such as line-rate="1..0", a hit count above its
# total, or a line total the format requires but the file lacks. Consumers
# must treat it as unreadable: never 0, never n/a, never a pass.
readonly COVERAGE_INVALID="invalid"

# Value the Istanbul summary readers pass through for istanbul's blank metric
# (an empty coverage map: "pct": "Unknown" beside a total and a covered count
# of 0). Not measured, as n/a is: never 0, never a pass.
readonly COVERAGE_UNKNOWN="Unknown"

# Internal: read LCOV totals record by record, checking each record before it
# is added (#1692).
# Usage: _lcov_read_metrics "coverage.info"
# Output: one line, "LF LH BRF BRH FNF FNH": each metric's pair of sums,
# "absent absent" when no record measures it, or "invalid invalid".
#
# A record runs from SF: to end_of_record. A metric is invalid when any
# record gives one of its totals twice, a total that is not a whole number
# of at most nine digits, a hit total without its found total (or the
# reverse) or more hits than found, or when a record has its data lines
# (DA; BRDA; FN, FNDA, FNL, FNA) but not its totals. Every record needs LF
# and LH: lcov/geninfo, c8/istanbul, cargo-llvm-cov (llvm-cov export) and
# gcov2lcov all write them, LF:0/LH:0 for a file with no lines. A total key
# in the wrong case or with spaces (lf:90, "LF :90"), a total or data line
# outside a record, other text outside a record, a record never closed and
# an end_of_record without its SF: make the metrics they touch invalid
# rather than dropping a record. Other keys inside a record (TN, VER, MC*
# and later additions) are ignored; a CR before the newline and a byte-order
# mark at the start of the file are allowed. DA/BRDA/FN lines are not checked
# against the totals: the totals alone are what every reader sums.
#
# A NUL byte anywhere makes every metric invalid before awk reads the file:
# BWK awk (macOS) ends a line at a NUL, so LH:10<NUL>junk would read as
# LH:10 (#1692 review). The program is POSIX awk (no interval expressions,
# arrays cleared key by key, sums printed with %.0f, never %d, which can
# wrap past 2^31); it was run here with BWK awk 20200816 (macOS) and runs on
# the runner's awk in CI.
_lcov_read_metrics() {
	local file="${1:-}"
	# shellcheck disable=SC2094 # both only read the file: tr strips NULs, cmp compares
	if ! LC_ALL=C tr -d '\000' <"$file" | cmp -s - "$file"; then
		echo "invalid invalid invalid invalid invalid invalid"
		return 0
	fi
	awk -v bom="$(printf '\357\273\277')" '
		function forget(k) { for (k in seen) delete seen[k]; for (k in val) delete val[k]; for (k in has) delete has[k] }
		function close_record(i, found, hit) {
			for (i = 1; i <= 3; i++) {
				found = fkey[i]; hit = hkey[i]
				if ((found in seen) != (hit in seen)) bad[i] = 1
				else if (found in seen) {
					if (val[hit] > val[found]) bad[i] = 1
					else { sum[found] += val[found]; sum[hit] += val[hit]; present[i] = 1 }
				} else if (i == 1 || (i in has)) bad[i] = 1
			}
			forget()
		}
		BEGIN {
			split("LF BRF FNF", fkey, " "); split("LH BRH FNH", hkey, " ")
			for (i = 1; i <= 3; i++) { metric[fkey[i]] = i; metric[hkey[i]] = i }
			data["DA"] = 1; data["BRDA"] = 2; data["FN"] = 3; data["FNDA"] = 3; data["FNL"] = 3; data["FNA"] = 3
			open = 0
		}
		{
			line = $0
			sub(/\r$/, "", line)
			if (NR == 1 && index(line, bom) == 1) line = substr(line, length(bom) + 1)
			if (line ~ /^[ \t]*$/) next
			colon = index(line, ":")
			key = colon ? substr(line, 1, colon - 1) : line
			value = colon ? substr(line, colon + 1) : ""
			norm = toupper(key)
			gsub(/[ \t]/, "", norm)
			if (key == "SF") { if (open) { bad[1] = bad[2] = bad[3] = 1; forget() }; open = 1; next }
			if (key == "end_of_record") { if (open) close_record(); else bad[1] = 1; open = 0; next }
			if (key == "TN") next
			if ((norm in metric) && key != norm) { bad[metric[norm]] = 1; next }
			if (key in metric) {
				if (!open || (key in seen) || value !~ /^[0-9]+$/ || length(value) > 9) bad[metric[key]] = 1
				else { seen[key] = 1; val[key] = value + 0 }
				next
			}
			if (key in data) { if (open) has[data[key]] = 1; else bad[data[key]] = 1; next }
			if (!open) bad[1] = 1
		}
		END {
			if (open) bad[1] = bad[2] = bad[3] = 1
			for (i = 1; i <= 3; i++) {
				if (i in bad) pair = "invalid invalid"
				else if (i in present) pair = sprintf("%.0f %.0f", sum[fkey[i]], sum[hkey[i]])
				else pair = "absent absent"
				printf "%s%s", (i > 1 ? " " : ""), pair
			}
			printf "\n"
		}
	' "$file"
}

# Internal: one LCOV percentage from its found and hit totals.
# Usage: _lcov_percent FOUND HIT IF_ABSENT IF_ZERO
# A pair with an invalid total, a hit total without a found one (or the
# reverse), or more hits than found is invalid. With neither total in the
# file it prints IF_ABSENT, and with a found total of 0 it prints IF_ZERO.
_lcov_percent() {
	local found="$1" hit="$2" if_absent="$3" if_zero="$4"
	if [[ "$found" == absent && "$hit" == absent ]]; then
		echo "$if_absent"
	elif [[ ! "$found" =~ ^[0-9]+$ || ! "$hit" =~ ^[0-9]+$ ]] || ((hit > found)); then
		echo "$COVERAGE_INVALID"
	elif ((found == 0)); then
		echo "$if_zero"
	else
		awk -v h="$hit" -v f="$found" 'BEGIN { printf "%.2f", (h / f) * 100 }'
	fi
}

# Internal: the line and branch rates of a Cobertura report's root element.
# Usage: _cobertura_rates "coverage.xml"
# Output: "LINE BRANCH", each a percentage with two decimals, "absent" or
# "invalid" (cobertura_rates.py: a real XML parse of the document root, which
# must be one <coverage> element; scientific notation such as coverage.py's
# 1.234e-05 is converted, a rate outside 0..1 is invalid). Without a python3
# both rates are invalid: the report cannot be read safely.
_cobertura_rates() {
	local file="${1:-}"
	if ! command -v python3 >/dev/null 2>&1; then
		echo "::warning::No python3 on this runner; the Cobertura report cannot be read" >&2
		echo "$COVERAGE_INVALID $COVERAGE_INVALID"
		return 0
	fi
	python3 -I "${_LGTM_CI_TESTING_COV_EXTRACT_DIR}/cobertura_rates.py" "$file" ||
		echo "$COVERAGE_INVALID $COVERAGE_INVALID"
}

# jq definitions shared with generate-coverage-comment.sh, so the comment
# and every other consumer judge a JSON report the same way (#1692).
#
#   pct_ok    a number from 0 to 100
#   count_ok  a whole number from 0 to 999999999 (jq turns 1e400 into the
#             largest double, which is not one): a count of lines, branches
#             or functions
#   hits_ok   an execution counter: a whole number from 0 to 2^53 - 1
#             (9007199254740991, JavaScript's Number.MAX_SAFE_INTEGER).
#             Istanbul counts executions in JavaScript doubles, so no larger
#             count is written exactly, and jq's doubles hold every count up
#             to it exactly; nothing adds counters up here
#   coverage_py_branches_ok   (input: coverage.py .totals) every branch key
#             the report holds is readable and they agree: counts are
#             counts, percentages are percentages, num_branches and
#             covered_branches come together with covered <= num, and the
#             missing and partial counts only with them. Covered and
#             missing_branches add up to num, partial is at most the
#             branches not covered, and a branch percentage is
#             within 0.5 of covered / num * 100 (room for a rounded display
#             value; 100 when the code has no branch). Two branch
#             percentages are within 0.5 of each other, counts or not
#             (#1720). A report without branch keys passes: it did not
#             measure branches.
# shellcheck disable=SC2016,SC2089 # a jq program: its quotes are jq's, not shell's
_COVERAGE_JQ_DEFS='
def pct_ok: type == "number" and . >= 0 and . <= 100;
def count_ok: type == "number" and . >= 0 and . == floor and . <= 999999999;
def hits_ok: type == "number" and . >= 0 and . == floor and . <= 9007199254740991;
# The blank istanbul summary metric: what istanbul-reports writes for every
# metric of an empty coverage map (no file covered). Not measured, as on main.
def blank_metric: type == "object" and .pct == "Unknown" and .total == 0 and .covered == 0;
# A per-file istanbul report (coverage-final.json): every statement start
# line is a count and every statement hit count an execution counter (#1692).
# A file without statements passes.
def istanbul_statements_ok:
	[to_entries[] | select(.key != "total") | .value | objects | select(has("statementMap") or has("s"))]
	| all((.statementMap | type) == "object" and ((.s // {}) | type) == "object"
		and ([.statementMap[] | .start.line?] | all(count_ok))
		and ([(.s // {})[]] | all(hits_ok)));
def coverage_py_branches_ok:
	. as $t
	| def present(keys): [keys[] | . as $k | select($t | has($k)) | $t[$k]];
	(present(["num_branches", "covered_branches", "missing_branches", "num_partial_branches"])
		| all(count_ok))
	and (present(["percent_covered_branches", "percent_branches_covered"]) | all(pct_ok))
	and (present(["percent_covered_branches", "percent_branches_covered"])
		| length < 2 or (.[0] - .[1] | (if . < 0 then -. else . end) <= 0.5))
	and (has("num_branches") == has("covered_branches"))
	and (has("num_branches") or ((has("missing_branches") or has("num_partial_branches")) | not))
	and (if has("num_branches") and (.num_branches | count_ok) and (.covered_branches | count_ok)
		then .covered_branches <= .num_branches
			and ((has("missing_branches") | not) or .covered_branches + .missing_branches == .num_branches)
			and ((has("num_partial_branches") | not) or .num_partial_branches <= .num_branches - .covered_branches)
			and ((if .num_branches > 0 then .covered_branches / .num_branches * 100 else 100 end) as $derived
				| present(["percent_covered_branches", "percent_branches_covered"])
				| all((. - $derived) | (if . < 0 then -. else . end) <= 0.5))
		else true end);
'

# Internal: the one value a jq program prints for a JSON report, or
# COVERAGE_INVALID when jq fails or prints anything but one line. An empty
# file prints nothing and a file of two documents prints two values; neither
# is a report, and neither may pass as a percentage (#1776). jq prints a
# number below 0.0001 as 1e-05, which no consumer reads, so one from 0 up
# counts as 0 (#2110, #1720); a negative number stays as it is.
# Usage: _json_one_value JQ_PROGRAM FILE [JQ_OPTION ...]
_json_one_value() {
	local program="$1" file="$2" value
	shift 2
	program+=' | if type == "number" and . >= 0 and . < 0.0001 then 0 else . end'
	value=$(jq -r "$@" "$program" "$file" 2>/dev/null) || value=""
	if [[ -z "$value" || "$value" == *$'\n'* ]]; then
		value="$COVERAGE_INVALID"
	fi
	echo "$value"
}

# Internal: a JSON report's percentage, or COVERAGE_INVALID when it is not a
# number from 0 to 100 (absent, null, a string, or the file is not one JSON
# document).
# Usage: _json_percent "coverage.json" JQ_PATH
_json_percent() {
	_json_one_value "${_COVERAGE_JQ_DEFS} $2"' | if pct_ok then . else "invalid" end' "$1"
}

# Internal: one istanbul summary metric (.total.<METRIC>.pct): a percentage
# from 0 to 100; "Unknown" for istanbul's blank metric (total and covered 0,
# an empty coverage map), which is not measured, as on main; else
# COVERAGE_INVALID ("Unknown" beside a non-zero total included).
# Usage: _summary_percent "coverage-summary.json" lines
_summary_percent() {
	# shellcheck disable=SC2016 # jq program, not shell
	_json_one_value "${_COVERAGE_JQ_DEFS}"' .total[$m]
		| if blank_metric then "Unknown"
		else (.pct? // null) | if pct_ok then . else "invalid" end end' \
		"$1" --arg m "$2"
}

# Internal: validate all branch fields before choosing a percentage (#1719).
# Older coverage.py versions write only counts. Code without any branch is
# 100%, which is what coverage.py 7.18 writes for it. Other branch data
# without a rate is unreadable. Only absent data is n/a.
# Usage: _coverage_py_branches "coverage.json"
_coverage_py_branches() {
	_json_one_value "${_COVERAGE_JQ_DEFS}"' .totals
		| if coverage_py_branches_ok | not then "invalid"
		elif has("percent_branches_covered") then .percent_branches_covered
		elif has("percent_covered_branches") then .percent_covered_branches
		elif .num_branches == 0 then 100
		elif has("num_branches") then 100 * .covered_branches / .num_branches
		else "n/a" end' "$1"
}

# jq: the weighted percentage of a per-file istanbul metric (lines, branches,
# functions or statements), or "invalid" when any file that has the metric
# gives a covered and total that are not whole numbers with covered <= total
# (#1692). A file without the metric is skipped, as before; no total => 0.
# shellcheck disable=SC2016,SC2089 # a jq program: its quotes are jq's, not shell's
_ISTANBUL_WEIGHTED='
def weighted(metric):
	[to_entries[] | select(.key != "total") | .value | select(type != "object" or has(metric))
		| if type == "object" then .[metric] else . end] as $data
	| if ($data | all(type == "object"
		and ([.covered, .total] | all(type == "number" and . >= 0 and . == floor))
		and .covered <= .total))
	then ([$data[].covered] | add) as $covered
		| ([$data[].total] | add) as $total
		| if ($total // 0) > 0 then ($covered / $total * 100) else 0 end
	else "invalid" end;
'

# Internal: the reader for a report: the declared FORMAT, or the detected one
# when it is empty or auto (#1776). "json" names a file type, not a layout, so
# it is resolved by the report's shape (coverage_json_layout in detect.sh):
# coverage-py or istanbul, and json only for {"coverage": n} and for JSON
# that is no coverage report. A declared coverage-py, istanbul, cobertura or
# lcov is a claim about the content and is returned as it is.
# Usage: _coverage_reader "coverage.json" [FORMAT]
# Output: coverage-py|istanbul|cobertura|lcov|json, or a format no reader
#         knows (clover, xml, html, unknown)
_coverage_reader() {
	local file="$1" format="${2:-}"
	if [[ -z "$format" || "$format" == auto ]]; then
		format=$(detect_coverage_format "$file") || true
	fi
	if [[ "$format" == json ]]; then
		case "$(coverage_json_layout "$file")" in
		coverage-py) format="coverage-py" ;;
		istanbul-summary | istanbul-map) format="istanbul" ;;
		esac
	fi
	echo "${format:-unknown}"
}

# Internal: tell whether an Istanbul report is a json-summary (percentages
# under "total") rather than a per-file report.
# Usage: _istanbul_is_summary "coverage-summary.json"
_istanbul_is_summary() {
	[[ "$(coverage_json_layout "$1")" == istanbul-summary ]]
}

# Internal: tell whether an Istanbul report is a per-file report to read
# (coverage_json_layout's istanbul-map): an entry with per-file totals
# ("lines") or a coverage-final.json entry (a "statementMap" or a "path"),
# and no "total" key. JSON that only happens to be an object of objects (a
# coverage.py report under an istanbul label) is none, and is not read as 0%.
# Neither is a summary whose "total" is empty or malformed: its per-file rows
# are not a report in the aggregate's place (#1776).
# Usage: _istanbul_has_file_entries "coverage-final.json"
_istanbul_has_file_entries() {
	[[ "$(coverage_json_layout "$1")" == istanbul-map ]]
}

# Extract coverage percentage from various coverage file formats
# Usage: extract_coverage_percent "coverage.json" [FORMAT]
#        FORMAT as for coverage_report_readable; detected when omitted.
# Output: the line coverage percentage (e.g. "85.5"); exit status 0.
#         COVERAGE_INVALID and exit status 1 when the report holds it in a
#         form that is not a number (#1692): the same validated readers as
#         extract_coverage_details, so the merge, the threshold check and the
#         badge never read a percentage the comment calls unreadable.
#         "0" and exit status 1 for a missing file or an unknown format.
extract_coverage_percent() {
	local file="${1:-}" format

	if [[ ! -f "$file" ]]; then
		echo "0"
		return 1
	fi

	local percent
	format=$(_coverage_reader "$file" "${2:-}")

	case "$format" in
	coverage-py)
		# Python coverage.py JSON format
		percent=$(_json_percent "$file" '.totals.percent_covered')
		;;
	istanbul)
		# Istanbul/NYC JSON format (coverage-summary.json)
		if _istanbul_is_summary "$file"; then
			percent=$(_summary_percent "$file" lines)
		elif _istanbul_has_file_entries "$file"; then
			# Full istanbul format with per-file coverage - calculate weighted average
			percent=$(_istanbul_weighted "$file" lines)
		else
			# coverage-final.json format without .lines.pct - cannot extract coverage
			echo "Error: Istanbul coverage file does not contain .total.lines.pct or per-file .lines.pct" >&2
			echo "This appears to be coverage-final.json. Please use coverage-summary.json instead." >&2
			echo "Generate with: nyc report --reporter=json-summary" >&2
			echo "0"
			return 1
		fi
		;;
	cobertura)
		# The root element's line-rate, required by the format (#1692).
		local line_rate _branch_rate
		read -r line_rate _branch_rate < <(_cobertura_rates "$file")
		percent="$line_rate"
		[[ "$percent" == absent ]] && percent="$COVERAGE_INVALID"
		;;
	lcov)
		# LF/LH checked record by record (#1692); LF:0 overall is 0.
		local lf lh _rest
		read -r lf lh _rest < <(_lcov_read_metrics "$file")
		percent=$(_lcov_percent "$lf" "$lh" "$COVERAGE_INVALID" 0)
		;;
	json)
		# {"coverage": n}. coverage.py and Istanbul JSON were resolved to
		# their own readers above; JSON that is no coverage report has no
		# percentage and is unreadable.
		percent=$(_json_percent "$file" '.coverage')
		;;
	*)
		echo "0"
		return 1
		;;
	esac

	# The line percentage is a percentage only when the whole report is
	# readable (#1692): a malformed branch or function total makes the gate,
	# the badge and the merge refuse the file, as the comment does.
	if [[ "$percent" != "$COVERAGE_INVALID" ]] && ! coverage_report_readable "$file" "$format" >/dev/null; then
		percent="$COVERAGE_INVALID"
	fi
	echo "$percent"
	[[ "$percent" != "$COVERAGE_INVALID" ]]
}

# Tell whether a coverage report is readable as a whole (#1692): every metric
# it holds (lines, branches, functions, statements) is a number, through the
# same validated readers as extract_coverage_details. The one validity check
# for the merge, the threshold check, the badge and the coverage comment.
# Usage: coverage_report_readable "coverage.info" [FORMAT]
#        FORMAT (lcov, cobertura, coverage-py, istanbul, json) is the one the
#        caller declared; without it, or with auto, the file's is detected.
# Output: the metrics that are unreadable, one per line (lines, branches,
#         functions or statements).
# Returns: 0 readable; 1 unreadable; 2 missing file or a format no reader
#          knows (left to the caller's own checks).
coverage_report_readable() {
	local file="${1:-}" format metric value
	local COVERAGE_LINES COVERAGE_BRANCHES COVERAGE_FUNCTIONS COVERAGE_STATEMENTS COVERAGE_READER
	[[ -f "$file" ]] || return 2
	format=$(_coverage_reader "$file" "${2:-}")
	case "$format" in
	coverage-py | istanbul | cobertura | lcov | json)
		# Per-file istanbul statements are read by the converters, not by
		# extract_coverage_details: check them here (#1692).
		if [[ "$format" == istanbul ]] &&
			! jq -e "${_COVERAGE_JQ_DEFS} istanbul_statements_ok" "$file" >/dev/null 2>&1; then
			echo "lines"
			return 1
		fi
		extract_coverage_details "$file" "$format" 2>/dev/null || return 2
		;;
	*) return 2 ;;
	esac
	local unreadable=()
	for metric in lines branches functions statements; do
		value="COVERAGE_${metric^^}"
		[[ "${!value}" == "$COVERAGE_INVALID" ]] && unreadable+=("$metric")
	done
	((${#unreadable[@]} == 0)) && return 0
	printf '%s\n' "${unreadable[@]}"
	return 1
}

# Extract detailed coverage metrics from a coverage file
# Usage: extract_coverage_details "coverage.json" [FORMAT]
#        FORMAT as for coverage_report_readable; detected when omitted.
# Sets: COVERAGE_LINES, COVERAGE_BRANCHES, COVERAGE_FUNCTIONS, COVERAGE_STATEMENTS
#       each a percentage, COVERAGE_NOT_MEASURED (LCOV or coverage.py branches), COVERAGE_UNKNOWN
#       (istanbul's blank metric, an empty coverage map) or COVERAGE_INVALID
#       (a value the report holds but not as a number, #1692). A metric the
#       per-file Istanbul, generic JSON and Cobertura readers leave out
#       keeps its initial 0, as do coverage.py functions and statements.
#       COVERAGE_READER, the reader that read the report: coverage-py,
#       istanbul-summary, istanbul-map, cobertura, lcov or json; empty when
#       no reader knows the format, and every value is then the initial 0,
#       which is no measurement. Under istanbul-summary all four values are
#       the report's own (#1776): a 0 there is a real 0%.
extract_coverage_details() {
	local file="${1:-}"

	COVERAGE_LINES="0"
	COVERAGE_BRANCHES="0"
	COVERAGE_FUNCTIONS="0"
	COVERAGE_STATEMENTS="0"
	COVERAGE_READER=""

	if [[ ! -f "$file" ]]; then
		return 1
	fi

	local format
	format=$(_coverage_reader "$file" "${2:-}")

	case "$format" in
	coverage-py)
		COVERAGE_LINES=$(_json_percent "$file" '.totals.percent_covered')
		COVERAGE_BRANCHES=$(_coverage_py_branches "$file")
		COVERAGE_READER="coverage-py"
		;;
	istanbul)
		# A coverage-summary.json: the four percentages under .total
		if _istanbul_is_summary "$file"; then
			COVERAGE_LINES=$(_summary_percent "$file" lines)
			COVERAGE_BRANCHES=$(_summary_percent "$file" branches)
			COVERAGE_FUNCTIONS=$(_summary_percent "$file" functions)
			COVERAGE_STATEMENTS=$(_summary_percent "$file" statements)
			COVERAGE_READER="istanbul-summary"
		elif _istanbul_has_file_entries "$file"; then
			# Full istanbul format with per-file coverage - calculate weighted averages
			COVERAGE_LINES=$(_istanbul_weighted "$file" lines)
			COVERAGE_BRANCHES=$(_istanbul_weighted "$file" branches)
			COVERAGE_FUNCTIONS=$(_istanbul_weighted "$file" functions)
			COVERAGE_STATEMENTS=$(_istanbul_weighted "$file" statements)
			COVERAGE_READER="istanbul-map"
		else
			# coverage-final.json format - cannot extract detailed coverage
			echo "Error: Istanbul coverage file does not contain coverage percentages" >&2
			echo "This appears to be coverage-final.json. Please use coverage-summary.json instead." >&2
			echo "Generate with: nyc report --reporter=json-summary" >&2
			return 1
		fi
		;;
	cobertura)
		# The root element's rates, read by a real XML parse (#1692). The
		# format requires line-rate: absent is invalid, not 0%. An absent
		# branch-rate keeps the old 0; a present one, even empty, is checked.
		local line_rate branch_rate
		read -r line_rate branch_rate < <(_cobertura_rates "$file")
		COVERAGE_LINES="$line_rate"
		[[ "$COVERAGE_LINES" == absent ]] && COVERAGE_LINES="$COVERAGE_INVALID"
		[[ "$branch_rate" == absent ]] || COVERAGE_BRANCHES="$branch_rate"
		COVERAGE_READER="cobertura"
		;;
	lcov)
		# Totals checked record by record before they are added (#1692). A
		# metric no record measures (line-only LCOV omits BRF/BRH/FNF/FNH) is
		# "absent" instead of killing a `set -e` caller through a grep that
		# matched nothing (#1078).
		local lf lh bf bh ff fh
		read -r lf lh bf bh ff fh < <(_lcov_read_metrics "$file")

		# Lines are required: no LF/LH at all is invalid; LF:0 is a real report
		# of no instrumented lines and stays 0.
		COVERAGE_LINES=$(_lcov_percent "$lf" "$lh" "$COVERAGE_INVALID" 0)

		# Branches and functions: an absent or zero total means the producer
		# did not measure the metric, which is not the same as measuring 0%.
		COVERAGE_BRANCHES=$(_lcov_percent "$bf" "$bh" "$COVERAGE_NOT_MEASURED" "$COVERAGE_NOT_MEASURED")
		COVERAGE_FUNCTIONS=$(_lcov_percent "$ff" "$fh" "$COVERAGE_NOT_MEASURED" "$COVERAGE_NOT_MEASURED")

		# LCOV has no statement data (#1776): not measured, never a copy of
		# the line percentage, which is a different metric.
		COVERAGE_STATEMENTS="$COVERAGE_NOT_MEASURED"
		COVERAGE_READER="lcov"
		;;
	json)
		# {"coverage": n}: one percentage, read as lines. coverage.py and
		# Istanbul JSON were resolved to their own readers above (#1722);
		# JSON that is no coverage report has no percentage and is
		# unreadable, never the initial 0.
		COVERAGE_LINES=$(_json_percent "$file" '.coverage')
		COVERAGE_READER="json"
		;;
	esac

	return 0
}

# Internal: one per-file istanbul metric through _ISTANBUL_WEIGHTED.
# Usage: _istanbul_weighted "coverage.json" lines
_istanbul_weighted() {
	_json_one_value "${_ISTANBUL_WEIGHTED} weighted(\"$2\")" "$1"
}

# Export the functions and the values they read, for child shells
export COVERAGE_NOT_MEASURED COVERAGE_INVALID COVERAGE_UNKNOWN _LGTM_CI_TESTING_COV_EXTRACT_DIR
# shellcheck disable=SC2090 # _ISTANBUL_WEIGHTED is a jq program passed as one word
export _ISTANBUL_WEIGHTED
# shellcheck disable=SC2090 # _COVERAGE_JQ_DEFS is a jq program passed as one word
export _COVERAGE_JQ_DEFS
export -f _lcov_read_metrics _lcov_percent _cobertura_rates _json_percent _istanbul_weighted
export -f _json_one_value _summary_percent _coverage_reader _istanbul_is_summary
export -f _istanbul_has_file_entries
export -f extract_coverage_percent extract_coverage_details coverage_report_readable
export -f _coverage_py_branches

#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Coverage merging and conversion utilities
#
# Usage:
#   source "$(dirname "${BASH_SOURCE:-$0}")/merge.sh"
#   merge_lcov_files "output.lcov" "file1.lcov" "file2.lcov"

# Prevent multiple sourcing
[[ -n "${_LGTM_CI_TESTING_COVERAGE_MERGE_LOADED:-}" ]] && return 0

# Get directory of this script for sourcing dependencies
_LGTM_CI_TESTING_COV_MERGE_DIR="$(cd "$(dirname "${BASH_SOURCE:-$0}")/.." && pwd)" || {
	echo "merge.sh: cannot resolve coverage modules directory" >&2
	return 1
}

# Source detect.sh for format detection (required)
[[ -f "$_LGTM_CI_TESTING_COV_MERGE_DIR/detect.sh" ]] || {
	echo "merge.sh: missing required module detect.sh in $_LGTM_CI_TESTING_COV_MERGE_DIR" >&2
	return 1
}
# shellcheck source=../detect.sh
source "$_LGTM_CI_TESTING_COV_MERGE_DIR/detect.sh" || return 1

# Source log.sh for logging when the lib tree is present. merge.sh only needs
# log_warn, so it depends on the minimal log module rather than the heavy
# actions.sh aggregator (which also pulls in the unrelated github/sbom/installer
# trees). This keeps a coverage-only copy loadable when those trees are absent
# or broken, while still failing explicitly if log.sh itself is present but
# broken. If log.sh is missing entirely, fall back to a local log_warn.
_LGTM_CI_LIB_DIR="$(cd "$(dirname "${BASH_SOURCE:-$0}")/../.." && pwd)" || {
	echo "merge.sh: cannot resolve lib directory" >&2
	return 1
}
if [[ -f "$_LGTM_CI_LIB_DIR/log.sh" ]]; then
	# shellcheck source=../../log.sh
	source "$_LGTM_CI_LIB_DIR/log.sh" || return 1
fi
if ! declare -f log_warn &>/dev/null; then
	log_warn() { echo "[WARN] $*" >&2; }
fi

readonly _LGTM_CI_TESTING_COVERAGE_MERGE_LOADED=1

# Merge multiple LCOV files into one
# Usage: merge_lcov_files "output.lcov" "file1.lcov" "file2.lcov" ...
merge_lcov_files() {
	local output="${1:-}"
	shift
	local files=("$@")

	if [[ -z "$output" ]] || [[ ${#files[@]} -eq 0 ]]; then
		return 1
	fi

	# A single file has nothing to merge with: pass it through unchanged so
	# full LCOV (with BR/FN records) does not need the lcov binary that the
	# fallback below lacks (#1078).
	if [[ ${#files[@]} -eq 1 ]]; then
		if [[ ! -f "${files[0]}" ]]; then
			echo "Error: LCOV file not found: ${files[0]}" >&2
			return 1
		fi
		cp "${files[0]}" "$output" || return 1
		return 0
	fi

	# Check if lcov is available
	if command -v lcov &>/dev/null; then
		local lcov_args=()
		for file in "${files[@]}"; do
			if [[ -f "$file" ]]; then
				lcov_args+=("-a" "$file")
			fi
		done
		local lcov_exit_code=0
		lcov "${lcov_args[@]}" -o "$output" 2>/dev/null || lcov_exit_code=$?
		return "$lcov_exit_code"
	else
		# Fallback: concatenate and deduplicate LCOV records
		# LCOV format: TN:, SF:, DA:line,count, LF:, LH:, end_of_record
		local temp_concat
		temp_concat=$(mktemp)
		true >"$temp_concat"
		for file in "${files[@]}"; do
			if [[ -f "$file" ]]; then
				cat "$file" >>"$temp_concat"
			fi
		done

		# Check for branch/function records that the fallback cannot handle
		if grep -qE '^(BR|BRDA|FN|FNDA|FNF|FNH):' "$temp_concat" 2>/dev/null; then
			rm -f "$temp_concat"
			echo "Error: LCOV files contain branch/function coverage records (BR/FN/FNDA)" >&2
			echo "The fallback merge cannot handle these records. Please install lcov:" >&2
			echo "  brew install lcov  # macOS" >&2
			echo "  apt install lcov   # Ubuntu/Debian" >&2
			return 1
		fi

		# Deduplicate: for same SF (source file), merge DA lines by summing counts
		awk '
		BEGIN { current_sf = ""; tn = "" }
		/^TN:/ { if (tn == "") tn = $0; next }
		/^SF:/ { current_sf = substr($0, 4); next }
		/^DA:/ {
			# DA:line_number,execution_count
			split(substr($0, 4), parts, ",")
			line_num = parts[1]
			count = parts[2] + 0
			key = current_sf ":" line_num
			da_counts[key] += count
			da_files[key] = current_sf
			da_lines[key] = line_num
			next
		}
		/^LF:/ { lf[current_sf] = substr($0, 4) + 0; next }
		/^LH:/ { lh[current_sf] = substr($0, 4) + 0; next }
		/^end_of_record/ { files[current_sf] = 1; next }
		END {
			print tn
			for (sf in files) {
				print "SF:" sf
				for (key in da_files) {
					if (da_files[key] == sf) {
						print "DA:" da_lines[key] "," da_counts[key]
					}
				}
				# Recalculate LF (lines found) and LH (lines hit)
				lf_count = 0
				lh_count = 0
				for (key in da_files) {
					if (da_files[key] == sf) {
						lf_count++
						if (da_counts[key] > 0) lh_count++
					}
				}
				print "LF:" lf_count
				print "LH:" lh_count
				print "end_of_record"
			}
		}
		' "$temp_concat" >"$output"
		rm -f "$temp_concat"
	fi
}

# Merge multiple istanbul JSON coverage files
# Usage: merge_istanbul_files "output.json" "file1.json" "file2.json" ...
merge_istanbul_files() {
	local output="${1:-}"
	shift
	local files=("$@")

	if [[ -z "$output" ]] || [[ ${#files[@]} -eq 0 ]]; then
		return 1
	fi

	# Check if nyc is available
	if command -v nyc &>/dev/null; then
		local temp_dir
		temp_dir=$(mktemp -d)
		local i=0
		local copy_exit_code=0
		for file in "${files[@]}"; do
			if [[ -f "$file" ]]; then
				# A failed copy must not leave the staging directory behind
				cp "$file" "$temp_dir/coverage-$i.json" || {
					copy_exit_code=$?
					rm -rf "$temp_dir"
					return "$copy_exit_code"
				}
				# Not ((i++)): that returns 1 while i is 0, which stops a
				# caller running under errexit on the first file (#1199)
				i=$((i + 1))
			fi
		done
		local nyc_exit_code=0
		nyc merge "$temp_dir" "$output" 2>/dev/null || nyc_exit_code=$?
		rm -rf "$temp_dir"
		return "$nyc_exit_code"
	else
		# Manual merge using jq - only for single file
		if [[ ${#files[@]} -eq 1 ]]; then
			cp "${files[0]}" "$output"
		else
			# Multi-file merge requires nyc for proper statement/branch merging
			echo "Error: nyc is required to merge multiple Istanbul coverage files" >&2
			echo "Install with: npm install -g nyc" >&2
			return 1
		fi
	fi
}

# Report whether convert_coverage implements a conversion at all, independent
# of which tools are installed. Callers use this to fail with
# "unsupported coverage conversion" by name before producing output (#1078).
# Usage: coverage_conversion_supported "lcov" "json"
# Returns: 0 when supported (same format counts), 1 otherwise
coverage_conversion_supported() {
	local from_format="${1:-}"
	local to_format="${2:-}"

	[[ "$from_format" == "$to_format" ]] && return 0

	case "${from_format}->${to_format}" in
	"cobertura->lcov" | "istanbul->lcov" | "coverage-py->lcov" | "lcov->cobertura" | "istanbul->json")
		return 0
		;;
	*)
		return 1
		;;
	esac
}

# Convert coverage from one format to another
# Usage: convert_coverage "input.xml" "output.lcov" "cobertura" "lcov"
convert_coverage() {
	local input="${1:-}"
	local output="${2:-}"
	local from_format="${3:-auto}"
	local to_format="${4:-lcov}"

	if [[ ! -f "$input" ]]; then
		return 1
	fi

	if [[ "$from_format" == "auto" ]]; then
		from_format=$(detect_coverage_format "$input")
	fi

	# Conversion strategies based on available tools
	case "${from_format}->${to_format}" in
	"cobertura->lcov")
		if command -v pycobertura &>/dev/null; then
			pycobertura show --format lcov "$input" >"$output"
		else
			# Manual conversion (basic)
			_convert_cobertura_to_lcov "$input" "$output"
		fi
		;;
	"istanbul->lcov")
		if command -v nyc &>/dev/null; then
			# nyc report needs coverage files in a temp directory with specific naming
			# The caller tests our status, so errexit cannot protect this chain.
			# The project's own nyc threshold must not fail a mere conversion.
			(
				local temp_dir
				temp_dir=$(mktemp -d) || exit 1
				trap 'rm -rf "$temp_dir"' EXIT
				cp "$input" "$temp_dir/coverage-final.json" &&
					nyc report --check-coverage=false --reporter=lcovonly --temp-dir="$temp_dir" --report-dir="$temp_dir" >&2 &&
					cp "$temp_dir/lcov.info" "$output"
			)
		else
			_convert_istanbul_to_lcov "$input" "$output"
		fi
		;;
	"coverage-py->lcov")
		if command -v coverage &>/dev/null; then
			# coverage lcov requires .coverage binary data file, not JSON
			local input_basename
			input_basename=$(basename "$input")
			if [[ ! "$input_basename" =~ ^\.coverage ]]; then
				log_warn "coverage lcov requires .coverage data file; got: $input"
				log_warn "JSON/XML reports cannot be converted without the original .coverage file"
			fi
			# On a copy: coverage.py joins and deletes what lies beside its data file.
			python3 -I "$_LGTM_CI_TESTING_COV_MERGE_DIR/coverage_py_data.py" lcov "$output" "$input" 2>/dev/null || {
				log_warn "coverage lcov failed - may need .coverage file instead of JSON"
				return 1
			}
		else
			# coverage.py JSON doesn't easily convert without the tool
			log_warn "coverage tool not available for coverage-py->lcov conversion"
			return 1
		fi
		;;
	"lcov->cobertura")
		if command -v lcov_cobertura &>/dev/null; then
			lcov_cobertura "$input" -o "$output"
		else
			return 1
		fi
		;;
	"istanbul->json")
		# Istanbul reports are already JSON; the label is the only difference
		cp "$input" "$output"
		;;
	*)
		# Same format or unsupported conversion
		if [[ "$from_format" == "$to_format" ]]; then
			cp "$input" "$output"
		else
			return 1
		fi
		;;
	esac
}

# Internal: Convert Cobertura XML to LCOV format
_convert_cobertura_to_lcov() {
	local input="${1:-}"
	local output="${2:-}"

	# Parse Cobertura XML and emit LCOV format with DA lines
	# Cobertura structure: <class filename="..."><lines><line number="N" hits="H"/></lines></class>
	# Every record is closed with its LF/LH totals (#1692): a class that
	# never closes (self-closing, or the next class starts first) is closed
	# when the next one opens or the file ends, so the strict reader never
	# sees an unclosed record.
	awk '
	function close_class() {
		print "LF:" lf
		print "LH:" lh
		print "end_of_record"
		in_class = 0
	}
	BEGIN { print "TN:" }
	/<class[^>]+filename="/ {
		if (in_class) close_class()
		# Extract filename from class element
		match($0, /filename="[^"]*"/)
		if (RSTART > 0) {
			filename = substr($0, RSTART + 10, RLENGTH - 11)
			in_class = 1
			print "SF:" filename
			lf = 0
			lh = 0
		}
	}
	/<line[^>]+number="[0-9]+"[^>]+hits="[0-9]+"/ && in_class {
		# Extract line number and hits
		match($0, /number="[0-9]+"/)
		if (RSTART > 0) {
			line_num = substr($0, RSTART + 8, RLENGTH - 9)
		}
		match($0, /hits="[0-9]+"/)
		if (RSTART > 0) {
			hits = substr($0, RSTART + 6, RLENGTH - 7)
		}
		print "DA:" line_num "," hits
		lf++
		if (hits > 0) lh++
	}
	/<\/class>/ && in_class { close_class() }
	END { if (in_class) close_class() }
	' "$input" >"$output"
}

# Internal: Convert Istanbul JSON to LCOV format
# One DA line per statement, as before, then the LF/LH totals every LCOV
# record carries (#1692): LF counts the distinct lines with a statement and
# LH those whose highest statement hit count is above 0, as istanbul's own
# line coverage does. Without them the strict reader refuses the record.
_convert_istanbul_to_lcov() {
	local input="${1:-}"
	local output="${2:-}"

	# Use jq for basic conversion - capture .value as $file for correct scope
	jq -r '
		to_entries[] |
		select(.key != "total") |
		. as $entry |
		$entry.value as $file |
		[$file.statementMap | to_entries[] |
			.key as $k |
			{line: .value.start.line, hits: (if $file.s[$k] then $file.s[$k] else 0 end)}
			# A line or hit count that is not a whole number is unreadable
			# (#1692): jq ranks a string above every number, so "x" would
			# otherwise read as covered. No LCOV is written for such a file.
			# A hit count is an execution counter, up to 2^53 - 1 (as
			# extract.sh hits_ok); + 0 prints it as plain digits (jq 1.7 keeps
			# a literal 1e9 as written).
			| if (.line | type == "number" and . >= 0 and . == floor and . <= 999999999)
				and (.hits | type == "number" and . >= 0 and . == floor and . <= 9007199254740991)
			then {line: (.line + 0), hits: (.hits + 0)}
			else error("statement \($k) has no whole-number line or hit count") end] as $statements |
		($statements | group_by(.line) | map(max_by(.hits))) as $lines |
		"TN:\nSF:\($file.path // $entry.key)\n" +
		($statements | map("DA:\(.line),\(.hits)") | join("\n")) +
		"\nLF:\($lines | length)\nLH:\($lines | map(select(.hits > 0)) | length)" +
		"\nend_of_record"
	' "$input" >"$output" 2>/dev/null || {
		# Fallback: just create a minimal LCOV
		echo "TN:" >"$output"
	}
}

# Export functions
export -f merge_lcov_files merge_istanbul_files coverage_conversion_supported convert_coverage

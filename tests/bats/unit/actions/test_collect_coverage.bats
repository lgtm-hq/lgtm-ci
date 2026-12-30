#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Tests for scripts/ci/actions/collect-coverage.sh (#1078)
#
# Covers the coverage-format integrity contract: LCOV stays LCOV when no
# output format is requested, a conversion nothing implements fails by name
# with exit 2, and the tests/fixtures/coverage inputs (line-only, full, empty,
# invalid LCOV plus a coverage.py JSON report) each produce the documented
# result instead of an empty report.

load "../../../helpers/common"
load "../../../helpers/github_env"
load "../../../helpers/mocks"

SCRIPT="${PROJECT_ROOT}/scripts/ci/actions/collect-coverage.sh"

setup() {
	setup_temp_dir
	setup_github_env
	save_path
	export WORK="${BATS_TEST_TMPDIR}/work"
	mkdir -p "$WORK"
}

teardown() {
	restore_path
	teardown_github_env
	teardown_temp_dir
}

# Run one STEP of the script inside $WORK with the given VAR=value pairs
run_step() {
	local step="$1"
	shift
	# shellcheck disable=SC2016 # $WORK and $SCRIPT are expanded by the inner bash
	run env STEP="$step" WORK="$WORK" SCRIPT="$SCRIPT" "$@" bash -c 'cd "$WORK" && exec bash "$SCRIPT"'
}

# Assert that no line in GITHUB_OUTPUT starts with "<key>="
refute_github_output_key() {
	if grep -q "^$1=" "$GITHUB_OUTPUT"; then
		echo "# Expected GITHUB_OUTPUT not to contain key: $1" >&2
		return 1
	fi
}

# =============================================================================
# merge: output format follows the input when none is requested
# =============================================================================

@test "collect-coverage merge: line-only LCOV stays LCOV and reports line coverage" {
	install_fixture "coverage/lcov-line-only.info" "$WORK/lcov.info"

	run_step merge COVERAGE_FILES=lcov.info
	assert_success
	assert_github_output "merged-coverage-file" "merged-coverage.lcov"
	assert_github_output "coverage-percent" "50.00"
	assert_file_exists "$WORK/merged-coverage.lcov"
	refute_output --partial "Converting"
}

@test "collect-coverage merge: full LCOV passes through without calling lcov" {
	install_fixture "coverage/lcov-full.info" "$WORK/lcov.info"
	# A single file is copied, so neither the lcov binary nor the awk fallback
	# (which rejects BR/FN records) is involved
	mock_command_record "lcov" ""

	run_step merge COVERAGE_FILES=lcov.info
	assert_success
	assert_github_output "merged-coverage-file" "merged-coverage.lcov"
	assert_github_output "coverage-percent" "62.50"
	# Branch and function records survive the pass-through
	assert_file_contains "$WORK/merged-coverage.lcov" "^BRF:4"
	assert_file_contains "$WORK/merged-coverage.lcov" "^FNF:2"
	[[ ! -s "${BATS_TEST_TMPDIR}/mock_calls_lcov" ]] || fail "lcov was called for a single file"
}

@test "collect-coverage merge: empty LCOV merges to 0% with a warning, not silently" {
	install_fixture "coverage/lcov-empty.info" "$WORK/lcov.info"

	run_step merge COVERAGE_FILES=lcov.info
	assert_success
	assert_github_output "coverage-percent" "0"
	assert_output --partial "::warning::merged LCOV has no lines found"
}

@test "collect-coverage merge: invalid LCOV fails by name before merging" {
	install_fixture "coverage/lcov-invalid.info" "$WORK/lcov.info"

	run_step merge COVERAGE_FILES=lcov.info
	assert_failure 1
	assert_output --partial "invalid lcov"
	assert_output --partial "Coverage file is not valid lcov: lcov.info"
	assert_file_not_exists "$WORK/merged-coverage.lcov"
	assert_file_not_exists "$WORK/merged-coverage.json"
}

@test "collect-coverage merge: coverage.py JSON report stays JSON" {
	install_fixture "coverage/coverage.json" "$WORK/coverage.json"

	run_step merge COVERAGE_FILES=coverage.json
	assert_success
	assert_github_output "merged-coverage-file" "merged-coverage.json"
	assert_github_output "coverage-percent" "80.0"
	run jq -r '.totals.percent_covered' "$WORK/merged-coverage.json"
	assert_output "80.0"
}

@test "collect-coverage merge: lone coverage.py data file is rendered with the coverage CLI, never copied as JSON" {
	# Minimal SQLite-headed stand-in for a .coverage data file
	printf 'SQLite format 3\000rest-of-data' >"$WORK/.coverage"
	# shellcheck disable=SC2016 # case body runs inside the mock, not here
	mock_command_multi "coverage" '
		json\ -o\ *) printf "{\"meta\":{\"version\":\"7.6.1\"},\"totals\":{\"percent_covered\":42.0}}\n" >"${3}";;
		*) echo "unexpected coverage args: $*" >&2; exit 1;;
	'

	run_step merge COVERAGE_FILES=.coverage
	assert_success
	assert_github_output "merged-coverage-file" "merged-coverage.json"
	assert_github_output "coverage-percent" "42.0"
	run jq -r '.totals.percent_covered' "$WORK/merged-coverage.json"
	assert_output "42.0"
}

@test "collect-coverage merge: lone coverage.py data file renders straight to a requested lcov output" {
	printf 'SQLite format 3\000rest-of-data' >"$WORK/.coverage"
	# shellcheck disable=SC2016 # case body runs inside the mock, not here
	mock_command_multi "coverage" '
		lcov\ -o\ *) printf "TN:\nSF:src/a.py\nDA:1,1\nDA:2,0\nLF:2\nLH:1\nend_of_record\n" >"${3}";;
		*) echo "unexpected coverage args: $*" >&2; exit 1;;
	'

	run_step merge COVERAGE_FILES=.coverage OUTPUT_FORMAT=lcov
	assert_success
	assert_github_output "merged-coverage-file" "merged-coverage.lcov"
	assert_github_output "merged-format" "lcov"
	assert_github_output "coverage-percent" "50.00"
	refute_output --partial "unsupported coverage conversion"
}

@test "collect-coverage merge: explicit lcov label over a coverage.py JSON report fails by name" {
	install_fixture "coverage/coverage.json" "$WORK/coverage.json"

	run_step merge COVERAGE_FILES=coverage.json INPUT_FORMAT=lcov
	assert_failure 1
	assert_output --partial "invalid lcov"
	assert_file_not_exists "$WORK/merged-coverage.lcov"
}

@test "collect-coverage merge: lone coverage.py data file without the coverage CLI fails by name" {
	if command -v coverage >/dev/null 2>&1; then
		skip "a real coverage CLI is on PATH"
	fi
	printf 'SQLite format 3\000rest-of-data' >"$WORK/.coverage"

	run_step merge COVERAGE_FILES=.coverage
	assert_failure 1
	assert_output --partial "Cannot read coverage.py data file without the coverage CLI"
	assert_file_not_exists "$WORK/merged-coverage.json"
}

@test "collect-coverage merge: explicit coverage-py label over a Cobertura XML validates the file, not the label" {
	install_fixture "coverage/sample_cobertura.xml" "$WORK/coverage.xml"

	run_step merge COVERAGE_FILES=coverage.xml INPUT_FORMAT=coverage-py
	assert_success
	assert_github_output "merged-coverage-file" "merged-coverage.xml"
	assert_github_output "merged-format" "cobertura"
	assert_github_output "coverage-percent" "85.00"
}

@test "collect-coverage merge: explicit lcov label over a Cobertura XML fails by name, never 0%" {
	install_fixture "coverage/sample_cobertura.xml" "$WORK/coverage.xml"

	run_step merge COVERAGE_FILES=coverage.xml INPUT_FORMAT=lcov
	assert_failure 1
	assert_output --partial "invalid lcov"
	assert_file_not_exists "$WORK/merged-coverage.lcov"
}

@test "collect-coverage merge: explicit istanbul label over a Cobertura XML fails by name" {
	install_fixture "coverage/sample_cobertura.xml" "$WORK/coverage.xml"

	run_step merge COVERAGE_FILES=coverage.xml INPUT_FORMAT=istanbul
	assert_failure 1
	assert_output --partial "invalid json"
	assert_file_not_exists "$WORK/merged-coverage.json"
}

@test "collect-coverage merge: cobertura label over a Clover XML is rejected, not passed through" {
	install_fixture "detect/clover-php.xml" "$WORK/clover.xml"

	run_step merge COVERAGE_FILES=clover.xml INPUT_FORMAT=cobertura
	assert_failure 1
	assert_output --partial "Cannot use a clover file under the cobertura label"
}

@test "collect-coverage merge: reports merged-format for LCOV and JSON inputs" {
	install_fixture "coverage/lcov-line-only.info" "$WORK/lcov.info"
	run_step merge COVERAGE_FILES=lcov.info
	assert_success
	assert_github_output "merged-format" "lcov"

	: >"$GITHUB_OUTPUT"
	install_fixture "coverage/coverage.json" "$WORK/coverage.json"
	run_step merge COVERAGE_FILES=coverage.json
	assert_success
	assert_github_output "merged-format" "json"
}

@test "collect-coverage merge: undetectable input fails with a message" {
	echo "nothing to see" >"$WORK/report.txt"

	run_step merge COVERAGE_FILES=report.txt
	assert_failure 1
	assert_output --partial "Cannot detect coverage format: report.txt"
}

@test "collect-coverage merge: explicit json output on a coverage.py report is a no-op conversion" {
	install_fixture "coverage/coverage.json" "$WORK/coverage.json"

	run_step merge COVERAGE_FILES=coverage.json OUTPUT_FORMAT=json
	assert_success
	assert_github_output "merged-coverage-file" "merged-coverage.json"
}

@test "collect-coverage merge: explicit lcov output on LCOV input keeps the file" {
	install_fixture "coverage/lcov-line-only.info" "$WORK/lcov.info"

	run_step merge COVERAGE_FILES=lcov.info OUTPUT_FORMAT=lcov
	assert_success
	assert_github_output "merged-coverage-file" "merged-coverage.lcov"
}

# =============================================================================
# merge: unsupported conversions fail by name, never an empty report
# =============================================================================

@test "collect-coverage merge: LCOV to json has no converter and exits 2" {
	install_fixture "coverage/lcov-line-only.info" "$WORK/lcov.info"

	run_step merge COVERAGE_FILES=lcov.info OUTPUT_FORMAT=json
	assert_failure 2
	assert_output --partial "::error::unsupported coverage conversion: lcov -> json"
	assert_file_not_exists "$WORK/merged-coverage.json"
	refute_github_output_key "merged-coverage-file"
	refute_github_output_key "coverage-percent"
}

@test "collect-coverage merge: unsupported conversion is refused before a merge that would itself fail" {
	install_fixture "coverage/lcov-full.info" "$WORK/a.info"
	install_fixture "coverage/lcov-full.info" "$WORK/b.info"
	# Two full LCOV files need the lcov binary; shadow it with one that fails
	# so the awk fallback path (which rejects BR/FN records) is what would run
	mock_command "lcov" "lcov should not be reached" 1

	run_step merge COVERAGE_FILES="a.info,b.info" OUTPUT_FORMAT=json
	assert_failure 2
	assert_output --partial "::error::unsupported coverage conversion: lcov -> json"
	refute_output --partial "lcov should not be reached"
	refute_output --partial "branch/function coverage records"
}

@test "collect-coverage merge: implemented converter failing at runtime stays exit 1" {
	install_fixture "coverage/lcov-line-only.info" "$WORK/lcov.info"
	# lcov -> cobertura is implemented but delegates to lcov_cobertura; when
	# that tool fails the error is a tool failure, not an unsupported pair
	mock_command "lcov_cobertura" "boom" 1

	run_step merge COVERAGE_FILES=lcov.info OUTPUT_FORMAT=cobertura
	assert_failure 1
	assert_output --partial "Conversion failed"
	refute_output --partial "unsupported coverage conversion"
	assert_file_not_exists "$WORK/merged-coverage.xml"
}

@test "collect-coverage merge: failed conversion leaves a pre-existing OUTPUT_FILE untouched" {
	install_fixture "coverage/lcov-line-only.info" "$WORK/lcov.info"
	echo "caller-owned" >"$WORK/existing.xml"
	mock_command "lcov_cobertura" "boom" 1

	run_step merge COVERAGE_FILES=lcov.info OUTPUT_FORMAT=cobertura OUTPUT_FILE=existing.xml
	assert_failure 1
	assert_output --partial "Conversion failed"
	run cat "$WORK/existing.xml"
	assert_output "caller-owned"
}

@test "collect-coverage merge: a converter that emits a header-only LCOV is rejected, not published" {
	# A stand-in nyc makes the converter's result the same on every host,
	# whether nyc is installed or not (#1199): its report is a bare "TN:"
	# file with exit 0. A summary is passed through, never sent to nyc merge.
	# shellcheck disable=SC2016 # expanded inside the mock
	mock_command_multi "nyc" '
		report\ *)
			for arg in "$@"; do
				case "$arg" in --report-dir=*) dir=${arg#--report-dir=} ;; esac
			done
			printf "%s\n" "$dir" >"$BATS_TEST_TMPDIR/nyc-report-dir"
			printf "TN:\n" >"$dir/lcov.info"
			;;
		*) exit 91;;
	'
	echo '{"total": {"lines": {"total": 10, "covered": 8, "pct": 80}, "branches": {"total": 4, "covered": 2, "pct": 50}, "functions": {"total": 2, "covered": 2, "pct": 100}, "statements": {"total": 10, "covered": 8, "pct": 80}}}' >"$WORK/coverage-summary.json"
	mkdir "$WORK/scratch"

	run_step merge COVERAGE_FILES=coverage-summary.json INPUT_FORMAT=istanbul OUTPUT_FORMAT=lcov TMPDIR="$WORK/scratch"
	assert_failure 1
	assert_output --partial "Conversion produced no usable lcov report"
	assert_file_not_exists "$WORK/merged-coverage.lcov"
	refute_github_output_key "merged-coverage-file"
	refute_github_output_key "coverage-percent"
	# The stand-in did the conversion, and nothing of it is left behind: its
	# report directory is gone, and so is every scratch file (GNU mktemp puts
	# them under TMPDIR; BSD mktemp does not, so there the folder stays empty)
	assert_file_exists "${BATS_TEST_TMPDIR}/nyc-report-dir"
	[[ ! -e "$(cat "${BATS_TEST_TMPDIR}/nyc-report-dir")" ]] || fail "the converter's report directory was left behind"
	run find "$WORK/scratch" -mindepth 1
	assert_success
	assert_output ""
}

@test "collect-coverage merge: explicit json label over a coverage.py data file fails by name" {
	printf 'SQLite format 3\000rest-of-data' >"$WORK/coverage.json"

	run_step merge COVERAGE_FILES=coverage.json INPUT_FORMAT=json
	assert_failure 1
	assert_output --partial "invalid json"
	assert_file_not_exists "$WORK/merged-coverage.json"
}

@test "collect-coverage merge: unknown OUTPUT_FORMAT is rejected up front" {
	install_fixture "coverage/lcov-line-only.info" "$WORK/lcov.info"

	run_step merge COVERAGE_FILES=lcov.info OUTPUT_FORMAT=yaml
	assert_failure 1
	assert_output --partial "Invalid OUTPUT_FORMAT: yaml"
}

@test "collect-coverage merge: mixed LCOV and JSON inputs are rejected" {
	install_fixture "coverage/lcov-line-only.info" "$WORK/lcov.info"
	install_fixture "coverage/coverage.json" "$WORK/coverage.json"

	run_step merge COVERAGE_FILES="lcov.info,coverage.json"
	assert_failure 1
	assert_output --partial "Mixed coverage formats detected"
}

# =============================================================================
# convert step
# =============================================================================

@test "collect-coverage convert: LCOV to json exits 2 with the unsupported-conversion error" {
	install_fixture "coverage/lcov-line-only.info" "$WORK/lcov.info"

	run_step convert INPUT_FILE=lcov.info OUTPUT_FORMAT=json
	assert_failure 2
	assert_output --partial "::error::unsupported coverage conversion: lcov -> json"
	assert_file_not_exists "$WORK/coverage.json"
}

@test "collect-coverage convert: a converter that emits a header-only LCOV is rejected, not published" {
	echo '{"total": {"lines": {"total": 10, "covered": 8, "pct": 80}, "branches": {"total": 4, "covered": 2, "pct": 50}, "functions": {"total": 2, "covered": 2, "pct": 100}, "statements": {"total": 10, "covered": 8, "pct": 80}}}' >"$WORK/coverage-summary.json"
	echo "caller-owned" >"$WORK/out.lcov"

	run_step convert INPUT_FILE=coverage-summary.json INPUT_FORMAT=istanbul OUTPUT_FORMAT=lcov OUTPUT_FILE=out.lcov
	assert_failure 1
	assert_output --partial "Conversion produced no usable lcov report"
	run cat "$WORK/out.lcov"
	assert_output "caller-owned"
}

@test "collect-coverage convert: cobertura to lcov publishes a validated LCOV" {
	install_fixture "coverage/sample_cobertura.xml" "$WORK/coverage.xml"

	run_step convert INPUT_FILE=coverage.xml OUTPUT_FORMAT=lcov
	assert_success
	assert_github_output "converted-file" "coverage.lcov"
	assert_file_contains "$WORK/coverage.lcov" "^SF:"
	assert_file_contains "$WORK/coverage.lcov" "^LF:"
}

# =============================================================================
# summary step: line-only LCOV renders n/a for unmeasured metrics
# =============================================================================

@test "collect-coverage summary: line-only LCOV renders branches and functions as n/a" {
	install_fixture "coverage/lcov-line-only.info" "$WORK/merged-coverage.lcov"

	run_step summary COVERAGE_FILE=merged-coverage.lcov
	assert_success
	assert_github_output "lines-coverage" "50.00"
	assert_github_output "branches-coverage" "n/a"
	assert_github_output "functions-coverage" "n/a"
	run cat "$GITHUB_STEP_SUMMARY"
	assert_line "| Lines | 50.00% |"
	assert_line "| Branches | n/a |"
	assert_line "| Functions | n/a |"
	assert_line "| Statements | n/a |"
	refute_output --partial "| Branches | 0% |"
	refute_output --partial "| Statements | 50.00% |"
}

@test "collect-coverage summary: full LCOV renders every metric as a percentage" {
	install_fixture "coverage/lcov-full.info" "$WORK/merged-coverage.lcov"

	run_step summary COVERAGE_FILE=merged-coverage.lcov
	assert_success
	assert_github_output "lines-coverage" "62.50"
	assert_github_output "branches-coverage" "33.33"
	assert_github_output "functions-coverage" "66.67"
	run cat "$GITHUB_STEP_SUMMARY"
	assert_line "| Branches | 33.33% |"
	assert_line "| Functions | 66.67% |"
	# LCOV has no statement data: not measured, never the line percentage (#1776).
	assert_line "| Statements | n/a |"
	refute_output --partial "| Statements | 62.50% |"
}

@test "collect-coverage summary: empty LCOV does not fail the step and shows a real 0% for lines" {
	install_fixture "coverage/lcov-empty.info" "$WORK/merged-coverage.lcov"

	run_step summary COVERAGE_FILE=merged-coverage.lcov
	assert_success
	assert_github_output "lines-coverage" "0"
	assert_github_output "branches-coverage" "n/a"
	assert_github_output "functions-coverage" "n/a"
	run cat "$GITHUB_STEP_SUMMARY"
	assert_line "| Lines | 0% |"
	assert_line "| Branches | n/a |"
}

@test "collect-coverage summary: a malformed LCOV count is unreadable, not a percentage (#1692)" {
	printf 'SF:a\nLF:10\nLH:5\nBRF:oops\nBRH:2\nend_of_record\n' >"$WORK/merged-coverage.lcov"

	run_step summary COVERAGE_FILE=merged-coverage.lcov
	assert_success
	assert_output --partial "::warning::The coverage report's Branches value is not a number"
	assert_github_output "lines-coverage" "50.00"
	assert_github_output "branches-coverage" "invalid"
	run cat "$GITHUB_STEP_SUMMARY"
	assert_line "| Lines | 50.00% |"
	assert_line "| Branches | ⚠️ unreadable |"
	refute_output --partial "invalid%"
}

@test "collect-coverage merge: unrelated JSON is rejected instead of reading as 0%" {
	echo '{"unrelated": true}' >"$WORK/coverage.json"

	run_step merge COVERAGE_FILES=coverage.json
	assert_failure 1
	assert_output --partial "not a parsable coverage report"
	assert_file_not_exists "$WORK/merged-coverage.json"
}

# =============================================================================
# detect step
# =============================================================================

@test "collect-coverage detect: finds lcov.info and labels it lcov" {
	install_fixture "coverage/lcov-line-only.info" "$WORK/coverage-artifacts/lcov.info"

	run_step detect
	assert_success
	assert_github_output "files-found" "1"
	assert_output --partial "coverage-artifacts/lcov.info (lcov)"
}

@test "collect-coverage merge: outputs for readable reports are unchanged (#1692)" {
	load "../../../helpers/coverage_gate_golden"
	local name
	for name in merge-lcov-full merge-lcov-line-only-pair merge-cobertura; do
		run golden_matches "${PROJECT_ROOT}/tests/fixtures/coverage-gate-golden/${name}.txt" coverage_gate_render "$name" "${BATS_TEST_TMPDIR}/${name}"
		assert_success
	done
}

@test "collect-coverage merge: a set with an unreadable report gives no percentage, so the gate fails (#1692)" {
	# The Opus P1 input: LF:oops in the second record of one input.
	printf 'TN:\nSF:a\nDA:1,1\nLF:10\nLH:10\nend_of_record\nSF:b\nDA:1,0\nLF:oops\nLH:0\nend_of_record\n' \
		>"$WORK/bad.info"
	install_fixture "coverage/lcov-line-only.info" "$WORK/good.info"
	local files
	for files in bad.info "good.info bad.info"; do
		: >"$GITHUB_OUTPUT"
		run_step merge COVERAGE_FILES="$files" INPUT_FORMAT=lcov OUTPUT_FORMAT=lcov OUTPUT_FILE=merged.info \
			PATH="$PATH"
		assert_failure 1
		assert_output --partial "::error::The coverage report's line coverage is not a number"
		assert_github_output "coverage-percent" "invalid"
		run grep -c -E "^coverage-percent=[0-9]" "$GITHUB_OUTPUT"
		assert_output "0"
	done
	# check-coverage-threshold on that output fails, even at threshold 0.
	run env GITHUB_OUTPUT="$GITHUB_OUTPUT" COVERAGE=invalid THRESHOLD=0 \
		bash "${PROJECT_ROOT}/scripts/ci/actions/check-coverage-threshold.sh"
	assert_failure 1
}

@test "collect-coverage merge: a Cobertura report read from a nested element is refused (#1692)" {
	printf '<?xml version="1.0"?>\n<report><coverage line-rate="1" branch-rate="1"/></report>\n' >"$WORK/coverage.xml"
	run_step merge COVERAGE_FILES=coverage.xml INPUT_FORMAT=cobertura OUTPUT_FORMAT=
	assert_failure 1
	assert_github_output "coverage-percent" "invalid"
}

@test "coverage gate helper: hides only lcov from PATH, not the tools beside it (#1692)" {
	load "../../../helpers/coverage_gate_golden"
	local bin="${BATS_TEST_TMPDIR}/bin" hidden
	mkdir -p "$bin"
	printf '#!/bin/sh\necho "lcov ran" >&2\nexit 0\n' >"${bin}/lcov"
	chmod +x "${bin}/lcov"
	ln -s "$(command -v awk)" "${bin}/awk"
	hidden="$(PATH="${bin}:${PATH}" _coverage_gate_path_without_lcov "${BATS_TEST_TMPDIR}/work")"
	run env PATH="$hidden" bash -c 'command -v lcov'
	assert_failure
	run env PATH="$hidden" bash -c 'command -v awk'
	assert_success
	assert_output --partial "${BATS_TEST_TMPDIR}/work/path-without-lcov-"
	# With that lcov first on PATH the fallback merge still renders the golden.
	PATH="${bin}:${PATH}" run golden_matches \
		"${PROJECT_ROOT}/tests/fixtures/coverage-gate-golden/merge-lcov-line-only-pair.txt" \
		coverage_gate_render merge-lcov-line-only-pair "${BATS_TEST_TMPDIR}/pair"
	assert_success
}

@test "collect-coverage merge: istanbul converted without nyc matches main plus its LF/LH totals (#1692)" {
	# The golden was rendered by main's scripts: exit 0 with records that had
	# no LF/LH, so a wrong 0%. The converter now writes the totals; nothing
	# else in the outputs or the merged file differs.
	load "../../../helpers/coverage_gate_golden"
	golden_capture "${BATS_TEST_TMPDIR}/istanbul.txt" coverage_gate_render merge-istanbul \
		"${BATS_TEST_TMPDIR}/istanbul"
	run cat "${BATS_TEST_TMPDIR}/istanbul.txt"
	assert_output "$(awk '
		/^coverage-percent=0$/ { print "coverage-percent=50.00"; next }
		/^end_of_record$/ { print "LF:2"; print "LH:1" }
		{ print }
	' "${PROJECT_ROOT}/tests/fixtures/coverage-gate-golden/merge-istanbul.main.txt")"
}

# Writes one LCOV record whose lines are readable and whose branch totals
# are not (#1692 review, P1).
write_branch_invalid_lcov() {
	case "$2" in
	brf-oops) printf 'SF:a\nDA:1,1\nLF:1\nLH:1\nBRF:oops\nBRH:1\nend_of_record\n' >"$1" ;;
	brh-alone) printf 'SF:a\nDA:1,1\nLF:1\nLH:1\nBRH:5\nend_of_record\n' >"$1" ;;
	brf0-alone) printf 'SF:a\nDA:1,1\nLF:1\nLH:1\nBRF:0\nend_of_record\n' >"$1" ;;
	fnh-twice) printf 'SF:a\nDA:1,1\nLF:1\nLH:1\nFNF:1\nFNH:1\nFNH:1\nend_of_record\n' >"$1" ;;
	esac
}

@test "collect-coverage merge: malformed branch or function totals refuse the merge, with or without another file (#1692)" {
	printf 'SF:b\nDA:1,1\nLF:1\nLH:1\nend_of_record\n' >"$WORK/ok.info"
	local kind files
	for kind in brf-oops brh-alone brf0-alone fnh-twice; do
		write_branch_invalid_lcov "$WORK/bad.info" "$kind"
		for files in "bad.info ok.info" "bad.info"; do
			: >"$GITHUB_OUTPUT"
			rm -f "$WORK/merged.info"
			run_step merge COVERAGE_FILES="$files" INPUT_FORMAT=lcov OUTPUT_FORMAT=lcov OUTPUT_FILE=merged.info
			assert_failure 1
			assert_github_output "coverage-percent" "invalid"
			run grep -c -E "^coverage-percent=[0-9]" "$GITHUB_OUTPUT"
			assert_output "0"
		done
	done
}

@test "collect-coverage merge: a Cobertura report with an empty branch-rate is refused (#1692)" {
	printf '<?xml version="1.0" ?>\n<coverage line-rate="1" branch-rate="">\n</coverage>\n' >"$WORK/coverage.xml"
	run_step merge COVERAGE_FILES=coverage.xml INPUT_FORMAT=cobertura OUTPUT_FORMAT=
	assert_failure 1
	assert_github_output "coverage-percent" "invalid"
}

@test "collect-coverage convert: an unreadable input is refused, a readable one converts readably (#1692)" {
	write_branch_invalid_lcov "$WORK/bad.info" brf-oops
	run_step convert INPUT_FILE=bad.info INPUT_FORMAT=lcov OUTPUT_FORMAT=lcov OUTPUT_FILE=out.lcov
	assert_failure 1
	assert_output --partial "The coverage report is unreadable"
	assert_file_not_exists "$WORK/out.lcov"

	install_fixture "coverage/sample_cobertura.xml" "$WORK/coverage.xml"
	run_step convert INPUT_FILE=coverage.xml INPUT_FORMAT=cobertura OUTPUT_FORMAT=lcov OUTPUT_FILE=out.lcov \
		PATH="$PATH"
	assert_success
	run bash -c 'source "$1/scripts/ci/lib/testing/coverage/extract.sh"; coverage_report_readable "$2"' \
		_ "$PROJECT_ROOT" "$WORK/out.lcov"
	assert_success
}

@test "collect-coverage convert: a coverage.py data file converts to LCOV as on main (#1692 review)" {
	# The SQLite data file is no report: the coverage CLI reads it, and the
	# LCOV it writes is what gets checked.
	printf 'SQLite format 3\000rest-of-data' >"$WORK/.coverage"
	# shellcheck disable=SC2016 # case body runs inside the mock, not here
	mock_command_multi "coverage" '
		lcov\ -o\ *) printf "TN:\nSF:src/a.py\nDA:1,1\nDA:2,0\nLF:2\nLH:1\nend_of_record\n" >"${3}";;
		*) echo "unexpected coverage args: $*" >&2; exit 1;;
	'
	run_step convert INPUT_FILE=.coverage INPUT_FORMAT=coverage-py OUTPUT_FORMAT=lcov OUTPUT_FILE=out.lcov
	assert_success
	assert_github_output "converted-file" "out.lcov"
	run cat "$WORK/out.lcov"
	assert_output --partial "LH:1"
	# The CLI writing an LCOV with more lines hit than found is refused.
	# shellcheck disable=SC2016 # case body runs inside the mock, not here
	mock_command_multi "coverage" '
		lcov\ -o\ *) printf "TN:\nSF:src/a.py\nDA:1,1\nLF:1\nLH:5\nend_of_record\n" >"${3}";;
		*) exit 1;;
	'
	run_step convert INPUT_FILE=.coverage INPUT_FORMAT=coverage-py OUTPUT_FORMAT=lcov OUTPUT_FILE=bad.lcov
	assert_failure 1
	assert_output --partial "Conversion produced an unreadable lcov report"
	assert_file_not_exists "$WORK/bad.lcov"
}

@test "collect-coverage convert: istanbul to json, and istanbul without an extension, convert as on main (#1692 review)" {
	load "../../../helpers/coverage_gate_golden"
	install_fixture "detect/istanbul-js.json" "$WORK/coverage-final.json"
	run_step convert INPUT_FILE=coverage-final.json INPUT_FORMAT=istanbul OUTPUT_FORMAT=json OUTPUT_FILE=out.json
	assert_success
	run cmp "$WORK/coverage-final.json" "$WORK/out.json"
	assert_success

	install_fixture "detect/istanbul-js.json" "$WORK/coverage-final"
	run_step convert INPUT_FILE=coverage-final INPUT_FORMAT=istanbul OUTPUT_FORMAT=json OUTPUT_FILE=out2.json
	assert_success
	: >"$GITHUB_OUTPUT"
	run_step convert INPUT_FILE=coverage-final INPUT_FORMAT=istanbul OUTPUT_FORMAT=lcov OUTPUT_FILE=out.lcov \
		PATH="$(_coverage_gate_path_without_lcov "${BATS_TEST_TMPDIR}/hide")"
	assert_success
	assert_github_output "converted-file" "out.lcov"
}

@test "collect-coverage: an istanbul hit count that is not a whole number is unreadable, never covered (#1692)" {
	load "../../../helpers/coverage_gate_golden"
	local entry='"path":"/a.js","statementMap":{"0":{"start":{"line":1}},"1":{"start":{"line":2}}}'
	printf '{"/a.js":{%s,"s":{"0":"x","1":"y"}}}' "$entry" >"$WORK/coverage-final.json"
	local hide
	hide="$(_coverage_gate_path_without_lcov "${BATS_TEST_TMPDIR}/hide")"
	run_step convert INPUT_FILE=coverage-final.json INPUT_FORMAT=istanbul OUTPUT_FORMAT=lcov \
		OUTPUT_FILE=out.lcov PATH="$hide"
	assert_failure 1
	assert_output --partial "The coverage report is unreadable"
	assert_file_not_exists "$WORK/out.lcov"
	run_step merge COVERAGE_FILES=coverage-final.json OUTPUT_FORMAT=lcov PATH="$hide"
	assert_failure
	refute_output --regexp 'coverage-percent=[0-9]'
	run grep -E '^coverage-percent=[0-9]' "$GITHUB_OUTPUT"
	assert_failure
	# The converter on its own writes no LCOV records for such a file.
	run bash -c 'source "$1/scripts/ci/lib/testing/coverage.sh"
		convert_coverage "$2" "$3" istanbul lcov; grep -c "^DA:" "$3"' \
		_ "$PROJECT_ROOT" "$WORK/coverage-final.json" "$WORK/direct.lcov"
	assert_output --partial "0"
}

@test "collect-coverage: an empty istanbul coverage map merges as on main, and the threshold check refuses it (#1692)" {
	install_fixture vitest/coverage-summary-empty-map.json "$WORK/coverage-summary.json"
	run_step merge COVERAGE_FILES=coverage-summary.json INPUT_FORMAT=istanbul
	assert_success
	assert_github_output "coverage-percent" "Unknown"
	run env GITHUB_OUTPUT="$GITHUB_OUTPUT" COVERAGE=Unknown THRESHOLD=80 \
		bash "${PROJECT_ROOT}/scripts/ci/actions/check-coverage-threshold.sh"
	assert_failure 1
}

@test "collect-coverage convert: an istanbul execution counter up to 2^53 - 1 converts as on main (#1692)" {
	load "../../../helpers/coverage_gate_golden"
	local hide hits
	hide="$(_coverage_gate_path_without_lcov "${BATS_TEST_TMPDIR}/hide")"
	# What an unmodified istanbul FileCoverage writes; a counter is not a line count.
	for hits in 1000000000 9007199254740991; do
		printf '{"/src/a.js":{"path":"/src/a.js","statementMap":{"0":{"start":{"line":1,"column":0},"end":{"line":1,"column":5}}},"fnMap":{},"branchMap":{},"s":{"0":%s},"f":{},"b":{}}}' \
			"$hits" >"$WORK/coverage-final.json"
		run_step convert INPUT_FILE=coverage-final.json INPUT_FORMAT=istanbul OUTPUT_FORMAT=lcov \
			OUTPUT_FILE="out-${hits}.lcov" PATH="$hide"
		assert_success
		run grep -E '^(DA|LF|LH):' "$WORK/out-${hits}.lcov"
		assert_output "$(printf 'DA:1,%s\nLF:1\nLH:1' "$hits")"
	done
	# Not a whole number, or past what a JavaScript counter holds exactly.
	for hits in 1.5 9007199254740993; do
		printf '{"/src/a.js":{"path":"/src/a.js","statementMap":{"0":{"start":{"line":1}}},"s":{"0":%s}}}' \
			"$hits" >"$WORK/coverage-final.json"
		run_step convert INPUT_FILE=coverage-final.json INPUT_FORMAT=istanbul OUTPUT_FORMAT=lcov \
			OUTPUT_FILE=bad.lcov PATH="$hide"
		assert_failure 1
		assert_output --partial "The coverage report is unreadable"
		assert_file_not_exists "$WORK/bad.lcov"
	done
}

@test "collect-coverage merge: an istanbul report without an extension is read as the declared istanbul, as on main (#1692 review)" {
	load "../../../helpers/coverage_gate_golden"
	install_fixture coverage/istanbul-final-statements.json "$WORK/coverage-final"
	run_step merge COVERAGE_FILES=coverage-final INPUT_FORMAT=istanbul OUTPUT_FORMAT=lcov \
		OUTPUT_FILE=merged.info PATH="$(_coverage_gate_path_without_lcov "${BATS_TEST_TMPDIR}/hide")"
	assert_success
	assert_github_output "coverage-percent" "50.00"
	refute_output --partial "line coverage is not a number"
}

# =============================================================================
# Istanbul summaries, the effective merged format and LCOV statements (#1776)
# =============================================================================

# A stand-in nyc that records each call and fails: a percentage summary must
# never reach the per-file map merge.
forbid_nyc() {
	# shellcheck disable=SC2016 # expanded inside the mock
	mock_command_multi "nyc" '*) printf "%s\n" "$*" >>"$BATS_TEST_TMPDIR/nyc-calls"; exit 97;;'
}

@test "collect-coverage summary: a Vitest coverage-summary.json shows its four real percentages (#1776)" {
	install_fixture vitest/coverage-summary-standard.json "$WORK/coverage-summary.json"

	run_step summary COVERAGE_FILE=coverage-summary.json
	assert_success
	assert_github_output "lines-coverage" "85.5"
	assert_github_output "branches-coverage" "72.3"
	run grep -E '^functions-coverage=90(\.0)?$' "$GITHUB_OUTPUT"
	assert_success
	run cat "$GITHUB_STEP_SUMMARY"
	assert_line "| Lines | 85.5% |"
	assert_line "| Branches | 72.3% |"
	assert_line --regexp '^\| Functions \| 90(\.0)?% \|$'
	assert_line "| Statements | 85.5% |"
	refute_output --partial "| Lines | 0% |"
}

@test "collect-coverage summary: a summary's statements are its own, not its lines (#1776)" {
	install_fixture vitest/coverage-summary-distinct-statements.json "$WORK/coverage-summary.json"

	run_step summary COVERAGE_FILE=coverage-summary.json
	assert_success
	assert_github_output "lines-coverage" "85.5"
	assert_github_output "branches-coverage" "72.28"
	assert_github_output "functions-coverage" "90"
	run cat "$GITHUB_STEP_SUMMARY"
	assert_line "| Lines | 85.5% |"
	assert_line "| Branches | 72.28% |"
	assert_line "| Functions | 90% |"
	assert_line "| Statements | 82.27% |"
}

@test "collect-coverage summary: a summary's real 0% shows on every row, and an empty map is n/a (#1776)" {
	install_fixture vitest/coverage-summary-0.json "$WORK/coverage-summary.json"
	run_step summary COVERAGE_FILE=coverage-summary.json
	assert_success
	assert_github_output "lines-coverage" "0"
	assert_github_output "branches-coverage" "0"
	assert_github_output "functions-coverage" "0"
	run cat "$GITHUB_STEP_SUMMARY"
	assert_line "| Lines | 0% |"
	assert_line "| Branches | 0% |"
	assert_line "| Functions | 0% |"
	assert_line "| Statements | 0% |"

	: >"$GITHUB_OUTPUT"
	: >"$GITHUB_STEP_SUMMARY"
	install_fixture vitest/coverage-summary-empty-map.json "$WORK/coverage-summary.json"
	run_step summary COVERAGE_FILE=coverage-summary.json
	assert_success
	refute_output --partial "is not a number"
	assert_github_output "lines-coverage" "Unknown"
	assert_github_output "branches-coverage" "Unknown"
	assert_github_output "functions-coverage" "Unknown"
	run cat "$GITHUB_STEP_SUMMARY"
	assert_line "| Lines | n/a |"
	assert_line "| Branches | n/a |"
	assert_line "| Functions | n/a |"
	assert_line "| Statements | n/a |"
	refute_output --partial "0%"
	refute_output --partial "Unknown"
}

@test "collect-coverage summary: malformed, unrelated and empty JSON is unreadable with a notice, never 0% (#1776)" {
	local name
	install_fixture coverage/istanbul-summary-malformed.json "$WORK/malformed.json"
	install_fixture coverage/not-coverage.json "$WORK/unrelated.json"
	: >"$WORK/empty.json"
	printf '{"total": {"lines": {"pct": 85.5}' >"$WORK/truncated.json"
	for name in malformed unrelated empty truncated; do
		: >"$GITHUB_OUTPUT"
		: >"$GITHUB_STEP_SUMMARY"
		run_step summary COVERAGE_FILE="${name}.json"
		assert_success
		assert_output --partial "::warning::The coverage report's Lines value is not a number"
		assert_github_output "lines-coverage" "invalid"
		run cat "$GITHUB_STEP_SUMMARY"
		assert_line "| Lines | ⚠️ unreadable |"
		refute_output --partial "| Lines | 0% |"
		refute_output --partial "invalid%"
	done
	# The malformed summary's readable metrics still show.
	: >"$GITHUB_STEP_SUMMARY"
	run_step summary COVERAGE_FILE=malformed.json
	run cat "$GITHUB_STEP_SUMMARY"
	assert_line "| Branches | ⚠️ unreadable |"
	assert_line "| Functions | 90% |"
	assert_line "| Statements | 82.27% |"
}

@test "collect-coverage summary: a report in a format without a reader is unreadable, never 0% (#1776)" {
	install_fixture detect/clover-php.xml "$WORK/clover.xml"
	run_step summary COVERAGE_FILE=clover.xml
	assert_success
	assert_output --partial "::warning::The coverage report's Lines value is not a number"
	assert_github_output "lines-coverage" "invalid"
	run cat "$GITHUB_STEP_SUMMARY"
	assert_line "| Lines | ⚠️ unreadable |"
	refute_output --partial "| Lines | 0% |"
}

@test "collect-coverage summary: reads the report as COVERAGE_FORMAT says, not as its name suggests (#1776)" {
	# The merge step's merged-format, passed on: a summary the caller named
	# like an LCOV file.
	install_fixture vitest/coverage-summary-distinct-statements.json "$WORK/merged.info"
	run_step summary COVERAGE_FILE=merged.info COVERAGE_FORMAT=istanbul
	assert_success
	assert_github_output "lines-coverage" "85.5"
	run cat "$GITHUB_STEP_SUMMARY"
	assert_line "| Statements | 82.27% |"

	# "json" names a file type: the layout is read from the report's shape.
	: >"$GITHUB_OUTPUT"
	: >"$GITHUB_STEP_SUMMARY"
	install_fixture pytest/coverage-standard.json "$WORK/merged.out"
	run_step summary COVERAGE_FILE=merged.out COVERAGE_FORMAT=json
	assert_success
	assert_github_output "lines-coverage" "85.5"
	run cat "$GITHUB_STEP_SUMMARY"
	assert_line "| Lines | 85.5% |"

	# An empty or auto COVERAGE_FORMAT (a direct call) detects the format, as
	# before.
	: >"$GITHUB_OUTPUT"
	install_fixture coverage/lcov-full.info "$WORK/lcov.info"
	run_step summary COVERAGE_FILE=lcov.info COVERAGE_FORMAT=
	assert_success
	assert_github_output "lines-coverage" "62.50"
	: >"$GITHUB_OUTPUT"
	run_step summary COVERAGE_FILE=lcov.info COVERAGE_FORMAT=auto
	assert_success
	assert_github_output "lines-coverage" "62.50"
}

@test "collect-coverage summary: an unknown COVERAGE_FORMAT is rejected up front (#1776)" {
	install_fixture coverage/lcov-full.info "$WORK/lcov.info"
	run_step summary COVERAGE_FILE=lcov.info COVERAGE_FORMAT=yaml
	assert_failure 1
	assert_output --partial "Invalid COVERAGE_FORMAT: yaml"
	run cat "$GITHUB_STEP_SUMMARY"
	assert_output ""
}

@test "collect-coverage summary: Cobertura and coverage.py JSON report measured branches (#1719)" {
	install_fixture coverage/sample_cobertura.xml "$WORK/coverage.xml"
	run_step summary COVERAGE_FILE=coverage.xml COVERAGE_FORMAT=cobertura
	assert_success
	assert_github_output "lines-coverage" "85.00"
	assert_github_output "branches-coverage" "80.00"
	assert_github_output "functions-coverage" "0"
	run cat "$GITHUB_STEP_SUMMARY"
	assert_line "| Lines | 85.00% |"
	assert_line "| Branches | 80.00% |"
	refute_output --partial "Functions"
	refute_output --partial "Statements"

	: >"$GITHUB_OUTPUT"
	: >"$GITHUB_STEP_SUMMARY"
	install_fixture coverage/coverage.json "$WORK/coverage.json"
	run_step summary COVERAGE_FILE=coverage.json COVERAGE_FORMAT=json
	assert_success
	run grep -E '^lines-coverage=80(\.0)?$' "$GITHUB_OUTPUT"
	assert_success
	assert_github_output "branches-coverage" "100"
	run cat "$GITHUB_STEP_SUMMARY"
	assert_line --regexp '^\| Lines \| 80(\.0)?% \|$'
	assert_line "| Branches | 100% |"
	refute_output --partial "Statements"
}

@test "collect-coverage summary: coverage.py shows a measured zero and marks absent branches n/a (#1719)" {
	install_fixture pytest/coverage-0.json "$WORK/coverage.json"
	run_step summary COVERAGE_FILE=coverage.json
	assert_success
	assert_github_output "branches-coverage" "0"
	run cat "$GITHUB_STEP_SUMMARY"
	assert_line "| Branches | 0% |"

	: >"$GITHUB_OUTPUT"
	: >"$GITHUB_STEP_SUMMARY"
	install_fixture pytest/coverage-no-branches.json "$WORK/coverage.json"
	run_step summary COVERAGE_FILE=coverage.json
	assert_success
	assert_github_output "branches-coverage" "n/a"
	run cat "$GITHUB_STEP_SUMMARY"
	assert_line "| Branches | n/a |"
}

@test "collect-coverage: a summary merges to istanbul and the summary step reads it through merged-format (#1776)" {
	forbid_nyc
	install_fixture vitest/coverage-summary-distinct-statements.json "$WORK/coverage-summary.json"

	# The caller picks the output name; the format travels with the output.
	run_step merge COVERAGE_FILES=coverage-summary.json OUTPUT_FILE=merged.info
	assert_success
	assert_github_output "merged-coverage-file" "merged.info"
	assert_github_output "merged-format" "istanbul"
	assert_github_output "coverage-percent" "85.5"
	run cmp "$WORK/coverage-summary.json" "$WORK/merged.info"
	assert_success
	# A percentage summary never reaches the per-file map merge.
	assert_file_not_exists "${BATS_TEST_TMPDIR}/nyc-calls"

	local merged_format
	merged_format="$(sed -n 's/^merged-format=//p' "$GITHUB_OUTPUT")"
	: >"$GITHUB_OUTPUT"
	run_step summary COVERAGE_FILE=merged.info COVERAGE_FORMAT="$merged_format" COVERAGE_PERCENT=85.5
	assert_success
	assert_github_output "lines-coverage" "85.5"
	assert_github_output "branches-coverage" "72.28"
	assert_github_output "functions-coverage" "90"
	run cat "$GITHUB_STEP_SUMMARY"
	assert_line "| Statements | 82.27% |"
}

@test "collect-coverage merge: the standard Vitest summary keeps its percentage and format (#1722)" {
	install_fixture vitest/coverage-summary-standard.json "$WORK/coverage-summary.json"
	run_step merge COVERAGE_FILES=coverage-summary.json
	assert_success
	assert_github_output "merged-coverage-file" "merged-coverage.json"
	assert_github_output "merged-format" "istanbul"
	assert_github_output "coverage-percent" "85.5"

	: >"$GITHUB_OUTPUT"
	run_step summary COVERAGE_FILE=merged-coverage.json COVERAGE_FORMAT=istanbul
	assert_success
	assert_github_output "lines-coverage" "85.5"
	assert_github_output "branches-coverage" "72.3"
}

@test "collect-coverage merge: two summaries are refused by name, never merged as per-file maps (#1776)" {
	forbid_nyc
	install_fixture vitest/coverage-summary-standard.json "$WORK/a-summary.json"
	install_fixture vitest/coverage-summary-distinct-statements.json "$WORK/b-summary.json"

	run_step merge COVERAGE_FILES=a-summary.json,b-summary.json
	assert_failure 1
	assert_output --partial "Cannot merge 2 JSON coverage reports"
	assert_output --partial "a-summary.json"
	assert_file_not_exists "${BATS_TEST_TMPDIR}/nyc-calls"
	assert_file_not_exists "$WORK/merged-coverage.json"
	refute_github_output_key "coverage-percent"

	# A summary beside a per-file map is refused the same way.
	install_fixture coverage/istanbul-final-statements.json "$WORK/coverage-final.json"
	run_step merge COVERAGE_FILES=coverage-final.json,a-summary.json INPUT_FORMAT=istanbul
	assert_failure 1
	assert_output --partial "Cannot merge 2 JSON coverage reports"
	assert_file_not_exists "${BATS_TEST_TMPDIR}/nyc-calls"
}

@test "collect-coverage merge: per-file maps still go to the map merge (#1776)" {
	# shellcheck disable=SC2016 # expanded inside the mock
	mock_command_multi "nyc" '
		merge\ *) printf "%s\n" "$*" >>"$BATS_TEST_TMPDIR/nyc-calls"; exit 97;;
		*) exit 91;;
	'
	install_fixture coverage/istanbul-final-statements.json "$WORK/a.json"
	install_fixture detect/istanbul-js.json "$WORK/b.json"
	run_step merge COVERAGE_FILES=a.json,b.json
	assert_failure
	refute_output --partial "Cannot merge 2 JSON coverage reports"
}

@test "collect-coverage merge: several per-file maps reach nyc and the merged report is published (#1199)" {
	# The step runs under errexit and calls the map merge as a plain statement,
	# so a statement that returns non-zero inside it stops the step before nyc.
	# shellcheck disable=SC2016 # expanded inside the mock
	mock_command_multi "nyc" '
		merge\ *)
			ls "$2" >"$BATS_TEST_TMPDIR/nyc-staged"
			jq -s add "$2"/coverage-*.json >"$3"
			;;
		*) exit 91;;
	'
	install_fixture coverage/istanbul-final-statements.json "$WORK/a.json"
	install_fixture detect/istanbul-js.json "$WORK/b.json"

	run_step merge COVERAGE_FILES=a.json,b.json
	assert_success
	run cat "${BATS_TEST_TMPDIR}/nyc-staged"
	assert_output "$(printf 'coverage-0.json\ncoverage-1.json')"
	assert_github_output "merged-coverage-file" "merged-coverage.json"
	assert_github_output "merged-format" "istanbul"
	run jq -c 'keys' "$WORK/merged-coverage.json"
	assert_output '["/src/a.js","/src/app.js"]'
}

@test "collect-coverage merge: a malformed summary is refused as unreadable, never 0% (#1776)" {
	install_fixture coverage/istanbul-summary-malformed.json "$WORK/coverage-summary.json"
	run_step merge COVERAGE_FILES=coverage-summary.json
	assert_failure 1
	assert_output --partial "::error::The coverage report's line coverage is not a number: coverage-summary.json"
	assert_github_output "coverage-percent" "invalid"
	refute_github_output_key "merged-coverage-file"
	run grep -c -E "^coverage-percent=[0-9]" "$GITHUB_OUTPUT"
	assert_output "0"
}

@test "collect-coverage merge: empty and unrelated JSON are rejected by name, never 0% (#1776)" {
	local name
	: >"$WORK/empty.json"
	install_fixture coverage/not-coverage.json "$WORK/unrelated.json"
	printf '{"total": {}}' >"$WORK/hollow.json"
	for name in empty unrelated hollow; do
		: >"$GITHUB_OUTPUT"
		run_step merge COVERAGE_FILES="${name}.json"
		assert_failure 1
		assert_output --partial "${name}.json"
		assert_file_not_exists "$WORK/merged-coverage.json"
		run grep -c -E "^coverage-percent=[0-9]" "$GITHUB_OUTPUT"
		assert_output "0"
	done
}

@test "collect-coverage merge: coverage.py JSON without a meta object, or pretty-printed, merges as json (#1776)" {
	forbid_nyc
	local fixture
	for fixture in pytest/coverage-standard.json coverage/coverage-py-pretty.json; do
		: >"$GITHUB_OUTPUT"
		install_fixture "$fixture" "$WORK/coverage.json"
		run_step merge COVERAGE_FILES=coverage.json
		assert_success
		# Not istanbul: the comment would read .total.lines.pct of a report
		# that has none.
		assert_github_output "merged-format" "json"
		run cmp "$WORK/coverage.json" "$WORK/merged-coverage.json"
		assert_success
	done
	assert_file_not_exists "${BATS_TEST_TMPDIR}/nyc-calls"
	run grep -E '^coverage-percent=75(\.0)?$' "$GITHUB_OUTPUT"
	assert_success

	: >"$GITHUB_OUTPUT"
	run_step summary COVERAGE_FILE=merged-coverage.json COVERAGE_FORMAT=json
	assert_success
	run grep -E '^lines-coverage=75(\.0)?$' "$GITHUB_OUTPUT"
	assert_success
}

@test "collect-coverage merge: a generic coverage-number report keeps the json label and its percentage (#1776)" {
	forbid_nyc
	echo '{"coverage": 92.5}' >"$WORK/coverage.json"
	run_step merge COVERAGE_FILES=coverage.json
	assert_success
	assert_github_output "merged-format" "json"
	assert_github_output "coverage-percent" "92.5"
	assert_file_not_exists "${BATS_TEST_TMPDIR}/nyc-calls"

	: >"$GITHUB_OUTPUT"
	run_step summary COVERAGE_FILE=merged-coverage.json COVERAGE_FORMAT=json
	assert_success
	assert_github_output "lines-coverage" "92.5"
	run cat "$GITHUB_STEP_SUMMARY"
	assert_line "| Lines | 92.5% |"
}

@test "collect-coverage merge: the merged report is read as its merged format, whatever the output file is called (#1776)" {
	# LCOV under a .json name, and a converted report: the percentage comes
	# from the format the step reports, not from the name.
	install_fixture coverage/lcov-full.info "$WORK/lcov.info"
	run_step merge COVERAGE_FILES=lcov.info OUTPUT_FILE=merged.json
	assert_success
	assert_github_output "merged-format" "lcov"
	assert_github_output "coverage-percent" "62.50"

	: >"$GITHUB_OUTPUT"
	install_fixture coverage/sample_cobertura.xml "$WORK/coverage.xml"
	run_step merge COVERAGE_FILES=coverage.xml OUTPUT_FORMAT=lcov OUTPUT_FILE=converted.xml
	assert_success
	assert_github_output "merged-format" "lcov"
	assert_github_output "coverage-percent" "100.00"
	: >"$GITHUB_OUTPUT"
	run_step summary COVERAGE_FILE=converted.xml COVERAGE_FORMAT=lcov
	assert_success
	assert_github_output "lines-coverage" "100.00"
	run cat "$GITHUB_STEP_SUMMARY"
	assert_line "| Statements | n/a |"
}

@test "collect-coverage merge: a summary asked for as json keeps its percentages (#1776)" {
	install_fixture vitest/coverage-summary-distinct-statements.json "$WORK/coverage-summary.json"
	run_step merge COVERAGE_FILES=coverage-summary.json OUTPUT_FORMAT=json
	assert_success
	assert_github_output "merged-format" "json"
	assert_github_output "coverage-percent" "85.5"
	: >"$GITHUB_OUTPUT"
	run_step summary COVERAGE_FILE=merged-coverage.json COVERAGE_FORMAT=json
	assert_success
	run cat "$GITHUB_STEP_SUMMARY"
	assert_line "| Statements | 82.27% |"
}

@test "collect-coverage action: the summary step is given the merge step's merged-format (#1776)" {
	# The lines of the step with id "summary", up to the next step.
	local action="${PROJECT_ROOT}/.github/actions/collect-coverage/action.yml"
	run awk '
		/^    - name:/ { in_step = 0 }
		/^      id: summary$/ { in_step = 1 }
		in_step { print }
	' "$action"
	assert_success
	# shellcheck disable=SC2016 # a GitHub expression, not a shell expansion
	assert_line '        COVERAGE_FORMAT: ${{ steps.merge.outputs.merged-format }}'
	# shellcheck disable=SC2016 # a GitHub expression, not a shell expansion
	assert_line '        COVERAGE_FILE: ${{ steps.merge.outputs.merged-coverage-file }}'
}

@test "collect-coverage merge: explicit istanbul label over a coverage.py JSON report fails by name, never 0% (#1776)" {
	local fixture
	for fixture in coverage/coverage.json pytest/coverage-standard.json; do
		: >"$GITHUB_OUTPUT"
		install_fixture "$fixture" "$WORK/coverage.json"
		run_step merge COVERAGE_FILES=coverage.json INPUT_FORMAT=istanbul
		assert_failure 1
		assert_output --partial "invalid istanbul: not an Istanbul report"
		assert_output --partial "Coverage file is not valid istanbul: coverage.json"
		assert_file_not_exists "$WORK/merged-coverage.json"
		refute_github_output_key "coverage-percent"
	done
}

@test "collect-coverage summary: an Istanbul report with nothing to read is unreadable, not a dead step (#1776)" {
	install_fixture coverage/coverage.json "$WORK/coverage.json"
	run_step summary COVERAGE_FILE=coverage.json COVERAGE_FORMAT=istanbul
	assert_success
	assert_output --partial "::warning::The coverage report's Lines value is not a number"
	assert_github_output "lines-coverage" "invalid"
	run cat "$GITHUB_STEP_SUMMARY"
	assert_line "| Lines | ⚠️ unreadable |"
	refute_output --partial "| Lines | 0% |"
}

@test "collect-coverage convert: a detected summary has no line data to turn into LCOV, and stays json (#1776)" {
	install_fixture vitest/coverage-summary-standard.json "$WORK/coverage-summary.json"
	echo "caller-owned" >"$WORK/out.lcov"

	# Detected as istanbul now, so it fails like a declared istanbul summary.
	run_step convert INPUT_FILE=coverage-summary.json OUTPUT_FORMAT=lcov OUTPUT_FILE=out.lcov
	assert_failure 1
	assert_output --partial "Conversion produced no usable lcov report from istanbul input"
	run cat "$WORK/out.lcov"
	assert_output "caller-owned"

	run_step convert INPUT_FILE=coverage-summary.json OUTPUT_FORMAT=json OUTPUT_FILE=out.json
	assert_success
	assert_github_output "converted-file" "out.json"
	run cmp "$WORK/coverage-summary.json" "$WORK/out.json"
	assert_success
}

# =============================================================================
# Review round 2 (#1776): a "total" is never replaced by its file rows, a
# lines-only per-file report is read, and detected JSON converts to json
# =============================================================================

# Run the merge step with a shell trace, so a test can tell whether the
# per-file map merger was entered at all. The nyc mock alone cannot: the
# merger may stop before it reaches nyc.
run_merge_traced() {
	# Keep the child trace on stderr with a stable prefix even under kcov.
	# shellcheck disable=SC2016 # $WORK and $SCRIPT are expanded by the inner bash
	run env -u BASH_ENV -u BASH_XTRACEFD PS4='+ ' STEP=merge WORK="$WORK" SCRIPT="$SCRIPT" "$@" bash -c 'cd "$WORK" && exec bash -x "$SCRIPT"'
}

# Assert the traced merge never entered the per-file map merger or nyc.
refute_map_merge() {
	refute_output --regexp '\+ merge_istanbul_files '
	assert_file_not_exists "${BATS_TEST_TMPDIR}/nyc-calls"
}

@test "collect-coverage merge: an empty summary total is refused under every label, never read from its file rows (#1776)" {
	# The reviewed reproduction: the rows alone would read 85.5.
	forbid_nyc
	jq '.total = {}' "${FIXTURES_DIR}/vitest/coverage-summary-distinct-statements.json" >"$WORK/coverage-summary.json"
	local label
	for label in auto json istanbul; do
		: >"$GITHUB_OUTPUT"
		run_merge_traced COVERAGE_FILES=coverage-summary.json INPUT_FORMAT="$label"
		assert_failure 1
		assert_output --partial '"total" is not an Istanbul summary total'
		assert_output --partial "Coverage file is not valid"
		refute_map_merge
		refute_github_output_key "merged-coverage-file"
		refute_github_output_key "merged-format"
		assert_file_not_exists "$WORK/merged-coverage.json"
		run grep -c -E "^coverage-percent=[0-9]" "$GITHUB_OUTPUT"
		assert_output "0"
	done
}

@test "collect-coverage merge: a malformed summary total beside valid file rows is refused under every label (#1776)" {
	forbid_nyc
	local program label
	for program in '.total = null' '.total = 5' '.total |= map_values(del(.pct))' \
		'.total.lines.pct = "85.5%"' 'del(.total.lines)'; do
		jq "$program" "${FIXTURES_DIR}/vitest/coverage-summary-distinct-statements.json" >"$WORK/coverage-summary.json"
		for label in auto json istanbul; do
			: >"$GITHUB_OUTPUT"
			run_merge_traced COVERAGE_FILES=coverage-summary.json INPUT_FORMAT="$label"
			assert_failure 1
			# Refused as the input, before any merge: by name, or as a
			# percentage that is not a number.
			assert_output --regexp '("total" is not an Istanbul summary total|line coverage is not a number: coverage-summary\.json)'
			refute_map_merge
			refute_github_output_key "merged-coverage-file"
			assert_file_not_exists "$WORK/merged-coverage.json"
			run grep -c -E "^coverage-percent=[0-9]" "$GITHUB_OUTPUT"
			assert_output "0"
		done
	done
}

@test "collect-coverage merge: two reports with empty totals are refused, never merged as per-file maps (#1776)" {
	forbid_nyc
	jq '.total = {}' "${FIXTURES_DIR}/vitest/coverage-summary-distinct-statements.json" >"$WORK/a.json"
	cp "$WORK/a.json" "$WORK/b.json"
	local label
	for label in auto json istanbul; do
		run_merge_traced COVERAGE_FILES=a.json,b.json INPUT_FORMAT="$label"
		assert_failure 1
		assert_output --partial '"total" is not an Istanbul summary total'
		refute_map_merge
		assert_file_not_exists "$WORK/merged-coverage.json"
	done
}

@test "collect-coverage merge: a per-file report with only lines totals reads 80% under every label (#1776)" {
	printf '%s' '{"a.js":{"lines":{"total":10,"covered":8}}}' >"$WORK/coverage.json"
	local label
	for label in auto json istanbul; do
		: >"$GITHUB_OUTPUT"
		rm -f "$WORK/merged-coverage.json"
		run_merge_traced COVERAGE_FILES=coverage.json INPUT_FORMAT="$label"
		assert_success
		# A per-file report: this one does go to the map merger.
		assert_output --regexp '\+ merge_istanbul_files '
		assert_github_output "merged-format" "istanbul"
		assert_github_output "coverage-percent" "80"
		run cmp "$WORK/coverage.json" "$WORK/merged-coverage.json"
		assert_success
	done

	: >"$GITHUB_OUTPUT"
	run_step summary COVERAGE_FILE=merged-coverage.json COVERAGE_FORMAT=istanbul
	assert_success
	assert_github_output "lines-coverage" "80"
	run cat "$GITHUB_STEP_SUMMARY"
	assert_line "| Lines | 80% |"
}

@test "collect-coverage convert: a detected coverage.py JSON report passes through to json unchanged (#1776)" {
	# Compact with a meta object, pretty-printed, and totals only.
	local fixture
	for fixture in pytest/coverage-standard.json coverage/coverage-py-pretty.json coverage/coverage.json; do
		: >"$GITHUB_OUTPUT"
		rm -f "$WORK/out.json"
		install_fixture "$fixture" "$WORK/coverage.json"
		run_step convert INPUT_FILE=coverage.json OUTPUT_FORMAT=json OUTPUT_FILE=out.json
		assert_success
		refute_output --partial "unsupported coverage conversion"
		assert_github_output "converted-file" "out.json"
		run cmp "$WORK/coverage.json" "$WORK/out.json"
		assert_success
		# INPUT_FORMAT=auto is the same request.
		rm -f "$WORK/out.json"
		run_step convert INPUT_FILE=coverage.json INPUT_FORMAT=auto OUTPUT_FORMAT=json OUTPUT_FILE=out.json
		assert_success
		run cmp "$WORK/coverage.json" "$WORK/out.json"
		assert_success
	done
	# A generic coverage-number report is the same passthrough.
	echo '{"coverage": 92.5}' >"$WORK/coverage.json"
	run_step convert INPUT_FILE=coverage.json OUTPUT_FORMAT=json OUTPUT_FILE=out.json
	assert_success
	run cmp "$WORK/coverage.json" "$WORK/out.json"
	assert_success
}

@test "collect-coverage convert: the passthrough to json is validated, never a copy of an unreadable report (#1776)" {
	echo "caller-owned" >"$WORK/out.json"
	install_fixture coverage/not-coverage.json "$WORK/unrelated.json"
	printf '%s' '{"totals": {"percent_covered": "85.5%"}}' >"$WORK/bad-percent.json"
	jq '.total = {}' "${FIXTURES_DIR}/vitest/coverage-summary-distinct-statements.json" >"$WORK/hollow.json"
	local name
	for name in unrelated bad-percent hollow; do
		run_step convert INPUT_FILE="${name}.json" OUTPUT_FORMAT=json OUTPUT_FILE=out.json
		assert_failure 1
		assert_output --partial "The coverage report is unreadable: ${name}.json"
		run cat "$WORK/out.json"
		assert_output "caller-owned"
	done
	# The same emptied total under a declared istanbul label.
	run_step convert INPUT_FILE=hollow.json INPUT_FORMAT=istanbul OUTPUT_FORMAT=json OUTPUT_FILE=out.json
	assert_failure 1
	run cat "$WORK/out.json"
	assert_output "caller-owned"
}

@test "collect-coverage convert: a declared coverage-py and a coverage.py data file keep the coverage-py conversions (#1776)" {
	# Declared: the caller named the conversion, and no converter implements it.
	install_fixture pytest/coverage-standard.json "$WORK/coverage.json"
	run_step convert INPUT_FILE=coverage.json INPUT_FORMAT=coverage-py OUTPUT_FORMAT=json OUTPUT_FILE=out.json
	assert_failure 2
	assert_output --partial "::error::unsupported coverage conversion: coverage-py -> json"
	assert_file_not_exists "$WORK/out.json"

	# Detected: the SQLite data file is no JSON report to copy.
	printf 'SQLite format 3\000rest-of-data' >"$WORK/.coverage"
	run_step convert INPUT_FILE=.coverage OUTPUT_FORMAT=json OUTPUT_FILE=out.json
	assert_failure 2
	assert_output --partial "::error::unsupported coverage conversion: coverage-py -> json"
	assert_file_not_exists "$WORK/out.json"

	# Detected, to LCOV: the data file still goes to the coverage CLI.
	# shellcheck disable=SC2016 # case body runs inside the mock, not here
	mock_command_multi "coverage" '
		lcov\ -o\ *) printf "TN:\nSF:src/a.py\nDA:1,1\nDA:2,0\nLF:2\nLH:1\nend_of_record\n" >"${3}";;
		*) echo "unexpected coverage args: $*" >&2; exit 1;;
	'
	run_step convert INPUT_FILE=.coverage OUTPUT_FORMAT=lcov OUTPUT_FILE=out.lcov
	assert_success
	assert_github_output "converted-file" "out.lcov"

	# A detected JSON report has no converter to LCOV: refused by name, and
	# the coverage CLI is never run on a file that is not its data.
	run_step convert INPUT_FILE=coverage.json OUTPUT_FORMAT=lcov OUTPUT_FILE=report.lcov
	assert_failure 2
	assert_output --partial "::error::unsupported coverage conversion: json -> lcov"
	refute_output --partial "unexpected coverage args"
	assert_file_not_exists "$WORK/report.lcov"
}

# =============================================================================
# The marker a job stages in place of a coverage summary (#1775)
# =============================================================================

@test "collect-coverage merge: a glob over merged artifacts skips the not-staged marker and reads the real summary (#1775)" {
	# reusable-coverage.yml downloads *-coverage with merge-multiple: one
	# artifact brought a real summary, the Node one only its marker.
	mkdir -p "$WORK/coverage-artifacts"
	install_fixture "vitest/coverage-summary-100.json" "$WORK/coverage-artifacts/coverage-summary.json"
	echo "The coverage gate had no parsed line percentage" >"$WORK/coverage-artifacts/COVERAGE-SUMMARY-NOT-STAGED.txt"

	run_step merge COVERAGE_FILES='coverage-artifacts/*' INPUT_FORMAT=auto
	assert_success
	assert_output --partial "Skipping coverage-artifacts/COVERAGE-SUMMARY-NOT-STAGED.txt"
	refute_output --partial "Cannot detect coverage format"
	assert_github_output "coverage-percent" "100"
	assert_github_output "merged-format" "istanbul"
}

@test "collect-coverage merge: the marker is skipped with a nested summary too, and when it is named outright (#1775)" {
	mkdir -p "$WORK/coverage-artifacts/custom"
	install_fixture "vitest/coverage-summary-standard.json" "$WORK/coverage-artifacts/coverage-summary.json"
	install_fixture "vitest/coverage-summary-0.json" "$WORK/coverage-artifacts/custom/summary.json"
	echo "why" >"$WORK/coverage-artifacts/COVERAGE-SUMMARY-NOT-STAGED.txt"

	run_step merge COVERAGE_FILES='coverage-artifacts/*' INPUT_FORMAT=auto
	assert_success
	assert_github_output "coverage-percent" "85.5"

	run_step merge COVERAGE_FILES='coverage-artifacts/COVERAGE-SUMMARY-NOT-STAGED.txt,coverage-artifacts/coverage-summary.json' INPUT_FORMAT=auto
	assert_success
	assert_github_output "coverage-percent" "85.5"
}

@test "collect-coverage merge: a marker alone is no coverage and fails (#1775)" {
	mkdir -p "$WORK/coverage-artifacts"
	echo "why" >"$WORK/coverage-artifacts/COVERAGE-SUMMARY-NOT-STAGED.txt"

	run_step merge COVERAGE_FILES='coverage-artifacts/*' INPUT_FORMAT=auto
	assert_failure 1
	assert_output --partial "No valid coverage files found"
	refute_github_output_key "coverage-percent"
	refute_github_output_key "merged-coverage-file"
}

@test "collect-coverage merge: only the exact reserved name is skipped; any other invalid file is still rejected (#1775)" {
	local name
	mkdir -p "$WORK/coverage-artifacts"
	install_fixture "vitest/coverage-summary-100.json" "$WORK/coverage-artifacts/coverage-summary.json"
	for name in "NOTES.txt" "coverage-summary-not-staged.txt" "COVERAGE-SUMMARY-NOT-STAGED.txt.bak" \
		"X-COVERAGE-SUMMARY-NOT-STAGED.txt" "COVERAGE-SUMMARY-NOT-STAGED.json"; do
		rm -f "$WORK"/coverage-artifacts/*.txt "$WORK"/coverage-artifacts/*.bak \
			"$WORK/coverage-artifacts/COVERAGE-SUMMARY-NOT-STAGED.json"
		echo "not a coverage report" >"$WORK/coverage-artifacts/${name}"
		: >"$GITHUB_OUTPUT"
		run_step merge COVERAGE_FILES='coverage-artifacts/*' INPUT_FORMAT=auto
		assert_failure
		refute_output --partial "Skipping"
		refute_github_output_key "coverage-percent"
	done
}

@test "collect-coverage merge: the marker's name is the one the staging script writes (#1775)" {
	run bash -c 'source "$1" && printf "%s" "$COVERAGE_SUMMARY_NOT_STAGED"' name \
		"${PROJECT_ROOT}/scripts/ci/lib/testing/coverage/metrics.sh"
	assert_output "COVERAGE-SUMMARY-NOT-STAGED.txt"
	run grep -c 'MARKER="${STAGE_DIR}/${COVERAGE_SUMMARY_NOT_STAGED}"' \
		"${PROJECT_ROOT}/scripts/ci/actions/stage-node-coverage-test-summary.sh"
	assert_output "1"
}

@test "collect-coverage merge: failed nyc report cannot publish partial LCOV" {
	mock_command_multi "nyc" '
		merge\ *) jq -s add "$2"/coverage-*.json >"$3" ;;
		report\ *)
			for arg in "$@"; do
				case "$arg" in --report-dir=*) dir=${arg#--report-dir=} ;; esac
			done
			printf "TN:\nSF:a.js\nDA:1,1\nLF:1\nLH:1\nend_of_record\n" >"$dir/lcov.info"
			echo "nyc says why" >&2
			exit 42 ;;
		*) exit 91 ;;
	'
	install_fixture coverage/istanbul-final-statements.json "$WORK/a.json"
	install_fixture detect/istanbul-js.json "$WORK/b.json"
	run_step merge COVERAGE_FILES=a.json,b.json OUTPUT_FORMAT=lcov
	assert_failure 1
	assert_output --partial "Conversion failed"
	assert_output --partial "nyc says why"
	assert_file_not_exists "$WORK/merged-coverage.lcov"
	refute_github_output_key "coverage-percent"
}

@test "collect-coverage merge: the project's own nyc threshold does not stop a conversion" {
	mock_command_multi "nyc" '
		merge\ *) jq -s add "$2"/coverage-*.json >"$3" ;;
		report\ *)
			for arg in "$@"; do
				case "$arg" in --report-dir=*) dir=${arg#--report-dir=} ;; esac
			done
			printf "TN:\nSF:a.js\nDA:1,1\nLF:1\nLH:1\nend_of_record\n" >"$dir/lcov.info"
			[[ " $* " == *" --check-coverage=false "* ]] ;;
		*) exit 91 ;;
	'
	install_fixture coverage/istanbul-final-statements.json "$WORK/a.json"
	install_fixture detect/istanbul-js.json "$WORK/b.json"
	run_step merge COVERAGE_FILES=a.json,b.json OUTPUT_FORMAT=lcov
	assert_success
	assert_file_exists "$WORK/merged-coverage.lcov"
}

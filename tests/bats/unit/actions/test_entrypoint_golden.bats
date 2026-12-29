#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Well-formed coverage, test-result and security inputs render as
# main's scripts did through every entry point no other golden covers (#1692)

load "../../../helpers/common"
load "../../../helpers/entrypoint_golden"

setup() {
	setup_temp_dir
}

teardown() {
	teardown_temp_dir
}

@test "entry points: well-formed reports convert, summarise, badge, parse and format as on main (#1692)" {
	run golden_matches "${PROJECT_ROOT}/tests/fixtures/entrypoint-golden/well-formed.main.txt" \
		entrypoint_golden_render "${BATS_TEST_TMPDIR}/golden"
	assert_success
}

@test "entry points: lcov, nyc, pycobertura, lcov_cobertura and coverage on PATH are hidden from the golden (#1692 review)" {
	# Each stand-in fails loudly, so a converter that is not hidden changes
	# what the golden records.
	local stub="${BATS_TEST_TMPDIR}/stub-bin" tool
	mkdir -p "$stub"
	for tool in lcov nyc pycobertura lcov_cobertura coverage; do
		printf '#!/usr/bin/env bash\necho "stub %s" >&2\nexit 97\n' "$tool" >"${stub}/${tool}"
		chmod +x "${stub}/${tool}"
	done
	# stdout only, never through run: under kcov the traced shell's trace can
	# reach stderr, and run would capture it.
	local hidden found
	hidden="$(env PATH="${stub}:${PATH}" bash -c 'source "$1"; _entrypoint_golden_path "$2"' \
		_ "${PROJECT_ROOT}/tests/helpers/entrypoint_golden.bash" "${BATS_TEST_TMPDIR}/probe" 2>/dev/null)"
	[[ -n "$hidden" && "$hidden" != *"$stub"* ]]
	found="$(env PATH="$hidden" bash -c 'command -v lcov nyc pycobertura lcov_cobertura coverage' 2>/dev/null || true)"
	[[ -z "$found" ]]
	PATH="${stub}:${PATH}" run golden_matches "${PROJECT_ROOT}/tests/fixtures/entrypoint-golden/well-formed.main.txt" \
		entrypoint_golden_render "${BATS_TEST_TMPDIR}/golden"
	assert_success
}

# Prints one case of the golden file: the lines after "=== NAME" up to the
# next case.
golden_case() {
	awk -v name="$1" '
		/^=== / { in_case = ($0 == "=== " name); next }
		in_case { print }
	' "${PROJECT_ROOT}/tests/fixtures/entrypoint-golden/well-formed.main.txt"
}

@test "entry points: the golden records a Vitest summary's four real percentages, not 0 (#1776)" {
	# Reviewed rows: re-recording the golden from a regressed script fails here.
	run golden_case summary-coverage-summary-standard.json
	assert_success
	assert_line "exit=0"
	assert_line "lines-coverage=85.5"
	assert_line "branches-coverage=72.3"
	assert_line --regexp '^functions-coverage=90(\.0)?$'
	assert_line "| Lines | 85.5% |"
	assert_line "| Branches | 72.3% |"
	assert_line --regexp '^\| Functions \| 90(\.0)?% \|$'
	assert_line "| Statements | 85.5% |"
	refute_line "| Lines | 0% |"

	run golden_case summary-coverage-summary-distinct-statements.json
	assert_line "| Lines | 85.5% |"
	assert_line "| Statements | 82.27% |"
	run golden_case summary-declared-istanbul
	assert_line "lines-coverage=85.5"
	assert_line "| Statements | 82.27% |"
	run golden_case combine-summary-distinct-statements
	assert_line "merged-format=istanbul"
	assert_line "coverage-percent=85.5"
}

@test "entry points: the golden keeps a real 0% and an empty coverage map apart (#1776)" {
	run golden_case summary-coverage-summary-0.json
	assert_success
	assert_line "lines-coverage=0"
	assert_line "| Lines | 0% |"
	assert_line "| Branches | 0% |"
	assert_line "| Functions | 0% |"
	assert_line "| Statements | 0% |"

	run golden_case summary-coverage-summary-empty-map.json
	assert_line "lines-coverage=Unknown"
	assert_line "| Lines | n/a |"
	assert_line "| Statements | n/a |"
	refute_line "| Lines | 0% |"
}

@test "entry points: the golden records no statements value for LCOV (#1776)" {
	local name
	for name in summary-lcov-full.info summary-lcov-line-only.info; do
		run golden_case "$name"
		assert_success
		assert_line "| Statements | n/a |"
		refute_line --regexp '^\| Statements \| [0-9]'
	done
	run golden_case summary-lcov-full.info
	assert_line "| Lines | 62.50% |"
	assert_line "| Branches | 33.33% |"
	assert_line "| Functions | 66.67% |"
}

@test "entry points: the golden keeps Cobertura rows and reads coverage.py branches with and without meta (#1719)" {
	run golden_case summary-sample_cobertura.xml
	assert_success
	assert_output "$(printf '%s\n' 'exit=0' '--- outputs' 'lines-coverage=85.00' 'branches-coverage=80.00' \
		'functions-coverage=0' '--- summary' '## Coverage Summary' '' '| Metric | Coverage |' \
		'|--------|----------|' '| Lines | 85.00% |' '| Branches | 80.00% |')"
	run golden_case summary-coverage.json
	assert_line --regexp '^lines-coverage=80(\.0)?$'
	assert_line "branches-coverage=100"
	assert_line "| Branches | 100% |"
	refute_line --partial "Statements"
	# The #1722 reproduction: coverage.py JSON that detection called plain json.
	run golden_case summary-coverage-standard.json
	assert_line "lines-coverage=85.5"
	assert_line "branches-coverage=84"
	assert_line "| Branches | 84% |"
	assert_line "| Lines | 85.5% |"
	refute_line "| Lines | 0% |"
	run golden_case summary-declared-json-coverage-py
	assert_line "lines-coverage=85.5"
	assert_line "branches-coverage=84"
	assert_line "| Branches | 84% |"
}

@test "entry points: the golden refuses an emptied summary total, reads a lines-only report and copies detected coverage.py JSON (#1776)" {
	# Reviewed rows: re-recording the golden from a regressed script fails here.
	# The file rows beside the empty "total" would read 85.5.
	run golden_case merge-declared-istanbul-empty-total
	assert_success
	assert_output "$(printf '%s\n' 'exit=1' '--- outputs' '--- summary')"

	run golden_case merge-lines-only-map
	assert_line "exit=0"
	assert_line "merged-format=istanbul"
	assert_line "coverage-percent=80"
	assert_line '{"a.js": {"lines": {"total": 10, "covered": 8}}}'

	run golden_case convert-detected-coverage-py-json
	assert_line "exit=0"
	assert_line "converted-file=out.json"
	assert_line "--- ./out.json"
	assert_line --partial '"percent_covered": 85.5'
}

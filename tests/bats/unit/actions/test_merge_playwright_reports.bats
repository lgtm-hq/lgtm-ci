#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Tests for scripts/ci/actions/merge-playwright-reports.sh (#804):
#          the JSON fallback tolerates malformed shard reports, and (#1474)
#          the merged totals are the sum of the shards end to end.

load "../../../helpers/common"

SCRIPT="${PROJECT_ROOT}/scripts/ci/actions/merge-playwright-reports.sh"
SHARD_2="${PROJECT_ROOT}/tests/fixtures/playwright/reports/json-matrix-shard-2of2.json"

setup() {
	setup_temp_dir
	scrub_ci_step_env
	export INPUT_DIR="${BATS_TEST_TMPDIR}/reports"
	export OUTPUT_DIR="${BATS_TEST_TMPDIR}/merged"
	mkdir -p "$INPUT_DIR"
	export GITHUB_OUTPUT="${BATS_TEST_TMPDIR}/github_output"
	: >"$GITHUB_OUTPUT"
}

teardown() {
	teardown_temp_dir
}

_github_output_value() {
	grep "^$1=" "$GITHUB_OUTPUT" | tail -1 | cut -d= -f2-
}

# The step of the action after the merge: the record of every report. Its outputs get
# the names the action gives them.
_read_reports() {
	local told="${BATS_TEST_TMPDIR}/record_output" files
	files="$(awk '/^json-reports<</ { end = substr($0, 15); next } $0 == end { end = "" } end { print }' "$GITHUB_OUTPUT")"
	: >"$told"
	env GITHUB_OUTPUT="$told" GITHUB_STEP_SUMMARY="${BATS_TEST_TMPDIR}/page.md" GITHUB_RUN_ID=1 \
		GITHUB_RUN_ATTEMPT=1 GITHUB_SERVER_URL=https://github.com GITHUB_REPOSITORY=o/r \
		GITHUB_WORKSPACE="$BATS_TEST_TMPDIR" REPORT_CALL=merge TOOL=playwright RESULTS_RUNNER=merge \
		RESULTS_V2_OUTPUT="${BATS_TEST_TMPDIR}/record/results.v2.json" STARTED_AT=1 \
		TESTS_FORMAT=playwright-json TESTS_FILES="$files" EACH_FILE="$INPUT_DIR" \
		python3 -I "${PROJECT_ROOT}/scripts/ci/actions/results_report.py" write || return
	sed -E 's/^tests-(passed|failed|skipped|xfailed)=/total-\1=/; s/^job-counts=/shard-counts=/' "$told" >>"$GITHUB_OUTPUT"
	cat "${BATS_TEST_TMPDIR}/page.md"
	[[ "$(sed -n 's/^status=//p' "$told")" != "error" ]]
}

@test "merge-playwright-reports merge: sums per-shard JSON stats" {
	install_fixture "playwright/reports/json-shard-1of2.json" "${INPUT_DIR}/a/playwright-results.json"
	install_fixture "playwright/reports/json-shard-2of2.json" "${INPUT_DIR}/b/playwright-results.json"

	run env STEP=merge REPORT_FORMAT=json bash "$SCRIPT"
	assert_success
	assert_equal "${OUTPUT_DIR}/merged-results.json" "$(_github_output_value merged-path)"
	run jq -c '.stats | [.expected, .unexpected, .flaky, .skipped, (.duration | round)]' \
		"${OUTPUT_DIR}/merged-results.json"
	# Each statistic keeps Playwright's meaning.
	assert_output "[1,1,1,1,2940]"
}

@test "merge-playwright-reports merge: a malformed shard is skipped, never used as base" {
	# Sorted first so it would have been the base before #804.
	install_fixture "playwright/reports/json-malformed.json" "${INPUT_DIR}/0-broken/playwright-results.json"
	install_fixture "playwright/reports/json-shard-2of2.json" "${INPUT_DIR}/1-ok/playwright-results.json"

	run env STEP=merge REPORT_FORMAT=json bash "$SCRIPT"
	assert_success
	assert_output --partial "Unparseable Playwright report skipped"
	assert_output --partial "::warning title=Playwright merge::1 shard report(s) were not valid JSON"
	run _read_reports
	assert_failure 1
	assert_output --partial "0-broken"
	run jq -c '[.stats.expected, .stats.unexpected, .stats.skipped]' "${OUTPUT_DIR}/merged-results.json"
	assert_output "[1,0,1]"
}

@test "merge-playwright-reports merge: valid and skipped shard filenames cannot start commands" {
	install_fixture "playwright/reports/json-malformed.json" "$INPUT_DIR/"'bad%\n::error::x.json'
	install_fixture "playwright/reports/json-shard-2of2.json" "$INPUT_DIR/"'good%\n::error::y.json'

	run env STEP=merge REPORT_FORMAT=json bash -O xpg_echo "$SCRIPT"
	assert_success
	assert_output --partial 'bad%\\n::error::x.json'
	refute_output --partial $'\n::error::'
	# The record's step gets both names and shows neither as a command.
	run _read_reports
	refute_output --regexp $'(^|\n)::error::'
}

@test "merge-playwright-reports merge: only malformed reports yields no merged path" {
	install_fixture "playwright/reports/json-malformed.json" "${INPUT_DIR}/a/playwright-results.json"

	run env STEP=merge REPORT_FORMAT=json bash "$SCRIPT"
	assert_success
	assert_output --partial "No valid JSON reports found to merge"
	assert_output --partial "::warning title=Playwright merge::1 shard report(s) were not valid JSON; nothing merged"
	assert_equal "" "$(_github_output_value merged-path)"
	# The page of the run still names the report.
	run _read_reports
	assert_failure 1
	assert_output --partial "could not be read"
	assert_file_not_exists "${OUTPUT_DIR}/merged-results.json"
}

@test "merge-playwright-reports parse-merged: malformed merged file reports zero tests" {
	install_fixture "playwright/reports/json-malformed.json" "${BATS_TEST_TMPDIR}/merged-results.json"

	run env STEP=parse-merged MERGED_PATH="${BATS_TEST_TMPDIR}/merged-results.json" bash "$SCRIPT"
	assert_success
	assert_output --partial "not valid JSON"
	assert_equal "0" "$(_github_output_value total-passed)"
}

@test "merge-playwright-reports parse-merged: reads a merge-reports JSON" {
	install_fixture "playwright/reports/json-merged.json" "${BATS_TEST_TMPDIR}/merged-results.json"

	run env STEP=parse-merged MERGED_PATH="${BATS_TEST_TMPDIR}/merged-results.json" bash "$SCRIPT"
	assert_success
	assert_equal "1" "$(_github_output_value total-passed)"
	assert_equal "2" "$(_github_output_value total-failed)"
	assert_equal "1" "$(_github_output_value total-skipped)"
}

# --- merged totals equal the sum of the shards (#1474) ----------------------
#
# The e2e-matrix merge job downloads one directory per shard artifact
# (playwright-<suite>-<browser>-<shard>/playwright-results.json). The fixture
# reports are the two legs of the consumer fixture's matrix run, one test each.

_install_matrix_shards() {
	install_fixture "playwright/reports/json-matrix-shard-1of2.json" \
		"${INPUT_DIR}/playwright-smoke-chromium-1/playwright-results.json"
	install_fixture "playwright/reports/json-matrix-shard-2of2.json" \
		"${INPUT_DIR}/playwright-smoke-chromium-2/playwright-results.json"
}

# Runs merge and then the record of its reports, as the composite action does.
_merge_then_parse() {
	run env STEP=merge REPORT_FORMAT=html bash "$SCRIPT"
	assert_success
	run _read_reports
	assert_success
}

@test "merge-playwright-reports: collect counts one JSON report per shard directory" {
	_install_matrix_shards

	run env STEP=collect bash "$SCRIPT"
	assert_success
	assert_output --partial "Found 0 blob reports and 2 JSON reports"
	assert_equal "2" "$(_github_output_value report-count)"
}

@test "merge-playwright-reports: the totals are the sum of two real shards" {
	_install_matrix_shards

	_merge_then_parse
	# Each shard ran one test; before #1474 the merged file kept only the
	# first shard's suites and the action printed "1 passed".
	assert_output --partial "| **2** | 0 | 0 | 2 |"
	assert_equal "2" "$(_github_output_value total-passed)"
	assert_equal "0" "$(_github_output_value total-failed)"
	assert_equal "0" "$(_github_output_value total-skipped)"
}

@test "merge-playwright-reports: the merged report holds every shard's specs" {
	_install_matrix_shards

	run env STEP=merge REPORT_FORMAT=html bash "$SCRIPT"
	assert_success
	run jq -c '[.suites[].file] | sort' "${OUTPUT_DIR}/merged-results.json"
	assert_output '["matrix-a.spec.js","matrix-b.spec.js"]'
	run jq -c '[.stats.expected, .stats.unexpected, .stats.skipped, .stats.duration]' \
		"${OUTPUT_DIR}/merged-results.json"
	# Integer-ms sum: 1258 (1258.417) + 1400 (1400.075).
	assert_output "[2,0,0,2658.492]"
}

@test "merge-playwright-reports: the totals of mixed-status shards" {
	install_fixture "playwright/reports/json-shard-1of2.json" "${INPUT_DIR}/a/playwright-results.json"
	install_fixture "playwright/reports/json-shard-2of2.json" "${INPUT_DIR}/b/playwright-results.json"

	_merge_then_parse
	# The same totals playwright merge-reports gives (json-merged.json): 1 / 2 / 1.
	# A test that passed on a retry has passed; flaky-tests says when that blocks.
	assert_equal "2" "$(_github_output_value total-passed)"
	assert_equal "1" "$(_github_output_value total-failed)"
	assert_equal "1" "$(_github_output_value total-skipped)"
}

@test "merge-playwright-reports merge: publishes per-shard counts" {
	_install_matrix_shards

	_merge_then_parse
	run jq -c '.' <<<"$(_github_output_value shard-counts)"
	assert_success
	assert_output '[{"report":"playwright-smoke-chromium-1/playwright-results.json","passed":1,"failed":0,"skipped":0,"xfailed":0},{"report":"playwright-smoke-chromium-2/playwright-results.json","passed":1,"failed":0,"skipped":0,"xfailed":0}]'
}

@test "merge-playwright-reports: an earlier merged-results.json is not a shard" {
	_install_matrix_shards
	# A re-run's pattern also matches the earlier attempt's merged artifact.
	install_fixture "playwright/reports/json-matrix-shard-1of2.json" \
		"${INPUT_DIR}/playwright-merged-report/merged-results.json"

	run env STEP=collect bash "$SCRIPT"
	assert_equal "2" "$(_github_output_value json-count)"
	_merge_then_parse
	assert_equal "2" "$(_github_output_value total-passed)"
}

@test "merge-playwright-reports merge: blob zips of every shard reach one merge-reports dir" {
	# Same blob file name in both legs, as with shard index 1 of two browsers.
	mkdir -p "${INPUT_DIR}/playwright-smoke-chromium-1/blob-report" \
		"${INPUT_DIR}/playwright-smoke-firefox-1/blob-report"
	echo chromium >"${INPUT_DIR}/playwright-smoke-chromium-1/blob-report/report-1.zip"
	echo firefox >"${INPUT_DIR}/playwright-smoke-firefox-1/blob-report/report-1.zip"
	local stub_dir="${BATS_TEST_TMPDIR}/bin"
	mkdir -p "$stub_dir"
	# Records each argument; for a directory, also the contents of its zips.
	cat >"${stub_dir}/bunx" <<'STUB'
#!/usr/bin/env bash
for arg in "$@"; do
	echo "arg:${arg}"
	if [[ -d "$arg" ]]; then
		cat "$arg"/*.zip | LC_ALL=C sort | sed 's/^/zip:/'
	fi
done
STUB
	chmod +x "${stub_dir}/bunx"

	run env PATH="${stub_dir}:${PATH}" STEP=merge REPORT_FORMAT=html bash "$SCRIPT"
	assert_success
	assert_output --partial "zip:chromium"
	assert_output --partial "zip:firefox"
	# Exactly one directory argument, holding both shards' zips.
	run grep -c '^arg:/' <<<"$output"
	assert_output "1"
}

@test "merge-playwright-reports merge: the blob staging dir is removed when merge-reports fails" {
	mkdir -p "${INPUT_DIR}/playwright-smoke-chromium-1/blob-report"
	echo chromium >"${INPUT_DIR}/playwright-smoke-chromium-1/blob-report/report-1.zip"
	local stub_dir="${BATS_TEST_TMPDIR}/bin" record="${BATS_TEST_TMPDIR}/staged-dir"
	mkdir -p "$stub_dir"
	# Records the staging directory, then fails like a broken merge.
	cat >"${stub_dir}/bunx" <<STUB
#!/usr/bin/env bash
printf '%s' "\${@: -1}" >"${record}"
exit 1
STUB
	chmod +x "${stub_dir}/bunx"

	run env PATH="${stub_dir}:${PATH}" STEP=merge REPORT_FORMAT=html bash "$SCRIPT"
	assert_failure
	[ -s "$record" ]
	# A directory: assert_file_not_exists would pass on it vacuously.
	run test -e "$(cat "$record")"
	assert_failure
}

# --- expected shards (#1474) --------------------------------------------------
#
# The workflow passes the setup job's matrix. Every leg's artifact directory
# must hold exactly one results file, or the merge fails instead of publishing
# the surviving shards' totals as the run's totals.

# The matrix as the setup job's generate-matrix.sh emits it, so a change to
# its shape breaks these tests instead of the merge in CI.
# Usage: _matrix <suites> <browsers> <shards>
_matrix() {
	local out="${BATS_TEST_TMPDIR}/matrix_output"
	: >"$out"
	env GITHUB_OUTPUT="$out" STEP=e2e-matrix SUITES="$1" BROWSERS="$2" SHARDS="$3" \
		bash "${PROJECT_ROOT}/scripts/ci/actions/generate-matrix.sh" >/dev/null
	sed -n 's/^matrix=//p' "$out"
}

_merge_and_read() {
	env STEP=merge REPORT_FORMAT="${REPORT_FORMAT:-html}" "$@" bash "$SCRIPT" && _read_reports
}

_merge_expecting() {
	run _merge_and_read EXPECTED_MATRIX="$1" ARTIFACT_PREFIX="${2:-playwright}"
}

@test "merge-playwright-reports merge: a blob-prefixed artifact with JSON shards takes the JSON path" {
	# Valid prefix; its shard directories match the old blob* name test.
	install_fixture "playwright/reports/json-matrix-shard-1of2.json" \
		"${INPUT_DIR}/blob_smoke-smoke-chromium-1/playwright-results.json"
	install_fixture "playwright/reports/json-matrix-shard-2of2.json" \
		"${INPUT_DIR}/blob_smoke-smoke-chromium-2/playwright-results.json"

	_merge_expecting "$(_matrix smoke chromium 2)" blob_smoke
	assert_success
	refute_output --partial "Merging blob reports"
	assert_output --partial "All 2 expected shard reports present"
	assert_file_exists "${OUTPUT_DIR}/merged-results.json"
}

@test "merge-playwright-reports merge: a shard with only an HTML report fails" {
	install_fixture "playwright/reports/json-matrix-shard-1of2.json" \
		"${INPUT_DIR}/playwright-smoke-chromium-1/playwright-results.json"
	# The leg uploaded its HTML report but no results file.
	install_fixture "playwright/reports/html-sidecar/playwright-report/index.html" \
		"${INPUT_DIR}/playwright-smoke-chromium-2/playwright-report/index.html"

	_merge_expecting "$(_matrix smoke chromium 2)"
	assert_failure
	assert_output --partial "::error title=Playwright merge::shard playwright-smoke-chromium-2: expected 1 results file, found 0"
	assert_file_not_exists "${OUTPUT_DIR}/merged-results.json"
}

@test "merge-playwright-reports merge: a shard that uploaded nothing fails" {
	install_fixture "playwright/reports/json-matrix-shard-1of2.json" \
		"${INPUT_DIR}/playwright-smoke-chromium-1/playwright-results.json"

	_merge_expecting "$(_matrix smoke chromium 2)"
	assert_failure
	assert_output --partial "shard playwright-smoke-chromium-2: expected 1 results file, found 0"
}

# A leg that died on infrastructure before Playwright wrote results already
# failed the test job; the merge still fails but leaves the ::error:: to it.
@test "merge-playwright-reports merge: after a failed test job a missing shard is a warning" {
	install_fixture "playwright/reports/json-matrix-shard-1of2.json" \
		"${INPUT_DIR}/playwright-smoke-chromium-1/playwright-results.json"

	run env STEP=merge REPORT_FORMAT=html EXPECTED_MATRIX="$(_matrix smoke chromium 2)" \
		TEST_RESULT=failure bash "$SCRIPT"
	assert_failure 1
	assert_output --partial "::warning title=Playwright merge::shard playwright-smoke-chromium-2: expected 1 results file, found 0"
	assert_output --partial "Playwright merge incomplete: the test job ended failure"
	refute_output --partial "::error"
	assert_file_not_exists "${OUTPUT_DIR}/merged-results.json"
}

@test "merge-playwright-reports merge: after a green or unset test result a missing shard is an error" {
	install_fixture "playwright/reports/json-matrix-shard-1of2.json" \
		"${INPUT_DIR}/playwright-smoke-chromium-1/playwright-results.json"
	local result
	for result in success ""; do
		run env STEP=merge REPORT_FORMAT=html EXPECTED_MATRIX="$(_matrix smoke chromium 2)" \
			TEST_RESULT="$result" bash "$SCRIPT"
		assert_failure 1
		assert_output --partial "::error title=Playwright merge::shard playwright-smoke-chromium-2: expected 1 results file, found 0"
		refute_output --partial "::warning"
		refute_output --partial "merge incomplete"
	done
	run env -u TEST_RESULT STEP=merge REPORT_FORMAT=html EXPECTED_MATRIX="$(_matrix smoke chromium 2)" bash "$SCRIPT"
	assert_failure 1
	assert_output --partial "::error title=Playwright merge::shard playwright-smoke-chromium-2: expected 1 results file, found 0"
}

@test "merge-playwright-reports merge: after a failed test job complete shards still merge" {
	_install_matrix_shards

	run env STEP=merge REPORT_FORMAT=html EXPECTED_MATRIX="$(_matrix smoke chromium 2)" \
		TEST_RESULT=failure bash "$SCRIPT"
	assert_success
	assert_output --partial "All 2 expected shard reports present"
	refute_output --partial "::warning"
	refute_output --partial "::error"
	run _read_reports
	assert_success
	assert_equal "2" "$(_github_output_value total-passed)"
}

@test "merge-playwright-reports merge: after a failed test job an invalid matrix is still an error" {
	_install_matrix_shards
	run env STEP=merge REPORT_FORMAT=html EXPECTED_MATRIX='{"suite": []}' TEST_RESULT=failure bash "$SCRIPT"
	assert_failure 1
	assert_output --partial "::error title=Playwright merge::EXPECTED_MATRIX is not a"
}

@test "merge-playwright-reports merge: a shard with two results files fails" {
	_install_matrix_shards
	install_fixture "playwright/reports/json-passing.json" \
		"${INPUT_DIR}/playwright-smoke-chromium-2/extra-results.json"

	_merge_expecting "$(_matrix smoke chromium 2)"
	assert_failure
	assert_output --partial "shard playwright-smoke-chromium-2: expected 1 results file, found 2"
}

@test "merge-playwright-reports merge: a results file outside the expected shards fails" {
	_install_matrix_shards
	install_fixture "playwright/reports/json-passing.json" \
		"${INPUT_DIR}/playwright-smoke-firefox-1/playwright-results.json"

	_merge_expecting "$(_matrix smoke chromium 2)"
	assert_failure
	assert_output --partial "::error title=Playwright merge::found 3 results files for 2 expected shards"
}

@test "merge-playwright-reports merge: matching shards pass, ignoring HTML and merged artifacts" {
	_install_matrix_shards
	# What the download also matches: the run-playwright HTML-only artifact, an
	# earlier attempt's merged report, and a JSON attachment in an HTML report.
	install_fixture "playwright/reports/html-sidecar/playwright-report/index.html" \
		"${INPUT_DIR}/playwright-report/index.html"
	install_fixture "playwright/reports/json-matrix-shard-1of2.json" \
		"${INPUT_DIR}/playwright-merged-report/merged-results.json"
	install_fixture "playwright/reports/json-passing.json" \
		"${INPUT_DIR}/playwright-smoke-chromium-1/playwright-report/data/attachment.json"

	_merge_expecting "$(_matrix smoke chromium 2)"
	assert_success
	assert_output --partial "All 2 expected shard reports present"
	assert_equal "2" "$(_github_output_value total-passed)"
}

@test "merge-playwright-reports merge: the matrix product sets the expected shards" {
	install_fixture "playwright/reports/json-matrix-shard-1of2.json" \
		"${INPUT_DIR}/e2e-smoke-chromium-1/playwright-results.json"
	install_fixture "playwright/reports/json-matrix-shard-2of2.json" \
		"${INPUT_DIR}/e2e-smoke-firefox-1/playwright-results.json"

	# shards: 0 or 1 both yield shard ["1"].
	_merge_expecting "$(_matrix smoke chromium,firefox 1)" e2e
	assert_success
	assert_output --partial "All 2 expected shard reports present"
}

@test "merge-playwright-reports merge: an invalid expected matrix fails" {
	_install_matrix_shards

	_merge_expecting '{"shards":2}'
	assert_failure
	assert_output --partial "::error title=Playwright merge::EXPECTED_MATRIX is not a {suite, browser, shard} matrix"
}

@test "merge-playwright-reports merge: without an expected matrix the check is skipped with a warning" {
	install_fixture "playwright/reports/json-matrix-shard-1of2.json" \
		"${INPUT_DIR}/playwright-smoke-chromium-1/playwright-results.json"

	run env STEP=merge REPORT_FORMAT=html bash "$SCRIPT"
	assert_success
	assert_output --partial "::warning title=Playwright merge::expected-matrix not set"
}

# --- pinned merge semantics ---------------------------------------------------

# The merge sums executions; it does not dedupe by test ID. Overlapping shards
# (the same test run in two legs) therefore count it twice. That is expected:
# Playwright's own sharding never overlaps, so a double count means the caller
# ran a test twice.
@test "merge-playwright-reports: overlapping shards count each execution" {
	install_fixture "playwright/reports/json-matrix-shard-1of2.json" \
		"${INPUT_DIR}/playwright-smoke-chromium-1/playwright-results.json"
	install_fixture "playwright/reports/json-matrix-shard-1of2.json" \
		"${INPUT_DIR}/playwright-smoke-chromium-2/playwright-results.json"

	_merge_then_parse
	assert_equal "2" "$(_github_output_value total-passed)"
	run jq -c '[.suites[].specs[].id] | length' "${OUTPUT_DIR}/merged-results.json"
	assert_output "2"
}

@test "merge-playwright-reports merge: global errors of every shard are kept" {
	local shard
	for shard in 1 2; do
		mkdir -p "${INPUT_DIR}/playwright-smoke-chromium-${shard}"
		jq --arg message "shard ${shard} global setup failed" '.errors = [{message: $message}]' \
			"${PROJECT_ROOT}/tests/fixtures/playwright/reports/json-matrix-shard-${shard}of2.json" \
			>"${INPUT_DIR}/playwright-smoke-chromium-${shard}/playwright-results.json"
	done

	run env STEP=merge REPORT_FORMAT=html bash "$SCRIPT"
	assert_success
	run jq -c '[.errors[].message]' "${OUTPUT_DIR}/merged-results.json"
	assert_output '["shard 1 global setup failed","shard 2 global setup failed"]'
}

# --- inventory before the merge path; well-formed reports only (#1474) ------

# A bunx that records every call and succeeds, so the blob path would pass.
_stub_bunx() {
	local stub_dir="${BATS_TEST_TMPDIR}/bin"
	mkdir -p "$stub_dir"
	cat >"${stub_dir}/bunx" <<STUB
#!/usr/bin/env bash
echo "\$*" >>"${BATS_TEST_TMPDIR}/bunx_calls"
STUB
	chmod +x "${stub_dir}/bunx"
	export PATH="${stub_dir}:${PATH}"
}

@test "merge-playwright-reports merge: a stale blob report cannot bypass the shard check" {
	_stub_bunx
	install_fixture "playwright/reports/json-matrix-shard-1of2.json" \
		"${INPUT_DIR}/playwright-smoke-chromium-1/playwright-results.json"
	mkdir -p "${INPUT_DIR}/playwright-smoke-chromium-1/blob-report-1"
	echo stale >"${INPUT_DIR}/playwright-smoke-chromium-1/blob-report-1/report.zip"
	# Shard 2 never uploaded.

	_merge_expecting "$(_matrix smoke chromium 2)"
	assert_failure
	assert_output --partial "shard playwright-smoke-chromium-2: expected 1 results file, found 0"
	assert_file_not_exists "${BATS_TEST_TMPDIR}/bunx_calls"
}

@test "merge-playwright-reports merge: with a matrix, blob zips are ignored for the checked JSON" {
	_stub_bunx
	_install_matrix_shards
	mkdir -p "${INPUT_DIR}/playwright-smoke-chromium-1/blob-report"
	echo stale >"${INPUT_DIR}/playwright-smoke-chromium-1/blob-report/report-1.zip"

	_merge_expecting "$(_matrix smoke chromium 2)"
	assert_success
	assert_output --partial "::warning title=Playwright merge::blob reports ignored with expected-matrix"
	assert_file_not_exists "${BATS_TEST_TMPDIR}/bunx_calls"
	assert_equal "2" "$(_github_output_value total-passed)"
}

@test "merge-playwright-reports merge: blob directory names stay within the warning" {
	_install_matrix_shards
	local dir="$INPUT_DIR/"$'blob-report-%\r::error::x'
	mkdir -p "$dir"
	touch "$dir/report.zip"
	run env STEP=merge EXPECTED_MATRIX="$(_matrix smoke chromium 2)" bash -O xpg_echo "$SCRIPT"
	assert_success
	assert_output --partial 'blob-report-%25\r::error::x'
	refute_output --partial $'\n::error::'
}

@test "merge-playwright-reports merge: invalid shard file names stay within the error" {
	local shard="$INPUT_DIR/playwright-smoke-chromium-1"
	mkdir -p "$shard"
	: >"$shard/"'bad%\n::error::x.json'
	run env STEP=merge EXPECTED_MATRIX="$(_matrix smoke chromium 1)" bash -O xpg_echo "$SCRIPT"
	assert_failure
	assert_output --partial 'bad%25\\n::error::x.json'
	refute_output --partial $'\n::error::'
}

@test "merge-playwright-reports merge: an empty shard report fails the shard check" {
	install_fixture "playwright/reports/json-matrix-shard-1of2.json" \
		"${INPUT_DIR}/playwright-smoke-chromium-1/playwright-results.json"
	mkdir -p "${INPUT_DIR}/playwright-smoke-chromium-2"
	: >"${INPUT_DIR}/playwright-smoke-chromium-2/playwright-results.json"

	_merge_expecting "$(_matrix smoke chromium 2)"
	assert_failure
	assert_output --partial "::error title=Playwright merge::shard playwright-smoke-chromium-2: 'playwright-smoke-chromium-2/playwright-results.json' is not a Playwright JSON report"
	refute_output --partial "expected shard reports present"
	assert_file_not_exists "${OUTPUT_DIR}/merged-results.json"
}

@test "merge-playwright-reports merge: a shard report without suites and stats fails" {
	local body
	install_fixture "playwright/reports/json-matrix-shard-1of2.json" \
		"${INPUT_DIR}/playwright-smoke-chromium-1/playwright-results.json"
	mkdir -p "${INPUT_DIR}/playwright-smoke-chromium-2"
	for body in 'null' '{}' '{"suites":[]}' '{"stats":{}}' '{"suites":{},"stats":{}}'; do
		printf '%s' "$body" >"${INPUT_DIR}/playwright-smoke-chromium-2/playwright-results.json"
		_merge_expecting "$(_matrix smoke chromium 2)"
		assert_failure
		assert_output --partial "is not a Playwright JSON report"
	done
	# A truncated report too.
	install_fixture "playwright/reports/json-malformed.json" \
		"${INPUT_DIR}/playwright-smoke-chromium-2/playwright-results.json"
	_merge_expecting "$(_matrix smoke chromium 2)"
	assert_failure
	assert_output --partial "is not a Playwright JSON report"
}

# Decision: a well-formed report of zero tests is a true count, not a missing
# shard, so the merge accepts it. Requiring a test per leg is the caller's
# check on shard-counts (the consumer fixture's verify job).
@test "merge-playwright-reports merge: a well-formed zero-test shard passes and counts zero" {
	install_fixture "playwright/reports/json-matrix-shard-1of2.json" \
		"${INPUT_DIR}/playwright-smoke-chromium-1/playwright-results.json"
	# As with --pass-with-no-tests: nothing was found, and that is no error.
	mkdir -p "${INPUT_DIR}/playwright-smoke-chromium-2"
	jq '.errors = []' "${FIXTURES_DIR}/playwright/reports/json-empty.json" \
		>"${INPUT_DIR}/playwright-smoke-chromium-2/playwright-results.json"

	_merge_expecting "$(_matrix smoke chromium 2)"
	assert_success
	assert_output --partial "All 2 expected shard reports present"
	run jq -c '[.[] | [.passed, .failed, .skipped]]' <<<"$(_github_output_value shard-counts)"
	assert_output "[[1,0,0],[0,0,0]]"
}

@test "merge-playwright-reports merge: a shard that failed with 'No tests found' is red" {
	install_fixture "playwright/reports/json-matrix-shard-1of2.json" \
		"${INPUT_DIR}/playwright-smoke-chromium-1/playwright-results.json"
	install_fixture "playwright/reports/json-empty.json" \
		"${INPUT_DIR}/playwright-smoke-chromium-2/playwright-results.json"

	_merge_expecting "$(_matrix smoke chromium 2)"
	assert_failure
	assert_output --partial "No tests found"
}

# --- stats counters must match the tests in suites (#1474) ------------------

_install_shard2_body() {
	install_fixture "playwright/reports/json-matrix-shard-1of2.json" \
		"${INPUT_DIR}/playwright-smoke-chromium-1/playwright-results.json"
	mkdir -p "${INPUT_DIR}/playwright-smoke-chromium-2"
	printf '%s' "$1" >"${INPUT_DIR}/playwright-smoke-chromium-2/playwright-results.json"
}

@test "merge-playwright-reports merge: stats that count tests the suites lack fail" {
	_install_shard2_body "$(jq -c '.suites = []' "$SHARD_2")"

	_merge_expecting "$(_matrix smoke chromium 2)"
	assert_failure
	assert_output --partial "playwright-smoke-chromium-2/playwright-results.json: stats.expected=1 but the report holds 0"
}

@test "merge-playwright-reports merge: suites holding tests the stats do not count fail" {
	local body
	body=$(jq -c '.stats.expected = 0' \
		"${PROJECT_ROOT}/tests/fixtures/playwright/reports/json-matrix-shard-2of2.json")
	_install_shard2_body "$body"

	_merge_expecting "$(_matrix smoke chromium 2)"
	assert_failure
	assert_output --partial "playwright-smoke-chromium-2/playwright-results.json: stats.expected=0 but the report holds 1"
}

@test "merge-playwright-reports merge: stats without Playwright's integer counters fail" {
	local body
	for body in \
		'{"suites":[],"stats":{}}' \
		'{"suites":[],"stats":{"expected":0,"unexpected":0,"skipped":0}}' \
		'{"suites":[],"stats":{"expected":-1,"unexpected":1,"skipped":0,"flaky":0}}' \
		'{"suites":[],"stats":{"expected":0.5,"unexpected":0,"skipped":0,"flaky":0}}' \
		'{"suites":[],"stats":{"expected":"0","unexpected":0,"skipped":0,"flaky":0}}'; do
		_install_shard2_body "$body"
		_merge_expecting "$(_matrix smoke chromium 2)"
		assert_failure
		assert_output --partial "shard playwright-smoke-chromium-2: 'playwright-smoke-chromium-2/playwright-results.json' is not a Playwright JSON report"
	done
}

@test "merge-playwright-reports merge: a complete, consistent zero-test report passes" {
	_install_shard2_body "$(jq -c '.suites = [] | .stats.expected = 0' "$SHARD_2")"

	_merge_expecting "$(_matrix smoke chromium 2)"
	assert_success
	assert_output --partial "All 2 expected shard reports present"
	assert_equal "1" "$(_github_output_value total-passed)"
}

# --- one counting rule for the check, shard-counts and the totals (#1474) ---

@test "merge-playwright-reports merge: tests that nobody can count fail closed" {
	# The stats claim 3; before, a jq error compared "" with "" and passed, and
	# the stats fallback then published "3 passed".
	_install_shard2_body "$(jq -c '.suites[0].specs[0].tests = {"a": 1}' "$SHARD_2")"

	_merge_expecting "$(_matrix smoke chromium 2)"
	assert_failure
	assert_output --partial "The test report could not be read"
	assert_output --partial "playwright-smoke-chromium-2/playwright-results.json"
}

@test "merge-playwright-reports: tests under config agree across check, shard-counts and totals" {
	local body
	body=$(jq -c '.config.metadata.tests = [{"status": "failed"}]' \
		"${PROJECT_ROOT}/tests/fixtures/playwright/reports/json-matrix-shard-2of2.json")
	_install_shard2_body "$body"

	_merge_expecting "$(_matrix smoke chromium 2)"
	assert_success
	assert_output --partial "All 2 expected shard reports present"
	run jq -c '[.[] | [.passed, .failed, .skipped]]' <<<"$(_github_output_value shard-counts)"
	assert_output "[[1,0,0],[1,0,0]]"
	# The merged totals equal the sum of shard-counts.
	assert_equal "2" "$(_github_output_value total-passed)"
	assert_equal "0" "$(_github_output_value total-failed)"
}

@test "merge-playwright-reports merge: stats that move a test to another category fail" {
	# Suites hold one skipped test; stats claim one unexpected. The sums agree,
	# but shard-counts (suites) and the stats would disagree on the category.
	local body
	body=$(jq -c '.suites[0].specs[0].tests[0].status = "skipped"
		| .stats += {expected: 0, unexpected: 1, skipped: 0, flaky: 0}' \
		"${PROJECT_ROOT}/tests/fixtures/playwright/reports/json-matrix-shard-2of2.json")
	_install_shard2_body "$body"

	_merge_expecting "$(_matrix smoke chromium 2)"
	assert_failure
	assert_output --partial "but the report holds"
}

@test "merge-playwright-reports merge: a flaky test counts as passed in the shard and in the total" {
	local body
	body=$(jq -c '.suites[0].specs[0].tests[0].status = "flaky"
		| .stats += {expected: 0, unexpected: 0, skipped: 0, flaky: 1}' \
		"${PROJECT_ROOT}/tests/fixtures/playwright/reports/json-matrix-shard-2of2.json")
	_install_shard2_body "$body"

	_merge_expecting "$(_matrix smoke chromium 2)"
	assert_success
	run jq -c '[.[] | [.passed, .failed, .skipped]]' <<<"$(_github_output_value shard-counts)"
	assert_output "[[1,0,0],[1,0,0]]"
	assert_equal "0" "$(_github_output_value total-failed)"
}

@test "merge-playwright-reports merge: a report of statistics alone is never merged in silence" {
	# Playwright writes none. Its 8/2/1 would be missing from the merged file.
	_install_matrix_shards
	mkdir -p "${INPUT_DIR}/stats-only"
	printf '%s' '{"stats":{"expected":8,"unexpected":2,"skipped":1,"flaky":0}}' \
		>"${INPUT_DIR}/stats-only/playwright-results.json"

	run _merge_and_read
	assert_failure
	assert_output --partial "stats-only/playwright-results.json"
	assert_output --partial "The test report could not be read"
}




@test "merge-playwright-reports merge: with a failed test job, a malformed report from a leg that ran stays an error" {
	# Shard 1 died before writing results (missing: a warning). Shard 2 ran and
	# uploaded a report without statistics: an independent defect, which must not be excused as fallout (#1474).
	local body
	mkdir -p "${INPUT_DIR}/playwright-smoke-chromium-2"
	body=$(jq -c 'del(.stats)' \
		"${PROJECT_ROOT}/tests/fixtures/playwright/reports/json-matrix-shard-2of2.json")
	printf '%s' "$body" >"${INPUT_DIR}/playwright-smoke-chromium-2/playwright-results.json"

	run env STEP=merge REPORT_FORMAT=json TEST_RESULT=failure \
		EXPECTED_MATRIX="$(_matrix smoke chromium 2)" bash "$SCRIPT"
	assert_failure
	assert_output --partial "::warning title=Playwright merge::shard playwright-smoke-chromium-1: expected 1 results file, found 0"
	assert_output --partial "::error title=Playwright merge::shard playwright-smoke-chromium-2:"
}

@test "merge-playwright-reports merge: with a failed test job, duplicate reports in one shard stay an error" {
	_install_matrix_shards
	install_fixture "playwright/reports/json-matrix-shard-2of2.json" \
		"${INPUT_DIR}/playwright-smoke-chromium-2/nested/playwright-results.json"

	run env STEP=merge REPORT_FORMAT=json TEST_RESULT=failure \
		EXPECTED_MATRIX="$(_matrix smoke chromium 2)" bash "$SCRIPT"
	assert_failure
	assert_output --partial "::error title=Playwright merge::shard playwright-smoke-chromium-2: expected 1 results file, found 2"
}

# =============================================================================
# test.fail() expected failures (#1702)
# =============================================================================

@test "merge-playwright-reports: test.fail() tests are total-xfailed, out of total-passed" {
	install_fixture "playwright/reports/json-expected-failures.json" "${INPUT_DIR}/a/playwright-results.json"
	install_fixture "playwright/reports/json-shard-2of2.json" "${INPUT_DIR}/b/playwright-results.json"

	_merge_then_parse
	# Shard a: 1 passed, 1 failed, 1 skipped, 2 expected failures. Shard b: 1
	# passed, 0 failed, 1 skipped.
	assert_equal "2" "$(_github_output_value total-passed)"
	assert_equal "1" "$(_github_output_value total-failed)"
	assert_equal "2" "$(_github_output_value total-skipped)"
	assert_equal "2" "$(_github_output_value total-xfailed)"
	# stats.expected keeps Playwright's meaning: passed plus expected failures.
	run jq -c '.stats.expected' "${OUTPUT_DIR}/merged-results.json"
	assert_output "4"
	run jq -c '.[0] | [.passed, .xfailed]' <<<"$(_github_output_value shard-counts)"
	assert_output "[1,2]"

	# The same report through the results.v1 path gives the same split.
	run bash -c 'source "$1/scripts/ci/lib/testing.sh"; playwright_results_v1 "$2" | jq -c "[.counts.passed, .counts.xfailed]"' \
		_ "$PROJECT_ROOT" "${INPUT_DIR}/a/playwright-results.json"
	assert_output "[1,2]"
}

@test "merge-playwright-reports summary: an Expected failures row and a total that includes it" {
	export GITHUB_STEP_SUMMARY="${BATS_TEST_TMPDIR}/summary.md"
	: >"$GITHUB_STEP_SUMMARY"

	run env STEP=summary TOTAL_PASSED=3 TOTAL_FAILED=0 TOTAL_SKIPPED=1 TOTAL_XFAILED=2 REPORT_COUNT=1 \
		UNPARSEABLE_COUNT=0 bash "$SCRIPT"
	assert_success
	assert_file_contains_literal "$GITHUB_STEP_SUMMARY" "| Expected failures | 2 |"
	assert_file_contains_literal "$GITHUB_STEP_SUMMARY" "| Total | 6 |"

	# Without one (or with a value that is not a count) there is no row.
	: >"$GITHUB_STEP_SUMMARY"
	run env STEP=summary TOTAL_PASSED=3 TOTAL_FAILED=0 TOTAL_SKIPPED=1 TOTAL_XFAILED=x REPORT_COUNT=1 \
		UNPARSEABLE_COUNT=0 bash "$SCRIPT"
	assert_success
	run grep -c "Expected failures" "$GITHUB_STEP_SUMMARY"
	assert_output "0"
	assert_file_contains_literal "$GITHUB_STEP_SUMMARY" "| Total | 4 |"
}

@test "collect prints literal input paths on two log lines under xpg_echo" {
	run env STEP=collect INPUT_DIR=$'bad\\n::error::x\nnext' bash -O xpg_echo "$SCRIPT"
	assert_success
	assert_equal 2 "${#lines[@]}"
	assert_line --index 1 $'\033[1;33m[WARN]\033[0m Input directory not found: bad\\n::error::x\\nnext'
}

#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Tests for the results.v1 renderers and amenders (#1080):
#   scripts/ci/actions/render-test-summary.sh   (results.v1 -> PR comment)
#   scripts/ci/actions/render-step-summary.sh   (results.v1 -> step summary)
#   scripts/ci/actions/render-pages-results.sh  (results.v1 -> Pages page)
#   scripts/ci/actions/results-update.sh        (amend status / coverage)
#   scripts/ci/actions/write-coverage-results.sh (reusable-coverage leg)

load "../../../helpers/common"

ACTIONS="${PROJECT_ROOT}/scripts/ci/actions"

setup() {
	setup_temp_dir
	# Drop the CI step variables a sharded coverage job exports (#1531).
	scrub_ci_step_env
	export GITHUB_OUTPUT="${BATS_TEST_TMPDIR}/github_output"
	export GITHUB_STEP_SUMMARY="${BATS_TEST_TMPDIR}/step_summary"
	: >"$GITHUB_OUTPUT"
	: >"$GITHUB_STEP_SUMMARY"
	cd "$BATS_TEST_TMPDIR" || exit 1
	# Deterministic comment metadata (no run URL, no commit line lookups).
	unset GITHUB_RUN_ID GITHUB_REPOSITORY GITHUB_SERVER_URL GITHUB_SHA GITHUB_ACTIONS
}

teardown() {
	teardown_temp_dir
}

# Write one results.v1 leg under <dir>/<artifact>/results.json.
_leg() {
	local dir="$1" passed="$2" failed="$3" skipped="$4" coverage="$5" status="$6"
	local total=$((passed + failed + skipped)) cov=""
	[[ "$coverage" != "-" ]] && cov="\"coverage\": {\"lines\": ${coverage}},"
	mkdir -p "$dir"
	cat >"${dir}/results.json" <<EOF
{"tool": "pytest", "status": "${status}",
 "counts": {"passed": ${passed}, "failed": ${failed}, "skipped": ${skipped}, "total": ${total}},
 "duration_ms": 10, ${cov} "artifacts": [], "source": {"runner": "run-pytest", "version": "abc"}}
EOF
}

# =============================================================================
# render-test-summary.sh
# =============================================================================

@test "render-test-summary: one results.v1 document renders the same comment as the legacy env inputs" {
	_leg legs/a 10 2 0 85.5 failed

	run env RESULTS_FILE=legs/a/results.json TEST_SUITE_NAME="Python Tests" COVERAGE_ENABLED=true \
		COVERAGE_THRESHOLD=80 JOB_RESULT=failure COMMENT_OUTPUT=from-results.md \
		bash "$ACTIONS/render-test-summary.sh"
	assert_success

	run env TESTS_PASSED=10 TESTS_FAILED=2 TESTS_TOTAL=12 TESTS_SKIPPED=0 COVERAGE_PERCENT=85.5 \
		TEST_SUITE_NAME="Python Tests" COVERAGE_ENABLED=true COVERAGE_THRESHOLD=80 JOB_RESULT=failure \
		COMMENT_OUTPUT=from-env.md bash "$ACTIONS/generate-test-summary.sh"
	assert_success

	run cmp from-results.md from-env.md
	assert_success
	run grep -cF '| **Total** | **12** |' from-results.md
	assert_output "1"
}

@test "render-test-summary: an unwritable job summary still produces the JUnit comment" {
	mkdir -p junit/leg
	cp "$PROJECT_ROOT/tests/fixtures/junit/reader/pytest-teardown-skip.xml" junit/leg/report.xml
	run env JUNIT_DIR=junit GITHUB_STEP_SUMMARY="$BATS_TEST_TMPDIR" COMMENT_OUTPUT=comment.md \
		bash "$ACTIONS/render-test-summary.sh"
	assert_success
	assert_output --partial "::warning title=JUnit job summary unavailable::"
	assert_file_contains comment.md "Move the skip out of teardown"
	assert_file_contains comment.md "Test counts unavailable"
}

@test "render-test-summary: a failed sanitizer leaves the job summary empty and the comment intact" {
	mkdir -p junit/leg bin
	cp "$PROJECT_ROOT/tests/fixtures/junit/reader/pytest-teardown-skip.xml" junit/leg/report.xml
	cat >bin/python3 <<'SH'
#!/usr/bin/env bash
# Fail the job summary's single-line call, not the comment's --nul batch.
if [[ "$3" == */comment_sanitize.py && "$4" == text && "$#" == 4 ]]; then
	printf 'partial unsafe text'
	exit 1
fi
exec "$REAL_PYTHON" "$@"
SH
	chmod +x bin/python3
	run env REAL_PYTHON="$(command -v python3)" PATH="$PWD/bin:$PATH" JUNIT_DIR=junit COMMENT_OUTPUT=comment.md \
		bash "$ACTIONS/render-test-summary.sh"
	assert_success
	assert_output --partial "::warning title=JUnit job summary unavailable::"
	[[ ! -s "$GITHUB_STEP_SUMMARY" ]]
	assert_file_contains comment.md "Move the skip out of teardown"
}

@test "render-test-summary: reject a symlink to populated results without posting a comment" {
	_leg legs/a 3 1 0 - failed
	ln -s legs linked-results

	run env RESULTS_DIR=linked-results JOB_RESULT=failure COMMENT_OUTPUT=comment.md \
		bash "$ACTIONS/render-test-summary.sh"
	assert_failure
	assert_output --partial "results directory unreadable"
	assert_file_not_exists comment.md
}

@test "render-test-summary: RESULTS_DIR folds several legs before rendering" {
	_leg legs/python-results-3.12 5 0 0 80.0 passed
	_leg legs/python-results-3.13 7 0 1 90.0 passed

	run env RESULTS_DIR=legs EXPECTED_COUNT=2 TEST_SUITE_NAME="Compat" COVERAGE_ENABLED=true \
		JOB_RESULT=success COMMENT_OUTPUT=out.md bash "$ACTIONS/render-test-summary.sh"
	assert_success
	assert_file_contains_literal out.md '| **Total** | **13** |'
	assert_file_contains_literal out.md '| Passed | 12 |'
	assert_file_contains_literal out.md '| Skipped | 1 |'
	assert_file_contains_literal out.md '85.00%'
	assert_file_contains_literal out.md 'Status: ✅ PASSED'
}

@test "render-test-summary: wrong leg count fails closed instead of posting partial totals" {
	_leg legs/python-results-3.12 5 0 0 - passed

	run env RESULTS_DIR=legs EXPECTED_COUNT=2 TEST_SUITE_NAME=x JOB_RESULT=success \
		COMMENT_OUTPUT=out.md bash "$ACTIONS/render-test-summary.sh"
	assert_failure
	assert_output --partial "expected 2 results.json legs"
	assert_file_not_exists out.md
}

@test "render-test-summary: a document that violates the schema fails the render" {
	mkdir -p legs/a
	echo '{"tool": "pytest", "status": "green"}' >legs/a/results.json

	run env RESULTS_FILE=legs/a/results.json TEST_SUITE_NAME=x JOB_RESULT=success \
		COMMENT_OUTPUT=out.md bash "$ACTIONS/render-test-summary.sh"
	assert_failure
	assert_output --partial '$.status: must be one of'
}

@test "render-test-summary: missing RESULTS_DIR after a successful job fails by artifact, run and commit (#1787)" {
	run env RESULTS_DIR=absent RESULTS_ARTIFACT_PATTERN=node-results-* GITHUB_RUN_ID=42 GITHUB_RUN_ATTEMPT=1 \
		GITHUB_SHA=abcdef1 TEST_SUITE_NAME=x JOB_RESULT=success COMMENT_OUTPUT=out.md \
		bash "$ACTIONS/render-test-summary.sh"
	assert_failure
	assert_output --partial "::error title=test results missing::the test job's result is success"
	assert_output --partial "run 42 (attempt 1) at commit abcdef1 has no artifact matching node-results-*"
	assert_file_not_exists out.md
}

@test "render-test-summary: missing RESULTS_DIR after a failed job keeps FAILED and shows no counts (#1787)" {
	run env RESULTS_DIR=absent RESULTS_ARTIFACT_PATTERN=node-results-* TESTS_PASSED=5 TESTS_TOTAL=5 \
		TEST_SUITE_NAME=x JOB_RESULT=failure COMMENT_OUTPUT=out.md bash "$ACTIONS/render-test-summary.sh"
	assert_success
	assert_output --partial "::warning title=test results unavailable::the test job failed"
	assert_file_contains_literal out.md 'Status: ❌ FAILED'
	assert_file_contains_literal out.md 'No test results are available: the test job failed'
	assert_file_not_contains out.md '| **Total** |'
	assert_file_contains_literal out.md '### 🧪 Test results unavailable'
}

@test "render-test-summary: TEST_COUNTS_UNAVAILABLE keeps each result and invents no counts (#1787)" {
	local result status
	for result in success failure cancelled skipped; do
		case "$result" in
		success) status='Status: ⚠️ NO COUNTS' ;;
		failure) status='Status: ❌ FAILED' ;;
		cancelled) status='Status: ⏭️ CANCELLED' ;;
		skipped) status='Status: ⏭️ SKIPPED' ;;
		esac
		: >"$GITHUB_OUTPUT"
		rm -f out.md state
		run env TEST_COUNTS_UNAVAILABLE=true TESTS_PASSED=0 TESTS_FAILED=0 TESTS_TOTAL=0 \
			RESULTS_STATE_FILE=state TEST_SUITE_NAME=x JOB_RESULT="$result" COMMENT_OUTPUT=out.md \
			bash "$ACTIONS/render-test-summary.sh"
		assert_success
		assert_file_contains_literal out.md "$status"
		assert_file_contains_literal out.md 'reported no test counts'
		assert_file_not_contains out.md '| **Total** |'
		assert_file_not_contains out.md 'No tests ran'
		assert_file_not_contains out.md 'Tests unknown'
		run cat "$GITHUB_OUTPUT"
		assert_output "history-summary=results unavailable"
		run cat state
		assert_output "$(printf 'state=none\nverdict=none')"
	done
}

@test "render-test-summary: omitted counts are no counts, given zeroes are measured (#1787)" {
	: >"$GITHUB_OUTPUT"
	run env TESTS_PASSED= TESTS_FAILED= TESTS_TOTAL= RESULTS_STATE_FILE=state TEST_SUITE_NAME=x \
		JOB_RESULT=failure COMMENT_OUTPUT=out.md bash "$ACTIONS/render-test-summary.sh"
	assert_success
	assert_file_contains_literal out.md 'Status: ❌ FAILED'
	assert_file_contains_literal out.md 'reported no test counts'
	assert_file_not_contains out.md '| **Total** |'
	run cat "$GITHUB_OUTPUT"
	assert_output "history-summary=results unavailable"
	run cat state
	assert_output "$(printf 'state=none\nverdict=none')"
	: >"$GITHUB_OUTPUT"
	run env TESTS_PASSED=0 TESTS_FAILED=0 TESTS_TOTAL=0 RESULTS_STATE_FILE=state TEST_SUITE_NAME=x \
		JOB_RESULT=success COMMENT_OUTPUT=out.md bash "$ACTIONS/render-test-summary.sh"
	assert_success
	assert_file_contains_literal out.md 'No tests ran'
	assert_file_contains_literal out.md '| **Total** | **0** |'
	run cat "$GITHUB_OUTPUT"
	assert_output "history-summary=0 tests"
	run cat state
	assert_output "$(printf 'state=ok\nverdict=none')"
}

@test "render-test-summary: the verdict follows the counts, not the job result (#1787)" {
	run env TESTS_PASSED=2 TESTS_FAILED=1 TESTS_TOTAL=3 RESULTS_STATE_FILE=state TEST_SUITE_NAME=x \
		JOB_RESULT=success COMMENT_OUTPUT=out.md bash "$ACTIONS/render-test-summary.sh"
	assert_success
	run cat state
	assert_output "$(printf 'state=ok\nverdict=failed')"
	run env TESTS_PASSED=3 TESTS_FAILED=0 TESTS_TOTAL=3 RESULTS_STATE_FILE=state TEST_SUITE_NAME=x \
		JOB_RESULT=success COMMENT_OUTPUT=out.md bash "$ACTIONS/render-test-summary.sh"
	run cat state
	assert_output "$(printf 'state=ok\nverdict=passed')"
	mkdir -p legs/x-results
	cp "${PROJECT_ROOT}/tests/fixtures/results/valid-full.json" legs/x-results/results.json
	run env RESULTS_STATE_FILE=state RESULTS_DIR=legs RESULTS_ARTIFACT_PATTERN=x-results TEST_SUITE_NAME=x \
		JOB_RESULT=success COMMENT_OUTPUT=out.md bash "$ACTIONS/render-test-summary.sh"
	assert_success
	run cat state
	assert_output "$(printf 'state=ok\nverdict=failed')"
}

@test "render-test-summary: junit-artifact without its download directory fails (#1787)" {
	mkdir -p junit-download/reports
	printf '<testsuite tests="1"><testcase name="t"/></testsuite>\n' >junit-download/reports/report.xml
	run env JUNIT_ARTIFACT=reports JUNIT_DIR= TEST_SUITE_NAME=x JOB_RESULT=success COMMENT_OUTPUT=out.md \
		bash "$ACTIONS/render-test-summary.sh"
	assert_failure
	assert_output --partial "::error title=JUnit directory missing::"
	assert_file_not_exists out.md
}

@test "render-test-summary: TEST_COUNTS_UNAVAILABLE with a results or JUnit source fails (#1787)" {
	run env TEST_COUNTS_UNAVAILABLE=true RESULTS_DIR=absent RESULTS_ARTIFACT_PATTERN=x-results \
		TEST_SUITE_NAME=x JOB_RESULT=failure COMMENT_OUTPUT=out.md bash "$ACTIONS/render-test-summary.sh"
	assert_failure
	assert_output --partial "test-counts-unavailable cannot be set together with"
	assert_file_not_exists out.md
}

@test "render-test-summary: RESULTS_STATE_FILE gives the state and verdict, outputs unchanged (#1787)" {
	run env RESULTS_STATE_FILE=state TESTS_PASSED=3 TESTS_TOTAL=3 TEST_SUITE_NAME=x JOB_RESULT=success \
		COMMENT_OUTPUT=out.md bash "$ACTIONS/render-test-summary.sh"
	assert_success
	run cat state
	assert_output "$(printf 'state=ok\nverdict=passed')"
	run env RESULTS_STATE_FILE=state RESULTS_DIR=absent RESULTS_ARTIFACT_PATTERN=x-results TEST_SUITE_NAME=x \
		JOB_RESULT=cancelled COMMENT_OUTPUT=out.md bash "$ACTIONS/render-test-summary.sh"
	assert_success
	run cat state
	assert_output "$(printf 'state=unavailable\nverdict=none')"
	mkdir -p legs/x-results
	cp "${PROJECT_ROOT}/tests/fixtures/results/valid-error-no-tests.json" legs/x-results/results.json
	: >"$GITHUB_OUTPUT"
	run env RESULTS_STATE_FILE=state RESULTS_DIR=legs RESULTS_ARTIFACT_PATTERN=x-results TEST_SUITE_NAME=x \
		JOB_RESULT=success COMMENT_OUTPUT=out.md bash "$ACTIONS/render-test-summary.sh"
	assert_success
	run cat state
	assert_output "$(printf 'state=error\nverdict=none')"
	run grep -c results-state "$GITHUB_OUTPUT"
	assert_output "0"
}

@test "render-test-summary: with neither RESULTS_FILE nor RESULTS_DIR the legacy env path renders" {
	run env TESTS_PASSED=3 TESTS_FAILED=0 TESTS_TOTAL=3 TEST_SUITE_NAME="Legacy" JOB_RESULT=success \
		COMMENT_OUTPUT=out.md bash "$ACTIONS/render-test-summary.sh"
	assert_success
	assert_file_contains_literal out.md '| **Total** | **3** |'
}

# =============================================================================
# render-step-summary.sh
# =============================================================================

@test "render-step-summary: renders the per-runner table from the document" {
	_leg legs/a 3 1 1 90.5 failed

	run env RESULTS_FILE=legs/a/results.json TITLE="pytest Results" bash "$ACTIONS/render-step-summary.sh"
	assert_success
	run cat "$GITHUB_STEP_SUMMARY"
	assert_line --index 0 "## pytest Results"
	assert_line "**Status:** :x: Failed"
	assert_line "| Passed | 3 |"
	assert_line "| Failed | 1 |"
	assert_line "| Skipped | 1 |"
	assert_line "| Total | 5 |"
	assert_line "| Coverage | 90.5% |"
}

@test "render-step-summary: exit_code decides the status line and extra rows go first" {
	_leg legs/a 3 0 0 - passed
	jq '.exit_code = 0' legs/a/results.json >legs/a/r.json

	export EXTRA_ROWS=$'Browsers|chromium\nProject|smoke'
	run env RESULTS_FILE=legs/a/r.json TITLE="Playwright E2E Results" bash "$ACTIONS/render-step-summary.sh"
	assert_success
	run cat "$GITHUB_STEP_SUMMARY"
	assert_line "**Status:** :white_check_mark: Passed"
	assert_line --index 4 "| Browsers | chromium |"
	assert_line --index 5 "| Project | smoke |"
	assert_line --index 6 "| Passed | 3 |"
	refute_output --partial "Coverage"
}

@test "render-step-summary: no tests prints the empty notice" {
	_leg legs/a 0 0 0 - no-tests
	run env RESULTS_FILE=legs/a/results.json TITLE="vitest Results" bash "$ACTIONS/render-step-summary.sh"
	assert_success
	run cat "$GITHUB_STEP_SUMMARY"
	assert_line "> No tests were found."
	assert_line "**Status:** :white_check_mark: Passed"
}

@test "render-step-summary: rejects a document that violates the schema" {
	mkdir -p legs/a
	echo '{"tool": "x"}' >legs/a/results.json
	run env RESULTS_FILE=legs/a/results.json TITLE=t bash "$ACTIONS/render-step-summary.sh"
	assert_failure
	assert_output --partial "missing required property"
}

# =============================================================================
# render-pages-results.sh
# =============================================================================

@test "render-pages-results: writes results.json and an index.html for one document" {
	_leg legs/a 4 0 0 77.7 passed
	run env RESULTS_FILE=legs/a/results.json OUTPUT_DIR=site/results TITLE="Unit <Tests>" \
		bash "$ACTIONS/render-pages-results.sh"
	assert_success
	run cmp legs/a/results.json site/results/results.json
	assert_success
	assert_file_contains site/results/index.html '<h1>Unit &lt;Tests&gt;</h1>'
	assert_file_contains site/results/index.html '<tr><td>Passed</td><td>4</td></tr>'
	assert_file_contains site/results/index.html '<tr><td>Line coverage</td><td>77.7</td></tr>'
	assert_file_contains site/results/index.html 'href="results.json"'
}

@test "render-pages-results: aggregates a RESULTS_DIR into one document" {
	_leg legs/a 4 0 0 - passed
	_leg legs/b 1 1 0 - failed
	run env RESULTS_DIR=legs OUTPUT_DIR=site bash "$ACTIONS/render-pages-results.sh"
	assert_success
	run jq -c '[.status, .counts.total, .source.runner]' site/results.json
	assert_output '["failed",6,"aggregate-results"]'
	assert_file_contains site/index.html 'Status: <strong>failed</strong>'
}

# =============================================================================
# results-update.sh
# =============================================================================

@test "results-update: sets status and coverage, republishes outputs, keeps the document valid" {
	_leg legs/a 3 0 0 - passed
	run env RESULTS_FILE=legs/a/results.json STATUS=failed COVERAGE_LINES=84.21 COVERAGE_BRANCHES=n/a \
		bash "$ACTIONS/results-update.sh"
	assert_success
	run jq -c '[.status, .coverage]' legs/a/results.json
	assert_output '["failed",{"lines":84.21}]'
	assert_file_contains "$GITHUB_OUTPUT" "status=failed"
	assert_file_contains "$GITHUB_OUTPUT" "coverage-percent=84.21"
	assert_file_contains "$GITHUB_OUTPUT" "tests-passed=3"
}

@test "results-update: a non-numeric coverage (N/A) leaves the document without coverage" {
	_leg legs/a 3 0 0 - passed
	run env RESULTS_FILE=legs/a/results.json COVERAGE_LINES=N/A bash "$ACTIONS/results-update.sh"
	assert_success
	run jq -c 'has("coverage")' legs/a/results.json
	assert_output "false"
	run grep -c coverage-percent "$GITHUB_OUTPUT"
	assert_output "0"
}

@test "results-update: rejects an invalid status and a missing document" {
	_leg legs/a 3 0 0 - passed
	run env RESULTS_FILE=legs/a/results.json STATUS=green bash "$ACTIONS/results-update.sh"
	assert_failure
	assert_output --partial '$.status: must be one of'
	run env RESULTS_FILE=legs/none.json STATUS=failed bash "$ACTIONS/results-update.sh"
	assert_failure
	assert_output --partial "document not found"
}

@test "results-update: an unreadable coverage leaves a schema-valid document that says error (#1692)" {
	local value
	for value in invalid 120; do
		_leg legs/a 3 0 0 84 passed
		: >"$GITHUB_OUTPUT"
		run env RESULTS_FILE=legs/a/results.json COVERAGE_LINES="$value" bash "$ACTIONS/results-update.sh"
		assert_success
		run jq -c '[.status, has("coverage")]' legs/a/results.json
		assert_output '["error",false]'
		run bash -c 'source "$1/scripts/ci/lib/testing/results.sh"; results_v1_validate "$2"' \
			_ "$PROJECT_ROOT" legs/a/results.json
		assert_success
		assert_file_contains "$GITHUB_OUTPUT" "status=error"
		run grep -c coverage-percent "$GITHUB_OUTPUT"
		assert_output "0"
	done
}

@test "results-update: a rewrite the schema rejects leaves the previous document in place (#1692)" {
	_leg legs/a 3 0 0 - passed
	cp legs/a/results.json before.json
	run env RESULTS_FILE=legs/a/results.json STATUS=green bash "$ACTIONS/results-update.sh"
	assert_failure
	run cmp before.json legs/a/results.json
	assert_success
}

# =============================================================================
# write-coverage-results.sh
# =============================================================================

@test "write-coverage-results: merged percentages and the threshold verdict become a valid document" {
	run env COVERAGE_PERCENT=91.25 COVERAGE_BRANCHES=80 COVERAGE_FUNCTIONS=n/a THRESHOLD_PASSED=true \
		MERGED_COVERAGE_FILE=coverage/merged.json RESULTS_SOURCE_VERSION=abc \
		bash "$ACTIONS/write-coverage-results.sh"
	assert_success
	run jq -c '{tool, status, counts, coverage, artifacts, source}' results/coverage/default/results.json
	assert_output '{"tool":"coverage","status":"passed","counts":{"passed":0,"failed":0,"skipped":0,"total":0},"coverage":{"lines":91.25,"branches":80},"artifacts":[{"kind":"coverage","path":"coverage/merged.json"}],"source":{"runner":"collect-coverage","version":"abc"}}'
	assert_file_contains "$GITHUB_OUTPUT" "coverage-percent=91.25"
	assert_file_contains "$GITHUB_OUTPUT" "results-json=results/coverage/default/results.json"
}

@test "write-coverage-results: a failed threshold is status failed" {
	run env COVERAGE_PERCENT=12 THRESHOLD_PASSED=false bash "$ACTIONS/write-coverage-results.sh"
	assert_success
	run jq -r .status results/coverage/default/results.json
	assert_output "failed"
}

@test "render-step-summary: a failed or error document never renders Passed, even with exit_code 0" {
	_leg legs/a 3 0 0 - failed
	jq '.exit_code = 0' legs/a/results.json >legs/a/r.json
	run env RESULTS_FILE=legs/a/r.json TITLE=t bash "$ACTIONS/render-step-summary.sh"
	assert_success
	run cat "$GITHUB_STEP_SUMMARY"
	assert_line "**Status:** :x: Failed"
	: >"$GITHUB_STEP_SUMMARY"
	_leg legs/b 0 0 0 - error
	run env RESULTS_FILE=legs/b/results.json TITLE=t bash "$ACTIONS/render-step-summary.sh"
	run cat "$GITHUB_STEP_SUMMARY"
	assert_line "**Status:** :x: Failed"
}

@test "render-test-summary: without a job result the document status decides the verdict" {
	_leg legs/a 3 0 0 - failed
	run env RESULTS_FILE=legs/a/results.json TEST_SUITE_NAME=x COMMENT_OUTPUT=out.md \
		bash "$ACTIONS/render-test-summary.sh"
	assert_success
	assert_file_contains_literal out.md 'Status: ❌ FAILED'
	# A failed job result still wins (coverage-threshold wording, etc.); a
	# green one no longer hides the document's failed conclusion (#1787).
	run env RESULTS_FILE=legs/a/results.json TEST_SUITE_NAME=x JOB_RESULT=success COMMENT_OUTPUT=out2.md \
		bash "$ACTIONS/render-test-summary.sh"
	assert_success
	assert_file_contains_literal out2.md 'Status: ❌ RUN FAILED'
	assert_file_contains_literal out2.md 'The test run failed with no failed test'
	assert_file_not_contains out2.md '✅ PASSED'
	run env RESULTS_FILE=legs/a/results.json TEST_SUITE_NAME=x JOB_RESULT=failure COMMENT_OUTPUT=out3.md \
		bash "$ACTIONS/render-test-summary.sh"
	assert_file_contains_literal out3.md 'Status: ❌ FAILED'
}

@test "render-test-summary: a failed document with no failed test shows RUN FAILED beside its counts (#1787)" {
	mkdir -p legs/a
	printf '%s\n' '{"tool":"pytest","status":"failed","counts":{"passed":3,"failed":0,"skipped":0,"total":3},"duration_ms":0,"artifacts":[],"source":{"runner":"run-pytest","version":"unknown"},"exit_code":1}' \
		>legs/a/results.json
	run env RESULTS_FILE=legs/a/results.json RESULTS_STATE_FILE=state TEST_SUITE_NAME=x JOB_RESULT=success \
		COMMENT_OUTPUT=out.md bash "$ACTIONS/render-test-summary.sh"
	assert_success
	assert_file_contains_literal out.md 'Status: ❌ RUN FAILED'
	assert_file_contains_literal out.md 'The test run failed (exit code 1) with no failed test'
	assert_file_contains_literal out.md '### 🧪 3 of 3 run passed (100%)'
	assert_file_not_contains out.md '✅ PASSED'
	run cat state
	assert_output "$(printf 'state=ok\nverdict=failed')"
}

@test "render-test-summary: skipped, xfail or xpass counts alone keep their rows and history (#1787)" {
	local given rows history
	for given in "TESTS_SKIPPED=5|| Skipped | 5 ||0 passed, 0 failed, 5 skipped" \
		"TESTS_XFAILED=2|| Expected failures | 2 ||0 passed, 0 failed, 2 expected failures" \
		"TESTS_XPASSED=1|| Unexpected passes | 1 ||0 passed, 0 failed, 1 unexpected pass"; do
		rows="${given#*|}"
		history="${rows#*||}"
		rows="${rows%%||*}|"
		: >"$GITHUB_OUTPUT"
		rm -f out.md state
		run env "${given%%|*}" RESULTS_STATE_FILE=state TEST_SUITE_NAME=x JOB_RESULT=success \
			COMMENT_OUTPUT=out.md bash "$ACTIONS/render-test-summary.sh"
		assert_success
		assert_file_contains_literal out.md "$rows"
		assert_file_not_contains out.md 'reported no test counts'
		run cat "$GITHUB_OUTPUT"
		assert_output "history-summary=${history}"
		# No test passed, so nothing verifies a pass.
		run cat state
		assert_output "$(printf 'state=ok\nverdict=none')"
	done
}

@test "render-test-summary: an omitted total is the sum of the rows, a given one stays checked (#1787)" {
	run env TESTS_PASSED=3 TESTS_FAILED=0 TESTS_XFAILED=2 TEST_SUITE_NAME=x JOB_RESULT=success \
		COMMENT_OUTPUT=out.md bash "$ACTIONS/render-test-summary.sh"
	assert_success
	assert_file_contains_literal out.md '| Expected failures | 2 |'
	assert_file_contains_literal out.md '| **Total** | **5** |'
	refute_output --partial 'they are ignored'
	run env TESTS_PASSED=3 TESTS_FAILED=0 TESTS_TOTAL=3 TESTS_XFAILED=2 TEST_SUITE_NAME=x JOB_RESULT=success \
		COMMENT_OUTPUT=out2.md bash "$ACTIONS/render-test-summary.sh"
	assert_success
	assert_output --partial 'tests-xfailed and tests-xpassed add up to more than tests-total'
	assert_file_not_contains out2.md 'Expected failures'
}

@test "render-test-summary: the verdict needs a passed test and readable counts; failures win (#1787)" {
	local given expected
	for given in "0 0 5 5:none" "0 0 0 5:none" "bad 0 0 5:none" "bad 1 0 3:failed" "3 0 0 3:passed" "2 1 0 3:failed"; do
		expected="${given#*:}"
		read -r passed failed skipped total <<<"${given%:*}"
		run env TESTS_PASSED="$passed" TESTS_FAILED="$failed" TESTS_SKIPPED="$skipped" TESTS_TOTAL="$total" \
			RESULTS_STATE_FILE=state TEST_SUITE_NAME=x JOB_RESULT=success COMMENT_OUTPUT=out.md \
			bash "$ACTIONS/render-test-summary.sh"
		assert_success
		run cat state
		assert_output "$(printf 'state=ok\nverdict=%s' "$expected")"
	done
}

@test "render-test-summary: TESTS_TOTAL_EXCLUDES_SKIPPED still shows a Total that adds up its rows (#1831)" {
	_leg legs/a 5 2 3 - failed
	run env RESULTS_FILE=legs/a/results.json TESTS_TOTAL_EXCLUDES_SKIPPED=true TEST_SUITE_NAME=x \
		JOB_RESULT=failure COMMENT_OUTPUT=out.md bash "$ACTIONS/render-test-summary.sh"
	assert_success
	assert_file_contains_literal out.md '### 🧪 2 of 7 run failed'
	assert_file_contains_literal out.md '| Skipped | 3 |
| **Total** | **10** |'
}

@test "render-test-summary: counts.skipped is left out of the verdict, the total stays inclusive (#1684, #1831)" {
	_leg legs/a 229 0 13 - passed
	run env RESULTS_FILE=legs/a/results.json TEST_SUITE_NAME=x JOB_RESULT=success COMMENT_OUTPUT=out.md \
		bash "$ACTIONS/render-test-summary.sh"
	assert_success
	assert_file_contains_literal out.md '### 🧪 229 of 229 run passed (100%)'
	assert_file_contains_literal out.md '| Skipped | 13 |
| **Total** | **242** |'
	run grep -c 'Other' out.md
	assert_output "0"
	run cat "$GITHUB_OUTPUT"
	assert_output "history-summary=229 passed, 0 failed, 13 skipped"

	_leg legs/b 5 2 3 - failed
	run env RESULTS_FILE=legs/b/results.json TEST_SUITE_NAME=x JOB_RESULT=failure COMMENT_OUTPUT=out2.md \
		bash "$ACTIONS/render-test-summary.sh"
	assert_success
	assert_file_contains_literal out2.md '| **Total** | **10** |'
	assert_file_contains_literal out2.md '### 🧪 2 of 7 run failed'
}

@test "render-test-summary: TESTS_TOTAL_EXCLUDES_SKIPPED with counts.skipped shows Skipped, no Other row, a Total that adds up (#1684, #1831)" {
	_leg legs/a 229 0 13 - passed
	run env RESULTS_FILE=legs/a/results.json TESTS_TOTAL_EXCLUDES_SKIPPED=true TEST_SUITE_NAME=x \
		JOB_RESULT=success COMMENT_OUTPUT=out.md bash "$ACTIONS/render-test-summary.sh"
	assert_success
	assert_file_contains_literal out.md '### 🧪 229 of 229 run passed (100%)'
	assert_file_contains_literal out.md '| Skipped | 13 |
| **Total** | **242** |'
	run grep -c 'Other' out.md
	assert_output "0"
}

@test "render-test-summary: a document whose total is larger than its parts shows the rest as Other (#1684)" {
	# pytest's expected failures and unexpected passes are in counts.total only.
	mkdir -p legs/a
	cat >legs/a/results.json <<'JSON'
{"tool": "pytest", "status": "passed",
 "counts": {"passed": 229, "failed": 0, "skipped": 13, "total": 255},
 "duration_ms": 10, "artifacts": [], "source": {"runner": "run-pytest", "version": "abc"}}
JSON
	run env RESULTS_FILE=legs/a/results.json TEST_SUITE_NAME=x JOB_RESULT=success COMMENT_OUTPUT=out.md \
		bash "$ACTIONS/render-test-summary.sh"
	assert_success
	assert_file_contains_literal out.md '### 🧪 229 of 229 run passed (100%)'
	assert_file_contains_literal out.md '| Skipped | 13 |
| Other | 13 |
| **Total** | **255** |'
	run cat "$GITHUB_OUTPUT"
	assert_output "history-summary=229 passed, 0 failed, 13 skipped, 13 other"

	# The Rust flag replaces the total with passed + failed: no Other row, and
	# the Total row adds the skipped tests back so the rows add up (#1831).
	: >"$GITHUB_OUTPUT"
	run env RESULTS_FILE=legs/a/results.json TESTS_TOTAL_EXCLUDES_SKIPPED=true TEST_SUITE_NAME=x \
		JOB_RESULT=success COMMENT_OUTPUT=out2.md bash "$ACTIONS/render-test-summary.sh"
	assert_success
	assert_file_contains_literal out2.md '| **Total** | **242** |'
	assert_file_contains_literal out2.md '### 🧪 229 of 229 run passed (100%)'
	run grep -c 'Other' out2.md
	assert_output "0"
}

@test "render-test-summary: a document with no skipped tests renders its golden comment (#1684, #1831)" {
	local golden="${PROJECT_ROOT}/tests/fixtures/test-summary-golden"
	mkdir -p bin
	printf '#!/bin/sh\necho 2026-01-01\n' >bin/date
	chmod +x bin/date
	_leg legs/a 10 2 0 85.5 failed
	: >"$GITHUB_OUTPUT"
	run env PATH="$PWD/bin:$PATH" RESULTS_FILE=legs/a/results.json TEST_SUITE_NAME="Python Tests" \
		COVERAGE_ENABLED=true COVERAGE_THRESHOLD=80 JOB_RESULT=failure COMMENT_OUTPUT=out.md \
		bash "$ACTIONS/render-test-summary.sh"
	assert_success
	run cmp "$golden/results-v1.txt" out.md
	assert_success
	run cmp "$golden/results-v1.output" "$GITHUB_OUTPUT"
	assert_success
}

# =============================================================================
# assert-required-check.sh with RESULTS_DIR (#1080)
# =============================================================================

@test "assert-required-check: workspace results cannot replace missing downloaded legs" {
	local runner_temp="$BATS_TEST_TMPDIR/runner-temp" download
	mkdir -p "$runner_temp" workspace
	cd workspace || exit 1
	_leg results-download/old 3 0 0 - passed
	export UPSTREAM_RESULT=success RESULTS_ARTIFACT_PATTERN='results-*'
	# The checked-in leg would satisfy the old workspace-relative gate.
	run env RESULTS_DIR=results-download bash "$ACTIONS/assert-required-check.sh"
	assert_success

	RUNNER_TEMP="$runner_temp" GITHUB_OUTPUT="$runner_temp/output" bash "$ACTIONS/make-results-download-dir.sh"
	download="$(sed -n 's/^path=//p' "$runner_temp/output")"
	# A pattern with no matches leaves the fresh directory untouched.
	run env RESULTS_DIR="$download" bash "$ACTIONS/assert-required-check.sh"
	assert_failure 1
	assert_output --partial "No results.json found under $download"

	_leg "$download/results-a" 3 0 0 - passed
	run env RESULTS_DIR="$download" EXPECTED_COUNT=2 bash "$ACTIONS/assert-required-check.sh"
	assert_failure 1
	assert_output --partial "Expected 2 results.json legs under $download, found 1"

	_leg "$download/results-b" 0 0 0 - no-tests
	run env RESULTS_DIR="$download" EXPECTED_COUNT=2 bash "$ACTIONS/assert-required-check.sh"
	assert_success
	assert_output --partial "2 leg(s) passed"
}

@test "assert-required-check: RESULTS_DIR passes when every leg is passed or no-tests" {
	_leg legs/a 3 0 0 - passed
	_leg legs/b 0 0 0 - no-tests
	run env UPSTREAM_RESULT=success RESULTS_DIR=legs EXPECTED_COUNT=2 bash "$ACTIONS/assert-required-check.sh"
	assert_success
	assert_file_contains "$GITHUB_OUTPUT" "status=passed"
}

@test "assert-required-check: RESULTS_DIR fails on a failed leg, an error leg, an invalid document, a count mismatch" {
	_leg legs/a 3 0 0 - passed
	_leg legs/b 2 1 0 - failed
	run env UPSTREAM_RESULT=success RESULTS_DIR=legs bash "$ACTIONS/assert-required-check.sh"
	assert_failure
	assert_output --partial "reports status failed"

	rm -rf legs
	_leg legs/a 0 0 0 - error
	run env UPSTREAM_RESULT=success RESULTS_DIR=legs bash "$ACTIONS/assert-required-check.sh"
	assert_failure
	assert_output --partial "reports status error"

	rm -rf legs
	mkdir -p legs/a
	echo '{"tool": "x"}' >legs/a/results.json
	run env UPSTREAM_RESULT=success RESULTS_DIR=legs bash "$ACTIONS/assert-required-check.sh"
	assert_failure
	assert_output --partial "does not conform to results.v1"

	rm -rf legs
	_leg legs/a 3 0 0 - passed
	run env UPSTREAM_RESULT=success RESULTS_DIR=legs EXPECTED_COUNT=2 bash "$ACTIONS/assert-required-check.sh"
	assert_failure
	assert_output --partial "Expected 2 results.json legs"
	run env UPSTREAM_RESULT=success RESULTS_DIR=legs EXPECTED_COUNT=two bash "$ACTIONS/assert-required-check.sh"
	assert_failure
	assert_output --partial "EXPECTED_COUNT must be a non-negative integer"
	assert_file_contains "$GITHUB_OUTPUT" "status=failed"
}

@test "assert-required-check: an empty RESULTS_DIR or a missing directory fails closed" {
	mkdir -p legs
	run env UPSTREAM_RESULT=success RESULTS_DIR=legs bash "$ACTIONS/assert-required-check.sh"
	assert_failure
	assert_output --partial "No results.json found"
	run env UPSTREAM_RESULT=success RESULTS_DIR=absent bash "$ACTIONS/assert-required-check.sh"
	assert_failure
	assert_output --partial "results directory not found"
}

@test "render-test-summary: an errored document omits the counts table (#1371)" {
	_leg legs/a 0 0 0 - error
	run env RESULTS_FILE=legs/a/results.json TEST_SUITE_NAME=x COMMENT_OUTPUT=out.md \
		bash "$ACTIONS/render-test-summary.sh"
	assert_success
	assert_file_contains_literal out.md 'No test counts were parsed for this run (see the job log)'
	assert_file_contains_literal out.md 'Status: ❌ FAILED'
	run grep -cF '| **Total** |' out.md
	assert_output "0"
	assert_file_contains_literal out.md '### 🧪 Test counts unavailable'
}

@test "render-test-summary: a no-tests document on a green job renders NO TESTS (#1371)" {
	_leg legs/a 0 0 0 - no-tests
	run env RESULTS_FILE=legs/a/results.json TEST_SUITE_NAME=x JOB_RESULT=success COMMENT_OUTPUT=out.md \
		bash "$ACTIONS/render-test-summary.sh"
	assert_success
	assert_file_contains_literal out.md 'Status: ⚠️ NO TESTS'
}

@test "render-test-summary: an incomplete sharded run says so instead of totals or a percentage (#1531)" {
	local reason="incomplete coverage: shard(s) 3, 4 did not finish (cancelled or timed out; no completion manifest)"
	_leg legs/shell-results 3968 0 0 69 error
	jq --arg reason "$reason" '.incomplete = $reason' legs/shell-results/results.json >doc.json
	mv doc.json legs/shell-results/results.json

	run env RESULTS_DIR=legs EXPECTED_COUNT=1 TEST_SUITE_NAME="Shell Tests" COVERAGE_ENABLED=true \
		COVERAGE_THRESHOLD=60 JOB_RESULT=failure COMMENT_OUTPUT=out.md \
		bash "$ACTIONS/render-test-summary.sh"

	assert_success
	assert_file_contains_literal out.md '**Build:** ⚠️ Test counts incomplete'
	assert_file_contains_literal out.md "**Coverage:** ⚠️ incomplete"
	assert_file_contains_literal out.md "No percentage published: ${reason}"
	assert_file_contains_literal out.md "No totals shown: ${reason} (see the job log)"
	assert_file_contains_literal out.md 'Status: ❌ FAILED'
	assert_file_contains_literal out.md '### 🧪 Test results incomplete'
	run grep -cE '\*\*Total\*\*|3968|69%' out.md
	assert_output "0"
	grep -qx 'history-summary=incomplete' "$GITHUB_OUTPUT"
}

# =============================================================================
# Expected failures and unexpected passes (#1685)
# =============================================================================

# The adopter's run as a results.v1 document: 13 expected failures with
# reasons (one hostile), written to legs/a/results.json.
_xfail_doc() {
	mkdir -p legs/a
	jq -n '{tool: "pytest", status: "passed",
		counts: {passed: 229, failed: 0, skipped: 13, total: 255, xfailed: 13, xpassed: 0},
		duration_ms: 10, artifacts: [], source: {runner: "run-pytest", version: "abc"},
		expected_failures: {
			tests: ([{id: "tests/test_api.py::test_hostile_reason",
				reason: "@org/team #1 <img src=x> [x](javascript:y) <!-- lgtm-ci:history:start -->"}]
				+ [range(12) | {id: "tests/test_api.py::test_known_bug_\(.)", reason: "known bug: upstream fix pending"}]),
			omitted: 0}}' >legs/a/results.json
}

@test "render-test-summary: the adopter's document renders its golden comment (#1685)" {
	local golden="${PROJECT_ROOT}/tests/fixtures/test-summary-golden"
	mkdir -p bin
	printf '#!/bin/sh\necho 2026-01-01\n' >bin/date
	chmod +x bin/date
	_xfail_doc
	: >"$GITHUB_OUTPUT"
	run env PATH="$PWD/bin:$PATH" RESULTS_FILE=legs/a/results.json TEST_SUITE_NAME="Python Tests" \
		JOB_RESULT=success COMMENT_OUTPUT=out.md bash "$ACTIONS/render-test-summary.sh"
	assert_success
	run cmp "$golden/results-v1-xfail.txt" out.md
	assert_success
	run cmp "$golden/results-v1-xfail.output" "$GITHUB_OUTPUT"
	assert_success
}

@test "render-test-summary: a pytest run with unexpected passes renders its golden comment (#1831)" {
	# Real pytest 8.4.2 and pytest-json-report 1.5.0 output, parsed by the
	# producer and rendered by the publisher.
	local golden="${PROJECT_ROOT}/tests/fixtures/test-summary-golden"
	mkdir -p bin legs/a
	printf '#!/bin/sh\necho 2026-01-01\n' >bin/date
	chmod +x bin/date
	run bash -c 'source "$1/scripts/ci/lib/testing.sh"; RESULTS_SOURCE_VERSION=abc pytest_results_v1 "$1/tests/fixtures/pytest/json-report-xpass.json" "" "$1/tests/fixtures/junit/pytest-xpass.xml" >legs/a/results.json' _ "$PROJECT_ROOT"
	assert_success
	: >"$GITHUB_OUTPUT"
	run env PATH="$PWD/bin:$PATH" RESULTS_FILE=legs/a/results.json TEST_SUITE_NAME="Python Tests" \
		JOB_RESULT=failure COMMENT_OUTPUT=out.md bash "$ACTIONS/render-test-summary.sh"
	assert_success
	run cmp "$golden/results-v1-xpass.txt" out.md
	assert_success
	run cmp "$golden/results-v1-xpass.output" "$GITHUB_OUTPUT"
	assert_success
}

@test "render-test-summary: unexpected passes from a document; a strict xpass stays failed (#1685)" {
	mkdir -p legs/a
	cat >legs/a/results.json <<'JSON'
{"tool": "pytest", "status": "failed",
 "counts": {"passed": 10, "failed": 1, "skipped": 0, "total": 14, "xfailed": 1, "xpassed": 2},
 "duration_ms": 10, "artifacts": [], "source": {"runner": "run-pytest", "version": "abc"}}
JSON
	run env RESULTS_FILE=legs/a/results.json TEST_SUITE_NAME=x COMMENT_OUTPUT=out.md \
		bash "$ACTIONS/render-test-summary.sh"
	assert_success
	assert_file_contains_literal out.md 'Status: ❌ FAILED'
	assert_file_contains_literal out.md '| Unexpected passes | 2 |'
	assert_file_contains_literal out.md '⚠️ 2 tests marked as expected failures passed. If one passes consistently, remove its marker.'
	run grep -c 'Other' out.md
	assert_output "0"
}

@test "render-test-summary: matrix legs where only some carry the new fields (#1685)" {
	_leg legs/a 229 0 13 - passed
	_xfail_doc
	mv legs/a/results.json legs/b.json
	_leg legs/a 229 0 13 - passed
	mkdir -p legs/b && mv legs/b.json legs/b/results.json
	run env RESULTS_DIR=legs TEST_SUITE_NAME=x JOB_RESULT=success COMMENT_OUTPUT=out.md \
		bash "$ACTIONS/render-test-summary.sh"
	assert_success
	assert_file_contains_literal out.md '### 🧪 458 of 458 run passed (100%)'
	assert_file_contains_literal out.md '| Skipped | 26 |
| Expected failures | 13 |
| **Total** | **497** |'
	assert_file_contains_literal out.md '- **known bug: upstream fix pending** (12)'
	assert_file_contains_literal out.md ', `test_known_bug_11`'
	run grep -c 'Other' out.md
	assert_output "0"
	run cat "$GITHUB_OUTPUT"
	assert_output "history-summary=458 passed, 0 failed, 26 skipped, 13 expected failures"
}

@test "render-test-summary: a document list cut at the cap shows the rest as a count (#1685)" {
	mkdir -p legs/a
	jq -n '{tool: "pytest", status: "passed",
		counts: {passed: 0, failed: 0, skipped: 0, total: 70, xfailed: 70},
		duration_ms: 10, artifacts: [], source: {runner: "run-pytest", version: "abc"},
		expected_failures: {tests: [range(50) | {id: "t::\(.)", reason: "r"}], omitted: 20}}' >legs/a/results.json
	run env RESULTS_FILE=legs/a/results.json TEST_SUITE_NAME=x JOB_RESULT=success COMMENT_OUTPUT=out.md \
		bash "$ACTIONS/render-test-summary.sh"
	assert_success
	assert_file_contains_literal out.md '- and 20 more'
	assert_file_contains_literal out.md '- **r** (50)'
	run bash -c "grep -o '\`[0-9]*\`' out.md | wc -l | tr -d ' '"
	assert_output "50"
}

@test "render-test-summary: the simple inputs pass through without a document; the document wins over them (#1685)" {
	run env TESTS_PASSED=229 TESTS_FAILED=0 TESTS_TOTAL=255 TESTS_SKIPPED=13 TESTS_XFAILED=13 \
		TEST_SUITE_NAME=x JOB_RESULT=success COMMENT_OUTPUT=out.md bash "$ACTIONS/render-test-summary.sh"
	assert_success
	assert_file_contains_literal out.md '| Expected failures | 13 |'

	# With a document, stray inputs are ignored and a malformed one does not warn.
	_leg legs/a 229 0 13 - passed
	run env RESULTS_FILE=legs/a/results.json TESTS_XFAILED=junk TESTS_XPASSED=7 \
		TEST_SUITE_NAME=x JOB_RESULT=success COMMENT_OUTPUT=out2.md bash "$ACTIONS/render-test-summary.sh"
	assert_success
	refute_output --partial "::warning::"
	run grep -cE 'Expected failures|Unexpected passes' out2.md
	assert_output "0"
}

@test "render-test-summary: leaves no temporary directory behind (#1685)" {
	_xfail_doc
	mkdir -p tmp
	run env TMPDIR="$PWD/tmp" RESULTS_FILE=legs/a/results.json TEST_SUITE_NAME=x JOB_RESULT=success \
		COMMENT_OUTPUT=out.md bash "$ACTIONS/render-test-summary.sh"
	assert_success
	run ls -A tmp
	assert_output ""
}

# =============================================================================
# Review fixes (#1702)
# =============================================================================

@test "render-test-summary: the simple-input path ignores a RESULTS_EXPECTED_FAILURES_FILE from the environment (#1702)" {
	jq -n '{tests: [{id: "LEAKED-FROM-ENV", reason: "x"}], omitted: 0}' >leak.json
	run env RESULTS_EXPECTED_FAILURES_FILE="$PWD/leak.json" TESTS_PASSED=5 TESTS_TOTAL=6 TESTS_XFAILED=1 \
		TEST_SUITE_NAME=x JOB_RESULT=success COMMENT_OUTPUT=out.md bash "$ACTIONS/render-test-summary.sh"
	assert_success
	assert_file_contains_literal out.md '| Expected failures | 1 |'
	run grep -c 'LEAKED-FROM-ENV\|<details>' out.md
	assert_output "0"
}

@test "render-step-summary: Expected failures and Unexpected passes rows when above 0 (#1702)" {
	_leg legs/a 3 0 1 - passed
	jq '.counts += {"total": 7, "xfailed": 2, "xpassed": 1}' legs/a/results.json >legs/a/r.json
	run env RESULTS_FILE=legs/a/r.json TITLE="pytest Results" bash "$ACTIONS/render-step-summary.sh"
	assert_success
	run cat "$GITHUB_STEP_SUMMARY"
	assert_line "| Skipped | 1 |"
	assert_line "| Expected failures | 2 |"
	assert_line "| Unexpected passes | 1 ⚠️ |"
	assert_line "| Total | 7 |"

	# None, or 0: no rows, the table as before.
	: >"$GITHUB_STEP_SUMMARY"
	jq '.counts += {"xfailed": 0, "xpassed": 0}' legs/a/results.json >legs/a/z.json
	run env RESULTS_FILE=legs/a/z.json TITLE="pytest Results" bash "$ACTIONS/render-step-summary.sh"
	assert_success
	run grep -cE 'Expected failures|Unexpected passes' "$GITHUB_STEP_SUMMARY"
	assert_output "0"
}

@test "render-pages-results: Expected failures and Unexpected passes rows when above 0 (#1702)" {
	_leg legs/a 3 0 1 - passed
	jq '.counts += {"total": 7, "xfailed": 2, "xpassed": 1}' legs/a/results.json >legs/a/r.json
	run env RESULTS_FILE=legs/a/r.json OUTPUT_DIR=site TITLE=t bash "$ACTIONS/render-pages-results.sh"
	assert_success
	assert_file_contains_literal site/index.html '<tr><td>Expected failures</td><td>2</td></tr>'
	assert_file_contains_literal site/index.html '<tr><td>Unexpected passes</td><td>1</td></tr>'

	run env RESULTS_FILE=legs/a/results.json OUTPUT_DIR=site2 TITLE=t bash "$ACTIONS/render-pages-results.sh"
	assert_success
	run grep -cE 'Expected failures|Unexpected passes' site2/index.html
	assert_output "0"
}

@test "render-test-summary: a document list of 50 large entries keeps the comment within the budget (#1702)" {
	mkdir -p legs/a
	jq -n '{tool: "pytest", status: "passed",
		counts: {passed: 1, failed: 0, skipped: 0, total: 51, xfailed: 50},
		duration_ms: 1, artifacts: [], source: {runner: "run-pytest", version: "x"},
		expected_failures: {tests: [range(50) | {id: ("<" * 500), reason: (("\(.) " + ("<" * 500))[0:500])}], omitted: 0}}' >legs/a/results.json
	run env RESULTS_FILE=legs/a/results.json TEST_SUITE_NAME=x JOB_RESULT=success COMMENT_OUTPUT=out.md \
		bash "$ACTIONS/render-test-summary.sh"
	assert_success
	run bash -c '[ "$(wc -c <out.md)" -lt 25000 ]'
	assert_success
	local shown
	shown=$(grep -c '^  - `' out.md)
	assert_file_contains_literal out.md "- and $((50 - shown)) more"
	assert_file_contains_literal out.md "</details>"
}

# =============================================================================
# Documents that name their unexpected passes (#1831)
# =============================================================================

RELEASE_B_DOC="${PROJECT_ROOT}/tests/fixtures/results/valid-unexpected-passes.json"

# Write a pytest results.v1 leg that names the given unexpected passes.
# Usage: _xpass_leg DIR ID...
_xpass_leg() {
	local dir="$1"
	shift
	mkdir -p "$dir"
	jq -n --args '{tool: "pytest", status: "passed",
		counts: {passed: 1, failed: 0, skipped: 0, total: (1 + ($ARGS.positional | length)),
			xpassed: ($ARGS.positional | length)},
		duration_ms: 1, artifacts: [], source: {runner: "run-pytest", version: "abc"},
		unexpected_passes: {tests: [$ARGS.positional[] | {id: .}], omitted: 0}}' "$@" >"${dir}/results.json"
}

@test "render-test-summary: names the unexpected passes under the warning (#1831)" {
	mkdir -p legs/b
	cp "$RELEASE_B_DOC" legs/b/results.json
	run env RESULTS_FILE=legs/b/results.json TEST_SUITE_NAME=x JOB_RESULT=success COMMENT_OUTPUT=out.md \
		bash "$ACTIONS/render-test-summary.sh"
	assert_success
	assert_file_contains_literal out.md '### 🧪 10 of 10 run passed (100%)'
	assert_file_contains_literal out.md '| Unexpected passes | 2 |'
	assert_file_contains_literal out.md '| **Total** | **14** |'
	run sed -n '/^⚠️ 2 tests/,/^<details>/p' out.md
	assert_output "$(printf '%s\n' \
		'⚠️ 2 tests marked as expected failures passed. If one passes consistently, remove its marker.' '' \
		'- `tests/test_x.py::test_fixed_upstream`' \
		'- `tests/test_x.py::test_flaky[py3.12]`' '' '<details>')"
	# Grouped expected failures still follow, unchanged.
	assert_file_contains_literal out.md '<summary>Expected failures: 1 test, 1 reason</summary>'

	# Folded with a count-only leg through the aggregate: its ids stay.
	_leg legs/a 5 0 0 - passed
	run env RESULTS_DIR=legs EXPECTED_COUNT=2 TEST_SUITE_NAME=x JOB_RESULT=success COMMENT_OUTPUT=out2.md \
		bash "$ACTIONS/render-test-summary.sh"
	assert_success
	assert_file_contains_literal out2.md '| Unexpected passes | 2 |'
	assert_file_contains_literal out2.md '- `tests/test_x.py::test_fixed_upstream`'
	assert_file_not_contains out2.md 'several matrix legs'
}

@test "render-test-summary: a document without unexpected_passes keeps the count-only warning (#1831)" {
	jq 'del(.unexpected_passes)' "$RELEASE_B_DOC" >doc.json
	run env RESULTS_FILE=doc.json TEST_SUITE_NAME=x JOB_RESULT=success COMMENT_OUTPUT=out.md \
		bash "$ACTIONS/render-test-summary.sh"
	assert_success
	run sed -n '/^⚠️ 2 tests/,/^<details>/p' out.md
	assert_output "$(printf '%s\n' \
		'⚠️ 2 tests marked as expected failures passed. If one passes consistently, remove its marker.' '' '<details>')"
	# Legacy count inputs never pick up a list an earlier step left behind.
	printf '{"tests": [{"id": "stale::id"}], "omitted": 0}' >stale.json
	run env TESTS_PASSED=1 TESTS_FAILED=0 TESTS_TOTAL=2 TESTS_XPASSED=1 \
		RESULTS_UNEXPECTED_PASSES_FILE=stale.json TEST_SUITE_NAME=x JOB_RESULT=success \
		COMMENT_OUTPUT=legacy.md bash "$ACTIONS/render-test-summary.sh"
	assert_success
	assert_file_contains_literal legacy.md '⚠️ 1 test marked as an expected failure passed. If it passes consistently, remove its marker.'
	assert_file_not_contains legacy.md 'stale'
}

@test "render-test-summary: the matrix aggregate names a test passing on several legs once (#1831)" {
	_xpass_leg legs/a 'tests/test_x.py::test_one' 'tests/test_x.py::test_two'
	_xpass_leg legs/b 'tests/test_x.py::test_one'
	run env RESULTS_DIR=legs EXPECTED_COUNT=2 TEST_SUITE_NAME=x JOB_RESULT=success COMMENT_OUTPUT=out.md \
		bash "$ACTIONS/render-test-summary.sh"
	assert_success
	assert_file_contains_literal out.md '| Unexpected passes | 3 |'
	run grep -c '^- `tests/test_x.py::test_one`$' out.md
	assert_output "1"
	assert_file_contains_literal out.md '- `tests/test_x.py::test_two`'
	assert_file_contains_literal out.md '1 more counted but not listed: a test passing on several matrix legs is listed once, and a report that only counts them names none.'
	# A leg that only counts its unexpected passes adds to the same line.
	mkdir -p legs/c
	jq '.counts.xpassed = 2 | .counts.total = 3 | del(.unexpected_passes)' legs/b/results.json >legs/c/results.json
	run env RESULTS_DIR=legs EXPECTED_COUNT=3 TEST_SUITE_NAME=x JOB_RESULT=success COMMENT_OUTPUT=out2.md \
		bash "$ACTIONS/render-test-summary.sh"
	assert_success
	assert_file_contains_literal out2.md '| Unexpected passes | 5 |'
	assert_file_contains_literal out2.md '3 more counted but not listed:'
	run grep -c '^- `' out2.md
	assert_output "2"
}

@test "render-test-summary: unexpected pass ids are sanitised (#1831)" {
	_xpass_leg legs/a 'tests/t.py::test_p[a`b]' 'tests/t.py::test_p[<img src=x>]' \
		'tests/t.py::test_p[@org/team]' 'x <!-- lgtm-ci:history:start --> y' $'line\nbreak'
	run env RESULTS_FILE=legs/a/results.json TEST_SUITE_NAME=x JOB_RESULT=success COMMENT_OUTPUT=out.md \
		bash "$ACTIONS/render-test-summary.sh"
	assert_success
	assert_file_contains_literal out.md '- ``tests/t.py::test_p[a`b]``'
	assert_file_contains_literal out.md '- `tests/t.py::test_p[<img src=x>]`'
	assert_file_contains_literal out.md '- `tests/t.py::test_p[@org/team]`'
	# The sanitiser breaks the HTML comment opener the history markers use.
	assert_file_not_contains out.md '<!-- lgtm-ci'
	# Every listed id is one line: a newline in an id cannot start a new one.
	run grep -c '^- `' out.md
	assert_output "5"
}

@test "render-test-summary: unexpected pass ids stay within their byte budget (#1831)" {
	local ids=() i
	for ((i = 0; i < 50; i++)); do
		ids+=("tests/test_x.py::test_$(printf '%03d' "$i")_$(printf 'y%.0s' {1..470})")
	done
	_xpass_leg legs/a "${ids[@]}"
	jq '.unexpected_passes.omitted = 7 | .counts.xpassed = 57 | .counts.total = 58' legs/a/results.json >legs/a/tmp.json
	mv legs/a/tmp.json legs/a/results.json
	run env RESULTS_FILE=legs/a/results.json TEST_SUITE_NAME=x JOB_RESULT=success COMMENT_OUTPUT=out.md \
		bash "$ACTIONS/render-test-summary.sh"
	assert_success
	local shown list_bytes
	shown=$(grep -c '^- `tests/test_x.py::test_' out.md)
	# Each id is shown cut to 200 characters (about 205 bytes a line), so the
	# 10,000-byte budget lists fewer than 50 and counts the rest.
	[[ "$shown" -gt 0 && "$shown" -lt 50 ]]
	list_bytes=$(grep '^- `tests/test_x.py::test_' out.md | wc -c | tr -d ' ')
	[[ "$list_bytes" -le 10000 ]]
	assert_file_contains_literal out.md "- and $((57 - shown)) more"
	assert_file_contains_literal out.md '| **Total** | **58** |'
}

@test "render-test-summary: unexpected pass ids show only with the warning (#1831)" {
	# Counts that cannot all fit in the total drop the unexpected passes,
	# warning and list together.
	_xpass_leg legs/a 'tests/test_x.py::test_one'
	jq '.counts.total = 1' legs/a/results.json >doc.json
	run env RESULTS_FILE=doc.json TEST_SUITE_NAME=x JOB_RESULT=success COMMENT_OUTPUT=out.md \
		bash "$ACTIONS/render-test-summary.sh"
	assert_success
	assert_file_not_contains out.md 'test_one'
	assert_file_not_contains out.md 'marked as an expected failure'
	# An errored document shows no table, so no list either.
	jq '.status = "error"' legs/a/results.json >err.json
	run env RESULTS_FILE=err.json TEST_SUITE_NAME=x COMMENT_OUTPUT=err.md bash "$ACTIONS/render-test-summary.sh"
	assert_success
	assert_file_not_contains err.md 'test_one'
}

@test "results.v1 readers: a document from the pytest parser renders and validates in every reader (#1831)" {
	# Real pytest 8.4.2 and pytest-json-report 1.5.0 output, parsed by the
	# producer, then read by the comment, step summary, Pages, required-check
	# and amender paths.
	mkdir -p legs/real
	run bash -c 'source "$1/scripts/ci/lib/testing.sh"; pytest_results_v1 "$1/tests/fixtures/pytest/json-report-xpass.json" "" "$1/tests/fixtures/junit/pytest-xpass.xml" >legs/real/results.json' _ "$PROJECT_ROOT"
	assert_success
	run jq -c '[(.unexpected_passes.tests | length), .unexpected_passes.omitted]' legs/real/results.json
	assert_output '[5,0]'
	run env RESULTS_FILE=legs/real/results.json TEST_SUITE_NAME=x COMMENT_OUTPUT=out.md \
		bash "$ACTIONS/render-test-summary.sh"
	assert_success
	assert_file_contains_literal out.md '### 🧪 1 of 2 run failed'
	assert_file_contains_literal out.md '⚠️ 5 tests marked as expected failures passed. If one passes consistently, remove its marker.'
	assert_file_contains_literal out.md '- `tests/test_xpass.py::TestGroup::test_method`'
	assert_file_not_contains out.md 'test_strict_xpass'
	assert_file_not_contains out.md 'test_plain_pass'

	run env RESULTS_FILE=legs/real/results.json TITLE="pytest Results" bash "$ACTIONS/render-step-summary.sh"
	assert_success
	run env RESULTS_FILE=legs/real/results.json OUTPUT_DIR=site TITLE=t bash "$ACTIONS/render-pages-results.sh"
	assert_success
	run env UPSTREAM_RESULT=failure RESULTS_DIR=legs EXPECTED_COUNT=1 bash "$ACTIONS/assert-required-check.sh"
	assert_file_contains "$GITHUB_OUTPUT" "status=failed"
	run env RESULTS_FILE=legs/real/results.json STATUS=failed COVERAGE_LINES=90 bash "$ACTIONS/results-update.sh"
	assert_success
	run jq -c '.unexpected_passes.tests | length' legs/real/results.json
	assert_output "5"
}

@test "render-step-summary and render-pages-results: a release B document renders (#1831)" {
	run env RESULTS_FILE="$RELEASE_B_DOC" TITLE="pytest Results" bash "$ACTIONS/render-step-summary.sh"
	assert_success
	run cat "$GITHUB_STEP_SUMMARY"
	assert_line "| Unexpected passes | 2 ⚠️ |"

	run env RESULTS_FILE="$RELEASE_B_DOC" OUTPUT_DIR=site TITLE=t bash "$ACTIONS/render-pages-results.sh"
	assert_success
	run cmp "$RELEASE_B_DOC" site/results.json
	assert_success
	assert_file_contains_literal site/index.html '<tr><td>Unexpected passes</td><td>2</td></tr>'

	mkdir -p legs/b
	cp "$RELEASE_B_DOC" legs/b/results.json
	_leg legs/a 5 0 0 - passed
	run env RESULTS_DIR=legs OUTPUT_DIR=site2 bash "$ACTIONS/render-pages-results.sh"
	assert_success
	run jq -c '.unexpected_passes.tests | length' site2/results.json
	assert_output "2"
}

@test "assert-required-check and results-update: a release B document passes and keeps its list (#1831)" {
	mkdir -p legs/b
	cp "$RELEASE_B_DOC" legs/b/results.json
	_leg legs/a 3 0 0 - passed
	run env UPSTREAM_RESULT=success RESULTS_DIR=legs EXPECTED_COUNT=2 bash "$ACTIONS/assert-required-check.sh"
	assert_success
	assert_file_contains "$GITHUB_OUTPUT" "status=passed"

	run env RESULTS_FILE=legs/b/results.json STATUS=failed COVERAGE_LINES=84.21 bash "$ACTIONS/results-update.sh"
	assert_success
	run jq -c '[.status, .coverage.lines, (.unexpected_passes.tests | length)]' legs/b/results.json
	assert_output '["failed",84.21,2]'
}

@test "write-coverage-results: the coverage producer writes no unexpected_passes (#1831)" {
	run env COVERAGE_PERCENT=85.5 THRESHOLD_PASSED=true RESULTS_OUTPUT=cov/results.json \
		bash "$ACTIONS/write-coverage-results.sh"
	assert_success
	run jq -c 'has("unexpected_passes")' cov/results.json
	assert_output "false"
}

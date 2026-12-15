#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Tests for scripts/ci/lib/testing/detect.sh

load "../../../../helpers/common"

setup() {
	setup_temp_dir
	export LIB_DIR

	# Create project directory structure
	PROJECT_DIR="${BATS_TEST_TMPDIR}/project"
	mkdir -p "$PROJECT_DIR"
}

teardown() {
	teardown_temp_dir
}

# =============================================================================
# detect_test_runner tests - pytest detection
# =============================================================================

@test "detect_test_runner: detects pytest from pytest.ini" {
	echo "[pytest]" >"$PROJECT_DIR/pytest.ini"

	run bash -c "source \"\$LIB_DIR/testing/detect.sh\" && detect_test_runner \"$PROJECT_DIR\""
	assert_success
	assert_output "pytest"
}

@test "detect_test_runner: detects pytest from pyproject.toml" {
	install_fixture "detect/pyproject-pytest.toml" "$PROJECT_DIR/pyproject.toml"

	run bash -c "source \"\$LIB_DIR/testing/detect.sh\" && detect_test_runner \"$PROJECT_DIR\""
	assert_success
	assert_output "pytest"
}

@test "detect_test_runner: detects pytest from test files in tests/" {
	mkdir -p "$PROJECT_DIR/tests"
	touch "$PROJECT_DIR/tests/test_main.py"

	run bash -c "source \"\$LIB_DIR/testing/detect.sh\" && detect_test_runner \"$PROJECT_DIR\""
	assert_success
	assert_output "pytest"
}

@test "detect_test_runner: detects pytest from *_test.py naming" {
	mkdir -p "$PROJECT_DIR/tests"
	touch "$PROJECT_DIR/tests/main_test.py"

	run bash -c "source \"\$LIB_DIR/testing/detect.sh\" && detect_test_runner \"$PROJECT_DIR\""
	assert_success
	assert_output "pytest"
}

# =============================================================================
# detect_test_runner tests - vitest detection
# =============================================================================

@test "detect_test_runner: detects vitest from vitest.config.ts" {
	touch "$PROJECT_DIR/vitest.config.ts"

	run bash -c "source \"\$LIB_DIR/testing/detect.sh\" && detect_test_runner \"$PROJECT_DIR\""
	assert_success
	assert_output "vitest"
}

@test "detect_test_runner: detects vitest from vitest.config.js" {
	touch "$PROJECT_DIR/vitest.config.js"

	run bash -c "source \"\$LIB_DIR/testing/detect.sh\" && detect_test_runner \"$PROJECT_DIR\""
	assert_success
	assert_output "vitest"
}

@test "detect_test_runner: detects vitest from vitest.config.mts" {
	touch "$PROJECT_DIR/vitest.config.mts"

	run bash -c "source \"\$LIB_DIR/testing/detect.sh\" && detect_test_runner \"$PROJECT_DIR\""
	assert_success
	assert_output "vitest"
}

@test "detect_test_runner: detects vitest from package.json dependency" {
	install_fixture "detect/package-vitest.json" "$PROJECT_DIR/package.json"

	run bash -c "source \"\$LIB_DIR/testing/detect.sh\" && detect_test_runner \"$PROJECT_DIR\""
	assert_success
	assert_output "vitest"
}

# =============================================================================
# detect_test_runner tests - playwright detection
# =============================================================================

@test "detect_test_runner: detects playwright from playwright.config.ts" {
	touch "$PROJECT_DIR/playwright.config.ts"

	run bash -c "source \"\$LIB_DIR/testing/detect.sh\" && detect_test_runner \"$PROJECT_DIR\""
	assert_success
	assert_output "playwright"
}

@test "detect_test_runner: detects playwright from playwright.config.js" {
	touch "$PROJECT_DIR/playwright.config.js"

	run bash -c "source \"\$LIB_DIR/testing/detect.sh\" && detect_test_runner \"$PROJECT_DIR\""
	assert_success
	assert_output "playwright"
}

@test "detect_test_runner: detects playwright from package.json dependency" {
	install_fixture "detect/package-playwright.json" "$PROJECT_DIR/package.json"

	run bash -c "source \"\$LIB_DIR/testing/detect.sh\" && detect_test_runner \"$PROJECT_DIR\""
	assert_success
	assert_output "playwright"
}

# =============================================================================
# detect_test_runner tests - priority and unknowns
# =============================================================================

@test "detect_test_runner: returns unknown for empty directory" {
	run bash -c "source \"\$LIB_DIR/testing/detect.sh\" && detect_test_runner \"$PROJECT_DIR\""
	assert_failure
	assert_output "unknown"
}

@test "detect_test_runner: pytest has priority over vitest when both present" {
	echo "[pytest]" >"$PROJECT_DIR/pytest.ini"
	touch "$PROJECT_DIR/vitest.config.ts"

	run bash -c "source \"\$LIB_DIR/testing/detect.sh\" && detect_test_runner \"$PROJECT_DIR\""
	assert_success
	assert_output "pytest"
}

@test "detect_test_runner: defaults to current directory when no arg" {
	cd "$PROJECT_DIR"
	echo "[pytest]" >pytest.ini

	run bash -c "cd \"$PROJECT_DIR\" && source \"\$LIB_DIR/testing/detect.sh\" && detect_test_runner"
	assert_success
	assert_output "pytest"
}

# =============================================================================
# detect_all_runners tests
# =============================================================================

@test "detect_all_runners: returns empty for empty directory" {
	run bash -c "source \"\$LIB_DIR/testing/detect.sh\" && detect_all_runners \"$PROJECT_DIR\""
	assert_success
	assert_output ""
}

@test "detect_all_runners: detects single runner" {
	touch "$PROJECT_DIR/vitest.config.ts"

	run bash -c "source \"\$LIB_DIR/testing/detect.sh\" && detect_all_runners \"$PROJECT_DIR\""
	assert_success
	assert_output "vitest"
}

@test "detect_all_runners: detects multiple runners" {
	echo "[pytest]" >"$PROJECT_DIR/pytest.ini"
	touch "$PROJECT_DIR/vitest.config.ts"
	touch "$PROJECT_DIR/playwright.config.ts"

	run bash -c "source \"\$LIB_DIR/testing/detect.sh\" && detect_all_runners \"$PROJECT_DIR\""
	assert_success
	assert_output --partial "pytest"
	assert_output --partial "vitest"
	assert_output --partial "playwright"
}

# =============================================================================
# detect_coverage_format tests
# =============================================================================

@test "detect_coverage_format: detects cobertura from xml" {
	install_fixture "detect/cobertura-empty.xml" "$PROJECT_DIR/coverage.xml"

	run bash -c "source \"\$LIB_DIR/testing/detect.sh\" && detect_coverage_format \"$PROJECT_DIR/coverage.xml\""
	assert_success
	assert_output "cobertura"
}

@test "detect_coverage_format: detects lcov from .info extension" {
	touch "$PROJECT_DIR/coverage.info"

	run bash -c "source \"\$LIB_DIR/testing/detect.sh\" && detect_coverage_format \"$PROJECT_DIR/coverage.info\""
	assert_success
	assert_output "lcov"
}

@test "detect_coverage_format: detects lcov from TN: prefix" {
	echo "TN:" >"$PROJECT_DIR/lcov.data"
	echo "SF:/path/to/file.js" >>"$PROJECT_DIR/lcov.data"

	run bash -c "source \"\$LIB_DIR/testing/detect.sh\" && detect_coverage_format \"$PROJECT_DIR/lcov.data\""
	assert_success
	assert_output "lcov"
}

@test "detect_coverage_format: detects coverage-py from .coverage file" {
	# .coverage files are binary SQLite databases from coverage.py
	touch "$PROJECT_DIR/.coverage"

	run bash -c "source \"\$LIB_DIR/testing/detect.sh\" && detect_coverage_format \"$PROJECT_DIR/.coverage\""
	assert_success
	assert_output "coverage-py"
}

@test "detect_coverage_format: detects istanbul from json structure" {
	install_fixture "detect/istanbul-statement-map.json" "$PROJECT_DIR/coverage.json"

	run bash -c "source \"\$LIB_DIR/testing/detect.sh\" && detect_coverage_format \"$PROJECT_DIR/coverage.json\""
	assert_success
	assert_output "istanbul"
}

@test "detect_coverage_format: detects html extension" {
	touch "$PROJECT_DIR/coverage.html"

	run bash -c "source \"\$LIB_DIR/testing/detect.sh\" && detect_coverage_format \"$PROJECT_DIR/coverage.html\""
	assert_success
	assert_output "html"
}

@test "detect_coverage_format: returns unknown for nonexistent file" {
	run bash -c "source \"\$LIB_DIR/testing/detect.sh\" && detect_coverage_format \"/nonexistent/file\""
	assert_failure
	assert_output "unknown"
}

# =============================================================================
# detect_coverage_source tests
# =============================================================================

@test "detect_coverage_source: detects python from cobertura with .py files" {
	install_fixture "detect/cobertura-python.xml" "$PROJECT_DIR/coverage.xml"

	run bash -c "source \"\$LIB_DIR/testing/detect.sh\" && detect_coverage_source \"$PROJECT_DIR/coverage.xml\""
	assert_success
	assert_output "python"
}

@test "detect_coverage_source: detects javascript from istanbul format" {
	install_fixture "detect/istanbul-js.json" "$PROJECT_DIR/coverage.json"

	run bash -c "source \"\$LIB_DIR/testing/detect.sh\" && detect_coverage_source \"$PROJECT_DIR/coverage.json\""
	assert_success
	assert_output "javascript"
}

@test "detect_coverage_source: detects javascript from lcov with .ts files" {
	install_fixture "detect/lcov-tsx.info" "$PROJECT_DIR/lcov.info"

	run bash -c "source \"\$LIB_DIR/testing/detect.sh\" && detect_coverage_source \"$PROJECT_DIR/lcov.info\""
	assert_success
	assert_output "javascript"
}

@test "detect_coverage_source: returns unknown for empty file" {
	touch "$PROJECT_DIR/empty.txt"

	run bash -c "source \"\$LIB_DIR/testing/detect.sh\" && detect_coverage_source \"$PROJECT_DIR/empty.txt\""
	assert_failure
	assert_output "unknown"
}

@test "detect_coverage_source: detects coverage-py from .coverage file" {
	touch "$PROJECT_DIR/.coverage"

	run bash -c "source \"\$LIB_DIR/testing/detect.sh\" && detect_coverage_source \"$PROJECT_DIR/.coverage\""
	assert_success
	assert_output "python"
}

@test "detect_coverage_source: detects php from clover XML" {
	install_fixture "detect/clover-php.xml" "$PROJECT_DIR/clover.xml"

	run bash -c "source \"\$LIB_DIR/testing/detect.sh\" && detect_coverage_source \"$PROJECT_DIR/clover.xml\""
	assert_success
	assert_output "php"
}

@test "detect_coverage_source: detects java from clover XML" {
	install_fixture "detect/clover-java.xml" "$PROJECT_DIR/clover.xml"

	run bash -c "source \"\$LIB_DIR/testing/detect.sh\" && detect_coverage_source \"$PROJECT_DIR/clover.xml\""
	assert_success
	assert_output "java"
}

@test "detect_coverage_source: detects python from lcov with .py files" {
	install_fixture "detect/lcov-python.info" "$PROJECT_DIR/lcov.info"

	run bash -c "source \"\$LIB_DIR/testing/detect.sh\" && detect_coverage_source \"$PROJECT_DIR/lcov.info\""
	assert_success
	assert_output "python"
}

@test "detect_coverage_source: returns unknown for lcov with unknown extensions" {
	install_fixture "detect/lcov-unknown.info" "$PROJECT_DIR/lcov.info"

	run bash -c "source \"\$LIB_DIR/testing/detect.sh\" && detect_coverage_source \"$PROJECT_DIR/lcov.info\""
	assert_success
	assert_output "unknown"
}

@test "detect_coverage_source: returns unknown for nonexistent file" {
	run bash -c "source \"\$LIB_DIR/testing/detect.sh\" && detect_coverage_source \"/nonexistent/file\""
	assert_failure
	assert_output "unknown"
}

# =============================================================================
# detect_coverage_format tests - additional format detection
# =============================================================================

@test "detect_coverage_format: detects clover from xml" {
	install_fixture "detect/clover-empty.xml" "$PROJECT_DIR/clover.xml"

	run bash -c "source \"\$LIB_DIR/testing/detect.sh\" && detect_coverage_format \"$PROJECT_DIR/clover.xml\""
	assert_success
	assert_output "clover"
}

@test "detect_coverage_format: detects plain xml when no coverage markers" {
	install_fixture "detect/plain-data.xml" "$PROJECT_DIR/data.xml"

	run bash -c "source \"\$LIB_DIR/testing/detect.sh\" && detect_coverage_format \"$PROJECT_DIR/data.xml\""
	assert_success
	assert_output "xml"
}

@test "detect_coverage_format: detects coverage-py json from meta key" {
	install_fixture "detect/coverage-py-meta.json" "$PROJECT_DIR/coverage.json"

	run bash -c "source \"\$LIB_DIR/testing/detect.sh\" && detect_coverage_format \"$PROJECT_DIR/coverage.json\""
	assert_success
	assert_output "coverage-py"
}

@test "detect_coverage_format: detects generic json for unknown structure" {
	install_fixture "detect/generic.json" "$PROJECT_DIR/data.json"

	run bash -c "source \"\$LIB_DIR/testing/detect.sh\" && detect_coverage_format \"$PROJECT_DIR/data.json\""
	assert_success
	assert_output "json"
}

@test "detect_coverage_format: detects lcov from .lcov extension" {
	touch "$PROJECT_DIR/coverage.lcov"

	run bash -c "source \"\$LIB_DIR/testing/detect.sh\" && detect_coverage_format \"$PROJECT_DIR/coverage.lcov\""
	assert_success
	assert_output "lcov"
}

@test "detect_coverage_format: content-based cobertura detection" {
	install_fixture "detect/cobertura-empty.xml" "$PROJECT_DIR/coverage.dat"

	run bash -c "source \"\$LIB_DIR/testing/detect.sh\" && detect_coverage_format \"$PROJECT_DIR/coverage.dat\""
	assert_success
	assert_output "cobertura"
}

@test "detect_coverage_format: content-based clover detection" {
	install_fixture "detect/clover-empty.xml" "$PROJECT_DIR/coverage.dat"

	run bash -c "source \"\$LIB_DIR/testing/detect.sh\" && detect_coverage_format \"$PROJECT_DIR/coverage.dat\""
	assert_success
	assert_output "clover"
}

@test "detect_coverage_format: content-based xml fallback" {
	install_fixture "detect/plain-report.xml" "$PROJECT_DIR/coverage.dat"

	run bash -c "source \"\$LIB_DIR/testing/detect.sh\" && detect_coverage_format \"$PROJECT_DIR/coverage.dat\""
	assert_success
	assert_output "xml"
}

@test "detect_coverage_format: content-based json detection" {
	install_fixture "detect/generic-data.json" "$PROJECT_DIR/coverage.dat"

	run bash -c "source \"\$LIB_DIR/testing/detect.sh\" && detect_coverage_format \"$PROJECT_DIR/coverage.dat\""
	assert_success
	assert_output "json"
}

@test "detect_coverage_format: SF: prefix detected as lcov" {
	echo "SF:/path/to/file.js" >"$PROJECT_DIR/coverage.dat"

	run bash -c "source \"\$LIB_DIR/testing/detect.sh\" && detect_coverage_format \"$PROJECT_DIR/coverage.dat\""
	assert_success
	assert_output "lcov"
}

@test "detect_coverage_format: returns unknown for binary file" {
	# Avoid \x00 null bytes — bash 5.x warns "ignored null byte in input"
	# which leaks into the captured output and breaks assert_output
	printf '\x01\x02\x03\x04\x05' >"$PROJECT_DIR/binary.dat"

	run bash -c "source \"\$LIB_DIR/testing/detect.sh\" && detect_coverage_format \"$PROJECT_DIR/binary.dat\""
	assert_failure
	assert_output "unknown"
}

# =============================================================================
# detect_all_runners tests - additional edge cases
# =============================================================================

@test "detect_all_runners: detects vitest from package.json" {
	install_fixture "detect/package-vitest.json" "$PROJECT_DIR/package.json"

	run bash -c "source \"\$LIB_DIR/testing/detect.sh\" && detect_all_runners \"$PROJECT_DIR\""
	assert_success
	assert_output "vitest"
}

@test "detect_all_runners: detects playwright from package.json" {
	install_fixture "detect/package-playwright.json" "$PROJECT_DIR/package.json"

	run bash -c "source \"\$LIB_DIR/testing/detect.sh\" && detect_all_runners \"$PROJECT_DIR\""
	assert_success
	assert_output "playwright"
}

@test "detect_all_runners: detects pytest from pyproject.toml" {
	install_fixture "detect/pyproject-pytest.toml" "$PROJECT_DIR/pyproject.toml"

	run bash -c "source \"\$LIB_DIR/testing/detect.sh\" && detect_all_runners \"$PROJECT_DIR\""
	assert_success
	assert_output "pytest"
}

@test "detect_all_runners: detects pytest from test files" {
	mkdir -p "$PROJECT_DIR/tests"
	touch "$PROJECT_DIR/tests/test_main.py"

	run bash -c "source \"\$LIB_DIR/testing/detect.sh\" && detect_all_runners \"$PROJECT_DIR\""
	assert_success
	assert_output "pytest"
}

# =============================================================================
# Function export tests
# =============================================================================

@test "testing/detect.sh: exports detect_test_runner function" {
	run bash -c 'source "$LIB_DIR/testing/detect.sh" && bash -c "type detect_test_runner"'
	assert_success
}

@test "testing/detect.sh: exports detect_all_runners function" {
	run bash -c 'source "$LIB_DIR/testing/detect.sh" && bash -c "type detect_all_runners"'
	assert_success
}

# =============================================================================
# validate_coverage_file tests (#1078)
# =============================================================================

@test "validate_coverage_file: accepts the line-only, full and empty LCOV fixtures" {
	for name in lcov-line-only lcov-full lcov-empty; do
		run bash -c "source \"\$LIB_DIR/testing/detect.sh\" && validate_coverage_file \"\$FIXTURES_DIR/coverage/$name.info\" lcov"
		assert_success
	done
}

@test "validate_coverage_file: rejects the invalid LCOV fixture with a reason" {
	run bash -c 'source "$LIB_DIR/testing/detect.sh" && validate_coverage_file "$FIXTURES_DIR/coverage/lcov-invalid.info" lcov'
	assert_failure
	assert_output --partial "invalid lcov: first record must start with TN: or SF:"
}

@test "validate_coverage_file: rejects LCOV with a header but no records" {
	local file="${BATS_TEST_TMPDIR}/header-only.info"
	echo "TN:" >"$file"

	run bash -c "source \"\$LIB_DIR/testing/detect.sh\" && validate_coverage_file \"$file\" lcov"
	assert_failure
	assert_output --partial "no SF:/end_of_record records"
}

@test "validate_coverage_file: rejects truncated LCOV with no DA/LF line records" {
	local file="${BATS_TEST_TMPDIR}/truncated.info"
	printf 'TN:\nSF:a.js\nend_of_record\n' >"$file"

	run bash -c "source \"\$LIB_DIR/testing/detect.sh\" && validate_coverage_file \"$file\" lcov"
	assert_failure
	assert_output --partial "no DA:/LF: line records"
}

@test "validate_coverage_file: accepts the coverage.json fixture as coverage-py" {
	run bash -c 'source "$LIB_DIR/testing/detect.sh" && validate_coverage_file "$FIXTURES_DIR/coverage/coverage.json" coverage-py'
	assert_success
}

@test "validate_coverage_file: rejects unparsable JSON" {
	local file="${BATS_TEST_TMPDIR}/coverage.json"
	echo '{"totals": ' >"$file"

	run bash -c "source \"\$LIB_DIR/testing/detect.sh\" && validate_coverage_file \"$file\" json"
	assert_failure
	assert_output --partial "invalid json"
}

@test "validate_coverage_file: rejects JSON that is not an object" {
	local file="${BATS_TEST_TMPDIR}/coverage.json"
	echo '[]' >"$file"

	run bash -c "source \"\$LIB_DIR/testing/detect.sh\" && validate_coverage_file \"$file\" coverage-py"
	assert_failure
	assert_output --partial "not a parsable coverage report"
}

@test "validate_coverage_file: rejects unrelated JSON that is not a coverage report" {
	local file="${BATS_TEST_TMPDIR}/coverage.json"
	echo '{"unrelated": true}' >"$file"

	run bash -c "source \"\$LIB_DIR/testing/detect.sh\" && validate_coverage_file \"$file\" json"
	assert_failure
	assert_output --partial "not a parsable coverage report"
}

@test "validate_coverage_file: accepts every JSON report layout the extractors read" {
	local dir="${BATS_TEST_TMPDIR}/layouts"
	mkdir -p "$dir"
	echo '{"total": {"lines": {"pct": 80}}}' >"$dir/summary.json"
	echo '{"/src/a.js": {"path": "/src/a.js", "statementMap": {}, "s": {}}}' >"$dir/final.json"
	echo '{"coverage": 92.5}' >"$dir/generic.json"

	for name in summary final generic; do
		run bash -c "source \"\$LIB_DIR/testing/detect.sh\" && validate_coverage_file \"$dir/$name.json\" json"
		assert_success
	done
}

@test "validate_coverage_file: accepts a coverage.py SQLite data file by header, not name" {
	local file="${BATS_TEST_TMPDIR}/.coverage"
	printf 'SQLite format 3\000data' >"$file"

	run bash -c "source \"\$LIB_DIR/testing/detect.sh\" && validate_coverage_file \"$file\" coverage-py"
	assert_success
}

@test "validate_coverage_file: a .coverage-named file that is neither SQLite nor JSON is rejected" {
	local file="${BATS_TEST_TMPDIR}/.coverage"
	echo "not a database" >"$file"

	run bash -c "source \"\$LIB_DIR/testing/detect.sh\" && validate_coverage_file \"$file\" coverage-py"
	assert_failure
	assert_output --partial "invalid json"
}

@test "is_coverage_py_data_file: true only for the SQLite header" {
	local data="${BATS_TEST_TMPDIR}/.coverage"
	local report="${BATS_TEST_TMPDIR}/.coverage.json"
	printf 'SQLite format 3\000data' >"$data"
	echo '{"totals": {"percent_covered": 1}}' >"$report"

	run bash -c "source \"\$LIB_DIR/testing/detect.sh\" && is_coverage_py_data_file \"$data\""
	assert_success
	run bash -c "source \"\$LIB_DIR/testing/detect.sh\" && is_coverage_py_data_file \"$report\""
	assert_failure
	run bash -c 'source "$LIB_DIR/testing/detect.sh" && is_coverage_py_data_file "/nonexistent"'
	assert_failure
}

@test "validate_coverage_file: accepts Cobertura and Clover XML with a <coverage> root" {
	for fixture in coverage/sample_cobertura.xml detect/cobertura-python.xml detect/clover-php.xml; do
		run bash -c "source \"\$LIB_DIR/testing/detect.sh\" && validate_coverage_file \"\$FIXTURES_DIR/$fixture\" cobertura"
		assert_success
	done
}

@test "validate_coverage_file: accepts minified XML with <coverage> on the declaration line" {
	local file="${BATS_TEST_TMPDIR}/coverage.xml"
	printf '<?xml version="1.0"?><coverage line-rate="0.5" branch-rate="0.5"><packages/></coverage>\n' >"$file"

	run bash -c "source \"\$LIB_DIR/testing/detect.sh\" && validate_coverage_file \"$file\" cobertura"
	assert_success
}

@test "validate_coverage_file: XML check survives a huge first line under pipefail" {
	local file="${BATS_TEST_TMPDIR}/coverage.xml"
	{
		printf '<?xml version="1.0"?><coverage line-rate="0.5">'
		head -c 300000 /dev/zero | tr '\0' ' '
		printf '</coverage>\n'
	} >"$file"

	run bash -c "set -o pipefail; source \"\$LIB_DIR/testing/detect.sh\" && validate_coverage_file \"$file\" cobertura"
	assert_success
}

@test "validate_coverage_file: json label does not accept a SQLite data file" {
	local file="${BATS_TEST_TMPDIR}/coverage.json"
	printf 'SQLite format 3\000data' >"$file"

	run bash -c "source \"\$LIB_DIR/testing/detect.sh\" && validate_coverage_file \"$file\" json"
	assert_failure
}

@test "validate_coverage_file: rejects XML without a <coverage> root" {
	local file="${BATS_TEST_TMPDIR}/coverage.xml"
	printf '<?xml version="1.0"?>\n<testsuite tests="1"/>\n' >"$file"

	run bash -c "source \"\$LIB_DIR/testing/detect.sh\" && validate_coverage_file \"$file\" cobertura"
	assert_failure
	assert_output --partial "no <coverage> root element"
}

@test "validate_coverage_file: passes formats without a content check" {
	local file="${BATS_TEST_TMPDIR}/index.html"
	echo "<html></html>" >"$file"

	run bash -c "source \"\$LIB_DIR/testing/detect.sh\" && validate_coverage_file \"$file\" html"
	assert_success
}

@test "validate_coverage_file: missing file fails" {
	run bash -c 'source "$LIB_DIR/testing/detect.sh" && validate_coverage_file "/nonexistent.info" lcov'
	assert_failure
}

@test "testing/detect.sh: exports validate_coverage_file function" {
	run bash -c 'source "$LIB_DIR/testing/detect.sh" && bash -c "type validate_coverage_file"'
	assert_success
}

@test "testing/detect.sh: exports detect_coverage_format function" {
	run bash -c 'source "$LIB_DIR/testing/detect.sh" && bash -c "type detect_coverage_format"'
	assert_success
}

# =============================================================================
# Guard pattern tests
# =============================================================================

@test "testing/detect.sh: sets guard variable" {
	run bash -c 'source "$LIB_DIR/testing/detect.sh" && echo "${_LGTM_CI_TESTING_DETECT_LOADED}"'
	assert_success
	assert_output "1"
}

# =============================================================================
# JSON coverage layouts told apart by shape, in one place (#1776)
# =============================================================================

# Prints the layout coverage_json_layout gives one JSON body.
json_layout() {
	local file="${BATS_TEST_TMPDIR}/layout.json"
	printf '%s' "$1" >"$file"
	run bash -c 'source "$LIB_DIR/testing/detect.sh" && coverage_json_layout "$1"' _ "$file"
	assert_success
}

@test "coverage_json_layout: an Istanbul summary, a per-file map, coverage.py and generic JSON are told apart (#1776)" {
	local fixture
	for fixture in vitest/coverage-summary-standard.json vitest/coverage-summary-distinct-statements.json \
		vitest/coverage-summary-0.json vitest/coverage-summary-100.json vitest/coverage-summary-empty-map.json \
		vitest/coverage-summary-lines-primary.json coverage/istanbul-summary-malformed.json; do
		run bash -c 'source "$LIB_DIR/testing/detect.sh" && coverage_json_layout "$1"' _ "${FIXTURES_DIR}/${fixture}"
		assert_success
		assert_output "istanbul-summary"
	done
	for fixture in detect/istanbul-js.json detect/istanbul-statement-map.json coverage/istanbul-final-statements.json; do
		run bash -c 'source "$LIB_DIR/testing/detect.sh" && coverage_json_layout "$1"' _ "${FIXTURES_DIR}/${fixture}"
		assert_success
		assert_output "istanbul-map"
	done
	for fixture in coverage/coverage.json coverage/coverage-py-pretty.json detect/coverage-py-meta.json \
		pytest/coverage-standard.json pytest/coverage-no-branches.json pytest/coverage-0.json; do
		run bash -c 'source "$LIB_DIR/testing/detect.sh" && coverage_json_layout "$1"' _ "${FIXTURES_DIR}/${fixture}"
		assert_success
		assert_output "coverage-py"
	done
	json_layout '{"coverage": 92.5}'
	assert_output "generic"
}

@test "coverage_json_layout: unrelated, empty and malformed JSON is no coverage layout (#1776)" {
	local fixture body
	for fixture in coverage/not-coverage.json detect/generic.json detect/generic-data.json \
		detect/package-vitest.json vitest/all-passing.json; do
		run bash -c 'source "$LIB_DIR/testing/detect.sh" && coverage_json_layout "$1"' _ "${FIXTURES_DIR}/${fixture}"
		assert_success
		assert_output "none"
	done
	# A "total" that holds no metric with a percentage is not a summary.
	for body in '{}' '[]' '42' '"total"' '{"total": {}}' '{"total": 5}' '{"total": {"lines": 85}}' \
		'{"total": {"passed": 5, "failed": 0}}' '{"totals": 5}' '{"meta": {"name": "x"}}'; do
		json_layout "$body"
		assert_output "none"
	done
	# Not one JSON document: empty, truncated, or two documents.
	for body in '' '{"total": {"lines": {"pct": 85}' 'not json' '{"coverage": 1} {"coverage": 2}'; do
		json_layout "$body"
		assert_output "unparsable"
	done
	run bash -c 'source "$LIB_DIR/testing/detect.sh" && coverage_json_layout /nonexistent'
	assert_failure
	assert_output "unparsable"
}

@test "coverage_json_layout: a summary is one whatever else the document holds (#1776)" {
	# Istanbul's json-summary lists every file beside "total"; one metric with
	# a percentage is enough to claim the layout (the readers then require
	# all four).
	json_layout '{"total":{"lines":{"pct":85}},"/src/a.js":{"lines":{"total":4,"covered":3,"skipped":0,"pct":75}}}'
	assert_output "istanbul-summary"
	json_layout '{"total":{"branches":{"pct":null}}}'
	assert_output "istanbul-summary"
	json_layout '{"total":{"lines":{"pct":"Unknown"}},"x":{"path":"a","statementMap":{}}}'
	assert_output "istanbul-summary"
}

@test "detect_coverage_format: an Istanbul coverage-summary.json is istanbul by its shape, not plain json (#1776)" {
	local fixture
	for fixture in coverage-summary-standard.json coverage-summary-distinct-statements.json \
		coverage-summary-0.json coverage-summary-empty-map.json; do
		install_fixture "vitest/${fixture}" "$PROJECT_DIR/coverage-summary.json"
		run bash -c 'source "$LIB_DIR/testing/detect.sh" && detect_coverage_format "$1"' _ "$PROJECT_DIR/coverage-summary.json"
		assert_success
		assert_output "istanbul"
	done
	# The same content without the extension.
	install_fixture "vitest/coverage-summary-standard.json" "$PROJECT_DIR/coverage-summary"
	run bash -c 'source "$LIB_DIR/testing/detect.sh" && detect_coverage_format "$1"' _ "$PROJECT_DIR/coverage-summary"
	assert_success
	assert_output "istanbul"
	run bash -c 'source "$LIB_DIR/testing/detect.sh" && detect_coverage_source "$1"' _ "$PROJECT_DIR/coverage-summary.json"
	assert_success
	assert_output "javascript"
}

@test "detect_coverage_format: coverage.py JSON is coverage-py by its shape, pretty-printed or without meta (#1776)" {
	local fixture
	for fixture in coverage/coverage-py-pretty.json pytest/coverage-standard.json coverage/coverage.json; do
		install_fixture "$fixture" "$PROJECT_DIR/coverage.json"
		run bash -c 'source "$LIB_DIR/testing/detect.sh" && detect_coverage_format "$1"' _ "$PROJECT_DIR/coverage.json"
		assert_success
		assert_output "coverage-py"
	done
}

@test "detect_coverage_format: generic, unrelated, empty and truncated JSON stay plain json (#1776)" {
	local body
	for body in '{"coverage": 92.5}' '{"name": "x", "total": {"downloads": 3}}' '{}' '' '{"total": {"lines": '; do
		printf '%s' "$body" >"$PROJECT_DIR/coverage.json"
		run bash -c 'source "$LIB_DIR/testing/detect.sh" && detect_coverage_format "$1"' _ "$PROJECT_DIR/coverage.json"
		assert_success
		assert_output "json"
	done
}

@test "detect_coverage_format: without jq the first lines decide, as before (#1776)" {
	install_fixture "detect/istanbul-statement-map.json" "$PROJECT_DIR/coverage.json"
	install_fixture "detect/coverage-py-meta.json" "$PROJECT_DIR/report.json"
	run bash -c '
		command() { if [[ "${2:-}" == jq ]]; then return 1; fi; builtin command "$@"; }
		jq() { return 127; }
		source "$LIB_DIR/testing/detect.sh"
		detect_coverage_format "$1"
		detect_coverage_format "$2"
	' _ "$PROJECT_DIR/coverage.json" "$PROJECT_DIR/report.json"
	assert_success
	assert_output $'istanbul\ncoverage-py'
}

@test "testing/detect.sh: exports coverage_json_layout function" {
	run bash -c 'source "$LIB_DIR/testing/detect.sh" && bash -c "type coverage_json_layout"'
	assert_success
}

@test "validate_coverage_file: an istanbul label needs an Istanbul report, not other coverage JSON (#1776)" {
	local dir="${BATS_TEST_TMPDIR}/istanbul-label" name
	mkdir -p "$dir"
	echo '{"coverage": 92.5}' >"$dir/generic.json"
	install_fixture coverage/coverage.json "$dir/coverage-py.json"
	install_fixture pytest/coverage-standard.json "$dir/totals.json"
	for name in generic coverage-py totals; do
		run bash -c 'source "$LIB_DIR/testing/detect.sh" && validate_coverage_file "$1" istanbul' _ "$dir/$name.json"
		assert_failure
		assert_output --partial "invalid istanbul: not an Istanbul report"
		# The json label still takes every layout.
		run bash -c 'source "$LIB_DIR/testing/detect.sh" && validate_coverage_file "$1" json' _ "$dir/$name.json"
		assert_success
	done
	local fixture
	for fixture in vitest/coverage-summary-standard.json vitest/coverage-summary-empty-map.json \
		detect/istanbul-js.json coverage/istanbul-final-statements.json; do
		run bash -c 'source "$LIB_DIR/testing/detect.sh" && validate_coverage_file "$FIXTURES_DIR/$1" istanbul' _ "$fixture"
		assert_success
	done
}

# =============================================================================
# A "total" key is the summary's aggregate; lines-only per-file reports (#1776)
# =============================================================================

@test "coverage_json_layout: a per-file report with only lines totals is an Istanbul map (#1776)" {
	# The per-file entries validate_coverage_file accepts are the ones the
	# classifier names.
	json_layout '{"a.js":{"lines":{"total":10,"covered":8}}}'
	assert_output "istanbul-map"
	json_layout '{"a.js":{"lines":{"total":10,"covered":8}},"b.js":{"lines":{"total":30,"covered":12}}}'
	assert_output "istanbul-map"
	# Still no coverage layout: objects that hold none of the entry keys.
	json_layout '{"a.js":{"name":"x"},"b.js":{"size":3}}'
	assert_output "none"
	json_layout '{"lines":{"total":10,"covered":8}}'
	assert_output "none"

	local file="${BATS_TEST_TMPDIR}/per-file.json" bare="${BATS_TEST_TMPDIR}/per-file"
	printf '%s' '{"a.js":{"lines":{"total":10,"covered":8}}}' >"$file"
	cp "$file" "$bare"
	local target
	for target in "$file" "$bare"; do
		run bash -c 'source "$LIB_DIR/testing/detect.sh" && detect_coverage_format "$1"' _ "$target"
		assert_success
		assert_output "istanbul"
	done
}

@test "coverage_json_layout: a report with a total is never a per-file map, whatever rows stand beside it (#1776)" {
	# An empty or malformed aggregate is not replaced by the file rows.
	local rows='"a.js":{"lines":{"total":10,"covered":8}},"b.js":{"path":"b.js","statementMap":{}}' total
	for total in '{}' 'null' '5' '"85.5%"' '[]' '{"lines":{"total":10,"covered":8}}' '{"lines":85}'; do
		json_layout "{\"total\":${total},${rows}}"
		assert_output "none"
	done
	# The reviewed reproduction: the fixture's aggregate emptied, rows kept.
	local file="${BATS_TEST_TMPDIR}/coverage-summary.json"
	jq '.total = {}' "${FIXTURES_DIR}/vitest/coverage-summary-distinct-statements.json" >"$file"
	run bash -c 'source "$LIB_DIR/testing/detect.sh" && coverage_json_layout "$1" && detect_coverage_format "$1"' _ "$file"
	assert_success
	assert_output $'none\njson'
	# Without the "total" key the same rows are a per-file report.
	jq 'del(.total)' "${FIXTURES_DIR}/vitest/coverage-summary-distinct-statements.json" >"$file"
	run bash -c 'source "$LIB_DIR/testing/detect.sh" && coverage_json_layout "$1"' _ "$file"
	assert_output "istanbul-map"
}

@test "validate_coverage_file: an empty or malformed summary total is refused under every label (#1776)" {
	local file="${BATS_TEST_TMPDIR}/coverage-summary.json" program label
	for program in '.total = {}' '.total = null' '.total = 5' '.total |= map_values(del(.pct))'; do
		jq "$program" "${FIXTURES_DIR}/vitest/coverage-summary-distinct-statements.json" >"$file"
		for label in json istanbul; do
			run bash -c 'source "$LIB_DIR/testing/detect.sh" && validate_coverage_file "$1" "$2"' _ "$file" "$label"
			assert_failure
			assert_output --partial '"total" is not an Istanbul summary total'
			assert_output --partial "$file"
		done
	done
	# A per-file report with only lines totals is valid under both labels.
	printf '%s' '{"a.js":{"lines":{"total":10,"covered":8}}}' >"$file"
	for label in json istanbul; do
		run bash -c 'source "$LIB_DIR/testing/detect.sh" && validate_coverage_file "$1" "$2"' _ "$file" "$label"
		assert_success
	done
	# Unrelated JSON and two documents in one file stay refused.
	for label in json istanbul; do
		run bash -c 'source "$LIB_DIR/testing/detect.sh" && validate_coverage_file "$FIXTURES_DIR/coverage/not-coverage.json" "$1"' _ "$label"
		assert_failure
		printf '%s' '{"coverage": 1} {"coverage": 2}' >"$file"
		run bash -c 'source "$LIB_DIR/testing/detect.sh" && validate_coverage_file "$1" "$2"' _ "$file" "$label"
		assert_failure
	done
}

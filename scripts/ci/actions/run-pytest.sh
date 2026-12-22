#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Run Python tests using pytest with optional coverage
#
# Required environment variables:
#   STEP - Which step to run: setup, run, parse, summary
#
# Optional environment variables:
#   TEST_PATH - Path to test files (default: tests)
#   COVERAGE - Whether to collect coverage (true/false)
#   COVERAGE_FORMAT - Coverage output format: xml, json, lcov (default: json)
#   MARKERS - pytest markers to filter tests (e.g., "not slow")
#   EXTRA_ARGS - Additional arguments to pass to pytest
#   JUNIT_REASONS - run step: "true" (default) lets the run add its own JUnit
#                   report for the expected failures' marker reasons; "false"
#                   adds none (a caller's own plain --junitxml is still read)
#   WORKING_DIRECTORY - Directory to run tests in
#   PYTHON_PACKAGE_MANAGER - uv (default; also when empty), pipenv or poetry
#                            (scripts/ci/lib/python/pm.sh). Under pipenv or
#                            poetry the setup step only checks that pytest,
#                            pytest-json-report and, with coverage, pytest-cov
#                            are locked and installed, and fails naming the
#                            missing one; it never installs them. The run
#                            step runs pytest from the venv setup-python made
#                            for this project. COVERAGE must then be true or
#                            false (unset means false); any other value,
#                            empty included, exits 2 in both steps.
#   EXIT_CODE - pytest exit code (parse step; feeds results.v1 status)
#   MATRIX_KEY / MATRIX_VALUE - matrix coordinate recorded in results.v1
#   RESULTS_OUTPUT - results.v1 path (default results/pytest/<matrix-value|default>/results.json)
#   RESULTS_FILE - summary step: results.v1 document to render
#   JUNIT_FILE - parse step (optional): pytest JUnit report of the same run;
#                its marker reasons replace the JSON report's for expected
#                failures (#1686). The action and the reusable pass the run
#                step's junit-file output (#1833).
#
# Outputs of the run step: exit-code, results-file, coverage-file and
# junit-file, the JUnit report this run wrote: a file under RUNNER_TEMP the
# run adds with --junitxml when nothing mentions JUnit settings, or the
# caller's own --junitxml file when its path is plain in the arguments.

set -euo pipefail

: "${STEP:?STEP is required}"

# Source common action libraries
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE:-$0}")" && pwd)"
# shellcheck source=../lib/actions.sh
source "$SCRIPT_DIR/../lib/actions.sh"
# shellcheck source=../lib/testing.sh
source "$SCRIPT_DIR/../lib/testing.sh"
# shellcheck source=../lib/python/pm.sh
source "$SCRIPT_DIR/../lib/python/pm.sh"
PY_PM="$(py_pm_validate)" || exit $?

# Under a manager other than uv, default only an unset COVERAGE and refuse
# anything but true or false, so a mistyped value cannot silently drop
# coverage. uv keeps its legacy handling (empty means false, and any value
# other than true means no coverage).
pytest_pm_coverage() {
	[[ "$PY_PM" != "uv" ]] || return 0
	[[ -n "${COVERAGE+set}" ]] || COVERAGE=false
	case "$COVERAGE" in
	true | false) ;;
	*)
		printf '::error title=Invalid coverage::coverage must be true or false with package-manager: %s, got %q\n' "$PY_PM" "$COVERAGE" >&2
		exit 2
		;;
	esac
}

# Decide the JUnit report of the run (#1833) from PYTEST_ARGS, the arguments
# of the real run without a --junitxml of ours. pytest_junit_plan.py reads
# text only (the arguments, PYTEST_ADDOPTS, argfiles, configuration files)
# and runs none of the caller's code; on any doubt nothing is added.
# Sets: junit_file (the report the parse step may read, empty for none),
#       JUNIT_ADDED (true when the run adds --junitxml="$junit_file") and
#       junit_since (set only when the caller's report already exists: a file
#       carrying that report's old timestamp, so the report is read only
#       when this run rewrote it).
pytest_junit_choose() {
	local answer plan="" path="" why="" reasons="${JUNIT_REASONS:-true}" off_why=""
	local temp=/tmp temp_source=/tmp junit_dir=""
	if [[ -n "${RUNNER_TEMP:-}" ]]; then
		temp="$RUNNER_TEMP"
		temp_source=RUNNER_TEMP
	elif [[ -n "${TMPDIR:-}" ]]; then
		temp="$TMPDIR"
		temp_source=TMPDIR
	fi
	JUNIT_ADDED="false"
	junit_file=""
	junit_since=""
	# Validated once, whatever the plan turns out to be. The value is echoed
	# back reduced to a safe character set, so the log line stays truthful.
	off_why="junit-reasons: false"
	if [[ "$reasons" != "true" && "$reasons" != "false" ]]; then
		local shown="${reasons:0:32}"
		shown="${shown//[^A-Za-z0-9._-]/?}"
		log_warn "junit-reasons must be true or false; '${shown}' is treated as false"
		off_why="junit-reasons: '${shown}', treated as false"
		reasons="false"
	fi
	if answer="$(python3 -I "$SCRIPT_DIR/../lib/testing/pytest_junit_plan.py" "${PYTEST_ARGS[@]}" 2>/dev/null)"; then
		plan="$(jq -r '.plan // ""' <<<"$answer" 2>/dev/null || true)"
		path="$(jq -r '.path // ""' <<<"$answer" 2>/dev/null || true)"
		why="$(jq -r '.why // ""' <<<"$answer" 2>/dev/null || true)"
	fi

	if [[ "$plan" == "add" && "$reasons" == "false" ]]; then
		plan="none"
		why="$off_why"
	fi
	# Temporary files are optional: without them nothing is added or read,
	# and pytest still runs with exactly the caller's arguments.
	if [[ "$plan" == "add" ]] && ! junit_dir="$(mktemp -d "${temp}/lgtm-ci-pytest-junit.XXXXXX" 2>/dev/null)"; then
		plan="none"
		why="no temporary directory could be created under $temp_source"
	fi
	if [[ "$plan" == "caller" && -e "$path" ]]; then
		# Freshness without a race on coarse timestamps: a report that does
		# not exist yet is this run's whenever it appears, however fast the
		# suite. Only an existing report needs a comparison, and it is made
		# against that report's own old timestamp (touch -r), never against
		# the clock, so a rewrite is newer while an untouched leftover is not.
		if ! junit_since="$(mktemp "${temp}/lgtm-ci-pytest-start.XXXXXX" 2>/dev/null)" ||
			! touch -r "$path" "$junit_since" 2>/dev/null; then
			[[ -z "$junit_since" ]] || rm -f "$junit_since"
			junit_since=""
			plan="none"
			why="the caller's existing report cannot be checked for freshness (no temporary file under $temp_source)"
		fi
	fi

	case "$plan" in
	add)
		# A new directory: a file found there afterwards is this run's.
		junit_file="${junit_dir}/junit.xml"
		JUNIT_ADDED="true"
		# Keep the real path for pytest and its output, even for an unusual TMPDIR.
		junit_display="${junit_file//$'\r'/\\r}"
		junit_display="${junit_display//$'\n'/\\n}"
		printf 'run-pytest: added --junitxml=%s to show expected-failure reasons %s\n' \
			"$junit_display" "(set junit-reasons: false to turn this off)" >&2
		;;
	caller)
		junit_file="$path"
		log_info "pytest already writes a JUnit report; the parse step reads the caller's file"
		;;
	none)
		# why holds no control character (pytest_junit_plan.py replaces them).
		printf '%s\n' "[INFO] No JUnit report is added (${why}); expected failures keep the JSON report's reasons" >&2
		;;
	*)
		log_warn "Could not check pytest's options for a JUnit report; none is added," \
			"so expected failures keep the JSON report's reasons"
		;;
	esac
}

# Print the JUnit report this run wrote, or nothing: the added report when
# it exists; the caller's when it did not exist before the run, or when it
# is newer than its own timestamp from before the run.
pytest_junit_written() {
	[[ -n "$junit_file" && -f "$junit_file" ]] || return 0
	if [[ -n "$junit_since" ]]; then
		[[ "$junit_file" -nt "$junit_since" ]] || {
			log_info "The caller's JUnit report was not written by this run; it is not read"
			return 0
		}
	fi
	printf '%s\n' "$junit_file"
}

case "$STEP" in
setup)
	: "${WORKING_DIRECTORY:=.}"

	cd "$WORKING_DIRECTORY"

	pytest_pm_coverage
	log_info "Checking pytest installation..."
	: "${COVERAGE:=false}"

	if [[ "$PY_PM" != "uv" ]]; then
		# A locked environment is the consumer's: report what is missing,
		# never install unpinned packages into it.
		py_pm_venv "$PY_PM" >/dev/null || exit 1
		missing=()
		py_pm_has "$PY_PM" pytest || missing+=(pytest)
		py_pm_has "$PY_PM" pytest_jsonreport || missing+=(pytest-json-report)
		if [[ "$COVERAGE" == "true" ]]; then
			py_pm_has "$PY_PM" pytest_cov || missing+=(pytest-cov)
		fi
		if ((${#missing[@]} > 0)); then
			echo "::error title=pytest plugins missing::Missing from the ${PY_PM} environment: ${missing[*]}. Add them to the lockfile's dev packages; run-pytest never installs into a ${PY_PM} environment." >&2
			exit 1
		fi
		log_success "pytest setup complete"
		exit 0
	fi

	# Check for both pytest and pytest-json-report
	if ! uv run --frozen python -c "import pytest; import pytest_jsonreport" 2>/dev/null; then
		log_info "Installing pytest and pytest-json-report..."
		uv pip install pytest pytest-json-report
	fi

	# Install coverage plugin if needed
	: "${COVERAGE:=false}"
	if [[ "$COVERAGE" == "true" ]]; then
		if ! uv run --frozen python -c "import pytest_cov" 2>/dev/null; then
			log_info "Installing pytest-cov..."
			uv pip install pytest-cov
		fi
	fi

	log_success "pytest setup complete"
	;;

run)
	pytest_pm_coverage
	: "${TEST_PATH:=tests}"
	: "${COVERAGE:=false}"
	: "${COVERAGE_FORMAT:=json}"
	: "${COVERAGE_SOURCE:=}"
	: "${MARKERS:=}"
	: "${EXTRA_ARGS:=}"
	: "${WORKING_DIRECTORY:=.}"

	cd "$WORKING_DIRECTORY"

	# Build pytest command
	PYTEST_ARGS=()
	PYTEST_ARGS+=("$TEST_PATH")

	# Add JSON report for parsing results
	PYTEST_ARGS+=("--json-report" "--json-report-file=pytest-results.json")

	# Add coverage options
	if [[ "$COVERAGE" == "true" ]]; then
		if [[ -n "$COVERAGE_SOURCE" ]]; then
			PYTEST_ARGS+=("--cov=$COVERAGE_SOURCE" "--cov-report=term")
		else
			PYTEST_ARGS+=("--cov" "--cov-report=term")
		fi

		case "$COVERAGE_FORMAT" in
		xml)
			PYTEST_ARGS+=("--cov-report=xml:coverage.xml")
			;;
		json)
			PYTEST_ARGS+=("--cov-report=json:coverage.json")
			;;
		lcov)
			PYTEST_ARGS+=("--cov-report=lcov:coverage.lcov")
			;;
		*)
			log_warn "Unknown COVERAGE_FORMAT '$COVERAGE_FORMAT', defaulting to json"
			PYTEST_ARGS+=("--cov-report=json:coverage.json")
			;;
		esac
	fi

	# Add markers if specified
	if [[ -n "$MARKERS" ]]; then
		PYTEST_ARGS+=("-m" "$MARKERS")
	fi

	# Add extra args
	if [[ -n "$EXTRA_ARGS" ]]; then
		# Split extra args by spaces (respecting quotes would need more complex parsing)
		read -ra EXTRA_ARRAY <<<"$EXTRA_ARGS"
		PYTEST_ARGS+=("${EXTRA_ARRAY[@]}")
	fi

	# A JUnit report of the same run gives the parse step the expected
	# failures' marker reasons (#1833). pytest keeps one --junitxml and the
	# last one wins, so the run adds its own only when the caller asked for
	# none; the caller's file is read instead. The added report uses the
	# xunit1 family: under pytest's default xunit2, record_property and
	# record_xml_attribute warn once a report is on, which would change the
	# JSON report and fail a run under -W error. The plan adds nothing when
	# the caller sets junit_family anywhere, so no choice of theirs is overridden.
	# The options go first: after a caller's "--" pytest would read them as
	# file paths.
	pytest_junit_choose
	if [[ "$JUNIT_ADDED" == "true" ]]; then
		PYTEST_ARGS=("--junitxml=$junit_file" "-o" "junit_family=xunit1" "${PYTEST_ARGS[@]}")
	fi

	log_info "Running pytest with args: ${PYTEST_ARGS[*]}"

	exit_code=0
	if [[ "$PY_PM" == "uv" ]]; then
		uv run --frozen pytest "${PYTEST_ARGS[@]}" || exit_code=$?
	else
		py_pm_exec "$PY_PM" pytest "${PYTEST_ARGS[@]}" || exit_code=$?
	fi

	# Set outputs
	set_github_output "exit-code" "$exit_code"

	if [[ -f "pytest-results.json" ]]; then
		set_github_output "results-file" "pytest-results.json"
	fi

	junit_written="$(pytest_junit_written)"
	[[ -z "$junit_since" ]] || rm -f "$junit_since"
	if [[ "$JUNIT_ADDED" == "true" && -z "$junit_written" ]]; then
		# A plugin that appends its own --junitxml while pytest starts wins
		# over ours; pytest may also have stopped before writing any report.
		printf 'run-pytest: no report at %s; %s\n' "$junit_display" \
			"the project's own JUnit setting took over or pytest stopped early, so expected failures keep the JSON report's reasons" >&2
	fi
	if [[ -n "$junit_written" ]]; then
		set_github_output "junit-file" "$junit_written"
	fi

	if [[ "$COVERAGE" == "true" ]]; then
		coverage_file=""
		case "$COVERAGE_FORMAT" in
		xml) coverage_file="coverage.xml" ;;
		json) coverage_file="coverage.json" ;;
		lcov) coverage_file="coverage.lcov" ;;
		*) coverage_file="coverage.json" ;; # Match the default from earlier
		esac
		if [[ -f "$coverage_file" ]]; then
			set_github_output "coverage-file" "$coverage_file"
		fi
	fi

	exit "$exit_code"
	;;

parse)
	: "${RESULTS_FILE:=pytest-results.json}"
	: "${COVERAGE_FILE:=}"
	: "${JUNIT_FILE:=}"
	: "${EXIT_CODE:=}"
	: "${MATRIX_KEY:=}"
	: "${MATRIX_VALUE:=}"
	: "${RESULTS_OUTPUT:=$(results_v1_path pytest "${MATRIX_VALUE:-default}")}"

	# Native report (+ coverage file) -> results.v1 (#1080). Every public
	# output below is read back from that document, never from parser state.
	artifacts=""
	if [[ -f "$RESULTS_FILE" ]]; then
		artifacts+="report=${RESULTS_FILE}"$'\n'
	else
		log_warn "Results file not found: $RESULTS_FILE"
	fi
	if [[ -n "$COVERAGE_FILE" ]]; then
		if [[ -f "$COVERAGE_FILE" ]]; then
			artifacts+="coverage=${COVERAGE_FILE}"$'\n'
		else
			log_warn "Coverage file not found: $COVERAGE_FILE"
		fi
	fi

	mkdir -p "$(dirname "$RESULTS_OUTPUT")"
	RESULTS_ARTIFACTS="$artifacts" pytest_results_v1 "$RESULTS_FILE" "$COVERAGE_FILE" "$JUNIT_FILE" >"$RESULTS_OUTPUT"
	results_v1_validate "$RESULTS_OUTPUT"
	results_v1_github_outputs "$RESULTS_OUTPUT"
	set_github_output "results-json" "$RESULTS_OUTPUT"

	log_info "Test results: $(format_test_summary)"
	if [[ -n "$COVERAGE_LINES" ]]; then
		log_info "Coverage: ${COVERAGE_LINES}%"
	fi
	log_info "results.v1 written: ${RESULTS_OUTPUT}"
	;;

summary)
	# Pure renderer over the contract document. The legacy TESTS_* /
	# COVERAGE_PERCENT / EXIT_CODE inputs are still accepted: without
	# RESULTS_FILE they are folded into a temporary document first.
	: "${RESULTS_FILE:=}"
	if [[ -z "$RESULTS_FILE" || ! -f "$RESULTS_FILE" ]]; then
		RESULTS_FILE="$(mktemp)"
		COVERAGE_LINES="${COVERAGE_PERCENT:-}" RESULTS_TOOL=pytest RESULTS_RUNNER=run-pytest \
			EXIT_CODE="${EXIT_CODE:-0}" results_v1_build >"$RESULTS_FILE"
	fi
	TITLE="pytest Results" RESULTS_FILE="$RESULTS_FILE" \
		bash "$SCRIPT_DIR/render-step-summary.sh"
	;;

*)
	die_unknown_step "$STEP"
	;;
esac

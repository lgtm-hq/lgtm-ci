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
#   WORKING_DIRECTORY - Directory to run tests in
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
# junit-file, the JUnit report of the run: the caller's own --junitxml file
# when the caller asked for one, else a file under RUNNER_TEMP that the run
# adds with --junitxml.

set -euo pipefail

: "${STEP:?STEP is required}"

# Source common action libraries
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE:-$0}")" && pwd)"
# shellcheck source=../lib/actions.sh
source "$SCRIPT_DIR/../lib/actions.sh"
# shellcheck source=../lib/testing.sh
source "$SCRIPT_DIR/../lib/testing.sh"

# Decide the JUnit report of the run (#1833) from PYTEST_ARGS, the arguments
# of the real run without a --junitxml of ours. pytest_junit_probe.py lets
# the caller's own pytest parse them (command line, PYTEST_ADDOPTS, the
# configuration file's addopts) and stops before collection.
# Sets: junit_file (the report the parse step reads, empty for none) and
#       JUNIT_ADDED (true when the run must add --junitxml="$junit_file").
pytest_junit_choose() {
	local probe_out state="failed" path=""
	JUNIT_ADDED="false"
	junit_file=""
	probe_out="$(mktemp "${RUNNER_TEMP:-${TMPDIR:-/tmp}}/lgtm-ci-pytest-probe.XXXXXX")"
	if uv run --frozen python -I "$SCRIPT_DIR/../lib/testing/pytest_junit_probe.py" \
		"$probe_out" "${PYTEST_ARGS[@]}" >/dev/null 2>&1; then
		state="$(jq -r '.state // "failed"' "$probe_out" 2>/dev/null || echo failed)"
		path="$(jq -r '.path // ""' "$probe_out" 2>/dev/null || true)"
	fi
	rm -f "$probe_out"

	case "$state" in
	none)
		junit_file="$(mktemp -d "${RUNNER_TEMP:-${TMPDIR:-/tmp}}/lgtm-ci-pytest-junit.XXXXXX")/junit.xml"
		JUNIT_ADDED="true"
		;;
	caller)
		# A path that cannot travel as a step output is left alone: the
		# caller's report is still written, the parse step just does not read it.
		if [[ "$path" == /* && "$path" != *$'\n'* && "$path" != *$'\r'* ]]; then
			junit_file="$path"
		fi
		log_info "pytest already writes a JUnit report; the parse step reads the caller's file"
		;;
	unavailable)
		log_info "pytest's junitxml plugin is disabled; expected failures keep the JSON report's reasons"
		;;
	*)
		log_warn "Could not read pytest's options before the run; no JUnit report is added," \
			"so expected failures keep the JSON report's reasons"
		;;
	esac
}

case "$STEP" in
setup)
	: "${WORKING_DIRECTORY:=.}"

	cd "$WORKING_DIRECTORY"

	log_info "Checking pytest installation..."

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
	# none; the caller's file is read instead.
	pytest_junit_choose
	if [[ "$JUNIT_ADDED" == "true" ]]; then
		PYTEST_ARGS+=("--junitxml=$junit_file")
	fi

	log_info "Running pytest with args: ${PYTEST_ARGS[*]}"

	exit_code=0
	uv run --frozen pytest "${PYTEST_ARGS[@]}" || exit_code=$?

	# Set outputs
	set_github_output "exit-code" "$exit_code"

	if [[ -f "pytest-results.json" ]]; then
		set_github_output "results-file" "pytest-results.json"
	fi

	if [[ -n "$junit_file" && -f "$junit_file" ]]; then
		set_github_output "junit-file" "$junit_file"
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

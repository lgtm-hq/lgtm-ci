#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Run JavaScript/TypeScript tests using vitest with optional coverage
#
# Required environment variables:
#   STEP - Which step to run: setup, run
#   PACKAGE_MANAGER - bun, npm, or pnpm (setup and run steps; never inferred
#                     from lockfiles, see lib/node/pm.sh)
#
# Optional environment variables:
#   TEST_PATH - Path to test files (default: .)
#   COVERAGE - Whether to collect coverage (true/false)
#   COVERAGE_FORMAT - Coverage output format: json, lcov, html (default: json)
#   EXTRA_ARGS - Additional arguments to pass to vitest
#   WORKING_DIRECTORY - Directory to run tests in
#   LGTM_CI_COVERAGE_SUMMARY - Where the caller reads the summary. At
#                              coverage/coverage-summary.json vitest gets that folder;
#                              empty or another file: its config decides
#
# Test tooling is a consumer prerequisite: vitest (and a coverage provider
# when COVERAGE=true) must already be in the installed tree. The setup step
# fails with an actionable message instead of installing anything (#1077).

set -euo pipefail

: "${STEP:?STEP is required}"

# Source common action libraries
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE:-$0}")" && pwd)"
# shellcheck source=../lib/actions.sh
source "$SCRIPT_DIR/../lib/actions.sh"
# shellcheck source=../lib/testing.sh
source "$SCRIPT_DIR/../lib/testing.sh"
# shellcheck source=../lib/node/pm.sh
source "$SCRIPT_DIR/../lib/node/pm.sh"

case "$STEP" in
setup)
	: "${LGTM_CI_WORKING_DIRECTORY=${WORKING_DIRECTORY:-.}}"
	: "${COVERAGE:=false}"

	cd "$LGTM_CI_WORKING_DIRECTORY"

	pm_require >/dev/null || exit $?

	log_info "Checking vitest installation (${PACKAGE_MANAGER})..."

	if ! pm_has vitest; then
		die "vitest is not installed in $(pwd): install vitest as a devDependency and commit the ${PACKAGE_MANAGER} lockfile"
	fi

	if [[ "$COVERAGE" == "true" ]]; then
		if ! pm_has @vitest/coverage-v8 && ! pm_has @vitest/coverage-istanbul; then
			die "coverage=true needs a vitest coverage provider: install @vitest/coverage-v8 (or @vitest/coverage-istanbul) as a devDependency and commit the ${PACKAGE_MANAGER} lockfile"
		fi
	fi

	log_success "vitest setup complete"
	;;

run)
	: "${LGTM_CI_TEST_PATH=${TEST_PATH:-}}"
	: "${COVERAGE:=false}"
	: "${COVERAGE_FORMAT:=json}"
	: "${EXTRA_ARGS:=}"
	: "${LGTM_CI_WORKING_DIRECTORY=${WORKING_DIRECTORY:-.}}"

	cd "$LGTM_CI_WORKING_DIRECTORY"

	pm_require >/dev/null || exit $?

	# Build vitest command
	VITEST_ARGS=()
	VITEST_ARGS+=("run")

	# Add test path if not current directory
	if [[ "${LGTM_CI_TEST_PATH:-.}" != "." ]]; then
		VITEST_ARGS+=("$LGTM_CI_TEST_PATH")
	fi

	# Add JSON reporter for parsing results
	VITEST_ARGS+=("--reporter=json")
	# A relative name would start in the root that vitest's config names
	VITEST_ARGS+=("--outputFile=${PWD}/vitest-results.json")

	# Add coverage options
	if [[ "$COVERAGE" == "true" ]]; then
		VITEST_ARGS+=("--coverage")
		VITEST_ARGS+=("--coverage.reporter=text")
		# Always add json-summary: the record can be made from it
		VITEST_ARGS+=("--coverage.reporter=json-summary")

		# Add user-selected reporter in addition to json-summary
		case "$COVERAGE_FORMAT" in
		lcov | html) VITEST_ARGS+=("--coverage.reporter=${COVERAGE_FORMAT}") ;;
		esac

		# The workflow reads one place, so vitest writes there, whatever root or
		# reportsDirectory its config has (#2207). Vitest deletes that folder
		# first, so one that exists is never given to it: it may hold sources.
		cov_summary="${LGTM_CI_COVERAGE_SUMMARY:-}"
		while [[ "$cov_summary" == ./* ]]; do cov_summary="${cov_summary#./}"; done
		if [[ "$cov_summary" == coverage/coverage-summary.json &&
			! -e coverage && ! -L coverage && "$EXTRA_ARGS" != *--coverage.reportsDirectory* ]]; then
			VITEST_ARGS+=("--coverage.reportsDirectory=${PWD}/coverage")
		fi
	fi

	# Add extra args
	if [[ -n "$EXTRA_ARGS" ]]; then
		read -ra EXTRA_ARRAY <<<"$EXTRA_ARGS"
		VITEST_ARGS+=("${EXTRA_ARRAY[@]}")
	fi

	log_info "Running vitest with args: ${VITEST_ARGS[*]}"

	exit_code=0
	pm_exec vitest "${VITEST_ARGS[@]}" || exit_code=$?

	# Set outputs
	set_github_output "exit-code" "$exit_code"

	if [[ -f "vitest-results.json" ]]; then
		set_github_output "results-file" "vitest-results.json"
	fi

	if [[ "$COVERAGE" == "true" ]]; then
		# vitest puts coverage in ./coverage directory by default
		coverage_file=""
		case "$COVERAGE_FORMAT" in
		json) coverage_file="coverage/coverage-summary.json" ;;
		lcov) coverage_file="coverage/lcov.info" ;;
		html) coverage_file="coverage/index.html" ;;
		esac
		if [[ -f "$coverage_file" ]]; then
			set_github_output "coverage-file" "$coverage_file"
		fi
	fi

	exit "$exit_code"
	;;

*)
	die_unknown_step "$STEP"
	;;
esac

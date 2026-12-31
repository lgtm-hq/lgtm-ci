#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Generic test runner that delegates to language-specific runners
#
# Required environment variables:
#   STEP - Which step to run: validate, detect, run
#
# Optional environment variables:
#   RUNNER - Test runner to use: pytest, vitest, playwright, auto (default: auto)
#   CONFIG_FILE - Path to test config file
#   COVERAGE - Whether to collect coverage (true/false)
#   EXTRA_ARGS - Additional arguments to pass to the runner
#   WORKING_DIRECTORY - Directory to run tests in. The run step
#                       enters it once and hands the runner "." so it is not
#                       entered twice.
#   PACKAGE_MANAGER - Node package manager, for vitest and playwright
#   PYTHON_PACKAGE_MANAGER - Python package manager for pytest: uv (default;
#                            also when empty), pipenv or poetry. The validate
#                            step exits 2 on any other value
#                            (scripts/ci/lib/python/pm.sh).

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

case "$STEP" in
validate)
	py_pm_validate >/dev/null || exit $?
	;;

detect)
	: "${WORKING_DIRECTORY:=.}"

	cd "$WORKING_DIRECTORY"

	# Guard against set -e exiting on detection failure
	runner=""
	if ! runner=$(detect_test_runner "."); then
		runner="unknown"
	fi
	runner="${runner:-unknown}"

	all_runners=""
	if ! all_runners=$(detect_all_runners "."); then
		all_runners=""
	fi

	log_info "Detected test runner: $runner"
	if [[ -n "$all_runners" ]]; then
		log_info "All available runners: $all_runners"
	fi

	set_github_output "runner" "$runner"
	set_github_output "all-runners" "$all_runners"
	;;

run)
	: "${RUNNER:=auto}"
	: "${WORKING_DIRECTORY:=.}"
	: "${COVERAGE:=false}"
	: "${EXTRA_ARGS:=}"

	cd "$WORKING_DIRECTORY"
	# The runners enter WORKING_DIRECTORY themselves; they start in it now.
	export WORKING_DIRECTORY=.

	# Auto-detect runner if needed
	if [[ "$RUNNER" == "auto" ]]; then
		if ! RUNNER=$(detect_test_runner "."); then
			RUNNER="unknown"
		fi
		RUNNER="${RUNNER:-unknown}"
		if [[ "$RUNNER" == "unknown" ]]; then
			log_error "Could not auto-detect test runner"
			exit 1
		fi
		log_info "Auto-detected runner: $RUNNER"
	fi

	# Delegate to the appropriate runner
	exit_code=0
	case "$RUNNER" in
	pytest)
		export STEP="run"
		export COVERAGE
		export EXTRA_ARGS
		"$SCRIPT_DIR/run-pytest.sh" || exit_code=$?
		;;
	vitest)
		export STEP="run"
		export COVERAGE
		export EXTRA_ARGS
		"$SCRIPT_DIR/run-vitest.sh" || exit_code=$?
		;;
	playwright)
		export STEP="run"
		export EXTRA_ARGS
		"$SCRIPT_DIR/run-playwright.sh" || exit_code=$?
		;;
	*)
		log_error "Unknown or unsupported runner: $RUNNER"
		exit 1
		;;
	esac

	set_github_output "exit-code" "$exit_code"
	set_github_output "runner" "$RUNNER"

	exit "$exit_code"
	;;

*)
	die_unknown_step "$STEP"
	;;
esac

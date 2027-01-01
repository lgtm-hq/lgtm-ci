#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Run E2E tests using Playwright
#
# Required environment variables:
#   STEP - Which step to run: cache-key, setup, run
#   PACKAGE_MANAGER - bun, npm, or pnpm (setup and run steps; never inferred
#                     from lockfiles, see lib/node/pm.sh)
#
# Optional environment variables:
#   PROJECT - Playwright project to run
#   PLAYWRIGHT_BROWSER - Browser to use: chromium, firefox, webkit, all (default: chromium).
#     Not BROWSER: programs run that variable as a command (#1624).
#   REPORTER - Reporter to use: json, html, junit (default: json); case and
#              whitespace ignored, any other value runs as json
#   SHARD - Shard configuration (e.g., "1/3" for shard 1 of 3)
#   EXTRA_ARGS - Additional arguments to pass to playwright
#   WORKING_DIRECTORY - Directory to run tests in
#   BROWSER_INSTALL_MODE - full (default) | headless-shell (cache-key, setup; #1433)
#   BROWSER_SYSTEM_DEPS - always (default here) | if-missing (setup; #1433)
#   BROWSER_CACHE_HIT - true when the browser cache restored its exact key
#                          (setup skips the download; #1433)
#   BROWSER_CACHE_PATH - the cache-key step's cache-path (setup; #1659)
#
# Outputs: cache-key, cache-path (cache-key step);
# browsers-ready (setup step: true only when the browser cache may be saved,
# see playwright_install_browsers; #1659).
#
# @playwright/test is a consumer prerequisite: the setup step installs browser
# binaries (outside the project tree) but never the package itself (#1077).

set -euo pipefail

# shellcheck source=../lib/annotation.sh
source "$(dirname "${BASH_SOURCE[0]}")/../lib/annotation.sh"

: "${STEP:?STEP is required}"

# Source common action libraries
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE:-$0}")" && pwd)"
# shellcheck source=../lib/actions.sh
source "$SCRIPT_DIR/../lib/actions.sh"
# shellcheck source=../lib/testing.sh
source "$SCRIPT_DIR/../lib/testing.sh"
# shellcheck source=../lib/node/pm.sh
source "$SCRIPT_DIR/../lib/node/pm.sh"
# shellcheck source=../lib/testing/playwright_install_step.sh
source "$SCRIPT_DIR/../lib/testing/playwright_install_step.sh"
# shellcheck source=../lib/testing/playwright_reporter.sh
source "$SCRIPT_DIR/../lib/testing/playwright_reporter.sh"

# The run and parse steps read one normalised reporter (case and whitespace
# ignored; values the run maps to JSON, such as `html,junit`, parse as JSON).
# Before, `JUnit` fell through to the JSON default here while GitHub
# expressions read it as junit, and `html,junit` ran JSON that the parse step
# then refused, publishing zero totals (#1474).
LGTM_CI_REPORTER=$(playwright_effective_reporter "${LGTM_CI_REPORTER=${REPORTER:-}}")

case "$STEP" in
cache-key)
	# Browser cache key and path (#1433): OS, architecture, the installed
	# Playwright version, install mode and browsers. An empty key (version,
	# OS or architecture unknown) makes the action skip the cache.
	: "${LGTM_CI_WORKING_DIRECTORY=${WORKING_DIRECTORY:-.}}"
	: "${LGTM_CI_PLAYWRIGHT_BROWSER=${PLAYWRIGHT_BROWSER:-chromium}}"

	cd "$LGTM_CI_WORKING_DIRECTORY"
	pm_require >/dev/null || exit $?
	mode="$(playwright_install_option BROWSER_INSTALL_MODE full full headless-shell)" || exit 2

	pw_version="$(pm_exec playwright --version 2>/dev/null | awk '{print $NF; exit}' || true)"
	# The key and path, shared with install-playwright-browsers
	# (playwright_step_cache_key, #1800).
	playwright_step_cache_key "$LGTM_CI_PLAYWRIGHT_BROWSER" "$mode" "${pw_version:-}"
	;;

setup)
	: "${LGTM_CI_WORKING_DIRECTORY=${WORKING_DIRECTORY:-.}}"
	: "${LGTM_CI_PLAYWRIGHT_BROWSER=${PLAYWRIGHT_BROWSER:-chromium}}"

	cd "$LGTM_CI_WORKING_DIRECTORY"

	pm_require >/dev/null || exit $?

	log_info "Checking Playwright installation (${PACKAGE_MANAGER})..."

	if ! pm_has @playwright/test; then
		die "@playwright/test is not installed in $(pwd): install @playwright/test as a devDependency and commit the ${PACKAGE_MANAGER} lockfile"
	fi

	# Fail before the install when the package predates the runner image (#1313).
	if playwright_runner_is_ubuntu_2604; then
		pw_version="$(pm_exec playwright --version 2>/dev/null | awk '{print $NF; exit}' || true)"
		check_playwright_runner_support "${pw_version:-unknown}" || exit 1
	fi

	# Install browser binaries; system packages go through the shared apt
	# helper (#1432). Shared with install-playwright-browsers
	# (playwright_step_setup, #1800).
	pm_exec_argv playwright || exit $?
	playwright_step_setup "$LGTM_CI_PLAYWRIGHT_BROWSER" "${PM_EXEC_ARGV[@]}"

	log_success "Playwright setup complete"
	;;

run)
	: "${LGTM_CI_PROJECT=${PROJECT:-}}"
	: "${LGTM_CI_PLAYWRIGHT_BROWSER=${PLAYWRIGHT_BROWSER:-chromium}}"
	: "${LGTM_CI_REPORTER=${REPORTER:-json}}"
	: "${LGTM_CI_SHARD=${SHARD:-}}"
	: "${EXTRA_ARGS:=}"
	: "${LGTM_CI_WORKING_DIRECTORY=${WORKING_DIRECTORY:-.}}"

	# The normalised reporter, for the action's HTML report upload gate.
	set_github_output "reporter" "$LGTM_CI_REPORTER"

	cd "$LGTM_CI_WORKING_DIRECTORY"

	pm_require >/dev/null || exit $?

	# Build playwright command
	PLAYWRIGHT_ARGS=()
	PLAYWRIGHT_ARGS+=("test")

	# Add project if specified
	if [[ -n "$LGTM_CI_PROJECT" ]]; then
		PLAYWRIGHT_ARGS+=("--project=$LGTM_CI_PROJECT")
	fi

	# Add browser filter (only if not using project)
	if [[ -z "$LGTM_CI_PROJECT" ]] && [[ "$LGTM_CI_PLAYWRIGHT_BROWSER" != "all" ]]; then
		PLAYWRIGHT_ARGS+=("--project=$LGTM_CI_PLAYWRIGHT_BROWSER")
	fi

	# Add reporter. *_OUTPUT_FILE outranks *_OUTPUT_NAME in Playwright, so an
	# inherited value would silently redirect the sidecar the parse step reads.
	unset PLAYWRIGHT_JSON_OUTPUT_FILE PLAYWRIGHT_JUNIT_OUTPUT_FILE
	case "$LGTM_CI_REPORTER" in
	json)
		PLAYWRIGHT_ARGS+=("--reporter=json")
		export PLAYWRIGHT_JSON_OUTPUT_NAME="playwright-results.json"
		;;
	html)
		# HTML reporter with JSON sidecar for machine-readable metrics. One
		# combined flag: Playwright keeps only the last --reporter, so two
		# flags silently dropped the HTML report (#804).
		PLAYWRIGHT_ARGS+=("--reporter=html,json")
		export PLAYWRIGHT_JSON_OUTPUT_NAME="playwright-results.json"
		export PLAYWRIGHT_HTML_OUTPUT_DIR="playwright-report"
		# Legacy name of the same setting (Playwright < 1.45 reads only this one).
		export PLAYWRIGHT_HTML_REPORT="playwright-report"
		export PLAYWRIGHT_HTML_OPEN="never"
		;;
	junit)
		PLAYWRIGHT_ARGS+=("--reporter=junit")
		export PLAYWRIGHT_JUNIT_OUTPUT_NAME="playwright-results.xml"
		;;
	*)
		PLAYWRIGHT_ARGS+=("--reporter=json")
		export PLAYWRIGHT_JSON_OUTPUT_NAME="playwright-results.json"
		;;
	esac

	# Add sharding if specified
	if [[ -n "$LGTM_CI_SHARD" ]]; then
		PLAYWRIGHT_ARGS+=("--shard=$LGTM_CI_SHARD")
	fi

	# Add extra args
	if [[ -n "$EXTRA_ARGS" ]]; then
		if [[ "$EXTRA_ARGS" == *--reporter* ]]; then
			# Playwright keeps only the last --reporter flag, so this replaces
			# the reporter input's set (and its report/sidecar outputs).
			github_annotation "::warning title=reporter::extra-args passes --reporter; it overrides reporter=${LGTM_CI_REPORTER} and may drop the ${LGTM_CI_REPORTER} output" >&2
		fi
		read -ra EXTRA_ARRAY <<<"$EXTRA_ARGS"
		PLAYWRIGHT_ARGS+=("${EXTRA_ARRAY[@]}")
	fi

	log_info "Running Playwright with args: ${PLAYWRIGHT_ARGS[*]}"

	exit_code=0
	pm_exec playwright "${PLAYWRIGHT_ARGS[@]}" || exit_code=$?

	case "$LGTM_CI_REPORTER" in
	json)
		if [[ -f "playwright-results.json" ]]; then
			set_github_output "report-path" "playwright-results.json"
		fi
		;;
	html)
		# The HTML report is what reporter=html promises (the action uploads
		# it): its absence fails the run even when every test passed (#804).
		if [[ -d "playwright-report" ]]; then
			set_github_output "report-path" "playwright-report"
		else
			github_annotation "::error title=Playwright HTML report missing::expected playwright-report/ after playwright ${PLAYWRIGHT_ARGS[*]} (exit ${exit_code})" >&2
			if [[ "$exit_code" -eq 0 ]]; then
				exit_code=1
			fi
		fi
		# Also output JSON sidecar path for parsing
		if [[ -f "playwright-results.json" ]]; then
			set_github_output "json-report-path" "playwright-results.json"
		fi
		;;
	junit)
		if [[ -f "playwright-results.xml" ]]; then
			set_github_output "report-path" "playwright-results.xml"
		fi
		;;
	esac

	# Set outputs (after the report checks, which may raise the code)
	set_github_output "exit-code" "$exit_code"

	exit "$exit_code"
	;;

*)
	die_unknown_step "$STEP"
	;;
esac

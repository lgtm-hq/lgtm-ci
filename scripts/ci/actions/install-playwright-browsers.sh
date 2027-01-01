#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Install Playwright browsers and system packages through any launcher (#1800)
#
# The install-playwright-browsers action's steps. The launcher is the command
# that runs the Playwright CLI (`pipenv run playwright`, `uv run playwright`,
# `python -m playwright`, `npx playwright`); it is split on spaces with no
# shell evaluation, and one holding a shell metacharacter, quote, glob, tab or
# newline fails every step before anything runs (playwright_parse_launcher).
# PLAYWRIGHT_BROWSERS_PATH with a control character fails every step before
# the launcher runs (playwright_refuse_control_browsers_path); the rest of the
# environment the launcher reads is the caller's responsibility. The version
# is taken strictly (playwright_launcher_version). The cache key and the
# install are the ones run-playwright uses (lib/testing/playwright_install_step.sh).
#
# Required environment variables:
#   STEP     - Which step to run: cache-key, setup
#   LAUNCHER - The command that runs the Playwright CLI
#
# Optional environment variables:
#   INSTALL_BROWSERS - browser names separated by spaces or newlines, or all
#     (default: chromium). Not BROWSER: programs run that variable as a
#     command (#1624).
#   WORKING_DIRECTORY - Directory to run the launcher in (default: .)
#   CACHE_BROWSERS - true (default) | false (cache-key: false writes an empty
#     key, which skips the cache)
#   BROWSER_INSTALL_MODE - full (default) | headless-shell (cache-key, setup)
#   BROWSER_SYSTEM_DEPS - always (default) | if-missing (setup)
#   BROWSER_CACHE_HIT - true when the browser cache restored its exact key
#   BROWSER_CACHE_PATH - the cache-key step's cache-path (setup)
#   INPUT_INSTALL_BUDGET_SECONDS - overrides PLAYWRIGHT_INSTALL_BUDGET_SECONDS
#   INPUT_APT_CALL_TIMEOUT_SECONDS - overrides LGTM_CI_APT_CALL_TIMEOUT_SECONDS
#   INPUT_APT_TOTAL_TIMEOUT_SECONDS - overrides LGTM_CI_APT_TOTAL_TIMEOUT_SECONDS
#
# Outputs: cache-key, cache-path (cache-key step); browsers-ready and
# deps-fell-back (setup step: 0 when the Linux system packages went through
# the shared apt helper, 1 or 2 after a fallback, empty when no system
# package step ran).

set -euo pipefail

# shellcheck source=../lib/annotation.sh
source "$(dirname "${BASH_SOURCE[0]}")/../lib/annotation.sh"

: "${STEP:?STEP is required}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE:-$0}")" && pwd)"
# shellcheck source=../lib/actions.sh
source "$SCRIPT_DIR/../lib/actions.sh"
# shellcheck source=../lib/testing/playwright_install_step.sh
source "$SCRIPT_DIR/../lib/testing/playwright_install_step.sh"

: "${LGTM_CI_WORKING_DIRECTORY=${WORKING_DIRECTORY:-.}}"
browsers="${INSTALL_BROWSERS:-chromium}"

# Check the length and decimal spelling before any arithmetic. Never echo
# untrusted timeout text in a workflow command.
validate_seconds() {
	local LC_ALL=C name="$1" value="$2" low="$3" high="$4"
	if [[ ${#value} -gt ${#high} || ! "$value" =~ ^[1-9][0-9]*$ ]] ||
		((value < low || value > high)); then
		github_annotation "::error::${name} must be a positive integer from ${low} to ${high} without leading zeros" >&2
		return 2
	fi
}

# Keep the action inputs separate from the caller's environment until here.
# Check before either step can run the launcher. Compare the configured
# apt limits before the runner cuts the total to the remaining install time.
configure_timeouts() {
	if [[ -n "${INPUT_INSTALL_BUDGET_SECONDS:-}" ]]; then
		export PLAYWRIGHT_INSTALL_BUDGET_SECONDS="$INPUT_INSTALL_BUDGET_SECONDS"
	fi
	if [[ -n "${INPUT_APT_CALL_TIMEOUT_SECONDS:-}" ]]; then
		export LGTM_CI_APT_CALL_TIMEOUT_SECONDS="$INPUT_APT_CALL_TIMEOUT_SECONDS"
	fi
	if [[ -n "${INPUT_APT_TOTAL_TIMEOUT_SECONDS:-}" ]]; then
		export LGTM_CI_APT_TOTAL_TIMEOUT_SECONDS="$INPUT_APT_TOTAL_TIMEOUT_SECONDS"
	fi

	# The longest GitHub Actions step is 360 minutes (21600 seconds).
	local budget="${PLAYWRIGHT_INSTALL_BUDGET_SECONDS:-$PLAYWRIGHT_INSTALL_BUDGET_DEFAULT}"
	local call="${LGTM_CI_APT_CALL_TIMEOUT_SECONDS:-100}"
	local total="${LGTM_CI_APT_TOTAL_TIMEOUT_SECONDS:-$PLAYWRIGHT_APT_TIMEOUT_DEFAULT}"
	validate_seconds "install-budget-seconds / PLAYWRIGHT_INSTALL_BUDGET_SECONDS" "$budget" 1 21600 || return 2
	validate_seconds "apt-call-timeout-seconds / LGTM_CI_APT_CALL_TIMEOUT_SECONDS" "$call" 1 3600 || return 2
	validate_seconds "apt-total-timeout-seconds / LGTM_CI_APT_TOTAL_TIMEOUT_SECONDS" "$total" 30 3600 || return 2
	if ((call > total)); then
		github_annotation "::error::apt-call-timeout-seconds must not exceed apt-total-timeout-seconds (effective limits: ${call}s and ${total}s)" >&2
		return 2
	fi
}

# Validate before anything runs, in every step.
configure_timeouts
playwright_parse_launcher "${LAUNCHER:-}" || exit 2
launcher=("${PLAYWRIGHT_LAUNCHER_ARGV[@]}")
# Spaces, tabs and newlines all separate names, so a YAML block scalar lists
# one browser per line; every name is checked (#1800).
names=()
read -r -d '' -a names <<<"$browsers" || true
if [[ ${#names[@]} -eq 0 ]]; then
	names=(chromium)
fi
for name in "${names[@]}"; do
	if [[ ! "$name" =~ ^[A-Za-z0-9][A-Za-z0-9._-]*$ ]]; then
		github_annotation "::error title=Playwright browsers::browsers must be browser names separated by spaces or newlines, or all (got $(printf '%q' "$name"))" >&2
		exit 2
	fi
done
browsers="${names[*]}"

if ! cd -- "$LGTM_CI_WORKING_DIRECTORY" 2>/dev/null; then
	github_annotation "::error title=Playwright working directory::cannot enter the working directory $(printf '%q' "$LGTM_CI_WORKING_DIRECTORY")" >&2
	exit 2
fi
# Before the launcher runs, with the cache on or off (#1800).
playwright_refuse_control_browsers_path || exit 2

case "$STEP" in
cache-key)
	cache_browsers="$(playwright_install_option CACHE_BROWSERS true true false)" || exit 2
	if [[ "$cache_browsers" != "true" ]]; then
		set_github_output "cache-key" ""
		set_github_output "cache-path" ""
		log_info "cache-browsers is false; the browser cache is skipped"
		exit 0
	fi
	mode="$(playwright_install_option BROWSER_INSTALL_MODE full full headless-shell)" || exit 2
	if ! pw_version="$(playwright_launcher_version "${launcher[@]}")"; then
		# The setup step fails on this with an ::error::; here the cache is
		# only skipped, as for any unknown version.
		playwright_log WARN "'${launcher[*]} --version' failed or was not found; the browser cache is skipped"
		pw_version=""
	fi
	playwright_step_cache_key "$browsers" "$mode" "$pw_version"
	;;

setup)
	# Set only by the system package step of this install.
	unset PLAYWRIGHT_DEPS_FELL_BACK
	# A launcher whose --version fails stops the install with an ::error::
	# on every runner (run-playwright only reads the version on Ubuntu 26.04).
	if ! pw_version="$(playwright_launcher_version "${launcher[@]}")"; then
		playwright_launcher_failed "${launcher[@]}"
		exit 1
	fi
	# Fail before the install when Playwright predates the runner image (#1313).
	if playwright_runner_is_ubuntu_2604; then
		check_playwright_runner_support "${pw_version:-unknown}" || exit 1
	fi
	log_info "Installing Playwright browsers through: ${launcher[*]}"
	playwright_step_setup "$browsers" "${launcher[@]}"
	set_github_output "deps-fell-back" "${PLAYWRIGHT_DEPS_FELL_BACK-}"
	log_success "Playwright browsers installed"
	;;

*)
	die_unknown_step "$STEP"
	;;
esac

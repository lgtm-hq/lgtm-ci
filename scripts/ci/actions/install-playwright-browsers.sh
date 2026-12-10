#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Install Playwright browsers and system packages through any launcher (#1800)
#
# The install-playwright-browsers action's steps. The launcher is the command
# that runs the Playwright CLI (`pipenv run playwright`, `uv run playwright`,
# `python -m playwright`, `npx playwright`); it is split on spaces with no
# shell evaluation, and one holding a shell metacharacter, quote, glob, tab or
# newline fails every step before anything runs (playwright_parse_launcher).
# The cache key and the install are the ones run-playwright uses
# (lib/testing/playwright_install_step.sh).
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
#   PLAYWRIGHT_INSTALL_BUDGET_SECONDS - the install budget
#     (playwright_install_browsers)
#
# Outputs: cache-key, cache-path (cache-key step); browsers-ready and
# deps-fell-back (setup step: 0 when the Linux system packages went through
# the shared apt helper, 1 or 2 after a fallback, empty when no system
# package step ran).

set -euo pipefail

: "${STEP:?STEP is required}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE:-$0}")" && pwd)"
# shellcheck source=../lib/actions.sh
source "$SCRIPT_DIR/../lib/actions.sh"
# shellcheck source=../lib/testing/playwright_install_step.sh
source "$SCRIPT_DIR/../lib/testing/playwright_install_step.sh"

: "${WORKING_DIRECTORY:=.}"
browsers="${INSTALL_BROWSERS:-chromium}"

# Validate before anything runs, in every step.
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
		echo "::error title=Playwright browsers::browsers must be browser names separated by spaces or newlines, or all (got $(printf '%q' "$name"))" >&2
		exit 2
	fi
done
browsers="${names[*]}"

if ! cd -- "$WORKING_DIRECTORY" 2>/dev/null; then
	echo "::error title=Playwright working directory::cannot enter the working directory $(printf '%q' "$WORKING_DIRECTORY")" >&2
	exit 2
fi

case "$STEP" in
cache-key)
	cache_browsers="$(playwright_install_option CACHE_BROWSERS true true false)" || exit 2
	if [[ "$cache_browsers" != "true" ]]; then
		set_github_output "cache-key" ""
		set_github_output "cache-path" ""
		log_info "cache-browsers is false; the browser cache is skipped"
		exit 0
	fi
	playwright_step_cache_key "$browsers" "${launcher[@]}"
	;;

setup)
	# Set only by the system package step of this install.
	unset PLAYWRIGHT_DEPS_FELL_BACK
	# A launcher whose --version fails stops the install with an ::error::
	# on every runner, not only on Ubuntu 26.04 (run-playwright warns there).
	# A browser directory with a control character fails before the launcher
	# runs (playwright_refuse_control_browsers_path), with or without the cache.
	PLAYWRIGHT_VERSION_CHECK=always
	log_info "Installing Playwright browsers through: ${launcher[*]}"
	playwright_step_setup "$browsers" "${launcher[@]}"
	set_github_output "deps-fell-back" "${PLAYWRIGHT_DEPS_FELL_BACK-}"
	log_success "Playwright browsers installed"
	;;

*)
	die_unknown_step "$STEP"
	;;
esac

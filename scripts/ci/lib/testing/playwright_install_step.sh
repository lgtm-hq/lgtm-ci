#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Playwright browser cache-key and install steps shared by the actions (#1800)
#
# run-playwright (the Playwright CLI through a Node package manager) and
# install-playwright-browsers (the CLI through any launcher, such as
# `pipenv run playwright`) share one cache key and one install path:
# playwright_browsers.py makes the cache key, playwright_install_browsers
# installs (#1432, #1433, #1659). Each caller resolves the Playwright version
# itself: run-playwright as it always has, install-playwright-browsers
# strictly (playwright_launcher_version), and runs the Ubuntu 26.04 check.
#
# Usage:
#   source "$(dirname "${BASH_SOURCE:-$0}")/playwright_install_step.sh"
#   playwright_parse_launcher "$LAUNCHER" && launcher=("${PLAYWRIGHT_LAUNCHER_ARGV[@]}")
#   playwright_step_cache_key <browsers|all> <mode> <version>
#   playwright_step_setup <browsers|all> <launcher...>
#
# The step functions write GitHub outputs (cache-key and cache-path;
# browsers-ready); playwright_step_setup reads the variables
# playwright_install_browsers reads (BROWSER_INSTALL_MODE,
# BROWSER_SYSTEM_DEPS, BROWSER_CACHE_HIT, BROWSER_CACHE_PATH,
# PLAYWRIGHT_INSTALL_BUDGET_SECONDS).

# Prevent multiple sourcing
[[ -n "${_LGTM_CI_PLAYWRIGHT_INSTALL_STEP_LOADED:-}" ]] && return 0
readonly _LGTM_CI_PLAYWRIGHT_INSTALL_STEP_LOADED=1

# shellcheck source=../annotation.sh
source "$(dirname "${BASH_SOURCE[0]}")/../annotation.sh"

_PLAYWRIGHT_INSTALL_STEP_LIB_DIR="$(cd "$(dirname "${BASH_SOURCE:-$0}")" && pwd)"
if ! declare -F set_github_output >/dev/null 2>&1; then
	# shellcheck source=../actions.sh
	source "$_PLAYWRIGHT_INSTALL_STEP_LIB_DIR/../actions.sh"
fi
# shellcheck source=playwright_runner.sh
source "$_PLAYWRIGHT_INSTALL_STEP_LIB_DIR/playwright_runner.sh"

# The only characters a launcher may contain: letters, digits, the space that
# separates its words, and the punctuation of paths, module names and
# options. Everything a shell would read specially is outside it: ; | & $ `
# < > ( ) { } [ ] * ? ! ~ # \ ' " and every tab, newline or other control
# character.
_PLAYWRIGHT_LAUNCHER_ALLOWED='A-Za-z0-9 _./:=@+,%-'

# Split launcher $1 into PLAYWRIGHT_LAUNCHER_ARGV on spaces, with no shell
# evaluation: no expansion, quoting, globbing or command substitution. A
# launcher that is empty, or that holds any character outside
# _PLAYWRIGHT_LAUNCHER_ALLOWED, fails with one ::error:: naming the
# characters, before anything runs (#1800).
# Usage: playwright_parse_launcher <launcher>
playwright_parse_launcher() {
	local launcher="${1-}" refused
	PLAYWRIGHT_LAUNCHER_ARGV=()
	refused="${launcher//[$_PLAYWRIGHT_LAUNCHER_ALLOWED]/}"
	if [[ -n "$refused" ]]; then
		# printf %q shows a newline or other control character visibly.
		github_annotation "::error title=Playwright launcher::launcher must be a plain command and its arguments separated by spaces; shell metacharacters, quotes, globs, tabs and newlines are refused (got $(printf '%q' "$refused"))" >&2
		return 2
	fi
	local IFS=' '
	read -ra PLAYWRIGHT_LAUNCHER_ARGV <<<"$launcher"
	if [[ ${#PLAYWRIGHT_LAUNCHER_ARGV[@]} -eq 0 ]]; then
		printf '%s\n' "::error title=Playwright launcher::launcher is required: the command that runs the Playwright CLI, such as 'pipenv run playwright' or 'npx playwright'" >&2
		return 2
	fi
}

# The version forms playwright_launcher_version takes: `Version X.Y.Z`, which
# the Node and the Python package print alike, or a bare X.Y.Z, with an
# optional prerelease suffix (EXACT_VERSION in playwright_browsers.py).
_PLAYWRIGHT_VERSION_RE='[0-9]+\.[0-9]+\.[0-9]+(-[0-9A-Za-z.-]+)?'

# Print the Playwright version <launcher...> --version reports: X.Y.Z from the
# first line that reads `Version X.Y.Z`, else from the first line that is a
# bare X.Y.Z, so a banner a wrapper prints first does not displace it (#1800).
# Prints nothing when no line has that form. Returns 1, printing nothing, when
# the launcher exits non-zero or is missing: its output is not trusted then.
# Usage: playwright_launcher_version <launcher...>
playwright_launcher_version() {
	local output line bare=""
	output="$("$@" --version 2>/dev/null)" || return 1
	while IFS= read -r line || [[ -n "$line" ]]; do
		line="${line%$'\r'}"
		line="${line#"${line%%[![:space:]]*}"}"
		line="${line%"${line##*[![:space:]]}"}"
		if [[ "$line" =~ ^Version[[:space:]]+($_PLAYWRIGHT_VERSION_RE)$ ]]; then
			printf '%s' "${BASH_REMATCH[1]}"
			return 0
		fi
		if [[ -z "$bare" && "$line" =~ ^($_PLAYWRIGHT_VERSION_RE)$ ]]; then
			bare="${BASH_REMATCH[1]}"
		fi
	done <<<"$output"
	printf '%s' "$bare"
}

# Print the ::error:: for a launcher whose --version exits non-zero. The
# launcher words are already validated (playwright_parse_launcher) or come from
# the package manager, so they print as they are, with printf (#1800).
# Usage: playwright_launcher_failed <launcher...>
playwright_launcher_failed() {
	github_annotation "::error title=Playwright launcher::'$* --version' failed or was not found: install Playwright (the playwright PyPI package or @playwright/test) before this step, and check that the launcher runs in the working directory" >&2
}

# The cache-key step: write the cache-key and cache-path outputs for
# <browsers>, install mode <mode> (BROWSER_INSTALL_MODE, validated by the
# caller with playwright_install_option) and Playwright version <version>
# (#1433). The caller resolves the version: run-playwright as it always has,
# install-playwright-browsers strictly (playwright_launcher_version). The key
# carries the OS and its release, the architecture, the version, the mode and
# the browsers. Fail safe: an unknown version, OS or architecture, or no
# Python, leaves both empty, so the action skips the cache and the step
# succeeds. The path is resolved here, in the install's working directory, as
# Playwright resolves a relative PLAYWRIGHT_BROWSERS_PATH.
# Usage: playwright_step_cache_key <browsers|all> <mode> <version>
playwright_step_cache_key() {
	local browsers="$1" mode="$2" pw_version="${3-}" cache_key cache_path
	cache_key="$(playwright_browsers_py cache-key --version "$pw_version" \
		--browsers "$browsers" --mode "$mode")" || cache_key=""
	cache_path="$(playwright_browsers_py cache-path)" || cache_path=""
	if [[ -z "$cache_path" || -z "$cache_key" ]]; then
		cache_key=""
		cache_path=""
	fi
	set_github_output "cache-key" "$cache_key"
	set_github_output "cache-path" "$cache_path"
	# playwright_log and playwright_shown: the version and path are
	# caller-supplied, so they print on one line with no escape interpretation.
	if [[ -n "$cache_key" ]]; then
		playwright_log INFO "Playwright browser cache key: ${cache_key} (path $(playwright_shown "$cache_path"))"
	else
		playwright_log INFO "No exact Playwright browser cache key (version $(playwright_shown "$pw_version")); the browser cache is skipped"
	fi
}

# Fail with one ::error:: when PLAYWRIGHT_BROWSERS_PATH, the browser directory
# install-playwright-browsers documents and caches, holds a control character
# (#1800): Playwright prints that path in its own log lines, so a newline in it
# would start a line the runner reads as a workflow command. Deliberately only
# this variable: the rest of the environment the launcher reads is the
# caller's responsibility. run-playwright does not call this.
# Usage: playwright_refuse_control_browsers_path
playwright_refuse_control_browsers_path() {
	local value="${PLAYWRIGHT_BROWSERS_PATH-}"
	if [[ "$value" == *[[:cntrl:]]* ]]; then
		github_annotation "::error title=Playwright browsers path::PLAYWRIGHT_BROWSERS_PATH $(playwright_shown "$value") holds a control character; set a browser directory without one" >&2
		return 2
	fi
}

# The setup step: install <browsers> through <launcher...> and, on Linux,
# their system packages through the shared apt helper
# (playwright_install_browsers, #1432), then write the browsers-ready output
# (#1659). The caller runs the Ubuntu 26.04 version check (#1313) first.
# Returns the install's exit code.
# Usage: playwright_step_setup <browsers|all> <launcher...>
playwright_step_setup() {
	local browsers="$1" rc
	shift
	log_info "Installing Playwright browsers..."
	# A plain call, so a caller's errexit still stops the install at its first
	# unchecked failure, as before this was shared.
	playwright_install_browsers "$browsers" "$@"
	rc=$?
	((rc == 0)) || return "$rc"
	set_github_output "browsers-ready" "$PLAYWRIGHT_BROWSERS_READY"
}

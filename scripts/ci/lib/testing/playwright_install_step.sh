#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Playwright browser cache-key and install steps shared by the actions (#1800)
#
# run-playwright (the Playwright CLI through a Node package manager) and
# install-playwright-browsers (the CLI through any launcher, such as
# `pipenv run playwright`) call these with the launcher argv, so both take one
# install path: the launcher reports the version, playwright_browsers.py makes
# the cache key, playwright_install_browsers installs (#1432, #1433, #1659).
#
# Usage:
#   source "$(dirname "${BASH_SOURCE:-$0}")/playwright_install_step.sh"
#   playwright_parse_launcher "$LAUNCHER" && launcher=("${PLAYWRIGHT_LAUNCHER_ARGV[@]}")
#   playwright_step_cache_key <browsers|all> <launcher...>
#   playwright_step_setup <browsers|all> <launcher...>
#
# The step functions write GitHub outputs (cache-key and cache-path;
# browsers-ready) and read the variables playwright_install_browsers reads
# (BROWSER_INSTALL_MODE, BROWSER_SYSTEM_DEPS, BROWSER_CACHE_HIT,
# BROWSER_CACHE_PATH, PLAYWRIGHT_INSTALL_BUDGET_SECONDS), and
# PLAYWRIGHT_VERSION_CHECK (playwright_step_setup).

# Prevent multiple sourcing
[[ -n "${_LGTM_CI_PLAYWRIGHT_INSTALL_STEP_LOADED:-}" ]] && return 0
readonly _LGTM_CI_PLAYWRIGHT_INSTALL_STEP_LOADED=1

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
		echo "::error title=Playwright launcher::launcher must be a plain command and its" \
			"arguments separated by spaces; shell metacharacters, quotes, globs, tabs and" \
			"newlines are refused (got $(printf '%q' "$refused"))" >&2
		return 2
	fi
	local IFS=' '
	read -ra PLAYWRIGHT_LAUNCHER_ARGV <<<"$launcher"
	if [[ ${#PLAYWRIGHT_LAUNCHER_ARGV[@]} -eq 0 ]]; then
		echo "::error title=Playwright launcher::launcher is required: the command that runs" \
			"the Playwright CLI, such as 'pipenv run playwright' or 'npx playwright'" >&2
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
# the package manager, so they print as they are.
# Usage: playwright_launcher_failed <launcher...>
playwright_launcher_failed() {
	echo "::error title=Playwright launcher::'$* --version' failed or was not found:" \
		"install Playwright (the playwright PyPI package or @playwright/test) before" \
		"this step, and check that the launcher runs in the working directory" >&2
}

# The cache-key step: write the cache-key and cache-path outputs for
# <browsers> (#1433). The key carries the OS and its release, the
# architecture, the version the launcher reports, BROWSER_INSTALL_MODE and the
# browsers. Fail safe: an unknown version, OS or architecture, or no Python,
# leaves both empty, so the action skips the cache and the step succeeds. The
# path is resolved here, in the install's working directory, as Playwright
# resolves a relative PLAYWRIGHT_BROWSERS_PATH. Returns 2 on an unknown
# BROWSER_INSTALL_MODE.
# Usage: playwright_step_cache_key <browsers|all> <launcher...>
playwright_step_cache_key() {
	local browsers="$1" mode pw_version cache_key cache_path
	shift
	mode="$(playwright_install_option BROWSER_INSTALL_MODE full full headless-shell)" || return 2
	if ! pw_version="$(playwright_launcher_version "$@")"; then
		# The setup step fails on this with an ::error::; here the cache is
		# only skipped, as for any unknown version.
		log_warn "'$* --version' failed or was not found; the browser cache is skipped"
		pw_version=""
	fi
	cache_key="$(playwright_browsers_py cache-key --version "${pw_version:-}" \
		--browsers "$browsers" --mode "$mode")" || cache_key=""
	cache_path="$(playwright_browsers_py cache-path)" || cache_path=""
	if [[ "$cache_path" == *[[:cntrl:]]* ]]; then
		playwright_log WARN "The browser cache path $(playwright_shown "$cache_path") holds a control character; the browser cache is skipped"
		cache_path=""
	fi
	if [[ -z "$cache_path" || -z "$cache_key" ]]; then
		cache_key=""
		cache_path=""
	fi
	set_github_output "cache-key" "$cache_key"
	set_github_output "cache-path" "$cache_path"
	if [[ -n "$cache_key" ]]; then
		playwright_log INFO "Playwright browser cache key: ${cache_key} (path $(playwright_shown "$cache_path"))"
	else
		log_info "No exact Playwright browser cache key (version '${pw_version:-}'); the browser cache is skipped"
	fi
}

# Fail with one ::error:: when a variable Playwright builds the browser
# directory from holds a control character (#1800): Playwright prints that
# path in its own log lines, so a newline in it would start a line the runner
# reads as a workflow command. The variables are PLAYWRIGHT_BROWSERS_PATH and,
# for a relative one, INIT_CWD and the working directory, else the per-OS
# default's XDG_CACHE_HOME, LOCALAPPDATA and HOME. Such a path is never a
# legitimate browser directory.
# Usage: playwright_refuse_control_browsers_path
playwright_refuse_control_browsers_path() {
	local override="${PLAYWRIGHT_BROWSERS_PATH-}" name names=()
	if [[ -n "$override" ]]; then
		names=(PLAYWRIGHT_BROWSERS_PATH)
		if [[ "$override" != 0 ]] && ! playwright_path_is_absolute "$override"; then
			names+=(INIT_CWD PWD)
		fi
	else
		names=(XDG_CACHE_HOME LOCALAPPDATA HOME)
	fi
	for name in "${names[@]}"; do
		if [[ "${!name-}" == *[[:cntrl:]]* ]]; then
			echo "::error title=Playwright browsers path::${name} $(playwright_shown "${!name}")" \
				"holds a control character; set a browser directory without one" >&2
			return 2
		fi
	done
}

# The setup step: refuse a browser directory with a control character
# (playwright_refuse_control_browsers_path). On every runner when
# PLAYWRIGHT_VERSION_CHECK is always (install-playwright-browsers), fail before
# the install when <launcher> --version exits non-zero (#1800); otherwise
# (run-playwright) such a launcher only leaves the version unknown, which the
# Ubuntu 26.04 check warns about. On Ubuntu 26.04 also fail when the version
# predates the runner image (#1313). Then install the browsers and, on Linux,
# their system packages through the shared apt helper
# (playwright_install_browsers), and write the browsers-ready output (#1659).
# Returns the install's exit code.
# Usage: playwright_step_setup <browsers|all> <launcher...>
playwright_step_setup() {
	local browsers="$1" pw_version rc
	shift
	playwright_refuse_control_browsers_path || return 2
	if [[ "${PLAYWRIGHT_VERSION_CHECK:-}" == always ]] || playwright_runner_is_ubuntu_2604; then
		if ! pw_version="$(playwright_launcher_version "$@")"; then
			if [[ "${PLAYWRIGHT_VERSION_CHECK:-}" == always ]]; then
				playwright_launcher_failed "$@"
				return 1
			fi
			pw_version=""
		fi
	fi
	if playwright_runner_is_ubuntu_2604; then
		check_playwright_runner_support "${pw_version:-unknown}" || return 1
	fi
	log_info "Installing Playwright browsers..."
	# A plain call, so a caller's errexit still stops the install at its first
	# unchecked failure, as before this was shared.
	playwright_install_browsers "$browsers" "$@"
	rc=$?
	((rc == 0)) || return "$rc"
	set_github_output "browsers-ready" "$PLAYWRIGHT_BROWSERS_READY"
}

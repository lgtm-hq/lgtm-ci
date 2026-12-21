#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Setup Node.js environment with bun, or validate and key npm (#1835)
#
# Required environment variables:
#   STEP - Which step to run: validate, node-version, bun-version, bun-cache,
#          npm-cache, or deps (deps is the Bun install; npm installs through
#          setup-package-manager.sh)
#   FROZEN_LOCKFILE - Whether to use --frozen-lockfile (for deps step)
#
# For validate: PACKAGE_MANAGER (bun or npm), OMIT_DEV, IGNORE_SCRIPTS,
#   CACHE_MODE. Any other value exits 2.
# For npm-cache: NODE_VERSION, OMIT_DEV, IGNORE_SCRIPTS, RUNNER_OS,
#   RUNNER_ARCH, RUNNER_TEMP, CACHE_DEPENDENCY_HASH (empty skips the cache).
#   The cache directory is fixed under RUNNER_TEMP, never read from npm
#   config, and the install pins npm to it (NPM_CACHE_DIR). Both spellings
#   of npm's cache variable go to GITHUB_ENV, so a later caller install
#   (install-dependencies: "false") uses the restored directory.
#
# Optional for bun-cache:
#   CACHE_DEPENDENCY_HASH - Runner hashFiles result. Empty means no match.
#   Leave unset when the caller only needs the cache directory.

set -euo pipefail

# shellcheck source=../lib/github/output.sh
source "$(dirname "${BASH_SOURCE[0]}")/../lib/github/output.sh"
# shellcheck source=../lib/node/pm.sh
source "$(dirname "${BASH_SOURCE[0]}")/../lib/node/pm.sh"

: "${STEP:?STEP is required}"

case "$STEP" in
validate)
	case "${PACKAGE_MANAGER:-}" in
	bun | npm) ;;
	*)
		echo "::error title=setup-node::package-manager must be bun or npm, got '${PACKAGE_MANAGER:-}'; it is never inferred" >&2
		exit 2
		;;
	esac
	case "${CACHE_MODE:-}" in
	read-write) ;;
	restore-only | off)
		if [[ "$PACKAGE_MANAGER" != npm ]]; then
			echo "::error title=setup-node::cache-mode ${CACHE_MODE} needs package-manager npm; use cache: false for bun" >&2
			exit 2
		fi
		;;
	*)
		echo "::error title=setup-node::cache-mode must be read-write, restore-only or off" >&2
		exit 2
		;;
	esac
	if ! message=$(pm_install_flags 2>&1); then
		echo "::error title=setup-node::${message}" >&2
		exit 2
	fi
	;;

node-version)
	version=$(node --version | sed 's/^v//')
	set_github_output version "$version"
	echo "Node.js version: $version"
	;;

bun-version)
	version=$(bun --version)
	set_github_output version "$version"
	echo "Bun version: $version"
	;;

bun-cache)
	# bun pm cache requires package.json, use default if not present
	if [[ -f "package.json" ]]; then
		cache_dir=$(bun pm cache)
	else
		cache_dir="${HOME}/.bun/install/cache"
	fi
	set_github_output dir "$cache_dir"
	if [[ ${CACHE_DEPENDENCY_HASH+set} ]]; then
		set_github_output hash "$CACHE_DEPENDENCY_HASH"
		if [[ -z "$CACHE_DEPENDENCY_HASH" ]]; then
			echo "::warning title=setup-node::no bun lockfile matched cache-dependency-path; cache key will not track dependencies"
		fi
	fi
	;;

npm-cache)
	if [[ -z "${CACHE_DEPENDENCY_HASH:-}" ]]; then
		echo "::warning title=setup-node::no package-lock.json or npm-shrinkwrap.json in working-directory; npm cache skipped"
		exit 0
	fi
	# A runner-owned directory, not `npm config get cache`: a project
	# .npmrc with `cache=node_modules` would otherwise make a default-branch
	# save archive node_modules. setup-package-manager.sh pins npm to it.
	cache_dir="${RUNNER_TEMP:?}/lgtm-ci-npm-cache"
	# The install options are part of the key: jobs that differ only in an
	# option never share an entry.
	prefix="npm-v1-${RUNNER_OS:?}-${RUNNER_ARCH:?}-${NODE_VERSION:?}"
	prefix+="-omit-dev-${OMIT_DEV:?}-ignore-scripts-${IGNORE_SCRIPTS:?}-"
	set_github_output path "$cache_dir"
	set_github_output prefix "$prefix"
	set_github_output key "${prefix}${CACHE_DEPENDENCY_HASH}"
	# Later job steps get the directory too. GITHUB_ENV cannot unset an
	# inherited NPM_CONFIG_CACHE, so both spellings carry the same value.
	set_github_env npm_config_cache "$cache_dir"
	set_github_env NPM_CONFIG_CACHE "$cache_dir"
	;;

deps)
	: "${FROZEN_LOCKFILE:=true}"
	has_lockfile=false
	if [[ -f bun.lock || -f bun.lockb ]]; then
		has_lockfile=true
	fi
	if [[ "$has_lockfile" == true || -f package.json ]]; then
		echo "Installing dependencies with bun..."
		if [[ "$FROZEN_LOCKFILE" == "true" && "$has_lockfile" == true ]]; then
			bun install --frozen-lockfile
		else
			bun install
		fi
	else
		echo "No package.json found, skipping install"
	fi
	;;

*)
	echo "Unknown step: $STEP"
	exit 1
	;;
esac

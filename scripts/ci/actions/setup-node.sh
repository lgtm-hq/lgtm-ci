#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Setup Node.js environment with bun, or validate and key npm and pnpm (#1835, #1982)
#
# Required environment variables:
#   STEP - Which step to run: validate, node-version, bun-version, bun-cache,
#          npm-cache, pnpm-cache, pnpm-prune, or deps (deps is the Bun
#          install; npm and pnpm install through setup-package-manager.sh)
#   FROZEN_LOCKFILE - Whether to use --frozen-lockfile (for deps step)
#
# For validate: PACKAGE_MANAGER (bun, npm or pnpm), OMIT_DEV, IGNORE_SCRIPTS,
#   CACHE_MODE. Any other value exits 2. With pnpm, WORKING_DIRECTORY's
#   package.json must name an exact version in `packageManager`
#   (pnpm@<SemVer>, optionally +sha256.<64 hex>/+sha512.<128 hex>), which
#   pnpm/action-setup reads, and any devEngines.packageManager must agree.
# For pnpm-version (after pnpm/action-setup): WORKING_DIRECTORY. Exits 2
#   unless `pnpm --version` there is the declared version; sets the output
#   version to it.
# For pnpm-cache: as npm-cache, with CACHE_DEPENDENCY_HASH the hash of
#   pnpm-lock.yaml and PNPM_VERSION the version pnpm-version verified, which
#   goes into the key and restore prefix, ended by "_", so a store written
#   by one pnpm is never restored for another. The store is fixed under RUNNER_TEMP and the
#   install pins pnpm to it (PNPM_STORE_DIR); store-dir goes to GITHUB_ENV
#   for later caller installs. For pnpm-prune: PNPM_STORE_DIR.
# For cache-check (right after the restore, and just before the save):
#   CACHE_DIR, RUNNER_TEMP.
#   npm-cache, pnpm-cache, pnpm-prune and cache-check exit 2 when the cache
#   directory is a symlink, not a real directory directly inside RUNNER_TEMP,
#   has a control character in its path, or holds any symlink at all
#   (pm_check_cache_dir). pnpm-prune first removes pnpm's project registry,
#   the store's only links, so the saved store holds none
#   (pm_drop_pnpm_registry).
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
	bun | npm | pnpm) ;;
	*)
		echo "::error title=setup-node::package-manager must be bun, npm or pnpm, got '${PACKAGE_MANAGER:-}'; it is never inferred" >&2
		exit 2
		;;
	esac
	case "${CACHE_MODE:-}" in
	read-write) ;;
	restore-only | off)
		if [[ "$PACKAGE_MANAGER" == bun ]]; then
			echo "::error title=setup-node::cache-mode ${CACHE_MODE} needs package-manager npm or pnpm; use cache: false for bun" >&2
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
	if [[ "$PACKAGE_MANAGER" == pnpm ]] &&
		! message=$(pm_pnpm_declared_version "${WORKING_DIRECTORY:-.}" 2>&1 >/dev/null); then
		echo "::error title=setup-node::${message}" >&2
		exit 2
	fi
	;;

pnpm-version)
	# pnpm/action-setup can still pick another version (a devEngines entry
	# added since validation, say), so check the pnpm the install will run.
	if ! message=$(pm_pnpm_verify_version "${WORKING_DIRECTORY:-.}" 2>&1 >/dev/null); then
		echo "::error title=setup-node::${message}" >&2
		exit 2
	fi
	# The pnpm on PATH reported exactly this version; the cache key uses it.
	version=$(pm_pnpm_declared_version "${WORKING_DIRECTORY:-.}")
	set_github_output version "$version"
	echo "pnpm version: ${version}, as packageManager declares"
	;;

cache-check)
	if ! message=$(pm_check_cache_dir "${CACHE_DIR:?CACHE_DIR is required}" 2>&1); then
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

npm-cache | pnpm-cache)
	manager="${STEP%-cache}"
	if [[ -z "${CACHE_DEPENDENCY_HASH:-}" ]]; then
		lockfiles="package-lock.json or npm-shrinkwrap.json"
		[[ "$manager" == pnpm ]] && lockfiles="pnpm-lock.yaml"
		echo "::warning title=setup-node::no ${lockfiles} in working-directory; ${manager} cache skipped"
		exit 0
	fi
	# A runner-owned directory, not `npm config get cache` or `pnpm store
	# path`: a project .npmrc with `cache=node_modules` or `store-dir=...`
	# would otherwise make a default-branch save archive the installed tree.
	# setup-package-manager.sh pins the manager to it.
	cache_dir="${RUNNER_TEMP:?}/lgtm-ci-npm-cache"
	[[ "$manager" == pnpm ]] && cache_dir="${RUNNER_TEMP}/lgtm-ci-pnpm-store"
	# Before the restore extracts into it: a planted symlink would send the
	# restore, the install and a later save elsewhere. The install, prune and
	# save steps check it again.
	if ! message=$(pm_check_cache_dir "$cache_dir" 2>&1); then
		echo "::error title=setup-node::${message}" >&2
		exit 2
	fi
	# The install options are part of the key: jobs that differ only in an
	# option never share an entry. So is the exact pnpm version, in the
	# restore prefix too, ended by "_", which no SemVer version contains: a
	# store one pnpm wrote is never restored for another, and 9.1.0 is never
	# a prefix of 9.1.0-rc.1 or 9.1.00.
	prefix="${manager}-v1-"
	if [[ "$manager" == pnpm ]]; then
		if [[ ! "${PNPM_VERSION:-}" =~ ^${_PM_SEMVER}$ ]]; then
			echo "::error title=setup-node::the pnpm cache key needs the verified pnpm version (PNPM_VERSION, an exact SemVer version), got '${PNPM_VERSION//[$'\r\n']/ }'" >&2
			exit 2
		fi
		prefix+="${PNPM_VERSION}_"
	fi
	prefix+="${RUNNER_OS:?}-${RUNNER_ARCH:?}-${NODE_VERSION:?}"
	prefix+="-omit-dev-${OMIT_DEV:?}-ignore-scripts-${IGNORE_SCRIPTS:?}-"
	set_github_output path "$cache_dir"
	set_github_output prefix "$prefix"
	set_github_output key "${prefix}${CACHE_DEPENDENCY_HASH}"
	# Later job steps get the directory too. GITHUB_ENV cannot unset an
	# inherited variable, so every spelling carries the same value.
	if [[ "$manager" == npm ]]; then
		set_github_env npm_config_cache "$cache_dir"
		set_github_env NPM_CONFIG_CACHE "$cache_dir"
	else
		set_github_env npm_config_store_dir "$cache_dir"
		set_github_env pnpm_config_store_dir "$cache_dir"
	fi
	;;

pnpm-prune)
	# Drop packages no project references any more, so a saved store does
	# not grow with every lockfile change. The install has just written the
	# project registry, the store's only symlinks, which the prune reads;
	# then the registry goes, so the saved store holds no symlink at all. A
	# failed prune only skips pruning; a store that is no longer the
	# runner-owned directory, or holds any other symlink, fails the step.
	if ! message=$(_pm_check_cache_root "${PNPM_STORE_DIR:?}" 2>&1); then
		echo "::error title=setup-node::${message}" >&2
		exit 2
	fi
	if ! pnpm store prune --store-dir "$PNPM_STORE_DIR"; then
		echo "::warning title=setup-node::pnpm store prune failed; saving the store unpruned"
	fi
	if ! message=$(pm_drop_pnpm_registry "$PNPM_STORE_DIR" 2>&1); then
		echo "::error title=setup-node::${message}" >&2
		exit 2
	fi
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

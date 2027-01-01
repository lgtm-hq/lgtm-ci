#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Install JavaScript dependencies for reusable workflows.
#
# Optional named options (npm and pnpm, "true" or "false", default false):
#   OMIT_DEV       - add --omit=dev (npm) or --prod (pnpm)
#   IGNORE_SCRIPTS - add --ignore-scripts
#
# Optional (pnpm only):
#   PNPM_STORE_DIR - pin pnpm's store to this directory with --store-dir,
#                    which outranks a project .npmrc `store-dir`, so the
#                    directory setup-node restores and saves is the store
#
# Optional (npm only):
#   NPM_CACHE_DIR  - pin npm's download cache to this directory, overriding
#                    any `cache=` in the project's .npmrc and an inherited
#                    NPM_CONFIG_CACHE, so the directory setup-node restores
#                    and saves is the one npm writes to
#
# Either directory must be the runner-owned one setup-node.sh made under
# RUNNER_TEMP: a symlink at it, or any symlink or special file at any depth
# inside it, exits 2 before the manager runs, so the install never writes
# through a planted or restored link (pm_check_cache_dir). After every pnpm
# install, whatever the event or cache hit, the project registry it wrote
# (v<digits>/projects/<name>, the store's only links) is removed and the
# store checked again, so the next setup in the job and a later save find
# no link (pm_drop_pnpm_registry).

set -euo pipefail

# shellcheck source=../lib/node/pm.sh
source "$(dirname "${BASH_SOURCE[0]}")/../lib/node/pm.sh"

: "${PACKAGE_MANAGER:=npm}"
: "${WORKING_DIRECTORY:=.}"
: "${FROZEN_LOCKFILE:=true}"

if [[ ! -d "$WORKING_DIRECTORY" ]]; then
	echo "Working directory does not exist: $WORKING_DIRECTORY" >&2
	exit 1
fi

# Each manager reads only its own directory variable.
case "$PACKAGE_MANAGER" in
npm) cache_dir="${LGTM_CI_NPM_CACHE_DIR=${NPM_CACHE_DIR:-}}" ;;
pnpm) cache_dir="${LGTM_CI_PNPM_STORE_DIR=${PNPM_STORE_DIR:-}}" ;;
*) cache_dir="" ;;
esac
if [[ -n "$cache_dir" ]]; then
	pm_check_cache_dir "$cache_dir" || exit $?
fi

cd "$WORKING_DIRECTORY"

# Validate the named options for every manager before touching the project.
if [[ -n "$PACKAGE_MANAGER" ]]; then
	case "$PACKAGE_MANAGER" in
	bun | npm | pnpm) pm_install_flags || exit $? ;;
	esac
fi

case "$PACKAGE_MANAGER" in
bun)
	if [[ "$FROZEN_LOCKFILE" == "true" && (-f "bun.lock" || -f "bun.lockb") ]]; then
		bun install --frozen-lockfile
	elif [[ "$FROZEN_LOCKFILE" == "true" ]]; then
		echo "FROZEN_LOCKFILE=true requires bun.lock or bun.lockb for bun install" >&2
		exit 1
	elif [[ -f "package.json" ]]; then
		bun install
	else
		echo "No package.json found, skipping bun install"
	fi
	;;
npm)
	# The command line outranks the environment and every .npmrc, so neither
	# a project `cache=` setting nor an inherited NPM_CONFIG_CACHE (the same
	# setting; npm picks one by environment order) can move the cache. Both
	# spellings are aligned too, for anything npm runs in turn.
	if [[ -n "${LGTM_CI_NPM_CACHE_DIR=${NPM_CACHE_DIR:-}}" ]]; then
		unset NPM_CONFIG_CACHE
		export npm_config_cache="$LGTM_CI_NPM_CACHE_DIR"
		PM_INSTALL_FLAGS+=("--cache=$LGTM_CI_NPM_CACHE_DIR")
	fi
	# npm ci accepts either lockfile; npm-shrinkwrap.json wins when both exist.
	if [[ "$FROZEN_LOCKFILE" == "true" && (-f "package-lock.json" || -f "npm-shrinkwrap.json") ]]; then
		npm ci ${PM_INSTALL_FLAGS[@]+"${PM_INSTALL_FLAGS[@]}"}
	elif [[ "$FROZEN_LOCKFILE" == "true" ]]; then
		echo "FROZEN_LOCKFILE=true requires package-lock.json or npm-shrinkwrap.json for npm install" >&2
		exit 1
	elif [[ -f "package.json" ]]; then
		npm install ${PM_INSTALL_FLAGS[@]+"${PM_INSTALL_FLAGS[@]}"}
	else
		echo "No package.json found, skipping npm install"
	fi
	;;
pnpm)
	if [[ -n "${LGTM_CI_PNPM_STORE_DIR=${PNPM_STORE_DIR:-}}" ]]; then
		PM_INSTALL_FLAGS+=("--store-dir=$LGTM_CI_PNPM_STORE_DIR")
	fi
	if [[ "$FROZEN_LOCKFILE" == "true" && -f "pnpm-lock.yaml" ]]; then
		pnpm install --frozen-lockfile ${PM_INSTALL_FLAGS[@]+"${PM_INSTALL_FLAGS[@]}"}
	elif [[ "$FROZEN_LOCKFILE" == "true" ]]; then
		echo "FROZEN_LOCKFILE=true requires pnpm-lock.yaml for pnpm install" >&2
		exit 1
	elif [[ -f "package.json" ]]; then
		pnpm install ${PM_INSTALL_FLAGS[@]+"${PM_INSTALL_FLAGS[@]}"}
	else
		echo "No package.json found, skipping pnpm install"
	fi
	if [[ -n "${LGTM_CI_PNPM_STORE_DIR=${PNPM_STORE_DIR:-}}" ]]; then
		pm_drop_pnpm_registry "$LGTM_CI_PNPM_STORE_DIR" || exit $?
	fi
	;;
"")
	echo "Dependency installation disabled"
	;;
*)
	echo "Unsupported package manager: $PACKAGE_MANAGER" >&2
	exit 1
	;;
esac

#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Setup Node.js environment with bun
#
# Required environment variables:
#   STEP - Which step to run: node-version, bun-version, bun-cache,
#          bun-cache-plan, or deps
#   FROZEN_LOCKFILE - Whether to use --frozen-lockfile (for deps step)
#
# bun-cache-plan (#1778) writes everything a Bun dependency cache step needs,
# so the read-write step (actions/cache) and the restore-only step
# (actions/cache/restore) of the Node test facades read one key and one path
# list instead of two copies of the expressions:
#   dir          - the Bun install cache directory (as bun-cache)
#   key          - bun-<RUNNER_OS>-<NODE_VERSION>-<LOCK_HASH>
#   restore-keys - bun-<RUNNER_OS>-<NODE_VERSION>- and bun-<RUNNER_OS>-, one
#                  per line (read-write only; restore-only uses none)
#   path         - dir and <WORKING_DIRECTORY>/node_modules, one per line
# These are the values the facade's cache step computed in expressions before
# #1778, so read-write restores and saves the same entries as before. It
# needs RUNNER_OS, NODE_VERSION (matrix.node-version), WORKING_DIRECTORY and
# LOCK_HASH (hashFiles of the Bun lock files; empty when there is none).

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=../lib/github/output.sh
source "$SCRIPT_DIR/../lib/github/output.sh"

: "${STEP:?STEP is required}"

# Print Bun's install cache directory.
bun_cache_dir() {
	# bun pm cache requires package.json, use default if not present
	if [[ -f "package.json" ]]; then
		bun pm cache
	else
		printf '%s\n' "${HOME}/.bun/install/cache"
	fi
}

case "$STEP" in
node-version)
	version=$(node --version | sed 's/^v//')
	echo "version=$version" >>"$GITHUB_OUTPUT"
	echo "Node.js version: $version"
	;;

bun-version)
	version=$(bun --version)
	echo "version=$version" >>"$GITHUB_OUTPUT"
	echo "Bun version: $version"
	;;

bun-cache)
	cache_dir="$(bun_cache_dir)"
	echo "dir=$cache_dir" >>"$GITHUB_OUTPUT"
	;;

bun-cache-plan)
	: "${GITHUB_OUTPUT:?GITHUB_OUTPUT is required}"
	: "${RUNNER_OS:?RUNNER_OS is required}"
	: "${NODE_VERSION:?NODE_VERSION is required}"
	: "${WORKING_DIRECTORY:?WORKING_DIRECTORY is required}"
	: "${LOCK_HASH?LOCK_HASH is required (empty when there is no lock file)}"
	cache_dir="$(bun_cache_dir)"
	prefix="bun-${RUNNER_OS}-"
	set_github_output dir "$cache_dir"
	set_github_output key "${prefix}${NODE_VERSION}-${LOCK_HASH}"
	set_github_output_multiline restore-keys "${prefix}${NODE_VERSION}-"$'\n'"${prefix}"
	set_github_output_multiline path "${cache_dir}"$'\n'"${WORKING_DIRECTORY}/node_modules"
	echo "Bun cache key: ${prefix}${NODE_VERSION}-${LOCK_HASH}"
	;;

deps)
	: "${FROZEN_LOCKFILE:=true}"
	if [[ -f "bun.lockb" ]] || [[ -f "package.json" ]]; then
		echo "Installing dependencies with bun..."
		if [[ "$FROZEN_LOCKFILE" == "true" ]] && [[ -f "bun.lockb" ]]; then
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

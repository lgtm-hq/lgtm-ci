#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Setup Node.js environment with bun
#
# Required environment variables:
#   STEP - Which step to run: node-version, bun-version, bun-cache, or deps
#   FROZEN_LOCKFILE - Whether to use --frozen-lockfile (for deps step)
#
# Optional for bun-cache:
#   CACHE_DEPENDENCY_HASH - Runner hashFiles result. Empty means no match.
#   Leave unset when the caller only needs the cache directory.

set -euo pipefail

# shellcheck source=../lib/github/output.sh
source "$(dirname "${BASH_SOURCE[0]}")/../lib/github/output.sh"

: "${STEP:?STEP is required}"

case "$STEP" in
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

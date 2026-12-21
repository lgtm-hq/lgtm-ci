#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Install JavaScript dependencies for reusable workflows.
#
# Optional named options (npm only, "true" or "false", default false):
#   OMIT_DEV       - add --omit=dev
#   IGNORE_SCRIPTS - add --ignore-scripts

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
	if [[ "$FROZEN_LOCKFILE" == "true" && -f "package-lock.json" ]]; then
		npm ci ${PM_INSTALL_FLAGS[@]+"${PM_INSTALL_FLAGS[@]}"}
	elif [[ "$FROZEN_LOCKFILE" == "true" ]]; then
		echo "FROZEN_LOCKFILE=true requires package-lock.json for npm install" >&2
		exit 1
	elif [[ -f "package.json" ]]; then
		npm install ${PM_INSTALL_FLAGS[@]+"${PM_INSTALL_FLAGS[@]}"}
	else
		echo "No package.json found, skipping npm install"
	fi
	;;
pnpm)
	if [[ "$FROZEN_LOCKFILE" == "true" && -f "pnpm-lock.yaml" ]]; then
		pnpm install --frozen-lockfile
	elif [[ "$FROZEN_LOCKFILE" == "true" ]]; then
		echo "FROZEN_LOCKFILE=true requires pnpm-lock.yaml for pnpm install" >&2
		exit 1
	elif [[ -f "package.json" ]]; then
		pnpm install
	else
		echo "No package.json found, skipping pnpm install"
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

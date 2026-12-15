#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Reject unknown Node test cache modes in prepare, before tool setup.

set -euo pipefail

case "${CACHE_MODE:-}" in
read-write | restore-only | off) ;;
*)
	echo "::error::cache-mode must be read-write, restore-only or off" >&2
	exit 1
	;;
esac

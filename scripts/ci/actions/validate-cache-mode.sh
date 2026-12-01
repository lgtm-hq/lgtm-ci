#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Validate the cache-mode input of the Node test facades (#1778)
#
# Runs in the prepare job of reusable-test-node.yml (and its generated
# variants), which every test job needs, so an unknown value fails before any
# cache step reads it. The test job's cache steps compare the input with the
# exact literals below; without this check a misspelt value would match none
# of them and run with no cache at all, silently.
#
#   read-write    restore (with the restore-keys fallback) and save, as before
#                 #1778; the default
#   restore-only  restore by the exact key only, never save
#   off           no restore and no save
#
# Environment variables:
#   CACHE_MODE - inputs.cache-mode
#
# Exit: 0 when the value is accepted; 1 with a ::error otherwise.

set -euo pipefail

case "${CACHE_MODE:-}" in
read-write | restore-only | off)
	echo "cache-mode: ${CACHE_MODE}"
	;;
*)
	# The value is not echoed: a newline in it could start a workflow command.
	echo "::error title=cache-mode refused::cache-mode must be read-write, restore-only or off" >&2
	exit 1
	;;
esac

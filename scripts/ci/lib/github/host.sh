#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Send gh to the server this run is on (#2123)
#
# Usage:
#   source "${SCRIPT_DIR}/../lib/github/host.sh"
#
# gh asks api.github.com unless GH_HOST says otherwise, also on a runner of an
# Enterprise Cloud tenant with a host of its own (<name>.ghe.com). The runner knows
# its server; nothing of a caller is read.

if [[ "${GITHUB_SERVER_URL:-}" =~ ^https://([A-Za-z0-9.-]+)/?$ ]]; then
	export GH_HOST="${BASH_REMATCH[1]}"
	# gh takes GH_TOKEN for github.com and *.ghe.com alone.
	if [[ "$GH_HOST" != github.com && "$GH_HOST" != *.ghe.com ]]; then
		export GH_ENTERPRISE_TOKEN="${GH_ENTERPRISE_TOKEN:-${GH_TOKEN:-}}"
	fi
fi

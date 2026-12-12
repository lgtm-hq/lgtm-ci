#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Find the commitlint configuration of a checkout (#1797)
#
# Sourced by scripts/ci/actions/validate-squash-message.sh. The Python twin is
# has_commitlint_config in scripts/ci/lib/squash_gate.py, which the compose step
# uses to skip before it reads anything; tests/python/test_squash_gate.py runs both
# over the same layouts so they cannot drift apart.

# True when package.json has a top-level "commitlint" key. A dependency that is named
# commitlint is not one. An unreadable file counts as a yes, so commitlint decides.
package_json_has_commitlint() {
	local file="$1"
	if command -v python3 >/dev/null 2>&1; then
		python3 -I -c 'import json, sys
try:
    with open(sys.argv[1], encoding="utf-8") as handle:
        data = json.load(handle)
except (OSError, ValueError):
    sys.exit(0)
sys.exit(0 if not isinstance(data, dict) or "commitlint" in data else 1)' "$file"
		return
	fi
	grep -Eq '^[[:space:]]{0,2}"commitlint"[[:space:]]*:' "$file"
}

# True when the checkout has a commitlint configuration anywhere commitlint looks:
# commitlint.config.*, .commitlintrc*, or a "commitlint" key in package.json or
# package.yaml. The patterns are broader than lintro's native-config list so a new
# file extension is never skipped by mistake; commitlint's own exit 9 stays the last
# word.
has_commitlint_config() {
	local root="$1" file
	for file in "$root"/commitlint.config.* "$root"/.commitlintrc*; do
		[[ -e "$file" ]] && return 0
	done
	if [[ -f "$root/package.json" ]] && package_json_has_commitlint "$root/package.json"; then
		return 0
	fi
	if [[ -f "$root/package.yaml" ]] && grep -Eq '^commitlint[[:space:]]*:' "$root/package.yaml"; then
		return 0
	fi
	return 1
}

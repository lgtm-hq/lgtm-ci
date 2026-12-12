#!/usr/bin/env bash
# Apply caller build-env lines to GITHUB_ENV without heredoc injection.
# SPDX-License-Identifier: MIT
set -euo pipefail

# shellcheck source=../lib/annotation.sh
source "$(dirname "${BASH_SOURCE[0]}")/../lib/annotation.sh"

: "${BUILD_ENV:=}"
: "${GITHUB_ENV:?GITHUB_ENV is required}"

while IFS= read -r line || [[ -n "$line" ]]; do
	line="${line#"${line%%[![:space:]]*}"}"
	line="${line%"${line##*[![:space:]]}"}"
	[[ -z "$line" || "$line" =~ ^# ]] && continue
	if [[ ! "$line" =~ ^[A-Za-z_][A-Za-z0-9_]*= ]]; then
		github_annotation "::error::Invalid build-env line rejected: ${line%%=*}" >&2
		exit 1
	fi
	printf '%s\n' "$line" >>"$GITHUB_ENV"
done <<<"$BUILD_ENV"

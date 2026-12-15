#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Exercise every port comparison channel with deterministic local inputs.
set -euo pipefail
[[ -z "${GH_TOKEN+x}${GITHUB_TOKEN+x}" ]] || exit 9

printf '%s %s\n' "$(cat message.txt)" "$1"
printf '%s\n' "$PWD" >&2
printf '%s\n' "$LABEL" >>message.txt
printf 'result=%s\n' "$LABEL" >>"$GITHUB_OUTPUT"
printf '%s\n' "$1" >>"$GITHUB_STEP_SUMMARY"
gh api "$1"
curl -K - <<<"$LABEL"

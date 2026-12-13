#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Remove the temporary lgtm-ci tooling checkout before PR creation.

set -euo pipefail

# shellcheck source=../lib/annotation.sh
source "$(dirname "${BASH_SOURCE[0]}")/../lib/annotation.sh"

: "${GITHUB_WORKSPACE:?GITHUB_WORKSPACE is required}"

if [[ ! -d "$GITHUB_WORKSPACE" ]]; then
	github_annotation "::error::GITHUB_WORKSPACE does not exist: $GITHUB_WORKSPACE" >&2
	exit 1
fi

rm -rf -- "$GITHUB_WORKSPACE/.lgtm-ci-tooling"
printf 'Removed temporary lgtm-ci tooling checkout\n'

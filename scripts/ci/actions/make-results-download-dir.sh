#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Create an empty results.v1 download directory for the test summary
#          and required check. actions/download-artifact leaves its path
#          untouched when the pattern matches nothing. A fresh directory under
#          RUNNER_TEMP holds only what this run downloaded.
#
# Environment:
#   RUNNER_TEMP    the runner's temporary directory (required)
#   GITHUB_OUTPUT  receives path=<the new directory>
# Exits 1 when RUNNER_TEMP or GITHUB_OUTPUT is unset or the directory cannot
# be created.

set -euo pipefail

# shellcheck source=../lib/github/output.sh
source "$(dirname "${BASH_SOURCE[0]}")/../lib/github/output.sh"

if [[ -z "${RUNNER_TEMP:-}" || ! -d "${RUNNER_TEMP}" ]]; then
	echo "::error title=results download directory::RUNNER_TEMP is not a directory" >&2
	exit 1
fi
if [[ -z "${GITHUB_OUTPUT:-}" ]]; then
	echo "::error title=results download directory::GITHUB_OUTPUT is not set" >&2
	exit 1
fi

dir="$(mktemp -d "${RUNNER_TEMP%/}/results-download.XXXXXXXX")"
set_github_output path "$dir"

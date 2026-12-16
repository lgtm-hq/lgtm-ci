#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Create an empty results.v1 download directory for the test summary
#          and required check. actions/download-artifact leaves its path
#          untouched when the pattern matches nothing, and extracts over
#          whatever the path already holds. A fresh directory under
#          RUNNER_TEMP holds only what this run downloaded.
#
# Environment:
#   RUNNER_TEMP     the runner's temporary directory (required)
#   GITHUB_OUTPUT   receives path=<the new directory>
#   DOWNLOAD_LABEL  what the directory is for, in its name and in the error
#                   titles: lower-case letters and hyphens (default: results).
#                   The test summary also makes one for its coverage
#                   download (#1775) and its JUnit download (#1787)
# Exits 1 when RUNNER_TEMP or GITHUB_OUTPUT is unset, the label is malformed
# or the directory cannot be created.

set -euo pipefail

# shellcheck source=../lib/github/output.sh
source "$(dirname "${BASH_SOURCE[0]}")/../lib/github/output.sh"

: "${DOWNLOAD_LABEL:=results}"
if [[ ! "$DOWNLOAD_LABEL" =~ ^[a-z]+(-[a-z]+)*$ ]]; then
	echo "::error title=download directory::DOWNLOAD_LABEL must be lower-case letters and hyphens" >&2
	exit 1
fi
if [[ -z "${RUNNER_TEMP:-}" || ! -d "${RUNNER_TEMP}" ]]; then
	echo "::error title=${DOWNLOAD_LABEL} download directory::RUNNER_TEMP is not a directory" >&2
	exit 1
fi
if [[ -z "${GITHUB_OUTPUT:-}" ]]; then
	echo "::error title=${DOWNLOAD_LABEL} download directory::GITHUB_OUTPUT is not set" >&2
	exit 1
fi

dir="$(mktemp -d "${RUNNER_TEMP%/}/${DOWNLOAD_LABEL}-download.XXXXXXXX")"
set_github_output path "$dir"

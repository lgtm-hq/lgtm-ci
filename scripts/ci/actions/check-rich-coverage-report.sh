#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Tell the test-summary publisher whether the coverage report its rich comment reads arrived.
#
# Environment variables:
#   DOWNLOAD_OUTCOME - Outcome of the coverage artifact download (success,
#     failure or skipped). The download is tolerated, so only its outcome,
#     never its conclusion, says whether it worked.
#   DOWNLOAD_DIR - The directory the artifact was downloaded into: a new,
#     empty directory under the runner's temporary directory
#     (make-results-download-dir.sh), so it holds only what this run
#     downloaded
#   COVERAGE_FILE - Path of the report inside the artifact
#   GITHUB_WORKSPACE - The checkout (set by the runner)
#
# Outputs:
#   available - "true" when the download succeeded and the report is a file
#     inside DOWNLOAD_DIR; "false" otherwise, and the publisher posts the
#     totals summary (#1775). An artifact can arrive without the report: the
#     producing job stages a marker in the report's place when it has no
#     report the comment may show.
#   report - The report's path, for the renderer; empty unless available.
#
# The report is only ever looked for inside DOWNLOAD_DIR, and DOWNLOAD_DIR is
# never the checkout: download-artifact extracts over existing files, so a
# report already in the checkout would otherwise pass for the downloaded one.
# An empty or relative DOWNLOAD_DIR, one inside the checkout, and a
# COVERAGE_FILE that is absolute or climbs out with "..", are all "not
# available".

set -euo pipefail

# shellcheck source=../lib/annotation.sh
source "$(dirname "${BASH_SOURCE[0]}")/../lib/annotation.sh"
# shellcheck source=../lib/github/output.sh
source "$(dirname "${BASH_SOURCE[0]}")/../lib/github/output.sh"

: "${DOWNLOAD_OUTCOME:=}"
: "${DOWNLOAD_DIR:=}"
: "${COVERAGE_FILE:=}"
: "${GITHUB_WORKSPACE:=}"

FALLBACK="the test totals are posted instead of the coverage table"

# Say why the report is not available.
# Usage: unavailable LEVEL REASON
unavailable() {
	github_annotation "::${1}::${2}; ${FALLBACK}."
}

available="false"
report=""
workspace="${GITHUB_WORKSPACE%/}"
directory="${DOWNLOAD_DIR%/}"
if [[ "$DOWNLOAD_OUTCOME" != "success" ]]; then
	unavailable notice "The coverage artifact was not downloaded"
elif [[ "$directory" != /* || ! -d "$directory" ]]; then
	unavailable warning "The coverage download directory is not an absolute path to a directory"
elif [[ -n "$workspace" && ("$directory" == "$workspace" || "$directory" == "$workspace"/*) ]]; then
	unavailable warning "The coverage download directory is inside the checkout, whose files are not this run's download"
elif [[ -z "$COVERAGE_FILE" || "$COVERAGE_FILE" == /* || "/${COVERAGE_FILE}/" == */../* ]]; then
	unavailable warning "coverage-file is not a path inside the coverage artifact"
elif [[ ! -f "${directory}/${COVERAGE_FILE}" ]]; then
	unavailable notice "The coverage artifact holds no report at ${COVERAGE_FILE}"
else
	available="true"
	report="${directory}/${COVERAGE_FILE}"
fi
set_github_output "available" "$available"
set_github_output "report" "$report"

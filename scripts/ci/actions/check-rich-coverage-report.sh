#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Tell the test-summary publisher whether the coverage report its rich comment reads arrived.
#
# Environment variables:
#   DOWNLOAD_OUTCOME - Outcome of the coverage artifact download (success,
#     failure or skipped). The download is tolerated, so only its outcome,
#     never its conclusion, says whether it worked.
#   COVERAGE_REPORT - Path of the report inside the download directory
#
# Output:
#   available - "true" when the download succeeded and the report is a file;
#     "false" otherwise, and the publisher posts the totals summary (#1775).
#     An artifact can arrive without the report: the producing job stages a
#     marker in the report's place when it has no report the comment may show.

set -euo pipefail

# shellcheck source=../lib/annotation.sh
source "$(dirname "${BASH_SOURCE[0]}")/../lib/annotation.sh"
# shellcheck source=../lib/github/output.sh
source "$(dirname "${BASH_SOURCE[0]}")/../lib/github/output.sh"

: "${DOWNLOAD_OUTCOME:=}"
: "${COVERAGE_REPORT:=}"

available="false"
if [[ "$DOWNLOAD_OUTCOME" != "success" ]]; then
	github_annotation "::notice::The coverage artifact was not downloaded; the test totals are posted instead of the coverage table."
elif [[ -z "$COVERAGE_REPORT" || ! -f "$COVERAGE_REPORT" ]]; then
	github_annotation "::notice::The coverage artifact holds no report at ${COVERAGE_REPORT}; the test totals are posted instead of the coverage table."
else
	available="true"
fi
set_github_output "available" "$available"

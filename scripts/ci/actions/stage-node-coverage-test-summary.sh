#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Stage Node.js coverage summary for publish-test-summary artifact upload.
#
# Environment variables:
#   WORKING_DIRECTORY - Directory the test command ran in (default: .)
#   COVERAGE_SUMMARY_FILE - Summary path under WORKING_DIRECTORY the comment
#     reads; the staged copy always lands at this path
#   COVERAGE - Whether coverage was requested (true or false)
#   GATE_EVIDENCE_FILE - Path under WORKING_DIRECTORY of the report the
#     coverage gate judged (optional, #1775; empty: COVERAGE_SUMMARY_FILE).
#     When it names another file, that file is staged in the summary's place,
#     so the comment shows the numbers the gate decided on. When it is
#     missing, the gate had no report: nothing is staged, so the comment
#     cannot show a report the gate never read.

set -euo pipefail

# shellcheck source=../lib/annotation.sh
source "$(dirname "${BASH_SOURCE[0]}")/../lib/annotation.sh"

: "${WORKING_DIRECTORY:=.}"
: "${COVERAGE_SUMMARY_FILE:?COVERAGE_SUMMARY_FILE is required}"
if [[ -z "${COVERAGE:-}" ]]; then
	echo "::error::COVERAGE is required (true or false)."
	exit 1
fi

: "${GATE_EVIDENCE_FILE:=}"
source_file="${WORKING_DIRECTORY}/${COVERAGE_SUMMARY_FILE}"

if [[ -n "$GATE_EVIDENCE_FILE" && "$GATE_EVIDENCE_FILE" != "$COVERAGE_SUMMARY_FILE" ]]; then
	source_file="${WORKING_DIRECTORY}/${GATE_EVIDENCE_FILE}"
	if [[ ! -f "$source_file" ]]; then
		github_annotation "::notice::The coverage gate read ${source_file}, which is absent; no coverage summary is staged for the comment."
		exit 0
	fi
fi

if [[ ! -f "$source_file" ]]; then
	if [[ "$COVERAGE" == "true" ]]; then
		github_annotation "::error::Coverage was requested (coverage: true) but the coverage summary file is missing: ${source_file}. Ensure the test command writes ${COVERAGE_SUMMARY_FILE} under ${WORKING_DIRECTORY}."
		exit 1
	fi
	github_annotation "::notice::Coverage not requested and coverage summary file absent (${source_file}); skipping coverage staging."
	exit 0
fi

dest="node-coverage-staged/${WORKING_DIRECTORY}/${COVERAGE_SUMMARY_FILE}"
mkdir -p "$(dirname "$dest")"
cp "$source_file" "$dest"
echo "Staged ${source_file} -> ${dest}"

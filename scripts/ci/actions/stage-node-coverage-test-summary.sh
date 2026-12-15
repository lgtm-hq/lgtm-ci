#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Stage Node.js coverage summary for publish-test-summary artifact upload.
#
# Environment variables:
#   WORKING_DIRECTORY - Directory the test command ran in (default: .)
#   COVERAGE_SUMMARY_FILE - Summary path under WORKING_DIRECTORY the comment
#     reads; a staged copy always lands at this path
#   COVERAGE - Whether coverage was requested (true or false)
#   GATE_EVIDENCE_FILE - Set only when the coverage gate judged the line
#     percentage the parse step reported (the single line threshold, #1775):
#     the path under WORKING_DIRECTORY of the report the parser read. Empty
#     otherwise (a per-metric threshold, or no threshold), and
#     COVERAGE_SUMMARY_FILE is then staged as always.
#   GATE_LINE_PERCENT - The line percentage the parse step reported, which is
#     what that gate judged; empty when it reported none. Read only with
#     GATE_EVIDENCE_FILE.
#
# The comment computes its own percentages from the staged report, so with
# GATE_EVIDENCE_FILE a report is staged only when the comment would show the
# line percentage the gate judged: the parser reported one, and the comment's
# reader (lib/testing/coverage/metrics.sh) gets the same number from the
# report. A gate that had no percentage judged 0; a report that still yields
# one (a per-file Istanbul report has no total for the parser but a weighted
# percentage for the reader) is not staged, and the publisher posts the totals
# summary instead. A measured 0 is a percentage like any other.
#
# Whenever coverage was requested and no summary is staged, a marker file is
# staged in its place. The upload then replaces the artifact an earlier
# attempt of the run left, so the comment never shows a report this attempt
# did not produce. The marker's name is reserved (COVERAGE_SUMMARY_NOT_STAGED,
# lib/testing/coverage/metrics.sh): the coverage collector skips it.

set -euo pipefail

# shellcheck source=../lib/annotation.sh
source "$(dirname "${BASH_SOURCE[0]}")/../lib/annotation.sh"
# shellcheck source=../lib/testing/coverage/metrics.sh
source "$(dirname "${BASH_SOURCE[0]}")/../lib/testing/coverage/metrics.sh"

: "${WORKING_DIRECTORY:=.}"
: "${COVERAGE_SUMMARY_FILE:?COVERAGE_SUMMARY_FILE is required}"
if [[ -z "${COVERAGE:-}" ]]; then
	echo "::error::COVERAGE is required (true or false)."
	exit 1
fi
: "${GATE_EVIDENCE_FILE:=}"

STAGE_DIR="node-coverage-staged"
MARKER="${STAGE_DIR}/${COVERAGE_SUMMARY_NOT_STAGED}"

# Stage the marker in place of a summary, with the reason.
# Usage: stage_marker REASON
stage_marker() {
	rm -rf "$STAGE_DIR"
	mkdir -p "$STAGE_DIR"
	printf '%s\n' "$1" >"$MARKER"
}

# Stage SOURCE at the path the comment reads.
# Usage: stage_summary SOURCE
stage_summary() {
	local dest="${STAGE_DIR}/${WORKING_DIRECTORY}/${COVERAGE_SUMMARY_FILE}"
	rm -rf "$STAGE_DIR"
	mkdir -p "$(dirname "$dest")"
	cp "$1" "$dest"
	echo "Staged ${1} -> ${dest}"
}

if [[ -n "$GATE_EVIDENCE_FILE" ]]; then
	source_file="${WORKING_DIRECTORY}/${GATE_EVIDENCE_FILE}"
	gate_percent="$(coverage_threshold_trim "${GATE_LINE_PERCENT-}")"
	reason=""
	if [[ -z "$gate_percent" ]]; then
		reason="The coverage gate had no parsed line percentage for ${source_file}"
	elif [[ ! -f "$source_file" ]]; then
		reason="The report the coverage gate judged is absent: ${source_file}"
	else
		# The line percentage the comment would compute from this report.
		coverage_metrics_read "$source_file" istanbul
		if ! coverage_is_percentage "$gate_percent" ||
			! coverage_is_percentage "$COVERAGE_METRIC_LINES" ||
			! awk -v gate="$gate_percent" -v report="$COVERAGE_METRIC_LINES" 'BEGIN { exit (gate + 0 == report + 0 ? 0 : 1) }'; then
			reason="The line percentage of ${source_file} is not the one the coverage gate judged"
		fi
	fi
	if [[ -n "$reason" ]]; then
		stage_marker "$reason"
		github_annotation "::notice::${reason}; no coverage summary is staged, and the comment falls back to the test totals."
		exit 0
	fi
	stage_summary "$source_file"
	exit 0
fi

source_file="${WORKING_DIRECTORY}/${COVERAGE_SUMMARY_FILE}"

if [[ ! -f "$source_file" ]]; then
	if [[ "$COVERAGE" == "true" ]]; then
		stage_marker "The coverage summary file is missing: ${source_file}"
		github_annotation "::error::Coverage was requested (coverage: true) but the coverage summary file is missing: ${source_file}. Ensure the test command writes ${COVERAGE_SUMMARY_FILE} under ${WORKING_DIRECTORY}."
		exit 1
	fi
	github_annotation "::notice::Coverage not requested and coverage summary file absent (${source_file}); skipping coverage staging."
	exit 0
fi

stage_summary "$source_file"

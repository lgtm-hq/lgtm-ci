#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Fail when an upstream reusable job did not pass required outputs.
#
# Two sources of truth, both optional beyond UPSTREAM_RESULT:
#   PASSED_OUTPUT / STATUS_OUTPUT   the outputs of the upstream job
#   RESULTS_DIR                     the downloaded artifacts: the records of test
#                                   runs (results.v2.json, #2123) are judged as
#                                   the report judges them, and the results.json
#                                   of an audit must be valid and "passed" or
#                                   "no-tests". EXPECTED_COUNT pins how many
#                                   different results must count.
#   RESULTS_ARTIFACT_PATTERN        when set, requires a resolved RESULTS_DIR.

set -euo pipefail

# shellcheck source=../lib/annotation.sh
source "$(dirname "${BASH_SOURCE[0]}")/../lib/annotation.sh"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE:-$0}")" && pwd)"

# shellcheck source=../lib/github/output.sh
source "$SCRIPT_DIR/../lib/github/output.sh"

write_gate_outputs() {
	local exit_code="$1"
	local status="$2"
	if [[ -n "${GITHUB_OUTPUT:-}" ]]; then
		set_github_output exit-code "${exit_code}"
		set_github_output status "${status}"
	fi
}

if [[ ! ${UPSTREAM_RESULT+x} ]]; then
	echo "::error::UPSTREAM_RESULT not set"
	write_gate_outputs 1 failed
	exit 1
fi

STATUS_EXPECTED="${STATUS_EXPECTED:-passed}"

if [[ "${UPSTREAM_RESULT}" != "success" ]]; then
	github_annotation "::error::Upstream job failed (result=${UPSTREAM_RESULT})"
	write_gate_outputs 1 failed
	exit 1
fi

if [[ -n "${PASSED_OUTPUT:-}" && "${PASSED_OUTPUT}" != "true" ]]; then
	github_annotation "::error::Upstream passed output is not true (passed=${PASSED_OUTPUT})"
	write_gate_outputs 1 failed
	exit 1
fi

if [[ -n "${STATUS_OUTPUT:-}" && "${STATUS_OUTPUT}" != "${STATUS_EXPECTED}" ]]; then
	github_annotation "::error::Upstream status is not ${STATUS_EXPECTED} (status=${STATUS_OUTPUT})"
	write_gate_outputs 1 failed
	exit 1
fi

if [[ -n "${RESULTS_ARTIFACT_PATTERN:-}" && -z "${RESULTS_DIR:-}" ]]; then
	github_annotation "::error::results-artifact-pattern is set but RESULTS_DIR is empty"
	write_gate_outputs 1 failed
	exit 1
fi

if [[ -n "${RESULTS_DIR:-}" ]]; then
	if [[ ! -d "${RESULTS_DIR}" ]]; then
		github_annotation "::error::results directory not found: ${RESULTS_DIR}"
		write_gate_outputs 1 failed
		exit 1
	fi
	# Which results count, and how many, is decided in one place (#2123):
	# docs/contract/results-v2-accepted.md.
	if ! RESULTS_DIR="$RESULTS_DIR" RESULTS_LIST="${RESULTS_LIST:-}" EXPECTED_COUNT="${EXPECTED_COUNT:-}" python3 -I "$SCRIPT_DIR/results_report.py" require --inputs "RESULTS_DIR RESULTS_LIST EXPECTED_COUNT"; then
		write_gate_outputs 1 failed
		exit 1
	fi
fi

echo "Required check satisfied (upstream=${UPSTREAM_RESULT})"
write_gate_outputs 0 passed

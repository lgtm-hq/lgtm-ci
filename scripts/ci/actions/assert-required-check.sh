#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Fail when an upstream reusable job did not pass required outputs.
#
# Two sources of truth, both optional beyond UPSTREAM_RESULT:
#   PASSED_OUTPUT / STATUS_OUTPUT   the outputs of the upstream job
#   RESULTS_DIR                     every result under it: the records of test
#                                   runs (results.v2.json, #2123) are judged as
#                                   the report judges them, and the results.json
#                                   of an audit must be valid and "passed" or
#                                   "no-tests". EXPECTED_COUNT pins how many
#                                   results must be there.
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
	# shellcheck source=../lib/testing/results.sh
	source "$SCRIPT_DIR/../lib/testing/results.sh"
	if [[ ! -d "${RESULTS_DIR}" ]]; then
		github_annotation "::error::results directory not found: ${RESULTS_DIR}"
		write_gate_outputs 1 failed
		exit 1
	fi
	# Test workflows leave records (results.v2, #2123), the audits results.v1 documents.
	legs=()
	while IFS= read -r leg; do legs+=("$leg"); done < <(
		find "${RESULTS_DIR}" -type f -name 'results.json' | LC_ALL=C sort
	)
	records="$(find "${RESULTS_DIR}" -type f -name 'results.v2.json' | wc -l | tr -d ' ')"
	count=$((${#legs[@]} + records))
	if [[ -n "${EXPECTED_COUNT:-}" && ! "${EXPECTED_COUNT}" =~ ^[0-9]+$ ]]; then
		github_annotation "::error::EXPECTED_COUNT must be a non-negative integer (got '${EXPECTED_COUNT}')"
		write_gate_outputs 1 failed
		exit 1
	fi
	if [[ -n "${EXPECTED_COUNT:-}" && "${count}" -ne "${EXPECTED_COUNT}" ]]; then
		github_annotation "::error::Expected ${EXPECTED_COUNT} results under ${RESULTS_DIR}, found ${count}"
		write_gate_outputs 1 failed
		exit 1
	fi
	if [[ "${count}" -eq 0 ]]; then
		github_annotation "::error::No results.v2.json and no results.json found under ${RESULTS_DIR}"
		write_gate_outputs 1 failed
		exit 1
	fi
	if [[ "$records" -gt 0 ]] && ! python3 -I "$SCRIPT_DIR/results_report.py" require; then
		write_gate_outputs 1 failed
		exit 1
	fi
	for leg in ${legs[@]+"${legs[@]}"}; do
		if ! results_v1_validate "$leg"; then
			github_annotation "::error::${leg} does not conform to results.v1"
			write_gate_outputs 1 failed
			exit 1
		fi
		leg_status="$(jq -r .status "$leg")"
		if [[ "$leg_status" != "passed" && "$leg_status" != "no-tests" ]]; then
			github_annotation "::error::${leg} reports status ${leg_status} ($(jq -c .counts "$leg"))"
			write_gate_outputs 1 failed
			exit 1
		fi
	done
	echo "${count} result(s) passed"
fi

echo "Required check satisfied (upstream=${UPSTREAM_RESULT})"
write_gate_outputs 0 passed

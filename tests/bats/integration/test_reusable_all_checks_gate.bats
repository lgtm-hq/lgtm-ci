#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Contract tests for reusable-all-checks-gate workflow

load "../../helpers/common"

WORKFLOW="${PROJECT_ROOT}/.github/workflows/reusable-all-checks-gate.yml"

@test "reusable-all-checks-gate: gate job has the static ruleset name" {
	run awk '
		/^  gate:/ { in_job = 1; next }
		/^  [a-zA-Z0-9_-]+:/ { in_job = 0 }
		in_job && /^    name: "✅ All Checks Passed"$/ { found = 1 }
		END { exit !found }
	' "$WORKFLOW"
	assert_success
}

@test "reusable-all-checks-gate: script default self name matches the job name" {
	run grep -F ': "${SELF_CHECK_NAME:=✅ All Checks Passed}"' \
		"${PROJECT_ROOT}/scripts/ci/actions/all-checks-gate.sh"
	assert_success
}

@test "reusable-all-checks-gate: job permissions are read-only and cover the polled APIs" {
	run awk '
		/^    permissions:/ { in_perm = 1; next }
		in_perm && /^    [a-z]/ { in_perm = 0 }
		in_perm && /^      [a-z-]+: / { print $1 $2 }
	' "$WORKFLOW"
	assert_success
	assert_output "actions:read
checks:read
contents:read
statuses:read"
}

@test "reusable-all-checks-gate: needs no secrets but the optional tooling credential" {
	require_python_yaml
	# The read-only tooling token (#1451) and the tooling App pair (#1622)
	# are the only secrets it may name, and all three are optional, so a
	# caller passing none of them keeps the gate working.
	run bash -c "grep -oE 'secrets\\.[A-Za-z0-9_]+' \"\$1\" | sort -u" _ "$WORKFLOW"
	assert_output "$(printf '%s\n' \
		secrets.LGTM_CI_TOOLING_APP_CLIENT_ID \
		secrets.LGTM_CI_TOOLING_APP_PRIVATE_KEY \
		secrets.LGTM_CI_TOOLING_TOKEN)"
	run "$PY" - "$WORKFLOW" <<'PY'
import sys
import yaml

doc = yaml.safe_load(open(sys.argv[1]))
call = (doc.get("on") or doc.get(True))["workflow_call"]
secrets = call.get("secrets") or {}
expected = [
    "LGTM_CI_TOOLING_TOKEN",
    "LGTM_CI_TOOLING_APP_CLIENT_ID",
    "LGTM_CI_TOOLING_APP_PRIVATE_KEY",
]
assert list(secrets) == expected, list(secrets)
for name in expected:
    assert secrets[name]["required"] is False, name
PY
	assert_success
}

@test "reusable-all-checks-gate: default egress permits Actions log receipt downloads" {
	# Observed redirect of the jobs/{id}/logs API, without its signed URL/query.
	require_python_yaml
	run "$PY" - "$WORKFLOW" <<'PY'
import json
import sys

import yaml

with open(sys.argv[1], encoding="utf-8") as stream:
    workflow = yaml.safe_load(stream)
preset = workflow["on"]["workflow_call"]["inputs"]["egress-preset"]["default"]
env = workflow["env"]
# The effective list, as the selector composes it (#1623): the preset's own
# hosts, plus the results storage carried once beside the map when the
# preset is listed in LGTM_CI_EGRESS_RESULTS_STORAGE_PRESETS.
endpoints = json.loads(env["LGTM_CI_EGRESS_PRESETS"])[preset].split()
if preset in json.loads(env.get("LGTM_CI_EGRESS_RESULTS_STORAGE_PRESETS", "[]")):
    endpoints += env["LGTM_CI_EGRESS_RESULTS_STORAGE"].split()
log_host = "productionresultssa13.blob.core.windows.net:443"
# Exact host, not a pattern match: a wildcard over blob.core.windows.net
# would admit any Azure storage account (#1495).
assert not any("*" in endpoint for endpoint in endpoints), endpoints
sys.exit(log_host not in endpoints)
PY
	assert_success
}

@test "reusable-all-checks-gate: gates the PR head on pull_request and the queue head on merge_group" {
	run grep -F 'HEAD_SHA: ${{ inputs.head-sha || github.event.pull_request.head.sha || github.event.merge_group.head_sha || github.sha }}' "$WORKFLOW"
	assert_success
}

@test "reusable-all-checks-gate: excludes its own workflow run" {
	run grep -F 'SELF_WORKFLOW_REF: ${{ github.workflow_ref }}' "$WORKFLOW"
	assert_success
	run grep -F 'SELF_RUN_ID: ${{ github.run_id }}' "$WORKFLOW"
	assert_success
}

@test "reusable-all-checks-gate: runs the gate script from the tooling checkout" {
	run grep -F 'run: bash .lgtm-ci-tooling/scripts/ci/actions/all-checks-gate.sh' "$WORKFLOW"
	assert_success
}

@test "reusable-all-checks-gate: hardens the runner before the tooling checkout" {
	run grep -E 'uses:[[:space:]]+step-security/harden-runner@[0-9a-f]{40}' "$WORKFLOW"
	assert_success
	run grep -E '^\s*uses:\s*\./\.lgtm-ci-tooling/\.github/actions/checkout-and-harden\s*$' "$WORKFLOW"
	assert_success
	# No repository checkout: the gate only reads the API.
	run awk '
		/- name: Harden runner/ { harden = NR }
		/- name: Checkout lgtm-ci tooling/ { tooling = NR }
		/- name: Checkout and harden/ { cah = NR }
		/- name: Checkout repository/ { repo = NR }
		END { exit !(harden && harden < tooling && tooling < cah && !repo) }
	' "$WORKFLOW"
	assert_success
}

@test "reusable-all-checks-gate: cancelled-without-jobs defaults to supersede" {
	run awk '
		/^      cancelled-without-jobs:/ { in_input = 1; next }
		/^      [a-z]/ { in_input = 0 }
		in_input && /^        (required|type|default):/ { print $1 $2 }
	' "$WORKFLOW"
	assert_success
	assert_output "required:false
type:string
default:supersede"
}

@test "reusable-all-checks-gate: wires every tuning input into the script" {
	for pair in \
		'IGNORE_PATTERN: ${{ inputs.ignore-checks }}' \
		'SETTLE_SECONDS: ${{ inputs.settle-seconds }}' \
		'POLL_INTERVAL: ${{ inputs.poll-interval-seconds }}' \
		'TIMEOUT_MINUTES: ${{ inputs.timeout-minutes }}' \
		'ALLOW_EMPTY: ${{ inputs.allow-empty }}' \
		'CANCELLED_WITHOUT_JOBS: ${{ inputs.cancelled-without-jobs }}' \
		'FAIL_ON_DRAFT: ${{ inputs.fail-on-draft }}' \
		'PR_DRAFT: ${{ github.event.pull_request.draft || false }}' \
		'timeout-minutes: ${{ inputs.timeout-minutes }}'; do
		run grep -F "$pair" "$WORKFLOW"
		assert_success
	done
}

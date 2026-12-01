#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Contract tests for reusable-pending-approval-reporter.yml (#1763)

load "../../helpers/common"

WORKFLOW="${PROJECT_ROOT}/.github/workflows/reusable-pending-approval-reporter.yml"

# wf <jq filter>: query the workflow as JSON (PyYAML, as the other contract
# tests parse workflows).
wf() {
	python3 -c 'import json, sys, yaml; json.dump(yaml.safe_load(open(sys.argv[1])), sys.stdout)' \
		"$WORKFLOW" | jq -c -r "$1"
}

# Print the lines of the report job.
report_job() {
	awk '
		/^  report:/ { in_job = 1; next }
		in_job && /^  [A-Za-z_][A-Za-z0-9_-]*:/ { exit }
		in_job { print }
	' "$WORKFLOW"
}

# Print the lines of one step of the report job, by name.
report_step() {
	report_job | awk -v name="$1" '
		$0 == "      - name: " name { in_step = 1; next }
		in_step && /^      - name:/ { exit }
		in_step { print }
	'
}

# Print one `<key>:` value of one workflow_call input.
input_value() {
	awk -v input="$1" -v key="$2" '
		$0 ~ "^      " input ":$" { in_input = 1; next }
		in_input && /^      [A-Za-z_-]+:$/ { in_input = 0 }
		in_input && $0 ~ "^        " key ":" { sub("^        " key ": *", ""); print; exit }
	' "$WORKFLOW"
}

@test "reusable-pending-approval-reporter: is callable only as a reusable workflow" {
	run wf '.on | keys | join(",")'
	assert_output "workflow_call"
}

@test "reusable-pending-approval-reporter: requires the workflow, environment and tracking key" {
	local input
	for input in workflow environment tracking-key; do
		run input_value "$input" required
		assert_output "true"
	done
	run input_value threshold-minutes default
	assert_output "60"
	run input_value max-runs default
	assert_output "20"
	run input_value failure-issue-labels default
	assert_output '"ci,release,automation"'
}

@test "reusable-pending-approval-reporter: grants exactly actions read, contents read and issues write" {
	run wf '.jobs.report.permissions'
	assert_output '{"actions":"read","contents":"read","issues":"write"}'
	run wf '.permissions'
	assert_output '{"contents":"read"}'
}

@test "reusable-pending-approval-reporter: serializes ticks per repository and key without cancelling" {
	run wf '.jobs.report.concurrency.group'
	assert_output 'pending-approval-${{ github.repository }}-${{ inputs.tracking-key }}'
	run wf '.jobs.report.concurrency."cancel-in-progress"'
	assert_output "false"
}

@test "reusable-pending-approval-reporter: hardens egress with the fixed github-minimal preset" {
	run report_step "Harden runner"
	assert_line "          allowed-endpoints: \${{ fromJSON(env.LGTM_CI_EGRESS_PRESETS)['github-minimal'] }}"
	run grep -F "# lgtm-ci-egress-accepts: github-minimal" "$WORKFLOW"
	assert_success
}

@test "reusable-pending-approval-reporter: refuses unenforceable block egress before tokenized steps" {
	run awk '
		/^    steps:/ { in_steps = 1; next }
		in_steps && /^      - name:/ { n++; print n ": " $0; if (n == 3) exit }
	' "$WORKFLOW"
	assert_output --partial "1:       - name: Harden runner"
	assert_output --partial "2:       - name: Verify harden-runner agent"
	assert_output --partial "3:       - name: Refuse block egress"
}

@test "reusable-pending-approval-reporter: checks out only the pinned tooling, never caller code" {
	run report_job
	run grep -c "uses: actions/checkout@" <<<"$output"
	assert_output "1"
	run report_step "Checkout lgtm-ci tooling"
	assert_output --partial "path: .lgtm-ci-tooling"
	assert_output --partial "persist-credentials: false"
	assert_output --partial "repository: \${{ job.workflow_repository || 'lgtm-hq/lgtm-ci' }}"
}

@test "reusable-pending-approval-reporter: passes every input through the environment, never the command line" {
	run report_step "Report pending environment approvals"
	assert_output --partial "GH_TOKEN: \${{ github.token }}"
	assert_output --partial "WATCH_WORKFLOW: \${{ inputs.workflow }}"
	assert_output --partial "APPROVAL_ENVIRONMENT: \${{ inputs.environment }}"
	assert_output --partial "THRESHOLD_MINUTES: \${{ inputs.threshold-minutes }}"
	assert_output --partial "TRACKING_KEY: \${{ inputs.tracking-key }}"
	assert_output --partial "MAX_RUNS: \${{ inputs.max-runs }}"
	assert_output --partial "FAILURE_ISSUE_LABELS: \${{ inputs.failure-issue-labels }}"
	run grep -E '^        run: bash \.lgtm-ci-tooling/scripts/ci/release/report-pending-approval\.sh$' <<<"$output"
	assert_success
	# No expression anywhere in a run: line of the job.
	run grep -E '^\s+run: .*\$\{\{' <<<"$(report_job)"
	assert_failure
}

@test "reusable-pending-approval-reporter: rechecks the harden-runner agent as the last step" {
	run wf '.jobs.report.steps[-1].name'
	assert_output "Recheck harden-runner agent"
}

#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Contract tests for reusable-vuln-suppression-check workflow inputs and job shape

load "../../helpers/common"

WORKFLOW="${PROJECT_ROOT}/.github/workflows/reusable-vuln-suppression-check.yml"

@test "reusable-vuln-suppression-check: osv-version defaults to empty" {
	run awk '/^      osv-version:$/{show=1;next} show&&/^      [a-z]/{exit} show{print}' \
		"$WORKFLOW"
	assert_success
	assert_output --partial 'default: ""'
}

@test "reusable-vuln-suppression-check: egress-policy defaults to block" {
	run awk '/^      egress-policy:$/{show=1;next} show&&/^      [a-z]/ {exit} show{print}' \
		"$WORKFLOW"
	assert_success
	assert_output --partial 'default: "block"'
}

@test "reusable-vuln-suppression-check: egress-preset defaults to osv-scanner" {
	run awk '/^      egress-preset:$/{show=1;next} show&&/^      [a-z]/ {exit} show{print}' \
		"$WORKFLOW"
	assert_success
	assert_output --partial 'default: "osv-scanner"'
}

@test "reusable-vuln-suppression-check: allowed-endpoints-mode defaults to append" {
	run awk '/^      allowed-endpoints-mode:$/{show=1;next} show&&/^      [a-z]/ {exit} show{print}' \
		"$WORKFLOW"
	assert_success
	assert_output --partial 'default: "append"'
}

@test "reusable-vuln-suppression-check: declares GH_TOKEN and the App secrets optional" {
	local name
	for name in GH_TOKEN RELEASE_APP_ID RELEASE_APP_CLIENT_ID RELEASE_APP_PRIVATE_KEY; do
		run awk -v key="      ${name}:" '
			$0 == key { found = 1; next }
			found && /^      [A-Za-z_][A-Za-z0-9_-]+:/ { exit }
			found && /^        required: false$/ { ok = 1 }
			END { exit !ok }
		' "$WORKFLOW"
		assert_success
	done
}

@test "reusable-vuln-suppression-check: job grants contents and pull-requests write" {
	run awk '
		/^  vuln-suppression-check:/ { in_job = 1 }
		/^  [a-zA-Z0-9_-]+:/ && !/^  vuln-suppression-check:/ { in_job = 0 }
		in_job && /contents: write/ { contents = 1 }
		in_job && /pull-requests: write/ { prs = 1 }
		END { exit !(contents && prs) }
	' "$WORKFLOW"
	assert_success
}

# Render the job as parsed from YAML, including any spaces introduced by folding.
# Run the actual Bash policy step before evaluating each credential consumer.
_check_run() {
	require_python_yaml
	run "$PY" -B - "$WORKFLOW" "$PROJECT_ROOT" "$BATS_TEST_TMPDIR" "$@" <<'PY'
from pathlib import Path
import subprocess
import sys

import yaml

workflow, root, tmp, event, ref, default, number, run_id, scope, app, caller = sys.argv[1:]
sys.path.insert(0, str(Path(root) / "tests/helpers"))
from gha_expr import evaluate, render

job = yaml.safe_load(Path(workflow).read_text())["jobs"]["vuln-suppression-check"]
steps = {step["name"]: step for step in job["steps"]}
context = {
    "github.repository": "owner/repo",
    "github.event_name": event,
    "github.ref": ref,
    "github.run_id": run_id,
    "github.token": "job",
    "inputs.concurrency-scope": scope,
    "inputs.cleanup-app-token": app == "true",
    "inputs.check-script": "custom.sh",
    "secrets.GH_TOKEN": caller,
}
if default:
    context["github.event.repository.default_branch"] = default
if number:
    context["github.event.pull_request.number"] = float(number)
policy = job["concurrency"]
print(render(policy["group"], context), flush=True)
print(policy["cancel-in-progress"], flush=True)
gate = steps["Determine cleanup eligibility"]
if evaluate(gate.get("if", "true"), context):
    output = Path(tmp) / "outputs"
    output.write_text("")
    env = {key: render(value, context) or "" for key, value in gate["env"].items()}
    env.update(GITHUB_OUTPUT=str(output), GITHUB_REF=ref, GITHUB_EVENT_NAME=event)
    subprocess.run(["bash", "-eo", "pipefail", "-c", gate["run"]], env=env, check=True)
    for line in output.read_text().splitlines():
        key, value = line.split("=", 1)
        context[f"steps.{gate['id']}.outputs.{key}"] = value

check = steps["Check cleanup token credential"]
eligible = evaluate(check.get("if", "true"), context)
if eligible:
    context["steps.cleanup-credential.outputs.mode"] = "app" if app == "true" else "github-token"
select = evaluate(steps["Select GitHub App credential"]["if"], context)
mint = evaluate(steps["Create GitHub App installation token"]["if"], context)
if mint:
    context["steps.app-token.outputs.token"] = "minted"
print(eligible, select, mint)
print(render(steps["Checkout repository"]["with"]["token"], context))
scan = steps["Check suppression staleness"]
print(render(scan["env"]["CLEANUP_MODE"], context), repr(render(scan["env"]["GH_TOKEN"], context)))
print(render(scan["env"]["CHECK_SCRIPT"], context))
PY
}

_check_policy() {
	local expected="vuln-suppression-cleanup-owner/repo$1" mode="$2"
	shift 2
	_check_run "$@" true ""
	assert_success
	assert_line --index 0 "$expected"
	assert_line --index 1 "False"
	assert_line --index 5 "custom.sh"
	if [[ "$mode" == writer ]]; then
		assert_line --index 2 "True True True"
		assert_line --index 3 "minted"
		assert_line --index 4 "pull-request 'minted'"
	else
		assert_line --index 2 "False False False"
		assert_line --index 3 "job"
		assert_line --index 4 "report ''"
	fi
}

@test "reusable-vuln-suppression-check: checkout and script use caller GH_TOKEN only for cleanup" {
	_check_run push refs/heads/main main "" 101 "" false caller
	assert_success
	assert_line "True False False"
	assert_line "caller"
	assert_line "pull-request 'caller'"
	_check_run pull_request refs/pull/1/merge main 1 101 "" false caller
	assert_success
	assert_line "False False False"
	assert_line "job"
	assert_line "report ''"
}

@test "reusable-vuln-suppression-check: default check script points to tooling script" {
	run grep -F \
		'default: ".lgtm-ci-tooling/scripts/ci/security/check-vuln-suppressions.sh"' \
		"$WORKFLOW"
	assert_success
}

@test "reusable-vuln-suppression-check: hardens via checkout-and-harden composite" {
	run awk '
		/^  vuln-suppression-check:/ { in_job = 1 }
		/^  [a-zA-Z0-9_-]+:/ && !/^  vuln-suppression-check:/ { in_job = 0 }
		in_job && /- name: Checkout repository/ { checkout = 1 }
		in_job && /- name: Checkout lgtm-ci tooling/ { tooling = 1 }
		in_job && tooling && /- name: Checkout and harden/ { found = 1 }
		END { exit !(checkout && tooling && found) }
	' "$WORKFLOW"
	assert_success
}

@test "reusable-vuln-suppression-check: installs osv-scanner before check step" {
	run awk '
		/^  vuln-suppression-check:/ { in_job = 1 }
		/^  [a-zA-Z0-9_-]+:/ && !/^  vuln-suppression-check:/ { in_job = 0 }
		in_job && /- name: Install osv-scanner/ { install = 1 }
		install && /- name: Check suppression staleness/ { found = 1; exit }
		END { exit !found }
	' "$WORKFLOW"
	assert_success
}

@test "reusable-vuln-suppression-check: cleanup-pr-labels defaults to security labels" {
	run awk '/^      cleanup-pr-labels:$/{show=1;next} show&&/^      [a-z]/ {exit} show{print}' \
		"$WORKFLOW"
	assert_success
	assert_output --partial 'default: "security,dependencies,automation"'
}

@test "reusable-vuln-suppression-check: passes cleanup-pr-labels to check script" {
	run awk '
		/- name: Check suppression staleness/ { step = 1 }
		step && /CLEANUP_PR_LABELS:/ { found = 1; exit }
		END { exit !found }
	' "$WORKFLOW"
	assert_success
}

@test "reusable-vuln-suppression-check: repository checkout does not persist credentials" {
	run awk '
		/^  vuln-suppression-check:/ { in_job = 1 }
		/^  [a-zA-Z0-9_-]+:/ && !/^  vuln-suppression-check:/ { in_job = 0 }
		in_job && /- name: Checkout repository/ { checkout = 1; next }
		checkout && /- name:/ { exit }
		checkout && /persist-credentials: false/ { found = 1; exit }
		END { exit !found }
	' "$WORKFLOW"
	assert_success
}

@test "reusable-vuln-suppression-check: default osv-scanner preset includes api.github.com" {
	run grep -F "fromJSON(env.LGTM_CI_EGRESS_PRESETS)[inputs.egress-preset || 'osv-scanner']" "$WORKFLOW"
	assert_success
	run bash -c "source '${PROJECT_ROOT}/scripts/ci/lib/egress/presets.sh' && egress_preset_endpoints osv-scanner"
	assert_success
	assert_output --partial 'api.github.com:443'
}

@test "reusable-vuln-suppression-check: independent PRs report even without cleanup credentials" {
	local event number
	for event in pull_request pull_request_target; do
		for number in 1 2 3 4; do
			_check_policy "-pr-$number" report "$event" refs/heads/main main "$number" 101 ""
		done
		_check_policy -pr-101 report "$event" "" "" "" 101 ""
	done
}

@test "reusable-vuln-suppression-check: only schedules and exact default branches clean up" {
	_check_policy "" writer schedule refs/heads/main "" "" 101 ""
	local event
	for event in push workflow_dispatch; do
		_check_policy "" writer "$event" refs/heads/release/v1 release/v1 "" 123 ""
		# Actions folds case in the group. Bash must still withhold credentials.
		_check_policy "" report "$event" refs/heads/Main main "" 123 ""
		_check_policy -run-123 report "$event" refs/heads/test main "" 123 ""
		_check_policy -run-123 report "$event" refs/tags/main main "" 123 ""
		_check_policy -run-123 report "$event" refs/heads/main "" "" 123 ""
		_check_policy -run-123 report "$event" refs/heads/ "" "" 123 ""
		_check_policy -run-123 report "$event" "" main "" 123 ""
	done
}

@test "reusable-vuln-suppression-check: merge queue and unknown events report per run" {
	_check_policy -run-101 report merge_group refs/heads/main main "" 101 ""
	_check_policy -run-102 report merge_group refs/heads/main main "" 102 ""
	_check_policy -run-103 report repository_dispatch refs/heads/main main "" 103 ""
}

@test "reusable-vuln-suppression-check: optional scope overrides every suffix without granting writes" {
	run awk '/^      concurrency-scope:$/{show=1;next} show&&/^      [a-z]/ {exit} show{print}' "$WORKFLOW"
	assert_success
	assert_output --partial 'required: false'
	assert_output --partial 'type: string'
	assert_output --partial 'default: ""'
	local scope=refs/heads/canary/abc
	_check_policy "-$scope" writer schedule "" "" "" 101 "$scope"
	_check_policy "-$scope" report pull_request refs/pull/1/merge main 1 101 "$scope"
	_check_policy "-$scope" report workflow_dispatch refs/heads/feature main "" 101 "$scope"
}

@test "gha_expr: format renders indexed values, parses skipped calls and rejects missing slots" {
	local evaluator="$PROJECT_ROOT/tests/helpers/gha_expr.py"
	run python3 "$evaluator" --value "format('{1}-{0}-{1}', 12, missing || 'pr') == 'pr-12-pr'"
	assert_success
	assert_output true
	run python3 "$evaluator" --value "true || format('{1}', 'unused')"
	assert_success
	assert_output true
	run python3 "$evaluator" --value "format('{1}', 'missing')"
	assert_failure 2
}

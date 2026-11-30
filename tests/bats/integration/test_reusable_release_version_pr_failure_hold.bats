#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: #910 final fixes: the version-pr job's failure hold acts on the own
# PR known at that point and runs after every step that can still fail before
# the final harden-runner recheck. Conditions are evaluated with the
# repository's expression evaluator (tests/helpers/gha_expr.py) against the
# real workflow, then the hold script runs against the stub gh with the
# rendered PR_NUMBER.

load "../../helpers/common"
load "../../helpers/github_env"
load "../../helpers/release_state"

WORKFLOW="${PROJECT_ROOT}/.github/workflows/reusable-release-version-pr.yml"
HOLD_SCRIPT="${PROJECT_ROOT}/scripts/ci/release/hold-version-pr-auto-merge.sh"
HOLD_NAME="Hold auto-merge off after a failure"
SHA1="1111111111111111111111111111111111111111"

setup() {
	setup_temp_dir
	setup_github_env
	require_python_yaml
	rs_git_env
	RS_GH="${BATS_TEST_TMPDIR}/gh-stub"
	export RS_GH
	rs_stub_gh
}

teardown() {
	teardown_github_env
	teardown_temp_dir
}

# Evaluate the hold step's `if:` and render its env for a context given as
# JSON. Prints "<true|false> <PR_NUMBER>".
evaluate_hold() {
	"$PY" - "$WORKFLOW" "$HOLD_NAME" "$1" "${PROJECT_ROOT}/tests/helpers" <<'PY'
import json
import sys

import yaml

sys.path.insert(0, sys.argv[4])
import gha_expr  # noqa: E402

steps = yaml.safe_load(open(sys.argv[1]))["jobs"]["version-pr"]["steps"]
step = next(s for s in steps if s.get("name") == sys.argv[2])
context = json.loads(sys.argv[3])
runs = gha_expr.evaluate(step["if"], context)
number = gha_expr.render(step["env"]["PR_NUMBER"], context)
print("true" if runs else "false", number if number is not None else "")
PY
}

run_hold_script() {
	run env REPO="$RS_REPO" DEFAULT_BRANCH=main RELEASE_AUTHOR="$RS_BOT" \
		BRANCH=release/v1.1.0 BRANCH_PREFIX=release/v "$@" bash -c '"$0" 2>&1' "$HOLD_SCRIPT"
}

@test "final fixes (Sol P1): no PR at the first check, unchanged own PR at revalidation, red merge-queue read: auto-merge ends off" {
	run evaluate_hold '{
		"job.status": "failure",
		"steps.check-pr.outputs.pr-number": "",
		"steps.revalidate.outputs.pr-number": "42",
		"steps.revalidate.outputs.outcome": "unchanged",
		"steps.revalidate.outputs.publish": "false",
		"steps.mq-check.outcome": "failure",
		"steps.stash-tooling.outputs.digest": ""
	}'
	assert_success
	assert_output "true 42"
	rs_set_pulls "$(rs_pr_json 42 release/v1.1.0 "$SHA1")"
	rs_pr_json 42 release/v1.1.0 "$SHA1" "$RS_BOT" "$RS_REPO" main on >"$RS_GH/pr-42.json"
	run_hold_script PR_NUMBER=42
	assert_success
	assert_equal "$(jq -r '.auto_merge' "$RS_GH/pr-42.json")" "null"
}

@test "final fixes (Sol P1): the publication step's number wins over the earlier ones" {
	run evaluate_hold '{
		"job.status": "failure",
		"steps.check-pr.outputs.pr-number": "7",
		"steps.revalidate.outputs.pr-number": "8",
		"steps.create-pr.outputs.pull-request-number": "9",
		"steps.stash-tooling.outputs.digest": ""
	}'
	assert_success
	assert_output "true 9"
}

@test "final fixes (Sol P1): publication failed without a number: the hold runs and finds the own PR by its branch" {
	run evaluate_hold '{
		"job.status": "failure",
		"steps.check-pr.outputs.pr-number": "",
		"steps.revalidate.outputs.pr-number": "",
		"steps.revalidate.outputs.publish": "true",
		"steps.create-pr.outcome": "failure",
		"steps.stash-tooling.outputs.digest": "abc",
		"steps.restore-tooling.outcome": "success"
	}'
	assert_success
	assert_output "true "
	rs_set_pulls "$(rs_pr_json 44 release/v1.1.0 "$SHA1")" "$(rs_pr_json 45 release/v1.0.9 "$SHA1")"
	rs_pr_json 44 release/v1.1.0 "$SHA1" "$RS_BOT" "$RS_REPO" main on >"$RS_GH/pr-44.json"
	rs_pr_json 45 release/v1.0.9 "$SHA1" "$RS_BOT" "$RS_REPO" main on >"$RS_GH/pr-45.json"
	run_hold_script PR_NUMBER=
	assert_success
	assert_equal "$(jq -r '.auto_merge' "$RS_GH/pr-44.json")" "null"
	# Only the PR on this run's release branch is touched.
	assert_equal "$(jq -r '.auto_merge.merge_method' "$RS_GH/pr-45.json")" "squash"
}

@test "final fixes (Sol P1): a successful run never holds" {
	run evaluate_hold '{
		"job.status": "success",
		"steps.revalidate.outputs.pr-number": "42",
		"steps.stash-tooling.outputs.digest": ""
	}'
	assert_success
	assert_output "false 42"
}

@test "final fixes (Sol P2): the hold runs after Write summary, right before the final recheck" {
	run "$PY" - "$WORKFLOW" "$HOLD_NAME" <<'PY'
import sys

import yaml

steps = yaml.safe_load(open(sys.argv[1]))["jobs"]["version-pr"]["steps"]
names = [s.get("name") for s in steps]
hold = names.index(sys.argv[2])
assert names.index("Write summary") < hold, names[-4:]
assert names[hold + 1] == "Recheck harden-runner agent", names[-4:]
assert hold + 2 == len(names), names[-4:]
PY
	assert_success
}

@test "final fixes (Sol P2): a failed Write summary after a successful enable still holds" {
	run evaluate_hold '{
		"job.status": "failure",
		"steps.check-pr.outputs.pr-number": "42",
		"steps.verify-pr.outputs.ready": "true",
		"steps.stash-tooling.outputs.digest": ""
	}'
	assert_success
	assert_output "true 42"
}

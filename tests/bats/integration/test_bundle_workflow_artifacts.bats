#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Contract tests for bundle workflow artifacts and deploy-site-with-reports (#226)
#
# The deploy trigger tests (#1739) run the workflow's own "Refuse an untrusted
# deploy trigger" step on the event fixtures under tests/fixtures/deploy-trigger:
# tests/helpers/deploy_trigger_workflow.py renders the step's env: from a
# fixture as the runner does, executes its run: text and reports what the
# workflow goes on to do.

load "../../helpers/common"

DEPLOY_WORKFLOW="${PROJECT_ROOT}/.github/workflows/reusable-deploy-site-with-reports.yml"
TRIGGER_HELPER="${PROJECT_ROOT}/tests/helpers/deploy_trigger_workflow.py"
TRIGGER_FIXTURES="${PROJECT_ROOT}/tests/fixtures/deploy-trigger"

# _trigger_run KIND NAME: run the workflow on one fixture.
_trigger_run() {
	run "$PY" "$TRIGGER_HELPER" run "$DEPLOY_WORKFLOW" "${TRIGGER_FIXTURES}/$1/$2.json"
}

# _assert_trigger_refused NAME MESSAGE: the build job fails at the check with
# one error, checks nothing out, keeps its final recheck, and deploy is skipped.
_assert_trigger_refused() {
	_trigger_run refused "$1"
	assert_success
	assert_line --index 0 "build trigger check: exit 1"
	assert_line --index 1 --partial "build trigger check: ::error title=deploy trigger refused::"
	assert_line --index 1 --partial "$2"
	assert_line --index 2 "build runner files written: none"
	assert_line --index 3 "build steps after the refusal: Recheck harden-runner agent"
	assert_line --index 4 "deploy job: not reached (build did not succeed)"
	[ "${#lines[@]}" -eq 5 ]
}

@test "bundle-workflow-artifacts action: references script not inline shell" {
	local action="${PROJECT_ROOT}/.github/actions/bundle-workflow-artifacts/action.yml"
	run grep -q 'bundle-workflow-artifacts.sh' "$action"
	assert_success
	run awk '
		/^    - name: Bundle workflow artifacts/ { in_bundle = 1 }
		in_bundle && /^    - name:/ && $0 !~ /Bundle workflow artifacts/ { exit 0 }
		in_bundle && /run: \|/ { exit 1 }
		END { exit 0 }
	' "$action"
	assert_success
}

@test "bundle-workflow-artifacts action: exposes bundle outputs" {
	local action="${PROJECT_ROOT}/.github/actions/bundle-workflow-artifacts/action.yml"
	run grep -q 'files-bundled' "$action"
	assert_success
	run grep -q 'bundles-applied' "$action"
	assert_success
	run grep -q 'bundle-warnings' "$action"
	assert_success
}

@test "bundle-workflow-artifacts action: passes GH_TOKEN for gh CLI" {
	local action="${PROJECT_ROOT}/.github/actions/bundle-workflow-artifacts/action.yml"
	run awk '
		/^    - name: Bundle workflow artifacts/ { in_bundle = 1 }
		in_bundle && /^    - name:/ && $0 !~ /Bundle workflow artifacts/ { in_bundle = 0 }
		in_bundle && /GH_TOKEN: \$\{\{ github\.token \}\}/ { gh_token = 1 }
		in_bundle && /GITHUB_TOKEN:/ { github_token = 1 }
		END { exit !(gh_token && !github_token) }
	' "$action"
	assert_success
}

@test "reusable-deploy-site-with-reports: build job has actions permission" {
	# actions: write (implies read) so it can both resolve/download workflow
	# artifacts for bundling and prune stale same-run Pages artifacts (#415).
	local workflow="${PROJECT_ROOT}/.github/workflows/reusable-deploy-site-with-reports.yml"
	run awk '
		/^  build:/ { in_build = 1 }
		/^  deploy:/ { in_build = 0 }
		in_build && /actions: (read|write)/ { actions = 1 }
		in_build && /contents: read/ { contents = 1 }
		END { exit !(actions && contents) }
	' "$workflow"
	assert_success
}

@test "reusable-deploy-site-with-reports: bundles after build and before upload" {
	local workflow="${PROJECT_ROOT}/.github/workflows/reusable-deploy-site-with-reports.yml"
	run awk '
		/^  build:/ { in_build = 1 }
		/^  deploy:/ { in_build = 0 }
		in_build && /name: Build site/ { build = NR }
		in_build && /name: Bundle workflow artifacts/ { bundle = NR }
		in_build && /name: Prepare and upload artifact/ { upload = NR }
		END { exit !(build > 0 && bundle > 0 && upload > 0 && build < bundle && bundle < upload) }
	' "$workflow"
	assert_success
}

@test "reusable-deploy-site-with-reports: uses official Pages deploy actions" {
	local workflow="${PROJECT_ROOT}/.github/workflows/reusable-deploy-site-with-reports.yml"
	run grep -q 'actions/deploy-pages@' "$workflow"
	assert_success
	run grep -q 'bundle-workflow-artifacts' "$workflow"
	assert_success
}

@test "reusable-deploy-site-with-reports: build job does not run configure-pages" {
	# configure-pages calls GET /repos/{owner}/{repo}/pages, which needs Pages
	# access on a private repository. build has no Pages permission (#1447).
	local workflow="${PROJECT_ROOT}/.github/workflows/reusable-deploy-site-with-reports.yml"
	run awk '
		/^  build:/ { in_build = 1; next }
		/^  [A-Za-z0-9_-]+:/ { in_build = 0 }
		in_build && /uses: *["'\'']?actions\/configure-pages@/ { found = 1 }
		END { exit found }
	' "$workflow"
	assert_success
	# build calls this composite, so it must not configure Pages either.
	run grep -c 'actions/configure-pages@' \
		"${PROJECT_ROOT}/.github/actions/deploy-pages/action.yml"
	assert_output "0"
}

@test "reusable-deploy-site-with-reports: build job holds no Pages permission" {
	local workflow="${PROJECT_ROOT}/.github/workflows/reusable-deploy-site-with-reports.yml"
	run awk '
		/^  build:/ { in_build = 1; next }
		/^  [A-Za-z0-9_-]+:/ { in_build = 0 }
		in_build && /^      pages:/ { found = 1 }
		# An inline value such as write-all or { pages: read } would grant
		# Pages access without a block-style pages: key.
		in_build && /^    permissions: *[^ #]/ { found = 1 }
		END { exit found }
	' "$workflow"
	assert_success
}

@test "reusable-deploy-site-with-reports: deploy job runs configure-pages before deploy-pages" {
	local workflow="${PROJECT_ROOT}/.github/workflows/reusable-deploy-site-with-reports.yml"
	run awk '
		/^  deploy:/ { in_deploy = 1; next }
		/^  [A-Za-z0-9_-]+:/ { in_deploy = 0 }
		in_deploy && /^      pages: write/ { pages = 1 }
		# Anchored so a commented-out step does not count as present.
		in_deploy && /^ +(- )?name: Checkout and harden/ { harden = NR }
		in_deploy && /^ +(- )?uses: actions\/configure-pages@/ { configure = NR; count++ }
		in_deploy && /^ +(- )?uses: actions\/deploy-pages@/ { deploy = NR }
		END {
			exit !(pages && count == 1 && harden > 0 && deploy > 0 \
				&& harden < configure && configure < deploy)
		}
	' "$workflow"
	assert_success
}

@test "reusable-deploy-site-with-reports: the configure-pages step is unconditional" {
	# A step switched off with if: or allowed to fail would pass the placement
	# test while skipping the Pages check.
	local workflow="${PROJECT_ROOT}/.github/workflows/reusable-deploy-site-with-reports.yml"
	run awk '
		/^      - / { in_step = 0 }
		/^      - name: Configure Pages$/ { in_step = 1; seen = 1; next }
		in_step && /^ +(if|continue-on-error):/ { bad = 1 }
		END { exit !(seen && !bad) }
	' "$workflow"
	assert_success
}

@test "reusable-deploy-site-with-reports: shared pages concurrency group" {
	local workflow="${PROJECT_ROOT}/.github/workflows/reusable-deploy-site-with-reports.yml"
	run grep -q 'group: pages-${{ github.repository }}-${{ github.ref }}' "$workflow"
	assert_success
}

@test "reusable-deploy-site-with-reports: build job checkout order" {
	local workflow="${PROJECT_ROOT}/.github/workflows/reusable-deploy-site-with-reports.yml"
	run egress_tooling_checkout_order_ok "$workflow" "build"
	assert_success
}

@test "reusable-deploy-site-with-reports: exposes page-url output" {
	local workflow="${PROJECT_ROOT}/.github/workflows/reusable-deploy-site-with-reports.yml"
	run grep -q 'jobs.deploy.outputs.page-url' "$workflow"
	assert_success
}

@test "reusable-deploy-site-with-reports: per-job allowed-endpoints inputs" {
	local workflow="${PROJECT_ROOT}/.github/workflows/reusable-deploy-site-with-reports.yml"
	run grep -q 'allowed-endpoints-build:' "$workflow"
	assert_success
	run grep -q 'allowed-endpoints-deploy:' "$workflow"
	assert_success
	run grep -q 'inputs.allowed-endpoints-build' "$workflow"
	assert_success
	run grep -q 'inputs.allowed-endpoints-deploy' "$workflow"
	assert_success
}

@test "reusable-deploy-site-with-reports: no inline shell in build job" {
	local workflow="${PROJECT_ROOT}/.github/workflows/reusable-deploy-site-with-reports.yml"
	run awk '
		/^  build:/ { in_build = 1 }
		/^  deploy:/ { in_build = 0 }
		# The generated harden-runner agent check and recheck (#1203), the
		# unknown-preset check (#1624) and the deploy trigger check (#1739) are
		# drift-checked, and so is the check step of the generated
		# tooling-app-mint block (#1622), which validate-tooling-token.sh also
		# holds to its exact text.
		/# lgtm-ci-inline:begin tooling-app-mint$/ { in_mint = 1 }
		/# lgtm-ci-inline:end tooling-app-mint$/ { in_mint = 0 }
		pending && !/# lgtm-ci-inline:begin ((verify|recheck)-harden-runner-agent|fail-unknown-egress-preset|refuse-untrusted-deploy-trigger|stop-on-enterprise-server)$/ { inline = 1 }
		{ pending = 0 }
		in_build && !in_mint && /run: \|/ { pending = 1 }
		END { exit inline }
	' "$workflow"
	assert_success
}

@test "deploy trigger: the check is unconditional and precedes every checkout in both jobs" {
	require_python_yaml
	run "$PY" "$TRIGGER_HELPER" placement "$DEPLOY_WORKFLOW"
	assert_success
	assert_line --index 0 --partial "build: trigger check after 3 hardening steps"
	assert_line --index 0 --partial "first checkout 'Checkout repository'"
	assert_line --index 1 --partial "deploy: trigger check after 3 hardening steps"
	assert_line --index 1 --partial "first checkout 'Checkout repository'"
	[ "${#lines[@]}" -eq 2 ]
}

@test "deploy trigger: the check reads only the github context and the commit-sha input" {
	# No secret, no token and no caller input other than commit-sha reaches
	# the step, in either job. This workflow builds, so it has no MORE_EVENTS.
	run awk '
		/^      - name: / { in_step = 0; in_env = 0 }
		/^      - name: Refuse an untrusted deploy trigger$/ { in_step = 1; steps++ }
		in_step && /^        env:$/ { in_env = 1; next }
		in_step && in_env && /^        [a-z-]+:/ { in_env = 0 }
		in_step && in_env {
			keys++
			if ($0 == "          MORE_EVENTS: \"\"") { none++; next }
			if ($0 !~ /: \$\{\{ (github\.(event_name|repository|repository_id|event\.workflow_run\.[a-z_.]+)|inputs\.commit-sha) \}\}$/) {
				bad = 1
			}
		}
		END { exit !(steps == 2 && keys == 18 && none == 2 && !bad) }
	' "$DEPLOY_WORKFLOW"
	assert_success
}

@test "deploy trigger: the fixture matrix covers every accepted and refused case" {
	local expected name
	expected="$(printf '%s\n' push schedule workflow-dispatch workflow-run-push \
		workflow-run-schedule workflow-run-workflow-dispatch)"
	run bash -c 'cd "$1/accepted" && ls *.json | sed "s/\.json$//"' _ "$TRIGGER_FIXTURES"
	assert_output "$expected"
	run bash -c 'cd "$1/golden" && ls *.txt | sed "s/\.txt$//"' _ "$TRIGGER_FIXTURES"
	assert_output "$expected"
	for name in missing-event-name missing-repository pull-request pull-request-target \
		release workflow-run-branch-name-as-commit workflow-run-fork-push-event \
		workflow-run-fork-same-branch workflow-run-malformed-head-repository \
		workflow-run-missing-event workflow-run-missing-head-repository \
		workflow-run-missing-head-sha workflow-run-missing-repository-id \
		workflow-run-nested-workflow-run workflow-run-other-commit \
		workflow-run-pull-request workflow-run-pull-request-target \
		workflow-run-same-name-other-id; do
		[ -f "${TRIGGER_FIXTURES}/refused/${name}.json" ]
	done
	run bash -c 'ls "$1/refused"/*.json | wc -l | tr -d " "' _ "$TRIGGER_FIXTURES"
	assert_output "18"
}

@test "deploy trigger: every accepted fixture gives byte-identical output (golden)" {
	# What a valid caller gets: the one line the check prints, nothing in the
	# runner's command files, the ref the checkout takes, the commit the
	# bundler resolves artifacts for, and a deploy job that runs.
	require_python_yaml
	local fixture name
	for fixture in "${TRIGGER_FIXTURES}"/accepted/*.json; do
		name="$(basename "$fixture" .json)"
		"$PY" "$TRIGGER_HELPER" run "$DEPLOY_WORKFLOW" "$fixture" \
			>"${BATS_TEST_TMPDIR}/${name}.txt"
		run cmp "${BATS_TEST_TMPDIR}/${name}.txt" "${TRIGGER_FIXTURES}/golden/${name}.txt"
		assert_success
	done
}

@test "deploy trigger: an accepted run checks out the commit a valid caller asked for" {
	require_python_yaml
	local main="1111111111111111111111111111111111111111"
	local head="2222222222222222222222222222222222222222"
	# Direct events default to github.sha.
	_trigger_run accepted push
	assert_line "build checkout ref: ${main}"
	assert_line "build bundle commit-sha: ${main}"
	# workflow_run with the triggering head commit: that commit.
	_trigger_run accepted workflow-run-push
	assert_line "build checkout ref: ${head}"
	assert_line "build bundle commit-sha: ${head}"
	assert_line "deploy job: reached"
}

@test "deploy trigger: workflow_run without commit-sha checks out and bundles the triggering head" {
	require_python_yaml
	local head="2222222222222222222222222222222222222222"
	_trigger_run accepted workflow-run-workflow-dispatch
	assert_success
	assert_line "build checkout ref: ${head}"
	assert_line "build bundle commit-sha: ${head}"
}

@test "deploy trigger: every refused fixture fails before checkout and never reaches deploy" {
	require_python_yaml
	local fixture
	for fixture in "${TRIGGER_FIXTURES}"/refused/*.json; do
		_assert_trigger_refused "$(basename "$fixture" .json)" "This job stops before its checkout"
		refute_output --partial "checkout ref"
		refute_output --partial "job: reached"
		refute_output --partial "deploy trigger accepted"
	done
}

@test "deploy trigger: a fork is refused whatever its branch or event says" {
	require_python_yaml
	local message="head repository 'example-fork/site' (id '2700159') is not this repository 'example-org/site' (id '1296269')"
	# A fork pull request from a branch named like the deployed one.
	_assert_trigger_refused workflow-run-fork-same-branch "$message"
	_assert_trigger_refused workflow-run-fork-push-event "$message"
	_assert_trigger_refused workflow-run-same-name-other-id \
		"head repository 'example-org/site' (id '2700159') is not this repository"
}

@test "deploy trigger: a missing or malformed head repository is refused" {
	require_python_yaml
	_assert_trigger_refused workflow-run-missing-head-repository \
		"names no usable head repository (name '', id '')"
	# The forged workflow command in the name is shown with ? and adds no line.
	_assert_trigger_refused workflow-run-malformed-head-repository \
		"names no usable head repository (name 'site???warning??forged', id '1296269')"
	_assert_trigger_refused workflow-run-missing-repository-id \
		"this repository's id '' is missing or malformed"
	_assert_trigger_refused missing-repository "this repository's name '' is missing or malformed"
}

@test "deploy trigger: pull request triggers and nested or unknown events are refused" {
	require_python_yaml
	_assert_trigger_refused pull-request "the event 'pull_request' is not one this workflow deploys for"
	_assert_trigger_refused pull-request-target \
		"the event 'pull_request_target' is not one this workflow deploys for"
	_assert_trigger_refused release "the event 'release' is not one this workflow deploys for"
	_assert_trigger_refused missing-event-name "the event '' is not one this workflow deploys for"
	_assert_trigger_refused workflow-run-pull-request \
		"the triggering run was started by the event 'pull_request'"
	_assert_trigger_refused workflow-run-pull-request-target \
		"the triggering run was started by the event 'pull_request_target'"
	_assert_trigger_refused workflow-run-nested-workflow-run \
		"the triggering run was started by the event 'workflow_run'"
	_assert_trigger_refused workflow-run-missing-event "the triggering run was started by the event ''"
}

@test "deploy trigger: a workflow_run commit-sha must be the triggering head commit" {
	require_python_yaml
	local head="2222222222222222222222222222222222222222"
	_assert_trigger_refused workflow-run-other-commit \
		"commit-sha '3333333333333333333333333333333333333333' is not the triggering run's head commit '${head}'"
	_assert_trigger_refused workflow-run-branch-name-as-commit \
		"commit-sha 'main' is not the triggering run's head commit '${head}'"
	_assert_trigger_refused workflow-run-missing-head-sha \
		"the triggering run's head commit '' is missing or malformed"
}

@test "deploy trigger: deploy depends on build alone and sets no condition of its own" {
	# The refusal fails build; deploy is unreachable only while it needs build
	# and no if: overrides the implicit success().
	run awk '
		/^  deploy:/ { in_deploy = 1; next }
		/^  [A-Za-z0-9_-]+:/ { in_deploy = 0 }
		in_deploy && /^    needs: build$/ { needs = 1 }
		in_deploy && /^    if:/ { condition = 1 }
		END { exit !(needs && !condition) }
	' "$DEPLOY_WORKFLOW"
	assert_success
}

@test "example turbo-themes manifest: valid JSON with expected bundles" {
	local manifest="${PROJECT_ROOT}/examples/bundle-manifest-turbo-themes.json"
	run jq -e '.bundles | length >= 5' "$manifest"
	assert_success
	run jq -e '.bundles[] | select(.dest == "coverage")' "$manifest"
	assert_success
}

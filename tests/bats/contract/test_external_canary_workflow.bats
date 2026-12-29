#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Contract for the external consumer canary workflow (#1074).
#
# The canary is a caller workflow that runs with a token for a foreign
# repository, so it must harden before anything else, allow only the GitHub
# API, resolve nothing through a caller-local action path, mint one
# fixture-scoped App token from two named secrets, and keep its header's
# gate / informational lists in step with the classification in
# scripts/ci/actions/external-canary.sh.

load "../../helpers/common"

WORKFLOW="${PROJECT_ROOT}/.github/workflows/external-consumer-canary.yml"
SCRIPT="${PROJECT_ROOT}/scripts/ci/actions/external-canary.sh"
VALIDATOR="${PROJECT_ROOT}/scripts/ci/actions/validate-harden-runner-action-ref.sh"
PRESETS="${PROJECT_ROOT}/scripts/ci/lib/egress/presets.sh"
SYNC="${PROJECT_ROOT}/scripts/ci/egress/sync-workflow-presets.sh"

# Runner *file* for calling functions of the script. Under kcov (CI
# coverage) `bash -c "source ..."` leaves BASH_SOURCE unbound and the
# script's `set -u` aborts; a script file keeps it bound (see
# test_egress_presets_rendered.bats). Usage: bash "$CANARY_EVAL" '<cmd>'
_write_canary_eval() {
	export CANARY_EVAL="${BATS_TEST_TMPDIR}/canary-eval.sh"
	printf '%s\n' '# shellcheck disable=SC1090' 'source "$SCRIPT"' 'eval "$1"' >"$CANARY_EVAL"
}

setup() {
	export SCRIPT
	_write_canary_eval
}

# Names listed under one header comment of the workflow (indented `#   `
# continuation lines up to the next non-continuation line).
_header_list() {
	awk -v header="$1" '
		index($0, header) { on = 1; next }
		on && /^#   / { sub(/^#   /, ""); print; next }
		on { exit }
	' "$WORKFLOW" | tr ' ' '\n' | sed '/^$/d' | sort
}

@test "external-canary workflow: first step of every job is the pinned direct harden-runner in block mode" {
	local harden_sha
	harden_sha="$(sed -nE "s/^HARDEN_SHA='([a-f0-9]{40})'.*/\1/p" "$VALIDATOR" | head -1)"
	[[ -n "$harden_sha" ]]
	# In the decide and the canary job, the first `uses:` after `steps:` is
	# harden-runner at the validator's SHA, and there is no other one.
	run awk '/^    steps:/ { on = 1; next } on && /uses:/ { sub(/ #.*/, ""); print; on = 0 }' "$WORKFLOW"
	assert_output "$(printf "        uses: step-security/harden-runner@${harden_sha}\n%.0s" 1 2)"
	run grep -c 'uses: step-security/harden-runner@' "$WORKFLOW"
	assert_output "2"
	# Block unless the caller's LGTM_CI_EGRESS_POLICY opts out (#1790).
	run grep -cxF "          egress-policy: \${{ vars.LGTM_CI_EGRESS_POLICY == 'audit' && 'audit' || 'block' }}" "$WORKFLOW"
	assert_output "2"
}

@test "external-canary workflow: harden-runner allowlist is the external-canary preset from the env map" {
	run grep -F "allowed-endpoints:" "$WORKFLOW"
	assert_success
	run grep -cF "\${{ fromJSON(env.LGTM_CI_EGRESS_PRESETS)['external-canary'] }}" "$WORKFLOW"
	assert_output "2"
	# The preset exists, is exactly the GitHub API pair, and the embedded map is current.
	run bash -c "source '$PRESETS' && egress_preset_endpoints external-canary"
	assert_success
	assert_output "$(printf 'github.com:443\napi.github.com:443')"
	run bash "$SYNC" --check
	assert_success
	run grep -cF "# lgtm-ci-egress-presets:begin" "$WORKFLOW"
	assert_output "1"
	run grep -F '"external-canary":"github.com:443 api.github.com:443"' "$WORKFLOW"
	assert_success
}

@test "external-canary workflow: references no caller-local or tooling action path" {
	run grep -E '\./\.github/actions|\.lgtm-ci-tooling|lgtm-hq/lgtm-ci/\.github/actions' "$WORKFLOW"
	refute_output
}

@test "external-canary workflow: shell logic lives in the script, not inline" {
	# The blocks are the generated harden-runner agent check and the end-of-job
	# recheck (#1203) of both jobs, and the pre-publish recheck before the
	# canary run (#1551), kept in sync with their source scripts by
	# sync_inline_blocks.py.
	run grep -E '^        run: ' "$WORKFLOW"
	assert_output "$(printf '%s\n' \
		'        run: |' \
		'        run: python3 -I scripts/ci/canary/run_mode.py' \
		'        run: |' \
		'        run: |' \
		'        run: |' \
		'        run: bash scripts/ci/actions/external-canary.sh "$CANDIDATE_REF"' \
		'        run: bash scripts/ci/actions/external-canary.sh --cleanup' \
		'        run: |')"
	run grep -A1 -F '        run: |' "$WORKFLOW"
	assert_line --index 1 --partial '# lgtm-ci-inline:begin verify-harden-runner-agent'
	assert_line --index 4 --partial '# lgtm-ci-inline:begin recheck-harden-runner-agent'
	assert_line --index 7 --partial '# lgtm-ci-inline:begin verify-harden-runner-agent'
	assert_line --index 10 --partial '# lgtm-ci-inline:begin recheck-harden-runner-agent'
	assert_line --index 13 --partial '# lgtm-ci-inline:begin recheck-harden-runner-agent'
	run grep -F 'run: bash scripts/ci/actions/external-canary.sh "$CANDIDATE_REF"' "$WORKFLOW"
	assert_success
	assert_file_exists "$SCRIPT"
}

@test "external-canary workflow: fixture token is a pinned App mint scoped to the fixture, fed to the canary step" {
	# One immutable App mint; pinning validators cover the release version.
	run grep -c 'uses: actions/create-github-app-token@' "$WORKFLOW"
	assert_output "1"
	run grep -E 'uses: actions/create-github-app-token@[0-9a-f]{40}( |$)' "$WORKFLOW"
	assert_success
	# Fixture repository and the three write permissions only.
	local block
	block="$(awk '/^      - name: Create fixture App installation token$/ { on = 1 } on && /^      - name: Run external consumer canary$/ { exit } on { print }' "$WORKFLOW")"
	[[ -n "$block" ]]
	# Exactly these `with:` inputs (no skip-token-revoke, no extra permission).
	run grep -E '^          [a-z-]+: ' <<<"$block"
	assert_output "$(printf '%s\n' \
		'          app-id: ${{ secrets.EXTERNAL_FIXTURE_APP_ID }}' \
		'          private-key: ${{ secrets.EXTERNAL_FIXTURE_APP_PRIVATE_KEY }}' \
		'          owner: TurboCoder13' \
		'          repositories: lgtm-ci-consumer-fixture' \
		'          permission-actions: write' \
		'          permission-contents: write' \
		'          permission-workflows: write')"
	run grep -F 'id: fixture-token' <<<"$block"
	assert_success
	# The decide job drops forks, which cannot read the secrets, so the mint has
	# no condition. The script names what is missing when it failed.
	run grep -F 'repo.fork' <<<"$block"
	refute_output
	run grep -F 'continue-on-error: true' <<<"$block"
	assert_success
	run grep -F 'GH_TOKEN is required for a full run' "$SCRIPT"
	assert_success
	# The mint precedes the canary step, which reads only its output.
	local mint_line run_line
	mint_line="$(grep -n '^      - name: Create fixture App installation token$' "$WORKFLOW" | cut -d: -f1)"
	run_line="$(grep -n '^      - name: Run external consumer canary$' "$WORKFLOW" | cut -d: -f1)"
	[[ -n "$mint_line" && -n "$run_line" && "$mint_line" -lt "$run_line" ]]
	local canary_step
	canary_step="$(awk '/^      - name: Run external consumer canary$/ { on = 1; print; next } on && /^      - name: / { exit } on { print }' "$WORKFLOW")"
	[[ -n "$canary_step" ]]
	run grep -F 'GH_TOKEN: ${{ steps.fixture-token.outputs.token }}' <<<"$canary_step"
	assert_success
}

@test "external-canary workflow: two named App secrets, no PAT, no secrets: inherit, no fixture write via GITHUB_TOKEN" {
	run grep -o 'secrets\.[A-Z_]*' "$WORKFLOW"
	assert_output "$(printf 'secrets.EXTERNAL_FIXTURE_APP_ID\nsecrets.EXTERNAL_FIXTURE_APP_PRIVATE_KEY')"
	run grep -F 'EXTERNAL_FIXTURE_TOKEN' "$WORKFLOW" "$SCRIPT"
	refute_output
	run grep -E "^[[:space:]]+secrets: inherit" "$WORKFLOW"
	refute_output
	run grep -cE '^permissions: \{\}$' "$WORKFLOW"
	assert_output "1"
	# Both jobs are read-only: contents (ref, scripts), pull-requests (state,
	# changed files), actions (stale-ref owner status, earlier runs) and checks
	# (stale-ref dispatch record, recorded verdict).
	run awk '/^    permissions:/ { on = 1; next } on && /^      [a-z-]+:/ { print } on && !/^      / { on = 0 }' "$WORKFLOW"
	assert_output "$(printf '      contents: read\n      pull-requests: read\n      actions: read\n      checks: read\n%.0s' 1 2)"
}

@test "external-canary workflow: runs on every pull_request and on workflow_dispatch(ref), with no paths filter" {
	run grep -cE '^  workflow_dispatch:$' "$WORKFLOW"
	assert_output "1"
	run grep -cE '^      ref:$' "$WORKFLOW"
	assert_output "1"
	run grep -F "    types: [opened, synchronize, reopened, ready_for_review, labeled]" "$WORKFLOW"
	assert_success
	# No `paths:` filter, so the check reports on every PR. A run without work
	# shows it as skipped (tests/python/canary/test_workflow.py).
	run grep -E '^    paths' "$WORKFLOW"
	refute_output
	run grep -E '^  (push|schedule|merge_group):' "$WORKFLOW"
	refute_output
}

@test "external-canary workflow: passes the decision inputs (event, PR number, labels) to the scripts" {
	run grep -F "EVENT_NAME: \${{ github.event_name }}" "$WORKFLOW"
	assert_success
	run grep -F "PR_NUMBER: \${{ github.event.pull_request.number }}" "$WORKFLOW"
	assert_success
	run grep -F "PR_LABELS: \${{ join(github.event.pull_request.labels.*.name, ',') }}" "$WORKFLOW"
	assert_success
	run grep -F "EVENT_ACTION: \${{ github.event.action }}" "$WORKFLOW"
	assert_success
	run grep -F "EVENT_LABEL: \${{ github.event.label.name }}" "$WORKFLOW"
	assert_success
	# Supersede older PR heads; every manual dispatch keys on its run ID (#1352).
	run grep -F "github.event_name == 'pull_request' && github.event.pull_request.number || github.run_id }}" "$WORKFLOW"
	assert_success
	run grep -F "inputs.ref || github.ref }}" "$WORKFLOW"
	assert_failure
	# The two labels the script honours are named in the header.
	run grep -F "needs-external-canary" "$WORKFLOW"
	assert_success
	run grep -F "canary-informational" "$WORKFLOW"
	assert_success
}

@test "external-canary workflow: header gate list equals the script's expected-gate list" {
	local listed expected
	listed="$(_header_list "Gate workflows (")"
	expected="$(env -u CANARY_EXPECTED_GATES bash "$CANARY_EVAL" "printf '%s\n' \$CANARY_EXPECTED_GATES | sort")"
	[[ -n "$listed" && -n "$expected" ]]
	run diff <(printf '%s\n' "$expected") <(printf '%s\n' "$listed")
	assert_output ""
	local name
	while IFS= read -r name; do
		run bash "$CANARY_EVAL" "classify_workflow '${name}.yml'"
		assert_output "$(printf 'gate\tsuccess')"
	done <<<"$listed"
}

@test "external-canary workflow: header informational and manual lists match the script's classification" {
	local name listed expected
	while IFS= read -r name; do
		[[ -n "$name" ]] || continue
		run bash "$CANARY_EVAL" "classify_workflow '${name}.yml' | cut -f1"
		assert_output "informational"
	done < <(_header_list "Informational workflows (")
	while IFS= read -r name; do
		[[ -n "$name" ]] || continue
		run bash "$CANARY_EVAL" "classify_workflow '${name}.yml' | cut -f1"
		assert_output "manual"
	done < <(_header_list "Manual workflows (")
	# Every non-gate arm of the script is listed in one of the two headers.
	listed="$( (_header_list "Informational workflows ("; _header_list "Manual workflows (") | sort)"
	expected="$(sed -nE 's/^\t([a-z0-9-]+\.yml( \| [a-z0-9-]+\.yml)*)\)$/\1/p' "$SCRIPT" | tr ' ' '\n' | grep -v '^|$' | sed 's/\.yml$//' | sort)"
	[[ -n "$expected" ]]
	run diff <(printf '%s\n' "$expected") <(printf '%s\n' "$listed")
	assert_output ""
}

@test "external-canary workflow: cancels superseded PR heads with always-run fixture cleanup" {
	# Every event but needs-external-canary, which waits (test_workflow.py).
	run grep -F "\${{ github.event.action != 'labeled' || github.event.label.name != 'needs-external-canary' }}" "$WORKFLOW"
	assert_success
	run grep -F "if: always() && steps.fixture-token.outputs.token != ''" "$WORKFLOW"
	assert_success
	run grep -F 'run: bash scripts/ci/actions/external-canary.sh --cleanup' "$WORKFLOW"
	assert_success
	# Cleanup uses the fixture token for refs and github.token for owner runs.
	run sed -n '/      - name: Cancel unfinished fixture runs and clean up ref/,$p' "$WORKFLOW"
	assert_output --partial 'LGTM_CI_TOKEN: ${{ github.token }}'
}

@test "external-canary workflow: job limit and stale-ref cleanup settings match the script, for both steps" {
	local minutes name value
	# The sweep's job-time check assumes the job's own timeout-minutes (#1656).
	minutes="$(sed -nE '/^  canary:$/,$s/^    timeout-minutes: ([0-9]+)$/\1/p' "$WORKFLOW")"
	[[ -n "$minutes" ]]
	run env -u CANARY_JOB_TIMEOUT_MINUTES bash "$CANARY_EVAL" 'printf "%s\n" "$CANARY_JOB_TIMEOUT_MINUTES"'
	assert_output "$minutes"
	# Job-level env, so the canary step (and its EXIT trap) and the always-run
	# cleanup step read the same values; the script's defaults agree.
	for name in CANARY_NEVER_STARTED_PRUNE_HOURS CANARY_SWEEP_MAX_REFS CANARY_SWEEP_BUDGET_SECONDS; do
		value="$(awk -v key="      ${name}: " '
			/^    env:$/ { on = 1; next }
			on && /^    [a-z]/ { exit }
			on && index($0, key) == 1 { sub(key, ""); gsub(/\047/, ""); print }
		' "$WORKFLOW")"
		[[ -n "$value" ]]
		run env -u "$name" bash "$CANARY_EVAL" "printf '%s\n' \"\$${name}\""
		assert_output "$value"
		# Set once, at job level: no step overrides it.
		run grep -c "^ *${name}:" "$WORKFLOW"
		assert_output 1
	done
}

@test "external-canary workflow: release evidence names match the reusable and hook runner" {
	local proof="$PROJECT_ROOT/scripts/ci/canary/release.sh"
	local reusable="$PROJECT_ROOT/.github/workflows/reusable-release-version-pr.yml"
	local hook="$PROJECT_ROOT/scripts/ci/release/run-version-update-hook.sh"
	local name marker='Version hook denied write to read-only release tooling.'
	for name in 'Create Version PR' 'Prepare version update hook' 'Run version update hook'; do
		grep -Fxq "    name: $name" "$reusable"
		grep -Fq "\"$name\"" "$proof"
	done
	for name in 'Run repo-specific version update script' 'Verify published version PR' \
		'Download version update changes' 'Apply version update changes' \
		'Publish version PR from the validated head' 'Create or update version PR'; do
		grep -Fxq "      - name: $name" "$reusable"
		grep -Fq "\"$name\"" "$proof"
	done
	grep -Fq "::error::$marker\"" "$hook"
	grep -Fq "\"$marker\"" "$proof"
}

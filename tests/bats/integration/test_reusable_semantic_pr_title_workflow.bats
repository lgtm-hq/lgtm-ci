#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Contract tests for reusable-semantic-pr-title workflow

load "../../helpers/common"

WORKFLOW="${PROJECT_ROOT}/.github/workflows/reusable-semantic-pr-title.yml"
SCRIPT="${PROJECT_ROOT}/scripts/ci/actions/prepare-semantic-pr-lists.sh"

@test "reusable-semantic-pr-title: passes types via prepare step output" {
	local expected='          types: ${{ steps.prepare.outputs.types }}'

	run grep -E '^[[:space:]]+types: \$\{\{ steps\.prepare\.outputs\.types \}\}$' \
		"$WORKFLOW"
	assert_success
	assert_equal "$expected" "$output"
}

@test "reusable-semantic-pr-title: does not pass raw types input to action" {
	run grep -E '^[[:space:]]+types: \$\{\{ inputs\.types \}\}$' "$WORKFLOW"
	assert_failure
}

@test "reusable-semantic-pr-title: passes scopes via prepare step output" {
	local expected='          scopes: ${{ steps.prepare.outputs.scopes }}'

	run grep -E '^[[:space:]]+scopes: \$\{\{ steps\.prepare\.outputs\.scopes \}\}$' \
		"$WORKFLOW"
	assert_success
	assert_equal "$expected" "$output"
}

@test "reusable-semantic-pr-title: does not pass raw scopes input to action" {
	run grep -E '^[[:space:]]+scopes: \$\{\{ inputs\.scopes \}\}$' "$WORKFLOW"
	assert_failure
}

@test "reusable-semantic-pr-title: prepare step runs tooling script" {
	local expected='        run: bash .lgtm-ci-tooling/scripts/ci/actions/prepare-semantic-pr-lists.sh'

	run grep -F 'bash .lgtm-ci-tooling/scripts/ci/actions/prepare-semantic-pr-lists.sh' \
		"$WORKFLOW"
	assert_success
	assert_equal "$expected" "$output"
}

@test "reusable-semantic-pr-title: checks out lgtm-ci tooling path" {
	local expected='          path: .lgtm-ci-tooling'

	run grep -F 'path: .lgtm-ci-tooling' "$WORKFLOW"
	assert_success
	assert_equal "$expected" "$output"
}

@test "reusable-semantic-pr-title: checks out tooling scripts via sparse-checkout" {
	local expected_key='          sparse-checkout: |'
	local expected_entry='            scripts/ci/'

	run grep -F 'sparse-checkout: |' "$WORKFLOW"
	assert_success
	assert_equal "$expected_key" "$output"

	run grep -E '^            scripts/ci/$' "$WORKFLOW"
	assert_success
	assert_equal "$expected_entry" "$output"
}

@test "reusable-semantic-pr-title: checks out post-pr-comment via sparse-checkout" {
	run grep -F '.github/actions/post-pr-comment' "$WORKFLOW"
	assert_success
}

@test "reusable-semantic-pr-title: types input default is empty" {
	run awk '/^      types:$/{show=1;next} show&&/^      [a-z]/ {exit} show{print}' \
		"$WORKFLOW"
	assert_success
	assert_output --partial 'default: ""'
}

@test "reusable-semantic-pr-title: post-failure-comment defaults to true" {
	run awk '/^      post-failure-comment:$/{show=1;next} show&&/^      [a-z]/ {exit} show{print}' \
		"$WORKFLOW"
	assert_success
	assert_output --partial 'default: true'
}

@test "reusable-semantic-pr-title: comment-marker defaults to semantic-pr-title" {
	run awk '/^      comment-marker:$/{show=1;next} show&&/^      [a-z]/ {exit} show{print}' \
		"$WORKFLOW"
	assert_success
	assert_output --partial 'default: "semantic-pr-title"'
}

@test "reusable-semantic-pr-title: max-length defaults to zero" {
	run awk '/^      max-length:$/{show=1;next} show&&/^      [a-z]/ {exit} show{print}' \
		"$WORKFLOW"
	assert_success
	assert_output --partial 'default: "0"'
}

@test "reusable-semantic-pr-title: length step requires pull_request context" {
	run grep -A8 'Validate PR title length' "$WORKFLOW"
	assert_success
	assert_output --partial "github.event_name == 'pull_request'"
}

@test "reusable-semantic-pr-title: validate step uses semantic id for error_message" {
	run grep -F 'id: semantic' "$WORKFLOW"
	assert_success

	run grep -F 'steps.semantic.outputs.error_message' "$WORKFLOW"
	assert_success
}

@test "reusable-semantic-pr-title: posts failure comment via post-pr-comment" {
	run grep -F 'Post semantic PR title failure comment' "$WORKFLOW"
	assert_success

	run grep -F './.lgtm-ci-tooling/.github/actions/post-pr-comment' "$WORKFLOW"
	assert_success
}

@test "reusable-semantic-pr-title: post step gates on formatted comment body" {
	run grep -F 'steps.failure-comment.outcome == '"'"'success'"'"'' "$WORKFLOW"
	assert_success
}

@test "reusable-semantic-pr-title: fail step uses always when validation fails" {
	run awk '
		/Fail on invalid PR title/ { show = 1 }
		show && /always\(\)/ { found = 1 }
		END { exit !found }
	' "$WORKFLOW"
	assert_success
}

@test "reusable-semantic-pr-title: passes length and semantic errors to format script" {
	run grep -F 'LENGTH_ERROR: ${{ steps.length.outputs.error }}' "$WORKFLOW"
	assert_success

	run grep -F 'SEMANTIC_ERROR: ${{ steps.semantic.outputs.error_message }}' "$WORKFLOW"
	assert_success
}

@test "reusable-semantic-pr-title: clears failure comment on success" {
	run grep -F 'Clear semantic PR title failure comment' "$WORKFLOW"
	assert_success

	run awk '
		/Clear semantic PR title failure comment/ { show = 1 }
		show && /always\(\)/ { found = 1 }
		END { exit !found }
	' "$WORKFLOW"
	assert_success

	run awk '
		/Clear semantic PR title failure comment/ { show = 1 }
		show && /delete-on-empty/ { found = 1 }
		END { exit !found }
	' "$WORKFLOW"
	assert_success

	run awk '
		/Clear semantic PR title failure comment/ { show = 1 }
		show && /steps\.length\.outputs\.error == '"'"''"'"'/ { found = 1 }
		END { exit !found }
	' "$WORKFLOW"
	assert_success

	run awk '
		/Clear semantic PR title failure comment/ { show = 1 }
		show && /steps\.semantic\.outputs\.error_message == '"'"''"'"'/ { found = 1 }
		END { exit !found }
	' "$WORKFLOW"
	assert_success

	run awk '
		/Clear semantic PR title failure comment/ { show = 1 }
		show && /steps\.semantic\.outcome == '"'"'success'"'"'/ { found = 1 }
		END { exit !found }
	' "$WORKFLOW"
	assert_success

	run awk '
		/Clear semantic PR title failure comment/ { show = 1 }
		show && /^      - name:/ { exit }
		show && /steps\.semantic\.outcome == '"'"'failure'"'"'/ { found = 1 }
		END { exit found }
	' "$WORKFLOW"
	assert_success
}

@test "reusable-semantic-pr-title: declares no concurrency group" {
	# Callers drop their own group so a push plus PR body edit cannot cancel a
	# run (semantic-pr-title.yml); a group here would bring that back.
	run grep -E '^[[:space:]]*concurrency:' "$WORKFLOW"
	assert_failure 1
}

@test "reusable-semantic-pr-title: job grants pull-requests write" {
	local expected='      pull-requests: write'

	run grep -E '^[[:space:]]+pull-requests: write$' "$WORKFLOW"
	assert_success
	assert_equal "$expected" "$output"
}

@test "reusable-semantic-pr-title: composite action removed" {
	[[ ! -f "${PROJECT_ROOT}/.github/actions/semantic-pr-title/action.yml" ]]
}

@test "reusable-semantic-pr-title: in-house validator script removed" {
	[[ ! -f "${PROJECT_ROOT}/scripts/ci/actions/semantic-pr-title.sh" ]]
}

@test "prepare-semantic-pr-lists: default types are newline-delimited" {
	local expected=$'default_types=$\'feat\\nfix\\ndocs\\nstyle\\nrefactor\\nperf\\ntest\\nbuild\\nci\\nchore\\nrevert\''

	run grep -F "default_types=\$'feat\\nfix\\n" "$SCRIPT"
	assert_success
	assert_equal "$expected" "$output"
}

@test "prepare-semantic-pr-lists: normalizes comma-separated lists" {
	local expected='		value="${value//,/$'\''\n'\''}"'

	run grep -F 'value="${value//,/$'\''\n'\''}"' "$SCRIPT"
	assert_success
	assert_equal "$expected" "$output"
}

@test "prepare-semantic-pr-lists: uses shared multiline output helper" {
	local expected='set_github_output_multiline types "$types"'

	run grep -F 'set_github_output_multiline types "$types"' "$SCRIPT"
	assert_success
	assert_equal "$expected" "$output"
}

@test "prepare-semantic-pr-lists: writes scopes only when non-empty" {
	run awk '
		/set_github_output_multiline scopes/ { found = 1 }
		END { exit !found }
	' "$SCRIPT"
	assert_success

	local expected='if [[ -n "${scopes//[[:space:]]/}" ]]; then'

	run grep -F 'if [[ -n "${scopes//[[:space:]]/}" ]]; then' "$SCRIPT"
	assert_success
	assert_equal "$expected" "$output"
}

@test "reusable-semantic-pr-title: takes the optional tooling token (#1451)" {
	run awk '
		/^      LGTM_CI_TOOLING_TOKEN:/ { found = 1 }
		found && /^        required: false/ { ok = 1; exit }
		found && /^[a-z]/ { exit }
		END { exit !ok }
	' "$WORKFLOW"
	assert_success
	# Both consumers fail closed when an App secret is set (#1622): the
	# minted token or the sentinel, then the stored token, then github.token.
	run grep -cF '${{ (secrets.LGTM_CI_TOOLING_APP_CLIENT_ID != ' "$WORKFLOW"
	assert_output "2"
	run grep -cxF "            && (steps.tooling-app-token.outputs.token || 'no-tooling-app-token')" "$WORKFLOW"
	assert_output "2"
	run grep -cxF '            || secrets.LGTM_CI_TOOLING_TOKEN || github.token }}' "$WORKFLOW"
	assert_output "1"
	run grep -cxF '            || secrets.LGTM_CI_TOOLING_TOKEN }}' "$WORKFLOW"
	assert_output "1"
	# Declaration, checkout token and composite input: nothing else names it.
	run grep -cE '^[^#]*LGTM_CI_TOOLING_TOKEN' "$WORKFLOW"
	assert_output "3"
}

@test "reusable-semantic-pr-title: takes the optional tooling App credential (#1622)" {
	for secret in LGTM_CI_TOOLING_APP_CLIENT_ID LGTM_CI_TOOLING_APP_PRIVATE_KEY; do
		run awk -v name="      ${secret}:" '
			$0 == name { found = 1; next }
			found && /^        required: false/ { ok = 1; exit }
			found && /^      [A-Z]/ { exit }
			END { exit !ok }
		' "$WORKFLOW"
		assert_success
	done
	# Declaration, job flag, mint input, the check step's message and the
	# two consumers for each secret: nothing else names them.
	run grep -cE '^[^#]*LGTM_CI_TOOLING_APP_CLIENT_ID' "$WORKFLOW"
	assert_output "6"
	run grep -cE '^[^#]*LGTM_CI_TOOLING_APP_PRIVATE_KEY' "$WORKFLOW"
	assert_output "6"
	# The token is read by the tooling checkout and the composite only.
	run grep -cF 'steps.tooling-app-token.outputs.token' "$WORKFLOW"
	assert_output "2"
}

@test "reusable-semantic-pr-title: mints right before the tooling checkout (#1622)" {
	run awk '
		/# lgtm-ci-inline:end tooling-app-mint/ { getline; print; exit }
	' "$WORKFLOW"
	assert_success
	assert_output "      - name: Checkout lgtm-ci tooling"
	# The job gains no permission for the mint: it signs with the App key.
	run awk '
		/^    permissions:/ { on = 1; next }
		on && /^    [a-z]/ { exit }
		on && /^      [a-z-]+:/ { print }
	' "$WORKFLOW"
	assert_output "      contents: read
      pull-requests: write"
}

@test "reusable-semantic-pr-title: mints only when the tooling consumers run (#1622)" {
	run grep -cxF "      LGTM_CI_TOOLING_APP_NEEDED: \${{ (github.event_name != 'merge_group') && 'true' || 'false' }}" "$WORKFLOW"
	assert_output "1"
	run grep -cxF "    env.LGTM_CI_TOOLING_APP_NEEDED != 'false'" "${PROJECT_ROOT}/scripts/ci/bootstrap/tooling-app-mint.yml"
	assert_output "1"
}

# --- squash commit message check (#1797) -------------------------------------

# A step's block, from its "- name:" line to the next step.
squash_step_block() {
	awk -v name="$1" '
		/^      - name: / { on = ($0 == "      - name: " name) }
		on { print }
	' "$WORKFLOW"
}

@test "reusable-semantic-pr-title: validate-squash-message defaults to true" {
	run awk '/^      validate-squash-message:$/ {on=1} on && /default:/ {print $2; exit}' "$WORKFLOW"
	assert_output "true"
}

@test "reusable-semantic-pr-title: squash settings inputs default to empty (read from the API)" {
	local name
	for name in squash-merge-commit-title squash-merge-commit-message; do
		run awk -v n="^      ${name}:$" '$0 ~ n {on=1} on && /default:/ {print $2; exit}' "$WORKFLOW"
		assert_output '""'
	done
}

@test "reusable-semantic-pr-title: the lintro image default is a digest pin shared with the other pins" {
	run grep -E '^        default: "ghcr\.io/lgtm-hq/py-lintro@sha256:[0-9a-f]{64}"$' "$WORKFLOW"
	assert_success
	local pin other
	pin="$(grep -oE 'sha256:[0-9a-f]{64}' <<<"$output" | head -1)"
	other="$(grep -oE 'py-lintro@sha256:[0-9a-f]{64}' "${PROJECT_ROOT}/.github/workflows/reusable-quality-lint.yml" | head -1)"
	assert_equal "py-lintro@${pin}" "$other"
}

@test "reusable-semantic-pr-title: the Renovate digest manager tracks this workflow's pin" {
	run grep -F 'reusable-semantic-pr-title' "${PROJECT_ROOT}/renovate.json"
	assert_success
}

@test "reusable-semantic-pr-title: composes then validates the squash message from tooling scripts" {
	run squash_step_block "Compose squash commit message"
	assert_output --partial "id: squash-compose"
	assert_output --partial "python3 -I .lgtm-ci-tooling/scripts/ci/actions/compose_squash_message.py"
	run squash_step_block "Validate squash commit message"
	assert_output --partial "id: squash"
	assert_output --partial "continue-on-error: true"
	assert_output --partial "bash .lgtm-ci-tooling/scripts/ci/actions/validate-squash-message.sh"
}

@test "reusable-semantic-pr-title: squash steps run on pull_request only, behind the input" {
	run squash_step_block "Compose squash commit message"
	assert_output --partial "github.event_name == 'pull_request'"
	assert_output --partial "inputs.validate-squash-message"
	run squash_step_block "Validate squash commit message"
	assert_output --partial "steps.squash-compose.outcome == 'success'"
	assert_output --partial "steps.squash-compose.outputs.mode != 'skipped'"
}

@test "reusable-semantic-pr-title: the token reaches only the compose step" {
	run grep -n 'GITHUB_TOKEN: \${{ github.token }}' "$WORKFLOW"
	# one for the title action (amannn) and one for the compose step
	assert_equal "$(grep -c 'github.token }}' <<<"$output")" "2"
	run squash_step_block "Validate squash commit message"
	refute_output --partial "token"
}

@test "reusable-semantic-pr-title: the squash check adds no permission and no registry login" {
	run grep -cE '^      (contents|pull-requests|packages|id-token|actions|statuses|checks): ' "$WORKFLOW"
	# the job block grants exactly contents: read and pull-requests: write
	assert_output "2"
	run grep -E 'docker/login-action|packages: read' "$WORKFLOW"
	assert_failure
}

@test "reusable-semantic-pr-title: the squash check passes the allow-list and both presets to the compose step" {
	run squash_step_block "Compose squash commit message"
	assert_output --partial "EFFECTIVE_ENDPOINTS:"
	assert_output --partial "inputs.allowed-endpoints-mode != 'append'"
	assert_output --partial "BASE_ENDPOINTS: \${{ fromJSON(env.LGTM_CI_EGRESS_PRESETS)['github-minimal'] }}"
	assert_output --partial "PACKAGES_ENDPOINTS: \${{ fromJSON(env.LGTM_CI_EGRESS_PRESETS)['github-packages'] }}"
}

@test "reusable-semantic-pr-title: egress-preset defaults to github-packages and still accepts github-minimal" {
	run awk '/^      egress-preset:$/ {on=1} on && /default:/ {print $2; exit}' "$WORKFLOW"
	assert_output '"github-packages"'
	run grep -F 'lgtm-ci-egress-accepts: github-minimal,github-packages' "$WORKFLOW"
	assert_success
}

@test "reusable-semantic-pr-title: every egress-preset fallback equals the github-packages default" {
	# harden-runner, the unknown-preset guard and the compose step must agree on the
	# preset a caller without egress-preset gets (the contract: fallback == default).
	run grep -c "inputs.egress-preset || 'github-packages'" "$WORKFLOW"
	assert_output "3"
	run grep -F "inputs.egress-preset || 'github-minimal'" "$WORKFLOW"
	assert_failure
}

@test "reusable-semantic-pr-title: the egress-preset description names the default and the github-minimal outcome" {
	run awk '/^      egress-preset:$/ {on=1} on && /required:/ {exit} on' "$WORKFLOW"
	assert_output --partial "(default github-packages)"
	assert_output --partial "pkg-containers.githubusercontent.com"
	assert_output --partial "skipped with a warning"
}

@test "reusable-semantic-pr-title: github-packages adds exactly the two image hosts to github-minimal" {
	run bash -c "source '${PROJECT_ROOT}/scripts/ci/lib/egress/presets.sh' && \
		diff <(egress_preset_endpoints github-minimal | sort) \
			<(egress_preset_endpoints github-packages | sort)"
	assert_output --partial "> ghcr.io:443"
	assert_output --partial "> pkg-containers.githubusercontent.com:443"
	refute_output --partial "<"
	assert_equal "$(grep -c '^>' <<<"$output")" "2"
}

@test "reusable-semantic-pr-title: a failed squash check fails the job, comments and blocks clearing the comment" {
	run grep -c "steps.squash.outputs.error != ''" "$WORKFLOW"
	assert_output "2"
	run grep -F "SQUASH_ERROR: \${{ steps.squash.outputs.error }}" "$WORKFLOW"
	assert_success
	run squash_step_block "Fail on invalid PR title"
	assert_output --partial "steps.squash.outcome == 'failure'"
	run squash_step_block "Clear semantic PR title failure comment"
	assert_output --partial "steps.squash.outputs.error == ''"
	assert_output --partial "steps.squash-compose.outcome != 'failure'"
}

@test "reusable-semantic-pr-title: the squash steps do not run on merge_group" {
	run squash_step_block "Compose squash commit message"
	refute_output --partial "merge_group"
	assert_output --partial "== 'pull_request'"
}

@test "reusable-semantic-pr-title: the compose step gets the workspace so it can look for a config first" {
	run squash_step_block "Compose squash commit message"
	assert_output --partial "WORKSPACE: \${{ github.workspace }}"
}

@test "reusable-semantic-pr-title: the validate step gets the extra message file the compose step wrote" {
	run squash_step_block "Validate squash commit message"
	assert_output --partial "EXTRA_MESSAGE_FILE: \${{ steps.squash-compose.outputs.extra-message-file }}"
}

@test "reusable-semantic-pr-title: the failure comment gets the squash status to word its text" {
	run squash_step_block "Format semantic PR title failure comment"
	assert_output --partial "SQUASH_STATUS: \${{ steps.squash.outputs.status }}"
}

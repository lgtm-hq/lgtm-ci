#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Contract + structure tests for reusable-ai-review.yml (#853)

load "../../helpers/common"

WORKFLOW="${PROJECT_ROOT}/.github/workflows/reusable-ai-review.yml"

# --- Repo contract validators must accept the reusable ------------------------

@test "reusable-ai-review: satisfies runner contract validator" {
	run "${PROJECT_ROOT}/scripts/ci/quality/validate-runner-contract.sh"
	assert_success
	assert_output --partial "OK:"
}

@test "reusable-ai-review: satisfies static job-name validator" {
	run "${PROJECT_ROOT}/scripts/ci/quality/validate-static-job-names.sh"
	assert_success
}

@test "reusable-ai-review: satisfies tooling sparse-checkout validator" {
	run "${PROJECT_ROOT}/scripts/ci/quality/validate-tooling-sparse-checkout.sh"
	assert_success
}

# --- Interface / inputs -------------------------------------------------------

@test "reusable-ai-review: exposes the documented inputs" {
	run grep -E '^      (provider|transport|auth|lintro-version|python-version|model|max-cost-usd|blocking):' "$WORKFLOW"
	assert_success
	assert_line --partial "provider:"
	assert_line --partial "transport:"
	assert_line --partial "auth:"
	assert_line --partial "lintro-version:"
	assert_line --partial "python-version:"
	assert_line --partial "model:"
	assert_line --partial "max-cost-usd:"
	assert_line --partial "blocking:"
}

@test "reusable-ai-review: provider and transport inputs have empty defaults" {
	run awk '/^      provider:$/{f=1;next} f&&/^      [a-z]/{exit} f&&/default:/{print}' "$WORKFLOW"
	assert_success
	assert_output --partial 'default: ""'
	run awk '/^      transport:$/{f=1;next} f&&/^      [a-z]/{exit} f&&/default:/{print}' "$WORKFLOW"
	assert_success
	assert_output --partial 'default: ""'
}

@test "reusable-ai-review: model input has no hardcoded default value" {
	run awk '/^      model:$/{f=1;next} f&&/^      [a-z]/{exit} f&&/default:/{print}' "$WORKFLOW"
	assert_success
	assert_output --partial 'default: ""'
}

@test "reusable-ai-review: lintro-version pin lives in versions.env with a Renovate annotation (#1096)" {
	# The workflow input defaults to empty; run-ai-review.sh resolves the pin
	# from scripts/ci/versions.env, the single source for supplier versions.
	run awk '/^      lintro-version:$/{f=1;next} f&&/^      [a-z-]+:/{exit} f&&/default:/{print}' "$WORKFLOW"
	assert_success
	assert_output --partial 'default: ""'
	run grep -F "# renovate: datasource=pypi depName=lintro" "$WORKFLOW"
	assert_failure
	run grep -B1 -E '^DEFAULT_LINTRO_VERSION="[0-9]+\.[0-9]+\.[0-9]+"' "${PROJECT_ROOT}/scripts/ci/versions.env"
	assert_success
	assert_output --partial "# renovate: datasource=pypi depName=lintro"
}

@test "reusable-ai-review: lintro-version pin meets the LINTRO_AI_REVIEW floor" {
	run sed -n 's/^DEFAULT_LINTRO_VERSION="\([^"]*\)".*/\1/p' "${PROJECT_ROOT}/scripts/ci/versions.env"
	assert_success
	[[ -n "$output" ]]
	printf '%s\n' "0.130.0" "$output" | sort -C -V
}

@test "reusable-ai-review: declares optional secrets by org name" {
	# Scope to the workflow_call secrets block only — printing through to the
	# job body would also match the run step's env keys and mask a removed
	# secret declaration.
	run awk '/^    secrets:/{f=1;next} f&&/^[^ ]/{exit} f{print}' "$WORKFLOW"
	assert_success
	assert_output --partial "LINTRO_REVIEW_APP_ID:"
	assert_output --partial "LINTRO_REVIEW_APP_PRIVATE_KEY:"
	assert_output --partial "ANTHROPIC_API_KEY:"
	assert_output --partial "CLAUDE_CODE_OAUTH_TOKEN:"
	assert_output --partial "OPENAI_API_KEY:"
	assert_output --partial "CODEX_API_KEY:"
	assert_output --partial "CODEX_AUTH_JSON:"
	assert_output --partial "CURSOR_API_KEY:"
}

@test "reusable-ai-review: timeout-minutes input is type number" {
	run awk '/^      timeout-minutes:$/{f=1;next} f&&/^      [a-z]/{exit} f{print}' "$WORKFLOW"
	assert_success
	assert_output --partial "type: number"
}

@test "reusable-ai-review: blocking defaults to false" {
	run awk '/^      blocking:$/{f=1;next} f&&/^      [a-z]/{exit} f&&/default:/{print}' "$WORKFLOW"
	assert_success
	assert_output --partial "default: false"
}

# --- Hardening ----------------------------------------------------------------

@test "reusable-ai-review: does not use job-level continue-on-error" {
	# Step-level continue-on-error is required on locate/download so a
	# missing prior artifact cannot skip the review. Job-level is still
	# forbidden — it would rewrite a red INCOMPLETE conclusion to green.
	run grep -E '^    continue-on-error:' "$WORKFLOW"
	assert_failure
	run grep -c 'continue-on-error: true' "$WORKFLOW"
	assert_success
	[[ "$output" -ge 2 ]]
}

@test "reusable-ai-review: review step is bounded below the job cap and owns its conclusion (#1098)" {
	# The run step receives the job cap so the script can bound lintro with
	# GNU timeout; the job cap itself must never be what ends the review
	# (a cancelled job is a failed check → UNSTABLE).
	run awk '/- name: Run AI review/{f=1} f&&/- name: Upload review-state/{exit} f{print}' "$WORKFLOW"
	assert_success
	assert_output --partial 'JOB_TIMEOUT_MINUTES: ${{ inputs.timeout-minutes }}'
	assert_output --partial 'JOB_STARTED_AT: ${{ steps.preflight.outputs.started-at }}'
	assert_output --partial 'MAX_DIFF_LINES: ${{ inputs.max-diff-lines }}'
	# No continue-on-error on the review step: the script exits 0 on a
	# timed-out / size-skipped review itself, and continue-on-error would
	# green real failures (INCOMPLETE, unexpected exit codes, blocking).
	run bash -c "awk '/- name: Run AI review/{f=1} f&&/- name: Upload review-state/{exit} f' '$WORKFLOW' | grep -vE '^[[:space:]]*#' | grep -c 'continue-on-error:'"
	assert_output "0"
	run awk '/^      max-diff-lines:$/{f=1;next} f&&/^      [a-z-]+:/{exit} f{print}' "$WORKFLOW"
	assert_success
	assert_output --partial "type: number"
	assert_output --partial "default: 0"
}

@test "reusable-ai-review: defaults to the ai-review egress preset" {
	run awk '/^      egress-preset:$/{f=1;next} f&&/^      [a-z]/{exit} f&&/default:/{print}' "$WORKFLOW"
	assert_success
	assert_output --partial 'default: "ai-review"'
}

@test "reusable-ai-review: default allowlist has no provider inference hosts" {
	# The baseline is the ai-review preset selected from the embedded map;
	# provider hosts are appended only by the gated expressions.
	run awk '/^      egress-preset:$/{f=1;next} f&&/^      [a-z-]+:/{exit} f{print}' "$WORKFLOW"
	assert_success
	assert_output --partial 'default: "ai-review"'
	run grep -F "fromJSON(env.LGTM_CI_EGRESS_PRESETS)[inputs.egress-preset || 'ai-review']" "$WORKFLOW"
	assert_success
	run bash -c "source '${PROJECT_ROOT}/scripts/ci/lib/egress/presets.sh' && egress_preset_endpoints ai-review"
	assert_success
	refute_output --partial "api.anthropic.com"
	refute_output --partial "api.openai.com"
	refute_output --partial "cursor.sh"
	assert_output --partial "pypi.org:443"
	assert_output --partial "astral.sh:443"
}

@test "reusable-ai-review: resolves egress before harden-runner" {
	run egress_tooling_checkout_order_ok "$WORKFLOW" ai-review
	assert_success
}

@test "reusable-ai-review: header documents pull_request trust model" {
	run grep -E "pull_request_target|PyPI release|never from the reviewed repo" "$WORKFLOW"
	assert_success
	assert_output --partial "pull_request_target"
	assert_output --partial "PyPI release"
	assert_output --partial "never from the reviewed repo"
}

@test "reusable-ai-review: maps inputs onto LINTRO_AI_* overlays" {
	run grep -E "LINTRO_AI_(PROVIDER|TRANSPORT|MODEL|MAX_COST_USD|ENABLED|REVIEW):" "$WORKFLOW"
	assert_success
	assert_output --partial "LINTRO_AI_PROVIDER:"
	assert_output --partial "LINTRO_AI_TRANSPORT:"
	assert_output --partial "LINTRO_AI_MODEL:"
	assert_output --partial "LINTRO_AI_MAX_COST_USD:"
	assert_output --partial "steps.resolve.outputs.model"
	assert_output --partial "steps.resolve.outputs.max-cost-usd"
	assert_output --partial "LINTRO_AI_ENABLED:"
	assert_output --partial "LINTRO_AI_REVIEW:"
}

@test "reusable-ai-review: model and max-cost input descriptions document vars fall-through" {
	run awk '/^      model:$/{f=1;next} f&&/^      [a-z]/{exit} f{print}' "$WORKFLOW"
	assert_success
	assert_output --partial "resolves via LINTRO_AI_MODEL"
	run awk '/^      max-cost-usd:$/{f=1;next} f&&/^      [a-z]/{exit} f{print}' "$WORKFLOW"
	assert_success
	assert_output --partial "resolves via LINTRO_AI_MAX_COST_USD"
}

@test "reusable-ai-review: run step forces ai.review via LINTRO_AI_REVIEW" {
	# The env replaces the deleted consumer ai.review config prerequisite —
	# dropping it while keeping the >=0.130.0 pin would silently produce
	# no-review for repos without an ai block, green under blocking=false.
	run grep -F 'LINTRO_AI_REVIEW: "1"' "$WORKFLOW"
	assert_success
}

@test "reusable-ai-review: declares no concurrency group; the caller owns supersession" {
	# A callee group inherits the caller's github context and cannot be
	# overridden; its github.ref fallback cancelled non-PR runs (#1352).
	run grep -E '^[[:space:]]*concurrency:' "$WORKFLOW"
	assert_failure
	run grep -F "Supersession is the caller's job; use the per-run group in" "$WORKFLOW"
	assert_success
	# The caller in this repository cancels superseded PR runs (#893).
	run grep -F "cancel-in-progress: \${{ github.event_name == 'pull_request' }}" \
		"${PROJECT_ROOT}/.github/workflows/ai-review.yml"
	assert_success
}

@test "reusable-ai-review: concurrency-scope is an accepted, deprecated no-op" {
	run awk '/^      concurrency-scope:$/{show=1;next} show&&/^      [a-z]/ {exit} show{print}' "$WORKFLOW"
	assert_success
	assert_output --partial 'DEPRECATED (#1352), no effect'
	assert_output --partial 'default: ""'
	run grep -F "inputs.concurrency-scope != ''" "$WORKFLOW"
	assert_success
	# An older tooling-ref without the warning script skips the step (no exit 127).
	run grep -F "&& hashFiles('.lgtm-ci-tooling/scripts/ci/actions/warn-deprecated-workflow-input.sh') != ''" "$WORKFLOW"
	assert_success
	run grep -c 'inputs.concurrency-scope' "$WORKFLOW"
	assert_output 2
}

@test "reusable-ai-review: locates and uploads consuming-repo review-state artifacts" {
	run grep -F "Locate prior review-state" "$WORKFLOW"
	assert_success
	run grep -F "Download prior review-state artifacts" "$WORKFLOW"
	assert_success
	run grep -F "Upload review-state artifacts" "$WORKFLOW"
	assert_success
	run grep -F "lintro-review-state-pr-" "$WORKFLOW"
	assert_success
	run grep -F "retention-days: 90" "$WORKFLOW"
	assert_success
	run grep -F "overwrite: true" "$WORKFLOW"
	assert_success
}

@test "reusable-ai-review: mints the App token immediately before the review step" {
	run awk '
		/- name: / {
			if ($0 ~ /Mint lintro-review App token/) { seen_mint = 1; next }
			if (seen_mint && $0 ~ /Run AI review/) { found = 1; exit }
			if (seen_mint) { exit }
		}
		END { exit !found }
	' "$WORKFLOW"
	assert_success
}

@test "reusable-ai-review: App token is scoped to review and oversized notice steps" {
	run grep -F "actions/create-github-app-token" "$WORKFLOW"
	assert_success
	run grep -c "GITHUB_TOKEN: \${{ steps.lintro-review-app.outputs.token }}" "$WORKFLOW"
	assert_success
	[[ "$output" -eq 3 ]]
}

@test "reusable-ai-review: fails early when App credentials are missing" {
	run grep -F "Require lintro-review App credentials" "$WORKFLOW"
	assert_success
	run grep -F "APP_KEY_PRESENT" "$WORKFLOW"
	assert_success
	run grep -F "are required to post as lintro-review[bot]" "$WORKFLOW"
	assert_success
}

@test "reusable-ai-review: provider credentials are gated on resolve outputs" {
	run grep -c "steps.resolve.outputs.provider ==" "$WORKFLOW"
	assert_success
	[[ "$output" -ge 5 ]]
}

@test "reusable-ai-review: run step is gated on preflight should-run" {
	run awk '
		/- name: Run AI review/ { seen = 1 }
		seen && /steps.preflight.outputs.should-run == .true./ { found = 1; exit }
		seen && /- name:/ && !/Run AI review/ { exit }
		END { exit !found }
	' "$WORKFLOW"
	assert_success
}

@test "reusable-ai-review: canonical tuple bindings, defaults, docs and egress regenerate cleanly" {
    run python3 "${PROJECT_ROOT}/scripts/ci/workflows/sync_ai_review_matrix.py" --check
    assert_success
}

@test "reusable-ai-review: OAuth invocation has no API-key environment slots" {
    run awk '/- name: Run OAuth AI review/{f=1} f&&/ai-review-steps:end/{exit} f{print}' "$WORKFLOW"
    assert_output --partial "CODEX_AUTH_JSON:"
    assert_output --partial "CLAUDE_CODE_OAUTH_TOKEN:"
    refute_output --partial "CODEX_API_KEY:"
    refute_output --partial "OPENAI_API_KEY:"
    refute_output --partial "ANTHROPIC_API_KEY:"
}

@test "reusable-ai-review: installs are credential-free and cleanup always runs" {
    run awk '/- name: Install provider CLI/{f=1} f&&/- name: Locate prior/{exit} f{print}' "$WORKFLOW"
    refute_output --partial 'secrets.'
    run awk '/- name: Remove isolated review credentials/{f=1} f&&/- name: Upload/{exit} f{print}' "$WORKFLOW"
    assert_output --partial 'if: always()'
    assert_output --partial 'ai_review_auth.py --cleanup'
}

@test "reusable-ai-review: pilot API slots map only dedicated review sources" {
    run cat "${PROJECT_ROOT}/.github/workflows/ai-review.yml"
    assert_output --partial 'ANTHROPIC_API_KEY: ${{ secrets.ANTHROPIC_REVIEW_API_KEY }}'
    assert_output --partial 'OPENAI_API_KEY: ${{ secrets.OPENAI_REVIEW_API_KEY }}'
    assert_output --partial 'CODEX_API_KEY: ${{ secrets.OPENAI_REVIEW_API_KEY }}'
    assert_output --partial 'CODEX_AUTH_JSON: ${{ secrets.CODEX_AUTH_JSON }}'
}

@test "reusable-ai-review: resolve step receives the effective egress policy for the visibility guard" {
	# The effective policy (#1790): block unless the caller opted out.
	run awk '
		/resolve-ai-review-provider\.sh/ { print prev; exit }
		/EGRESS_POLICY:/ { prev = $0 }
	' "$WORKFLOW"
	assert_output --partial "EGRESS_POLICY: \${{ vars.LGTM_CI_EGRESS_POLICY == 'audit' && 'audit' || 'block' }}"
}

@test "reusable-ai-review: never installs or runs PR code (no uv sync / pip install .)" {
	run bash -c "grep -vE '^[[:space:]]*#' '$WORKFLOW' | grep -E 'uv sync|pip install \\.|pip install -e'"
	assert_failure
}

@test "reusable-ai-review: sparse-checkout includes scripts/ci" {
	run grep -F "scripts/ci/" "$WORKFLOW"
	assert_success
	run grep -F "post-pr-comment" "$WORKFLOW"
	assert_failure
}

@test "reusable-ai-review: third-party actions are SHA-pinned with version comments" {
	run awk '/uses: [a-z][^ ]*\// && !/\.\/\.lgtm-ci-tooling/ {print}' "$WORKFLOW"
	assert_success
	while IFS= read -r line; do
		[[ "$line" =~ uses:\ [^@]+@[0-9a-f]{40}\ #\ v[0-9] ]] || {
			echo "unpinned action: $line"
			return 1
		}
	done <<<"$output"
}

@test "reusable-ai-review: job permissions do not grant pull-requests write" {
	run awk '
		/^  ai-review:/ { in_job = 1 }
		in_job && /^    permissions:/ { f = 1; next }
		f && /^    [a-z]/ { exit }
		f { print }
	' "$WORKFLOW"
	assert_success
	assert_output --partial "contents: read"
	assert_output --partial "pull-requests: read"
	assert_output --partial "actions: read"
	refute_output --partial "pull-requests: write"
}

@test "reusable-ai-review: caller grants actions read for artifact provenance" {
	run awk '
		/^    permissions:/ { f = 1; next }
		f && /^    [a-z]/ { exit }
		f { print }
	' "${PROJECT_ROOT}/.github/workflows/ai-review.yml"
	assert_success
	assert_output --partial "actions: read"
}

@test "reusable-ai-review: local caller forwards model and max-cost vars" {
	local caller="${PROJECT_ROOT}/.github/workflows/ai-review.yml"
	run grep -F "types: [opened, synchronize, reopened, ready_for_review]" "$caller"
	assert_success
	run grep -F 'model: ${{ vars.LINTRO_AI_MODEL }}' "$caller"
	assert_success
	run grep -F 'max-cost-usd: ${{ vars.LINTRO_AI_MAX_COST_USD }}' "$caller"
	assert_success
}

@test "reusable-ai-review: persist-credentials is false on checkouts" {
	run grep -c "persist-credentials: false" "$WORKFLOW"
	assert_success
	[[ "$output" -ge 2 ]]
}

@test "reusable-ai-review: size gate precedes all installations and skips credentialed invocation" {
    run awk '
        /- name: Check review size before installations/ { size = NR }
        /- name: Set up uv/ { if (!size || size >= NR) exit 1; found = 1 }
        END { if (!found) exit 1 }
    ' "$WORKFLOW"
    assert_success
    run awk '/- name: Run OAuth AI review/{f=1} f&&/ai-review-steps:end/{exit} f' "$WORKFLOW"
    assert_output --partial "steps.size.outputs.skip-size != 'true'"
    run awk '/- name: Report oversized review/{f=1} f&&/- name: Remove isolated/{exit} f' "$WORKFLOW"
    refute_output --partial 'secrets.'
    assert_output --partial 'STEP: skipped-size'
}

@test "reusable-ai-review: Codex execution preparation is pre-secret and size-gated" {
    run awk '/- name: Prepare Codex execution/{f=1} f&&/- name: Install provider CLI/{exit} f' "$WORKFLOW"
    assert_success
    assert_output --partial 'id: execution'
    assert_output --partial "steps.preflight.outputs.should-run == 'true'"
    assert_output --partial "steps.size.outputs.skip-size != 'true'"
    assert_output --partial "steps.resolve.outputs.provider == 'openai'"
    assert_output --partial "steps.resolve.outputs.transport == 'cli'"
    assert_output --partial 'ai_review_auth.py --prepare-execution'
    refute_output --partial 'secrets.'
    refute_output --partial 'TOKEN:'
    run grep -c 'steps.execution.outputs.ai-tools-prefix || format' "$WORKFLOW"
    assert_output '3'
    run awk '/- name: Install provider CLI/{f=1} f&&/- name: Install pinned lintro/{exit} f' "$WORKFLOW"
    assert_output --partial 'run: .lgtm-ci-tooling/scripts/ci/actions/install-ai-review-cli.sh'
    refute_output --partial 'secrets.'
    # The Codex CLI installs under umask 077; the script sets it (#1624).
    run grep -F 'umask 077' "${PROJECT_ROOT}/scripts/ci/actions/install-ai-review-cli.sh"
    assert_success
}

@test "reusable-ai-review: review depth and strictness fall back to variables, then lintro (#1954)" {
	local input
	for input in review-depth review-strictness; do
		run awk "/^      ${input}:\$/{f=1;next} f&&/^      [a-z-]+:/{exit} f&&/(type|default):/{print}" "$WORKFLOW"
		assert_success
		assert_output --partial "type: string"
		assert_output --partial 'default: ""'
	done
	# Preflight validates before any credential; both review steps pass them.
	run grep -cF 'AI_REVIEW_DEPTH: ${{ inputs.review-depth || vars.LINTRO_REVIEW_DEPTH }}' "$WORKFLOW"
	assert_output "3"
	run grep -cF 'AI_REVIEW_STRICTNESS: ${{ inputs.review-strictness || vars.LINTRO_REVIEW_STRICTNESS }}' "$WORKFLOW"
	assert_output "3"
}

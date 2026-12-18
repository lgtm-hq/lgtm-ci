#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Contract tests for reusable-quality-lint egress and timeout inputs

load "../../helpers/common"

WORKFLOW="${PROJECT_ROOT}/.github/workflows/reusable-quality-lint.yml"

@test "reusable-quality-lint: egress-policy defaults to block" {
	run awk '/^      egress-policy:$/{show=1;next} show&&/^      [a-z]/ {exit} show{print}' \
		"$WORKFLOW"
	assert_success
	assert_output --partial 'default: "block"'
}

@test "reusable-quality-lint: egress-preset defaults to quality" {
	run awk '/^      egress-preset:$/{show=1;next} show&&/^      [a-z]/ {exit} show{print}' \
		"$WORKFLOW"
	assert_success
	assert_output --partial 'default: "quality"'
}

@test "reusable-quality-lint: timeout-minutes defaults to 45" {
	run awk '/^      timeout-minutes:$/{show=1;next} show&&/^      [a-z]/ {exit} show{print}' \
		"$WORKFLOW"
	assert_success
	assert_output --partial 'default: 45'
}

@test "reusable-quality-lint: quality job uses timeout-minutes input" {
	run awk '
		/^  quality:/ { in_job = 1 }
		/^  [a-zA-Z0-9_-]+:/ && !/^  quality:/ { in_job = 0 }
		in_job && /^    timeout-minutes: \$\{\{ inputs\.timeout-minutes \}\}$/ { found = 1; exit }
		END { exit !found }
	' "$WORKFLOW"
	assert_success
}

@test "reusable-quality-lint: hardens via checkout-and-harden composite" {
	run grep -E '^\s*uses:\s*\./\.lgtm-ci-tooling/\.github/actions/checkout-and-harden\s*$' "$WORKFLOW"
	assert_success
	run grep -F "fromJSON(env.LGTM_CI_EGRESS_PRESETS)[inputs.egress-preset || 'quality']" "$WORKFLOW"
	assert_success
	run awk '
		/- name: Checkout repository/ { checkout = 1 }
		/- name: Checkout lgtm-ci tooling/ { tooling = 1 }
		tooling && /- name: Checkout and harden/ { found = 1 }
		END { exit !(checkout && tooling && found) }
	' "$WORKFLOW"
	assert_success
}

@test "reusable-quality-lint: tools is canonical; lintro-tools alias removed" {
	run grep -qE '^      tools:' "$WORKFLOW"
	assert_success
	run grep -qE '^      lintro-tools:' "$WORKFLOW"
	assert_failure
	run grep -qF 'inputs.lintro-tools' "$WORKFLOW"
	assert_failure
	run grep -qF 'inputs.tools' "$WORKFLOW"
	assert_success
}

# The report artifact is optional: reusable-publish-quality-summary downloads
# it with continue-on-error and warns when absent. A fatal upload here would
# make it mandatory to produce but optional to consume, failing builds whose
# lint actually passed (#686).
@test "reusable-quality-lint: report upload is non-fatal" {
	run awk '
		/- name: Upload linting report/ { in_step = 1 }
		in_step && /^      - name: / && !/Upload linting report/ { exit }
		in_step && /continue-on-error: true/ { found = 1 }
		END { exit !found }
	' "$WORKFLOW"
	assert_success
}

# A caller may invoke this workflow twice in one run (bounded lint retry).
# Without overwrite the retry's upload 409s, continue-on-error swallows it, and
# the artifact keeps the first attempt's report — consumers then resolve a stale
# report instead of the authoritative latest one (#717).
@test "reusable-quality-lint: report upload overwrites a prior attempt" {
	run awk '
		/- name: Upload linting report/ { in_step = 1 }
		in_step && /^      - name: / && !/Upload linting report/ { exit }
		in_step && /^          overwrite: true$/ { found = 1 }
		END { exit !found }
	' "$WORKFLOW"
	assert_success
}

# Scoped to the warn step: workflow-wide greps would still pass if the guard
# and the warning drifted into unrelated steps. The guard requires always() —
# without it, the implicit success() check skips this warning whenever the
# job is already failing, i.e. exactly when the upload failure matters most
# (#740).
@test "reusable-quality-lint: failed report upload warns instead of failing" {
	run awk '
		/- name: Warn on failed report upload/ { in_step = 1 }
		in_step && /^      - name: / && !/Warn on failed report upload/ { exit }
		in_step && /if: always\(\) && steps\.upload-report\.outcome == .failure./ { guarded = 1 }
		in_step && /::warning::Linting report upload failed/ { warned = 1 }
		END { exit !(guarded && warned) }
	' "$WORKFLOW"
	assert_success
}

@test "reusable-quality-lint: no failure-reason classifier output" {
	# Superseded by the non-fatal upload — transience is removed, not guessed.
	run grep -qF 'failure-reason' "$WORKFLOW"
	assert_failure
}

# --------------------------------------------------------------------------
# Timeout verdict (#746)
# --------------------------------------------------------------------------

@test "reusable-quality-lint: exposes timeout-flake and timed-out-tools outputs" {
	run awk '
		/^    outputs:$/ { in_outputs = 1 }
		in_outputs && /^      timeout-flake:$/ { flake = 1 }
		in_outputs && /^      timed-out-tools:$/ { tools = 1 }
		END { exit !(flake && tools) }
	' "$WORKFLOW"
	assert_success
	run grep -F 'value: ${{ jobs.quality.outputs.timeout-flake }}' "$WORKFLOW"
	assert_success
	run grep -F 'value: ${{ jobs.quality.outputs.timed-out-tools }}' "$WORKFLOW"
	assert_success
}

@test "reusable-quality-lint: job forwards the classifier step outputs" {
	run grep -F 'timeout-flake: ${{ steps.classify-timeout.outputs.timeout-flake }}' \
		"$WORKFLOW"
	assert_success
	run grep -F 'timed-out-tools: ${{ steps.classify-timeout.outputs.timed-out-tools }}' \
		"$WORKFLOW"
	assert_success
}

# A timeout is exactly the case where the lint step exits non-zero, so the
# classifier must run on failure. Without always() the implicit success()
# check skips it precisely when the verdict is needed.
@test "reusable-quality-lint: classifier runs even when lint fails" {
	run awk '
		/- name: Classify lint timeout/ { in_step = 1 }
		in_step && /^      - name: / && !/Classify lint timeout/ { exit }
		in_step && /^        if: always\(\)$/ { guarded = 1 }
		in_step && /classify-lint-timeout\.py/ { invoked = 1 }
		END { exit !(guarded && invoked) }
	' "$WORKFLOW"
	assert_success
}

# The verdict is advisory. A classifier fault must never turn red a lint run
# whose code actually passed, so the step absorbs its own failure and leaves
# the outputs empty — which consumers compare as fail-closed.
@test "reusable-quality-lint: classifier cannot fail the job" {
	run awk '
		/- name: Classify lint timeout/ { in_step = 1 }
		in_step && /^      - name: / && !/Classify lint timeout/ { exit }
		in_step && /^        continue-on-error: true$/ { found = 1 }
		END { exit !found }
	' "$WORKFLOW"
	assert_success
}

@test "reusable-quality-lint: run-quality classifier absorbs its own failure" {
	local action="${PROJECT_ROOT}/.github/actions/run-quality/action.yml"
	run awk '
		/- name: Classify lint timeout/ { in_step = 1 }
		in_step && /^    - name: / && !/Classify lint timeout/ { exit }
		in_step && /classify-lint-timeout-advisory\.sh"$/ { found = 1 }
		END { exit !found }
	' "$action"
	assert_success
	# The wrapper turns a classifier failure into a warning (#1624).
	run grep -F 'echo "::warning::lint timeout classification failed"' \
		"${PROJECT_ROOT}/scripts/ci/actions/classify-lint-timeout-advisory.sh"
	assert_success
}

@test "reusable-quality-lint: classifier reads this run's own report" {
	run awk '
		/- name: Classify lint timeout/ { in_step = 1 }
		in_step && /^      - name: / && !/Classify lint timeout/ { exit }
		in_step && /REPORT: \.lintro\/artifacts\/json\/results\.json/ { found = 1 }
		END { exit !found }
	' "$WORKFLOW"
	assert_success
}

@test "reusable-quality-lint: upload-json-report defaults to true" {
	run awk '/^      upload-json-report:$/{show=1;next} show&&/^      [a-z]/ {exit} show{print}' \
		"$WORKFLOW"
	assert_success
	assert_output --partial "default: true"
	assert_output --partial "type: boolean"
}

# The verdict must not depend on the artifact: a caller may want the outputs
# with upload-json-report disabled.
@test "reusable-quality-lint: classifier is not gated on upload-json-report" {
	run awk '
		/- name: Classify lint timeout/ { in_step = 1 }
		in_step && /^      - name: / && !/Classify lint timeout/ { exit }
		in_step && /upload-json-report/ { found = 1 }
		END { exit found }
	' "$WORKFLOW"
	assert_success
}

@test "reusable-quality-lint: JSON report upload is non-fatal and overwrites" {
	run awk '
		/- name: Upload lint JSON report/ { in_step = 1 }
		in_step && /^      - name: / && !/Upload lint JSON report/ { exit }
		in_step && /continue-on-error: true/ { nonfatal = 1 }
		in_step && /^          overwrite: true$/ { overwrite = 1 }
		in_step && /name: linting-json-report/ { named = 1 }
		END { exit !(nonfatal && overwrite && named) }
	' "$WORKFLOW"
	assert_success
}

# Backwards compatibility: a caller that sets no new inputs and reads no new
# outputs must behave exactly as today. Every new input is optional with a
# default, and the pre-existing outputs keep their names and wiring.
@test "reusable-quality-lint: new inputs are optional" {
	run awk '/^      upload-json-report:$/{show=1;next} show&&/^      [a-z]/ {exit} show{print}' \
		"$WORKFLOW"
	assert_success
	assert_output --partial "required: false"
}

@test "reusable-quality-lint: pre-existing outputs are unchanged" {
	# exit-code keeps lintro's code but a red job turns 0 into 1 (#1203):
	# callers pass it straight to reusable-publish-quality-summary.
	run grep -F "\${{ jobs.quality.result != 'success' && jobs.quality.outputs.exit-code == '0' && '1'" "$WORKFLOW"
	assert_success
	run grep -F '|| jobs.quality.outputs.exit-code }}' "$WORKFLOW"
	assert_success
	# status also requires the job result: a failed harden-runner recheck
	# after lintro passed must not export passed (#1203).
	run grep -F "\${{ jobs.quality.result != 'success' && jobs.quality.outputs.status == 'passed' && 'failed'" "$WORKFLOW"
	assert_success
	run grep -F '|| jobs.quality.outputs.status }}' "$WORKFLOW"
	assert_success
	run grep -F 'exit-code: ${{ steps.quality.outputs.exit-code }}' "$WORKFLOW"
	assert_success
	run grep -F 'status: ${{ steps.quality.outputs.status }}' "$WORKFLOW"
	assert_success
}

@test "reusable-quality-lint: every workflow_call input has a default" {
	run awk '
		/^  workflow_call:$/ { in_call = 1 }
		in_call && /^    inputs:$/ { in_inputs = 1; next }
		in_inputs && /^    [a-z]/ { in_inputs = 0 }
		in_inputs && /^      [a-z0-9-]+:$/ {
			if (name != "" && !has_default) { print "missing default: " name; bad = 1 }
			name = $1; has_default = 0
		}
		in_inputs && /^        default:/ { has_default = 1 }
		END {
			if (name != "" && !has_default) { print "missing default: " name; bad = 1 }
			exit bad
		}
	' "$WORKFLOW"
	assert_success
	assert_output ""
}

@test "reusable-quality-lint: run-quality action exposes the same verdict outputs" {
	local action="${PROJECT_ROOT}/.github/actions/run-quality/action.yml"
	run grep -F 'value: ${{ steps.classify-timeout.outputs.timeout-flake }}' "$action"
	assert_success
	run grep -F 'value: ${{ steps.classify-timeout.outputs.timed-out-tools }}' "$action"
	assert_success
	run grep -F 'classify-lint-timeout-advisory.sh' "$action"
	assert_success
	run grep -F 'classify-lint-timeout.py' "${PROJECT_ROOT}/scripts/ci/actions/classify-lint-timeout-advisory.sh"
	assert_success
}

# --------------------------------------------------------------------------
# Semgrep version-check passthrough (lgtm-hq/py-lintro#2521)
# --------------------------------------------------------------------------

@test "reusable-quality-lint: semgrep-enable-version-check defaults to 1" {
	run awk '/^      semgrep-enable-version-check:$/{show=1;next} show&&/^      [a-z]/ {exit} show{print}' \
		"$WORKFLOW"
	assert_success
	assert_output --partial 'default: "1"'
	assert_output --partial "type: string"
}

# The value only helps if it reaches the container: the lint step must export
# it so run-lintro-docker.sh can forward it with -e.
@test "reusable-quality-lint: lint step exports SEMGREP_ENABLE_VERSION_CHECK" {
	run awk '
		/- name: Run lintro quality checks/ { in_step = 1 }
		in_step && /^      - name: / && !/Run lintro quality checks/ { exit }
		in_step && /SEMGREP_ENABLE_VERSION_CHECK: \$\{\{ inputs\.semgrep-enable-version-check \}\}/ {
			found = 1
		}
		END { exit !found }
	' "$WORKFLOW"
	assert_success
}

# --------------------------------------------------------------------------
# Persistent mypy cache (#1955): without it every run type-checks the whole
# tree cold inside a fresh container and times out on slow hosted runners.
# --------------------------------------------------------------------------

# Prints one step block (from its "- name:" line to the next step).
_step_block() {
	local file="$1" name="$2" indent="$3"
	awk -v name="$name" -v indent="$indent" '
		index($0, indent "- name: " name) == 1 { in_step = 1; print; next }
		in_step && index($0, indent "- name: ") == 1 { exit }
		in_step { print }
	' "$file"
}

# Prints the key: entry of a cache step (including its continuation line).
_cache_key() {
	_step_block "$@" | awk '
		/^ +key:/ { k = 1; print; next }
		k && /^ +[a-z-]+:/ { exit }
		k && /^ +#/ { exit }
		k { print }
	'
}

@test "reusable-quality-lint: mypy-cache defaults to true" {
	run awk '/^      mypy-cache:$/{show=1;next} show&&/^      [a-z]/ {exit} show{print}' \
		"$WORKFLOW"
	assert_success
	assert_output --partial "type: boolean"
	assert_output --partial "default: true"
	assert_output --partial "required: false"
}

@test "reusable-quality-lint: mypy cache is restored before lint and saved after it" {
	run awk '
		/^      - name: Restore mypy cache$/ { restore = NR }
		/^      - name: Run lintro quality checks$/ { lint = NR }
		/^      - name: Save mypy cache$/ { save = NR }
		END { exit !(restore && lint && save && restore < lint && lint < save) }
	' "$WORKFLOW"
	assert_success
}

@test "reusable-quality-lint: mypy cache steps are gated, pinned and non-fatal" {
	run _step_block "$WORKFLOW" "Restore mypy cache" "      "
	assert_success
	assert_output --partial "if: inputs.mypy-cache"
	assert_output --partial "continue-on-error: true"
	assert_output --regexp "uses: actions/cache/restore@[0-9a-f]{40} "
	assert_output --partial 'path: ${{ runner.temp }}/lintro-mypy-cache'

	# always(): a run where mypy timed out still saves the modules it finished.
	run _step_block "$WORKFLOW" "Save mypy cache" "      "
	assert_success
	assert_output --partial "if: always() && inputs.mypy-cache && steps.quality.outcome != 'skipped'"
	assert_output --partial "continue-on-error: true"
	assert_output --regexp "uses: actions/cache/save@[0-9a-f]{40} "
	assert_output --partial 'path: ${{ runner.temp }}/lintro-mypy-cache'
}

# The save key must be the restore key, or a run's save never matches the
# next run's restore-keys prefix.
@test "reusable-quality-lint: mypy cache save key matches the restore key" {
	local restore save
	restore="$(_cache_key "$WORKFLOW" "Restore mypy cache" "      ")"
	save="$(_cache_key "$WORKFLOW" "Save mypy cache" "      ")"
	[[ -n "$restore" ]]
	assert_equal "$save" "$restore"
	[[ "$restore" == *'run_id'* && "$restore" == *'run_attempt'* ]]
	[[ "$restore" == *'inputs.working-directory'* && "$restore" == *'inputs.lintro-image'* ]]
}

@test "reusable-quality-lint: lint step hands the cache directory to the container" {
	run _step_block "$WORKFLOW" "Run lintro quality checks" "      "
	assert_success
	assert_output --partial "MYPY_CACHE_HOST_DIR: \${{ inputs.mypy-cache && format('{0}/lintro-mypy-cache', runner.temp) || '' }}"
}

@test "reusable-quality-lint: run-quality action persists the mypy cache too" {
	local action="${PROJECT_ROOT}/.github/actions/run-quality/action.yml"
	run awk '/^  mypy-cache:$/{show=1;next} show&&/^  [a-z]/ {exit} show{print}' "$action"
	assert_success
	assert_output --partial 'default: "true"'
	run awk '
		/^    - name: Restore mypy cache$/ { restore = NR }
		/^    - name: Run lintro quality checks$/ { lint = NR }
		/^    - name: Save mypy cache$/ { save = NR }
		END { exit !(restore && lint && save && restore < lint && lint < save) }
	' "$action"
	assert_success
	run _step_block "$action" "Run lintro quality checks" "    "
	assert_output --partial "MYPY_CACHE_HOST_DIR:"
	assert_output --partial "format('{0}/lintro-mypy-cache', runner.temp)"
	run _step_block "$action" "Save mypy cache" "    "
	assert_output --partial "always()"
	assert_equal "$(_cache_key "$action" "Save mypy cache" "    ")" \
		"$(_cache_key "$action" "Restore mypy cache" "    ")"
}

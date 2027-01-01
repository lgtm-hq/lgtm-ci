#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Contract tests for the #770 publishing split.
#
# Three producer workflows carried a conditional publishing job. Because a
# reusable workflow's `permissions:` request is validated STATICALLY, before any
# job `if:` is evaluated, those jobs' scopes were part of the union every caller
# had to grant — including callers that had publishing switched off. #737
# established that each scope was genuinely used by the job declaring it, which
# left moving the job as the only lever.
#
# The permission unions themselves are pinned in
# test_reusable_permission_unions.bats. What is asserted here is that the split
# is *usable*: the artifact handoff each migrating caller depends on still lines
# up end to end, and the inputs left behind are accepted, inert and loud.

load "../../helpers/common"

WORKFLOW_DIR="${PROJECT_ROOT}/.github/workflows"
SBOM_UPLOAD="${WORKFLOW_DIR}/reusable-sbom-release-upload.yml"
COVERAGE="${WORKFLOW_DIR}/reusable-coverage.yml"
E2E_MATRIX="${WORKFLOW_DIR}/reusable-test-e2e-matrix.yml"
SBOM="${WORKFLOW_DIR}/reusable-sbom.yml"

# Raw value of `key` under the `with:` block of the named step.
#
# Fails loudly when the step or key is absent: an empty string with status 0
# would let the comparisons below pass vacuously the moment a step is renamed.
_step_with_value() {
	local workflow="$1" step_name="$2" with_key="$3" value
	value="$(awk -v step="      - name: ${step_name}" -v key="          ${with_key}: " '
		$0 == step { in_step = 1; next }
		in_step && /^      - name: / { exit }
		in_step && index($0, key) == 1 { print substr($0, length(key) + 1); exit }
	' "$workflow")"
	if [[ -z "$value" ]]; then
		echo "no '${with_key}:' under step '${step_name}' in ${workflow}" >&2
		return 1
	fi
	printf '%s' "$value"
}

# --- the artifact handoff --------------------------------------------------
#
# The split turned three in-workflow `needs:` edges into three artifact
# handoffs across workflow boundaries. Nothing in GitHub Actions checks that a
# downloaded name matches an uploaded one, so a drifted name surfaces as a red
# publish job on an otherwise green run — after the tests have already passed.

# The producer's upload name is an input, so a migrating caller can pass the
# same expression to both. What must not happen is the producer hardcoding a
# name the publisher cannot be told about.
@test "coverage: the artifact a caller hands the publisher is caller-nameable" {
	local value
	value="$(_step_with_value "$COVERAGE" "Upload coverage report" name)"
	[ "$value" = '${{ inputs.coverage-artifact-name }}' ] || {
		echo "coverage uploads '${value}', which a caller cannot name" >&2
		return 1
	}
}

@test "e2e-matrix: the merged report name derives from artifact-prefix" {
	local value
	value="$(_step_with_value "$E2E_MATRIX" "Upload merged report" name)"
	[ "$value" = '${{ inputs.artifact-prefix }}-merged-report' ] || {
		echo "e2e-matrix uploads '${value}'; docs promise <prefix>-merged-report" >&2
		return 1
	}
}

# The SBOM handoff is the one the split created outright: release-assets mode
# used to generate, sign and upload to the release in a single job. Both the
# producer's upload and the uploader's download default to `sbom`, so a caller
# that overrides neither still works. The uploader blanks the name only when
# the caller passes artifact-id instead (#1750).
@test "sbom: producer upload and release upload agree on the artifact name" {
	local produced consumed
	produced="$(_step_with_value "$SBOM" "Upload SBOM assets as artifact" name)"
	consumed="$(_step_with_value "$SBOM_UPLOAD" "Download SBOM artifact" name)"
	[ "$produced" = '${{ inputs.artifact-name }}' ]
	[ "$consumed" = "\${{ inputs.artifact-id == '' && inputs.artifact-name || '' }}" ]
}

# release-assets mode signs before handing over, or the signatures never reach
# the release: the split moved the upload, not the signing.
@test "sbom: release-assets signs before the artifact handoff" {
	run awk '
		/^  release-assets:$/ { in_job = 1 }
		in_job && /^  [a-zA-Z0-9_-]+:$/ && !/^  release-assets:$/ { exit }
		in_job && /^      - name: / { n += 1 }
		in_job && /^      - name: Sign SBOM files$/ { sign = n }
		in_job && /^      - name: Upload SBOM assets as artifact$/ { upload = n }
		END { exit !(sign && upload && sign < upload) }
	' "$SBOM"
	assert_success
}

# --- deprecated inputs: accepted, inert, loud ------------------------------

# Accepted: a reusable workflow rejects an unknown input with a hard
# startup_failure, so deleting these now would break every pinned caller at
# parse time instead of letting it migrate.
@test "deprecated inputs are still accepted by their workflows" {
	local entry workflow input
	for entry in \
		"reusable-coverage.yml:publish-pages" \
		"reusable-test-e2e-matrix.yml:publish-results" \
		"reusable-test-e2e-matrix.yml:pages-target-dir" \
		"reusable-test-e2e-matrix.yml:publish-egress-preset" \
		"reusable-test-e2e-matrix.yml:publish-allowed-endpoints" \
		"reusable-sbom.yml:upload-release-assets"; do
		workflow="${entry%%:*}"
		input="${entry#*:}"
		run awk -v key="      ${input}:" '
			$0 == key { found = 1 }
			END { exit !found }
		' "${WORKFLOW_DIR}/${workflow}"
		assert_success
	done
}

# Inert: each is read exactly once, by its own deprecation warning. A second
# reader would mean some behaviour still hangs off it, and a caller told the
# input does nothing would be misled.
@test "deprecated inputs are read only by their deprecation warning" {
	local entry workflow input count
	for entry in \
		"reusable-coverage.yml:publish-pages" \
		"reusable-test-e2e-matrix.yml:publish-results" \
		"reusable-test-e2e-matrix.yml:pages-target-dir" \
		"reusable-test-e2e-matrix.yml:publish-egress-preset" \
		"reusable-test-e2e-matrix.yml:publish-allowed-endpoints" \
		"reusable-sbom.yml:upload-release-assets"; do
		workflow="${entry%%:*}"
		input="${entry#*:}"
		count="$(grep -c "inputs\.${input}" "${WORKFLOW_DIR}/${workflow}" || true)"
		[ "$count" -eq 1 ] || {
			echo "${workflow}: inputs.${input} is read ${count} times, expected 1" >&2
			return 1
		}
		run grep -qF "INPUT_VALUE: \${{ inputs.${input} }}" \
			"${WORKFLOW_DIR}/${workflow}"
		assert_success
	done
}

# Loud: every deprecated input has a warning wired to the real script, and
# every warning names a replacement rather than just saying "removed".
@test "every deprecated input warns and names its replacement" {
	local workflow
	for workflow in reusable-coverage.yml reusable-test-e2e-matrix.yml \
		reusable-sbom.yml; do
		run grep -q "warn-deprecated-workflow-input.sh" \
			"${WORKFLOW_DIR}/${workflow}"
		assert_success
		run grep -q "REPLACEMENT:" "${WORKFLOW_DIR}/${workflow}"
		assert_success
	done
	# The coverage and e2e migrations must name the workflow to call, not just
	# say the input is gone.
	run grep -q "reusable-deploy-site-with-reports.yml" "$COVERAGE"
	assert_success
	run grep -q "reusable-deploy-site-with-reports.yml" "$E2E_MATRIX"
	assert_success
	run grep -q "reusable-sbom-release-upload.yml" "$SBOM"
	assert_success
}

# The deprecated outputs must stay declared — a caller (and actionlint in the
# caller's repo) resolves a removed output to nothing — and must evaluate to a
# constant rather than to a job that no longer exists. The value is an empty
# *expression*, not an empty string: actionlint rejects `value: ""` outright.
@test "deprecated Pages URL outputs are declared and constant" {
	# Passed through -v rather than inlined: the literal contains the single
	# quotes that would otherwise close the awk program's own quoting.
	local constant="        value: \${{ '' }}"
	local entry workflow output
	for entry in "${COVERAGE}:pages-url" "${E2E_MATRIX}:report-url"; do
		workflow="${entry%:*}"
		output="${entry##*:}"
		run awk -v key="      ${output}:" -v constant="$constant" '
			$0 == key { in_output = 1; next }
			in_output && /^      [a-z-]+:$/ { exit }
			in_output && $0 == constant { ok = 1 }
			END { exit !ok }
		' "$workflow"
		assert_success
	done
}

@test "publisher: is reachable from the docs a migrating caller reads" {
	local doc
	for doc in docs/guides/publishing.md docs/pages-publishing.md \
		docs/workflows/testing.md docs/workflows/README.md; do
		run grep -q "reusable-deploy-site-with-reports" "${PROJECT_ROOT}/${doc}"
		assert_success
	done
	for doc in docs/guides/sbom-upload.md docs/contract/sbom.md \
		docs/workflows/README.md; do
		run grep -q "reusable-sbom-release-upload" "${PROJECT_ROOT}/${doc}"
		assert_success
	done
}

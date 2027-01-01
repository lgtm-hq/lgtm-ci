#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Contract tests for reusable-workflow artifact names (#726).
#
# actions/upload-artifact v4+ rejects a second upload of an existing name with
# 409 Conflict. Two collision classes are reachable: sibling reusables a caller
# runs in one workflow run sharing a default name, and one reusable invoked
# twice in a run re-uploading its own name.

load "../../helpers/common"

WORKFLOW_DIR="${PROJECT_ROOT}/.github/workflows"
E2E_MATRIX="${WORKFLOW_DIR}/reusable-test-e2e-matrix.yml"
PREFIX_VALIDATOR="${PROJECT_ROOT}/scripts/ci/actions/validate-artifact-prefix.sh"

# reusable-quality-lint.yml is asserted by
# test_reusable_quality_lint_workflow.bats instead (#717/#724 own that upload).
_reusable_workflows() {
	local wf
	for wf in "${WORKFLOW_DIR}"/reusable-*.yml; do
		if [[ "$(basename "$wf")" != "reusable-quality-lint.yml" ]]; then
			printf '%s\n' "$wf"
		fi
	done
}

# Emits "<file><TAB><raw name value>" for every upload-artifact step. The
# artifact name is always the first `with:` key on these steps.
_upload_names() {
	local wf
	while read -r wf; do
		awk -v file="$(basename "$wf")" '
			/uses: actions\/upload-artifact@/ { in_block = 1; next }
			in_block && /^ *name: / {
				line = $0
				sub(/^ *name: /, "", line)
				print file "\t" line
				in_block = 0
			}
			in_block && /^      - name: / { in_block = 0 }
		' "$wf"
	done < <(_reusable_workflows)
}

# Emits "<file>:<line>" for every upload-artifact step missing overwrite: true.
_uploads_missing_overwrite() {
	local wf
	while read -r wf; do
		awk -v file="$(basename "$wf")" '
			/uses: actions\/upload-artifact@/ {
				in_block = 1
				start = NR
				overwritten = 0
				next
			}
			in_block && /^ *overwrite: true$/ { overwritten = 1 }
			in_block && (/^      - name: / || /^  [a-zA-Z0-9_-]+:/) {
				if (!overwritten) { print file ":" start }
				in_block = 0
			}
			END { if (in_block && !overwritten) print file ":" start }
		' "$wf"
	done < <(_reusable_workflows)
}

# A caller may invoke the same reusable twice in one run (a bounded retry, or
# two fan-out legs). Without overwrite the second upload 409s; the later
# attempt is the authoritative one.
@test "reusable workflows: every artifact upload sets overwrite: true" {
	run _uploads_missing_overwrite
	assert_success
	assert_output ""
}

# Literal (non-expression) names are the ones a caller cannot disambiguate, so
# two reusables must never share one. Expression-valued names are covered by the
# per-workflow default assertions below.
@test "reusable workflows: no literal artifact name is uploaded by two workflows" {
	local shared
	shared="$(_upload_names | awk -F'\t' '
		$2 ~ /\$\{\{/ { next }
		$2 == ">-" || $2 == "|" || $2 == "" { next }
		{ print $2 "\t" $1 }
	' | sort -u | cut -f1 | uniq -d)"
	[ -z "$shared" ] || {
		echo "artifact names shared by two reusable workflows: ${shared}" >&2
		return 1
	}
}

@test "reusable-link-check: link report artifact name defaults to lychee-report" {
	run awk '/^      link-report-artifact-name:$/{show=1;next} show&&/^      [a-z]/ {exit} show{print}' \
		"${WORKFLOW_DIR}/reusable-link-check.yml"
	assert_success
	assert_output --partial 'default: "lychee-report"'
}

# Distinct from reusable-link-check.yml's default: a caller can run both in one
# run, and before #726 both uploaded `lychee-report` — the second 409'd.
@test "reusable-site-quality: link report artifact name defaults to site-lychee-report" {
	run awk '/^      link-report-artifact-name:$/{show=1;next} show&&/^      [a-z]/ {exit} show{print}' \
		"${WORKFLOW_DIR}/reusable-site-quality.yml"
	assert_success
	assert_output --partial 'default: "site-lychee-report"'
}

# reusable-coverage.yml's handoff has no tolerance guard, so a caller invoking
# it twice in one run (per working directory, say) must be able to keep the two
# uploads apart instead of having overwrite silently pick one.
@test "reusable-coverage: coverage artifact name defaults to coverage-report" {
	run awk '/^      coverage-artifact-name:$/{show=1;next} show&&/^      [a-z]/ {exit} show{print}' \
		"${WORKFLOW_DIR}/reusable-coverage.yml"
	assert_success
	assert_output --partial 'default: "coverage-report"'
}

# Upload and the summary publisher must both resolve the same name, or an
# override splits the handoff. Asserted per step block, not by file-wide grep: a
# hardcoded name inside the real step would otherwise hide behind matching text
# elsewhere in the file.
#
# The third consumer, the Pages publisher's download, moved out of this file in
# #770 and is asserted in test_reusable_publish_split.bats — it now takes the
# name as its own `artifact-name` input, which the caller wires up.
@test "reusable-coverage: every consumer of the artifact reuses the input" {
	local step
	for step in "Upload coverage report"; do
		run awk -v step="      - name: ${step}" '
			$0 == step { seen = 1; in_step = 1; next }
			in_step && /^      - name: / { exit }
			in_step && /^          name: / {
				line = $0
				sub(/^          name: /, "", line)
				resolved = (line == "${{ inputs.coverage-artifact-name }}")
				exit
			}
			END { exit !(seen && resolved) }
		' "${WORKFLOW_DIR}/reusable-coverage.yml"
		assert_success
	done
	# The publish-test-summary caller job reads the record named after the same input.
	run grep -cF 'results-artifact-pattern: ${{ inputs.coverage-artifact-name }}-results-tests' \
		"${WORKFLOW_DIR}/reusable-coverage.yml"
	assert_output "1"
}

@test "reusable-link-check: report publisher reuses link-report-artifact-name" {
	run grep -F 'artifact-name: ${{ inputs.link-report-artifact-name }}' \
		"${WORKFLOW_DIR}/reusable-link-check.yml"
	assert_success
}

# github.run_id is stable across a rerun, so the two Playwright reusables shared
# one name for any caller running both.
@test "reusable-test-e2e-playwright: report name falls back to playwright-report-<run_id>" {
	run grep -F "format('playwright-report-{0}', github.run_id)" \
		"${WORKFLOW_DIR}/reusable-test-e2e-playwright.yml"
	assert_success
}

@test "reusable-test-e2e: report name falls back to e2e-report-<run_id>" {
	run grep -F "format('e2e-report-{0}', github.run_id)" \
		"${WORKFLOW_DIR}/reusable-test-e2e.yml"
	assert_success
	run grep -F 'playwright-report-${{ github.run_id }}' \
		"${WORKFLOW_DIR}/reusable-test-e2e.yml"
	assert_failure
}

# Convenience/report payloads only: their verdict lives in a separate step, and
# every in-repo consumer already tolerates a missing artifact. A storage hiccup
# must not redden an otherwise green job (#696 pattern).
@test "reusable workflows: convenience report uploads are non-fatal and warn" {
	local entry wf step
	for entry in \
		"reusable-link-check.yml:Upload link report" \
		"reusable-site-quality.yml:Upload lychee report" \
		"reusable-security-audit.yml:Upload comment artifact" \
		"reusable-validate.yml:Upload validation report" \
		"reusable-test-shell.yml:Upload test results" \
		"reusable-test-shell.yml:Upload coverage report" \
		"reusable-test-e2e.yml:Upload report" \
		"reusable-test-e2e-playwright.yml:Upload Playwright report"; do
		wf="${entry%%:*}"
		step="${entry#*:}"
		run awk -v step="      - name: ${step}" '
			$0 == step { in_step = 1; next }
			in_step && /^      - name: / { exit }
			in_step && /^        continue-on-error: true$/ { found = 1 }
			END { exit !found }
		' "${WORKFLOW_DIR}/${wf}"
		assert_success
		# The warn step directly follows the upload it reports on.
		run awk -v step="      - name: ${step}" '
			$0 == step { in_step = 1; next }
			in_step && /^      - name: Warn on/ { found = 1; exit }
			in_step && /^      - name: / { exit }
			END { exit !found }
		' "${WORKFLOW_DIR}/${wf}"
		assert_success
	done
}

# The uploads these warnings report on are always()-gated, so the warning must be
# too: without it the implicit success() check skips the warning on exactly the
# runs where the tests failed — the storage hiccup would then go unreported.
@test "reusable workflows: upload warnings survive a failed job" {
	local wf missing=""
	while read -r wf; do
		# Warnings that report on an upload step's outcome only. Publisher-job
		# download warnings are excluded: nothing runs before their download, so
		# the job cannot already be failing when they are evaluated.
		if ! awk '
			/^      - name: Warn on/ { in_step = 1; next }
			in_step && /^        if: .*steps\.upload-[A-Za-z0-9_-]*\.outcome/ {
				if ($0 !~ /if: always\(\)/) { bad = 1 }
				in_step = 0
			}
			in_step && /^      - name: / { in_step = 0 }
			END { exit bad }
		' "$wf"; then
			missing+=" $(basename "$wf")"
		fi
	done < <(_reusable_workflows)
	[ -z "$missing" ] || {
		echo "warn steps missing always():${missing}" >&2
		return 1
	}
}

# The inverse guard: these artifacts are a job's verdict or a downstream job's
# required input, so continue-on-error would turn a real failure green.
@test "reusable workflows: verdict uploads stay fatal" {
	local entry wf step
	for entry in \
		"reusable-build-artifact.yml:Upload build artifact" \
		"reusable-build-python-dist.yml:Upload Python distribution" \
		"reusable-build-rust-binaries.yml:Upload binaries" \
		"reusable-coverage.yml:Upload coverage report" \
		"reusable-docker-multiplatform-publish.yml:Upload staging digest" \
		"reusable-site-quality.yml:Upload site artifact" \
		"reusable-test-e2e-matrix.yml:Upload merged report" \
		"reusable-test-node.yml:Upload build artifact" \
		"reusable-test-node.yml:Upload test record" \
		"reusable-test-node-custom.yml:Upload test record" \
		"reusable-test-python.yml:Upload test record" \
		"reusable-test-shell.yml:Upload test record" \
		"reusable-test-e2e-playwright.yml:Upload test record" \
		"reusable-test-e2e-matrix.yml:Upload test record" \
		"reusable-coverage.yml:Upload test record" \
		"reusable-site-quality.yml:Upload test record" \
		"reusable-rust-test.yml:Upload test record"; do
		wf="${entry%%:*}"
		step="${entry#*:}"
		run awk -v step="      - name: ${step}" '
			$0 == step { seen = 1; in_step = 1; next }
			in_step && /^      - name: / { exit }
			in_step && /^        continue-on-error: true$/ { bad = 1; exit }
			END { exit (!seen || bad) }
		' "${WORKFLOW_DIR}/${wf}"
		assert_success
	done
}

# --- reusable-test-e2e-matrix artifact namespacing (#739) -------------------
#
# The merge job collects shards with a glob. Before #739 every site was the
# literal `playwright`, so two calls of this reusable in one run shared one
# namespace and the second call's merge swallowed the first call's shards.

# Raw value of `key` under the `with:` or `env:` block of the named step, read out of the
# real YAML so the assertions below cannot drift from the workflow.
#
# Fails loudly when the step or key is absent: returning an empty string with
# status 0 would let the comparisons below pass vacuously against '' == '' the
# moment a step is renamed or its indentation drifts.
_e2e_matrix_with_value() {
	local step_name="$1" with_key="$2" value
	value="$(awk -v step="      - name: ${step_name}" -v key="          ${with_key}: " '
		$0 == step { in_step = 1; next }
		in_step && /^      - name: / { exit }
		in_step && index($0, key) == 1 { print substr($0, length(key) + 1); exit }
	' "$E2E_MATRIX")"
	if [[ -z "$value" ]]; then
		echo "no '${with_key}:' under step '${step_name}' in ${E2E_MATRIX}" >&2
		return 1
	fi
	printf '%s' "$value"
}

@test "reusable-test-e2e-matrix: artifact-prefix defaults to playwright" {
	run awk '/^      artifact-prefix:$/{show=1;next} show&&/^      [a-z]/ {exit} show{print}' \
		"$E2E_MATRIX"
	assert_success
	assert_output --partial 'default: "playwright"'
	assert_output --partial "type: string"
	assert_output --partial "required: false"
}

# Every shard artifact holds the same playwright-results.json; merged into one
# directory they overwrite each other and the merge sees only the last shard
# (#1474). The script gives each one a directory of its own, also a single one.
@test "reusable-test-e2e-matrix: shard reports are collected by the exact names of the matrix" {
	run _e2e_matrix_with_value "Download all reports" NAMES
	assert_success
	assert_output '${{ inputs.artifact-prefix }}-report-*-*-*'
	run _e2e_matrix_with_value "Download all reports" MATRIX_KEY
	assert_output 'suite, browser, shard'
	# A leg that died has an error of its own, and the canary retries only by that.
	run _e2e_matrix_with_value "Download all reports" MISSING_LEVEL
	assert_output "\${{ needs.test.result == 'success' && 'error' || 'warning' }}"
	run _e2e_matrix_with_value "Collect test records" MISSING_LEVEL
	assert_output "\${{ needs.test.result == 'success' && 'error' || 'warning' }}"
}

# The merge checks every leg against the setup matrix, so a leg that uploaded
# no results fails the merge instead of shrinking the totals (#1474).
@test "reusable-test-e2e-matrix: the merge expects every matrix leg" {
	run _e2e_matrix_with_value "Merge reports" expected-matrix
	assert_success
	assert_output "\${{ needs.setup.outputs.json-results == 'true' && needs.setup.outputs.matrix || '' }}"
	run _e2e_matrix_with_value "Merge reports" artifact-prefix
	assert_output '${{ inputs.artifact-prefix }}-report'
}

# A leg that died before Playwright wrote results already failed the test job:
# the merge must not add an ::error:: of its own, or the external canary
# cannot retry the run on the leg's infrastructure signature.
@test "reusable-test-e2e-matrix: the merge gets the test job's result" {
	run _e2e_matrix_with_value "Merge reports" test-result
	assert_success
	assert_output '${{ needs.test.result }}'
	run awk '/^  merge:$/ { m = 1; next } m && /^  [a-z]/ { exit } m && /^    needs:/ { print; exit }' "$E2E_MATRIX"
	assert_output --regexp '^    needs: \[(.*, )?test(, .*)?\]$'
}

# The runner and the merge gate must read one normalised reporter: expressions
# compare case-insensitively, the runner did not, and `JUnit` skipped the
# shard check while the legs wrote JSON (#1474). No step reads the raw input
# except the step that normalises it.
@test "reusable-test-e2e-matrix: only the setup normaliser reads inputs.reporter" {
	run _e2e_matrix_with_value "Run Playwright" reporter
	assert_output '${{ needs.setup.outputs.reporter }}'
	run grep -c 'inputs\.reporter' "$E2E_MATRIX"
	assert_output "1"
	run grep -F 'REPORTER: ${{ inputs.reporter }}' "$E2E_MATRIX"
	assert_success
	run grep -cF 'reporter: ${{ steps.reporter.outputs.reporter }}' "$E2E_MATRIX"
	assert_output "1"
	run grep -cF 'json-results: ${{ steps.reporter.outputs.json-results }}' "$E2E_MATRIX"
	assert_output "1"
}

# The fixture's verify job reads per-shard counts from the workflow outputs.
@test "reusable-test-e2e-matrix: shard-counts comes from the records" {
	run grep -cF 'shard-counts: ${{ steps.report.outputs.job-counts }}' "$E2E_MATRIX"
	assert_output "1"
	run grep -cF 'value: ${{ jobs.merge.outputs.shard-counts }}' "$E2E_MATRIX"
	assert_output "1"
	run grep -cF 'value: ${{ steps.record.outputs.job-counts }}' \
		"${PROJECT_ROOT}/.github/actions/merge-playwright-reports/action.yml"
	assert_output "1"
}

# The guard only helps if the workflow actually runs it, and it must run in the
# job every other job depends on so an invalid prefix fails before any upload.
@test "reusable-test-e2e-matrix: the setup job validates the prefix" {
	# Both facts must hold for the *same* step: tracked independently, a
	# validator step with no env plus an unrelated step carrying the env would
	# satisfy the assertion while the script ran with an empty prefix.
	run awk '
		/^  setup:$/ { in_job = 1 }
		in_job && /^  [a-zA-Z0-9_-]+:$/ && !/^  setup:$/ { exit }
		in_job && /^      - name: / { step_script = 0; step_wired = 0 }
		in_job && /validate-artifact-prefix\.sh$/ { step_script = 1 }
		in_job && /ARTIFACT_PREFIX: \$\{\{ inputs\.artifact-prefix \}\}$/ { step_wired = 1 }
		step_script && step_wired { ok = 1 }
		END { exit !ok }
	' "$E2E_MATRIX"
	assert_success
}

# always() on the merge job would otherwise run it after setup failed, i.e.
# after the prefix was rejected — globbing with the very value the validator
# refused. The test dependency stays loose so a report is still merged when
# tests fail; only setup is required to have succeeded.
@test "reusable-test-e2e-matrix: a failed setup blocks the merge job" {
	run awk '
		/^  merge:$/ { in_job = 1 }
		in_job && /^  [a-zA-Z0-9_-]+:$/ && !/^  merge:$/ { exit }
		in_job && /^    needs: / && /setup/ && /test/ { needs_setup = 1 }
		in_job && /^    if: / && /always\(\)/ &&
			/needs\.setup\.result == .success./ { gated = 1 }
		END { exit !(needs_setup && gated) }
	' "$E2E_MATRIX"
	assert_success
}

# The publish job used to guard `needs.merge.result == 'success'`, because
# !cancelled() alone also passes when merge was skipped or failed and publish
# then dies downloading a merged report that was never produced. #770 moved the
# deploy into a workflow the caller invokes, so the workflow can no longer
# enforce that ordering for the caller — the documented snippets have to, and a
# snippet without `needs:` would reproduce exactly that failure for everyone who
# copies it.
@test "docs: the publisher snippets order the deploy after its producer" {
	# The producer job names the snippets use. Asserting membership rather than
	# mere presence of a `needs:` is the point: a snippet depending on some
	# unrelated job would satisfy "has a needs" while still racing the report
	# upload, which is the exact failure the old `needs.merge.result` guard
	# existed to prevent.
	local producers="coverage e2e-matrix"
	local doc
	for doc in docs/pages-publishing.md docs/guides/publishing.md \
		docs/workflows/testing.md; do
		run awk -v producers="$producers" '
			BEGIN { split(producers, p, " "); for (i in p) is_producer[p[i]] = 1 }
			# A new job key ends the previous job block, so a `needs:` never
			# leaks across snippet boundaries.
			/^[[:space:]]*[a-z0-9-]+:[[:space:]]*$/ { pending = 0 }
			/^[[:space:]]+needs:[[:space:]]/ {
				value = $0
				sub(/^[[:space:]]+needs:[[:space:]]*/, "", value)
				# Normalise the list form `needs: [a, b]` to bare names so both
				# spellings are accepted and neither is accepted vacuously.
				gsub(/[][,]/, " ", value)
				pending = 0
				n = split(value, names, " ")
				for (i = 1; i <= n; i++) {
					if (names[i] in is_producer) { pending = 1 }
				}
			}
			/reusable-publish-test-results-pages\.yml@/ {
				calls += 1
				if (pending) { ordered += 1 }
			}
			END { exit !(calls > 0 && calls == ordered) }
		' "${PROJECT_ROOT}/${doc}"
		assert_success
	done
}

# --- language test reusables artifact namespacing (#1091) -------------------
#
# The language test reusables uploaded flat names (`python-coverage`,
# `rust-coverage-lcov`, `shell-coverage`, `<lang>-results-<version>`) with
# overwrite: true, so a caller invoking one of them twice in a run silently kept
# only the second call's coverage (#1074 reproduction). They now share the E2E
# `artifact-prefix` contract (#752): every upload name and download glob is
# built from the input, the same script validates it, and the default is the
# language word so a single-call consumer keeps today's names.
#
# "<file>:<default prefix>:<job that validates>[,<job>]"
LANGUAGE_TEST_WORKFLOWS=(
	"reusable-test-python.yml:python:prepare"
	"reusable-test-node.yml:node:prepare"
	"reusable-test-node-custom.yml:node_custom:prepare"
	"reusable-rust-test.yml:rust:prepare"
	"reusable-test-shell.yml:shell:test,shard-setup"
)

# Raw value of `key` under the `with:` block of the named step inside the named
# job (the shell workflow repeats step names across jobs). A `>-` folded scalar
# is joined into one line. Fails loudly when the job, step or key is absent so
# a renamed step cannot make the comparisons below pass vacuously.
_lang_with_value() {
	local file="$1" job="$2" step_name="$3" with_key="$4" value
	value="$(awk -v job="  ${job}:" -v step="      - name: ${step_name}" \
		-v key="          ${with_key}: " '
		$0 == job { in_job = 1; next }
		in_job && /^  [a-zA-Z0-9_-]+:$/ { exit }
		in_job && $0 == step { in_step = 1; next }
		in_step && folded {
			if ($0 ~ /^            /) {
				line = $0
				sub(/^ +/, "", line)
				out = (out == "" ? line : out " " line)
				next
			}
			exit
		}
		in_step && /^      - name: / { exit }
		in_step && index($0, key) == 1 {
			v = substr($0, length(key) + 1)
			if (v == ">-") { folded = 1; next }
			print v
			exit
		}
		END { if (folded) print out }
	' "${WORKFLOW_DIR}/${file}")"
	if [[ -z "$value" ]]; then
		echo "no '${with_key}:' under step '${step_name}' in job '${job}' of ${file}" >&2
		return 1
	fi
	printf '%s' "$value"
}

_lang_job_validates_prefix() {
	local file="$1" job="$2"
	# Both facts must hold for the *same* step, as in the E2E test above.
	awk -v job="  ${job}:" '
		$0 == job { in_job = 1; next }
		in_job && /^  [a-zA-Z0-9_-]+:$/ { exit }
		in_job && /^      - name: / { step_script = 0; step_wired = 0 }
		in_job && /validate-artifact-prefix\.sh$/ { step_script = 1 }
		in_job && /ARTIFACT_PREFIX: \$\{\{ inputs\.artifact-prefix \}\}$/ { step_wired = 1 }
		step_script && step_wired { ok = 1 }
		END { exit !ok }
	' "${WORKFLOW_DIR}/${file}"
}

@test "language test reusables: artifact-prefix defaults to the language word" {
	local entry wf prefix
	for entry in "${LANGUAGE_TEST_WORKFLOWS[@]}"; do
		IFS=: read -r wf prefix _ <<<"$entry"
		run awk '/^      artifact-prefix:$/{show=1;next} show&&/^      [a-z]/ {exit} show{print}' \
			"${WORKFLOW_DIR}/${wf}"
		assert_success
		assert_output --partial "default: \"${prefix}\""
		assert_output --partial "type: string"
		assert_output --partial "required: false"
		# The default itself must pass the validator the workflow runs.
		run env ARTIFACT_PREFIX="$prefix" bash "$PREFIX_VALIDATOR"
		assert_success
	done
}

# The validator must run in a job every upload and download depends on, so an
# invalid prefix fails before any artifact site uses it. The shell workflow has
# no prepare job: its single-job path validates in `test` and the sharded path
# in `shard-setup`, which `test-sharded` and `aggregate` depend on.
@test "language test reusables: an upstream job validates the prefix" {
	local entry wf jobs job
	for entry in "${LANGUAGE_TEST_WORKFLOWS[@]}"; do
		IFS=: read -r wf _ jobs <<<"$entry"
		for job in ${jobs//,/ }; do
			run _lang_job_validates_prefix "$wf" "$job"
			assert_success
		done
	done
}

# Validation only helps if a rejected prefix also stops the artifact sites that
# run under always(). The shell workflow is the one with such sites outside a
# prepare-dependent job: its aggregate job must list shard-setup and require
# its success (the E2E merge-job rule), and the single-job uploads must
# require the validator step's success rather than uploading under a value the
# validator refused.
@test "reusable-test-shell: a rejected prefix blocks the always()-gated artifact sites" {
	run awk '
		/^  aggregate:$/ { in_job = 1 }
		in_job && /^  [a-zA-Z0-9_-]+:$/ && !/^  aggregate:$/ { exit }
		in_job && /^    needs: / && /shard-setup/ && /test-sharded/ { needs_setup = 1 }
		in_job && /^    if: / { in_if = 1 }
		in_job && in_if && /always\(\)/ { always = 1 }
		in_job && in_if && /needs\.shard-setup\.result == .success./ { gated = 1 }
		in_job && in_if && /^    [a-z]/ && !/^    if: / { in_if = 0 }
		END { exit !(needs_setup && always && gated) }
	' "${WORKFLOW_DIR}/reusable-test-shell.yml"
	assert_success
	local step
	for step in "Upload test results" "Upload coverage report"; do
		run awk -v step="      - name: ${step}" '
			/^  test:$/ { in_job = 1 }
			in_job && /^  [a-zA-Z0-9_-]+:$/ && !/^  test:$/ { exit }
			in_job && $0 == step { in_step = 1; next }
			in_step && /^      - name: / { exit }
			in_step && /steps\.artifact-prefix\.outcome == .success./ { gated = 1 }
			END { exit !gated }
		' "${WORKFLOW_DIR}/reusable-test-shell.yml"
		assert_success
	done
	# The id those conditions refer to is the validator step itself.
	run awk '
		/^  test:$/ { in_job = 1 }
		in_job && /^  [a-zA-Z0-9_-]+:$/ && !/^  test:$/ { exit }
		in_job && /^      - name: Validate artifact prefix$/ { in_step = 1; next }
		in_step && /^      - name: / { in_step = 0 }
		in_step && /^        id: artifact-prefix$/ { has_id = 1 }
		END { exit !has_id }
	' "${WORKFLOW_DIR}/reusable-test-shell.yml"
	assert_success
}

# The *-publish workflows are consumers in a separate caller job: they must
# take the same input, validate it before the download, and download the
# prefixed name/glob, or a non-default prefix on the producer strands the
# Pages publish on a 404 (#1091).
@test "reusable-test-*-publish: the publish consumers accept and apply the prefix" {
	local entry wf prefix key expected value
	for entry in \
		"reusable-test-python-publish.yml|python|name|\${{ inputs.artifact-prefix }}-coverage" \
		"reusable-test-node-publish.yml|node|pattern|\${{ inputs.artifact-prefix }}-coverage-!(*-shard-*)"; do
		IFS='|' read -r wf prefix key expected <<<"$entry"
		run awk '/^      artifact-prefix:$/{show=1;next} show&&/^      [a-z]/ {exit} show{print}' \
			"${WORKFLOW_DIR}/${wf}"
		assert_success
		assert_output --partial "default: \"${prefix}\""
		run _lang_job_validates_prefix "$wf" publish
		assert_success
		value="$(_lang_with_value "$wf" publish "Download coverage" "$key")"
		[ "$value" = "$expected" ] || {
			echo "${wf}: Download coverage ${key} is ${value}, expected ${expected}" >&2
			return 1
		}
		# The validator precedes the download in the same job.
		run awk '
			/^  publish:$/ { in_job = 1 }
			in_job && /validate-artifact-prefix\.sh$/ { v = NR }
			in_job && /^      - name: Download coverage$/ { d = NR }
			END { exit !(v && d && v < d) }
		' "${WORKFLOW_DIR}/${wf}"
		assert_success
	done
	# The Node merge script receives the prefix the glob was built from.
	run awk '
		/^      - name: Merge coverage report$/ { in_step = 1; next }
		in_step && /^      - name: / { exit }
		in_step && /^          ARTIFACT_PREFIX: \$\{\{ inputs\.artifact-prefix \}\}$/ { ok = 1 }
		END { exit !ok }
	' "${WORKFLOW_DIR}/reusable-test-node-publish.yml"
	assert_success
	run grep -nE "name: python-coverage$|pattern: node-coverage-\*$" \
		"${WORKFLOW_DIR}/reusable-test-python-publish.yml" \
		"${WORKFLOW_DIR}/reusable-test-node-publish.yml"
	assert_failure
}

# Every job that runs a script sourcing results.sh validates against
# schemas/results.v1.json, so its tooling checkout must list schemas/ (#1080).
@test "workflows running results.v1 scripts check out schemas/" {
	local wf
	while IFS= read -r wf; do
		run grep -c '^            schemas/$' "$wf"
		[ "${output:-0}" -ge 1 ] || {
			echo "${wf}: runs a results.v1 script but its sparse-checkout-extra lacks schemas/" >&2
			return 1
		}
	done < <(grep -l -E 'run-lintro-audit\.sh|assert-required-check\.sh|results-update\.sh|write-coverage-results\.sh' "${WORKFLOW_DIR}"/*.yml)
}

# Two sibling Playwright calls that already keep their reports apart through
# report-artifact-name must keep their test records apart too (#752).
@test "reusable-test-e2e-playwright: results name follows report-artifact-name for sibling calls" {
	local wf="${WORKFLOW_DIR}/reusable-test-e2e-playwright.yml"
	# The look at the name before the tests, the record and the comment job, and the
	# input of its own comes first in all three.
	run grep -c "^ *&& format('{0}-results', inputs.report-artifact-name) || 'playwright-results' }}-tests" "$wf"
	assert_output "3"
	run grep -c "{{ inputs.results-artifact-name || inputs.report-artifact-name != ''\$" "$wf"
	assert_output "3"
}

# What a job uploads is what its gate judged (#2123): the record is written with the
# verdict of every threshold, uploaded also when it is red, and only then does the
# gate stop the job.
@test "test workflows: the record is uploaded before the gate stops the job" {
	local entry wf job
	for entry in "reusable-test-python.yml:test" "reusable-test-node.yml:test-vitest" \
		"reusable-test-node-custom.yml:test" "reusable-rust-test.yml:test" "reusable-test-shell.yml:test" \
		"reusable-test-shell.yml:aggregate" "reusable-test-e2e-playwright.yml:test" \
		"reusable-test-e2e-matrix.yml:test" "reusable-coverage.yml:coverage" "reusable-site-quality.yml:site-test"; do
		wf="${entry%%:*}"
		job="${entry##*:}"
		run awk -v job="  ${job}:" '
			$0 == job { in_job = 1; next }
			in_job && /^  [a-zA-Z0-9_-]+:$/ { exit }
			in_job && /results_report\.py (write|report)( |$)/ && !record { record = NR }
			in_job && /^      - name: Upload test record$/ { upload = NR; want = 1; next }
			want && /^        if: / { always = /always\(\)/ || />-$/; want = 0 }
			in_job && /results_report\.py gate( |$)/ { gate = NR }
			END { exit !(record && upload && gate && always && record < upload && upload < gate) }
		' "${WORKFLOW_DIR}/${wf}"
		[[ "$status" -eq 0 ]] || fail "${wf}: ${job} does not write, upload and judge in this order"
	done
}

#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Contract tests for the reusable-test-python workflow

load "../../helpers/common"

WORKFLOW="${PROJECT_ROOT}/.github/workflows/reusable-test-python.yml"
VALIDATOR="${PROJECT_ROOT}/scripts/ci/actions/validate-test-compat-coverage-contract.sh"

# =============================================================================
# Aggregate job reachability (#756, #1058)
#
# The `aggregate` job runs for every non-skipped call so its required check
# fails closed (#1058), but its summary steps (download + aggregate) run only
# with a non-empty `python-versions`. `prepare` runs the compat/coverage
# contract validator, which rejects `coverage: true` alongside a non-empty
# `python-versions` (#345), so the matrix summary path never sees coverage.
# The single-version path gates on the test job result alone; coverage is
# verdicted inside the test job. So no step in `aggregate` is gated on
# `inputs.coverage`, and the job touches no coverage artifacts. That is what
# orphaned the old `Merge per-version coverage artifacts` step, which is why
# these assertions exist rather than a bare "the step is gone" check.
# =============================================================================

# Prints the body of a top-level job, with whole-line comments dropped so prose
# describing the contract can never satisfy an assertion about it.
_job_block() {
	awk -v job="$1" '
		$0 == "  " job ":" { in_job = 1; next }
		in_job && /^  [a-zA-Z0-9_-]+:/ { exit }
		in_job && /^[[:space:]]*#/ { next }
		in_job { print }
	' "$WORKFLOW"
}

# Prints every `if:` condition in a job as one logical line, joining folded
# (`if: >-`) continuations. Without this a multi-line condition hides from a
# line-at-a-time grep — which is exactly how a dead gate could slip back in.
_job_if_expressions() {
	_job_block "$1" | awk '
		function flush() {
			if (collecting) {
				print expr
				collecting = 0
			}
		}
		/^[[:space:]]*if:/ {
			flush()
			indent = match($0, /[^ ]/)
			expr = $0
			sub(/^[[:space:]]*if:[[:space:]]*/, "", expr)
			if (expr ~ /^[>|][-+]?[0-9]*$/) {
				expr = ""
			}
			collecting = 1
			next
		}
		collecting {
			if (match($0, /[^ ]/) > indent) {
				line = $0
				gsub(/^[[:space:]]+|[[:space:]]+$/, "", line)
				expr = expr " " line
				next
			}
			flush()
		}
		END { flush() }
	'
}

# Prints the shell commands a job actually executes (`run:` scalars and their
# folded continuations), so "is this script invoked?" cannot be satisfied by a
# comment or an `env:` value.
_job_run_commands() {
	_job_block "$1" | grep -E "^[[:space:]]*(run:|bash )"
}

@test "reusable-test-python: aggregate steps run for single- and multi-version calls alike" {
	# Read off the `if:` expressions themselves, not any line that happens to
	# mention the input. Neither the job-level gate (#1058: single-version
	# calls still get a failing check) nor the download/aggregate steps may
	# require the input: since #1080 the aggregate reads this call's results.v1
	# documents for every call and the public outputs are derived from them.
	run _job_if_expressions aggregate
	assert_success
	[[ "${lines[0]}" == *"always()"* ]] || fail "aggregate job if must start with always()"
	[[ "${lines[0]}" != *"inputs.python-versions"* ]] ||
		fail "aggregate job must run for single-version calls too"
	local step cond
	for step in "Wait for and download matrix results" "Aggregate matrix results"; do
		cond="$(_job_block aggregate | awk -v name="$step" '
			$0 == "      - name: " name { in_step = 1; next }
			in_step && (/^      - / || /^    [a-zA-Z0-9_-]+:/) { exit }
			in_step && /^        if: / { sub(/^        if: /, ""); print; exit }
		')"
		[[ "$cond" == "needs.prepare.outputs.pipeline-skip != 'true'" ]] ||
			fail "step '${step}' must run unless the effective pipeline skip is true (got: '${cond}')"
	done
	# The single-version branch downloads an exact name, the matrix branch the
	# prefix glob (#752).
	run grep -F "format('{0}-results-{1}', inputs.artifact-prefix, inputs.python-version || '3.12')" "$WORKFLOW"
	assert_success
}

@test "reusable-test-python: prepare runs the compat/coverage contract validator" {
	# Must be an executed `run:` step, not a mention in a comment or an env var.
	run _job_run_commands prepare
	assert_success
	assert_line --partial "validate-test-compat-coverage-contract.sh"
}

@test "reusable-test-python: the validator still rejects matrix plus coverage" {
	# Pins the premise the reachability rule rests on. Relaxing the validator
	# flips this test, forcing a deliberate review of what becomes reachable
	# in `aggregate` rather than silently re-enabling a dead path.
	run env \
		MULTI_VERSIONS="3.12,3.14" \
		COVERAGE="true" \
		PUBLISH_TEST_SUMMARY="false" \
		PLATFORM="Python" \
		bash "$VALIDATOR"
	assert_failure
	assert_output --partial "coverage: true"
}

@test "reusable-test-python: no aggregate step is gated on inputs.coverage" {
	# The reachability rule itself. Any such step would be dead code — the
	# combination that reaches it fails `prepare` first.
	run _job_if_expressions aggregate
	assert_success
	refute_output --partial "inputs.coverage"
}

@test "reusable-test-python: aggregate job touches no coverage artifacts" {
	# Broader than "no upload-artifact/merge": any coverage artifact handling
	# here — a merge action, a download, a hand-rolled script — would sit on the
	# same unreachable path, so the whole job must stay clear of the name.
	run _job_block aggregate
	assert_success
	refute_output --partial "python-coverage"
	refute_output --partial "upload-artifact/merge"
}

@test "reusable-test-python: the coverage upload uses the unsuffixed <artifact-prefix>-coverage name" {
	# Positive half: one coverage artifact per call, with no version suffix.
	# Since #1091 the name is namespaced by the call's artifact-prefix (default
	# `python`, so downstream consumers that download `python-coverage` are
	# unchanged); the per-call expression is asserted in
	# test_reusable_artifact_names.bats.
	run grep -Eq '^ +name: \$\{\{ inputs\.artifact-prefix \}\}-coverage$' "$WORKFLOW"
	assert_success
	run grep -Eq '^ +name: python-coverage$' "$WORKFLOW"
	assert_failure
}

@test "reusable-test-python: no per-version coverage artifact name survives" {
	# Negative half: per-version coverage artifacts existed only to feed the
	# merge, and the compat/coverage contract meant they were never produced.
	run grep -n "python-coverage-" "$WORKFLOW"
	assert_failure
}

# The aggregate job polls the REST artifact listing before aggregating (#803),
# and GITHUB_TOKEN only reaches `GET /actions/runs/{id}/artifacts` with
# `actions: read`. A reusable workflow's permission request is validated
# statically, so this is a documented caller requirement; it must stay at
# `read` — `write` was the over-grant #730 removed, and nothing here mutates.
@test "reusable-test-python: aggregate job requests exactly actions: read" {
	run awk '
		/^  aggregate:/ { in_aggregate = 1 }
		/^  [a-zA-Z0-9_-]+:/ && !/^  aggregate:/ { in_aggregate = 0 }
		in_aggregate && /^ *actions: read$/ { found = 1 }
		in_aggregate && /^ *actions: write$/ { write = 1 }
		END { exit !(found && !write) }
	' "$WORKFLOW"
	assert_success
}

@test "reusable-test-python: aggregate waits for the matrix artifact count before aggregating" {
	# The wait step must precede aggregation, carry the token, and take its
	# expected count from the prepare job rather than a literal.
	run awk '
		/^  aggregate:/ { in_aggregate = 1 }
		/^  [a-zA-Z0-9_-]+:/ && !/^  aggregate:/ { in_aggregate = 0 }
		in_aggregate && /wait-for-artifacts\.sh/ { wait = NR }
		in_aggregate && /aggregate-results\.sh/ { agg = NR }
		in_aggregate && /GH_TOKEN: \$\{\{ github\.token \}\}/ { token = 1 }
		in_aggregate && /EXPECTED_COUNT: \$\{\{ needs\.prepare\.outputs\.matrix-count \}\}/ { count = 1 }
		in_aggregate && /MATRIX_KEY: .*'python-version'/ { key = 1 }
		in_aggregate && /DOWNLOAD_DIR: python-results$/ { dir = 1 }
		in_aggregate && /format\(.\{0\}-results-\*., inputs\.artifact-prefix\)/ { pattern = 1 }
		in_aggregate && /actions\/download-artifact@/ { dl = 1 }
		END { exit !(wait && agg && wait < agg && token && count && key && dir && pattern && !dl) }
	' "$WORKFLOW"
	assert_success
	run grep -F "matrix-count: \${{ steps.matrix.outputs.matrix-count }}" "$WORKFLOW"
	assert_success
}

@test "reusable-test-python: artifact steps omit findBy so they use the runtime token" {
	# Whole-line comments are stripped first: the permissions block explains the
	# contract in prose, and that explanation must not satisfy its own
	# assertion. Only whole-line comments — stripping from every `#` would also
	# blank out quoted content and could hide a real `findBy`.
	run bash -c 'grep -vE "^[[:space:]]*#" "$1" | grep -q "findBy"' _ "$WORKFLOW"
	assert_failure
}

@test "reusable-test-python: publish-test-summary maps pytest formats to comment semantics" {
	run awk '
		/^  publish-test-summary:/ {
			in_publish = 1
			in_cov = 0
			passthrough = 0
			has_coverage_py = 0
			has_cobertura = 0
			has_lcov = 0
		}
		/^  [a-zA-Z0-9_-]+:/ && !/^  publish-test-summary:/ { in_publish = 0 }
		in_publish && /coverage-format:/ { in_cov = 1 }
		in_publish && in_cov && /coverage-py/ { has_coverage_py = 1 }
		in_publish && in_cov && /cobertura/ { has_cobertura = 1 }
		in_publish && in_cov && /'\''lcov'\'' && '\''lcov'\''/ { has_lcov = 1 }
		in_publish && in_cov && /coverage-format: \$\{\{ inputs\.coverage-format \}\}/ { passthrough = 1 }
		END { exit !(has_coverage_py && has_cobertura && has_lcov && !passthrough) }
	' "$WORKFLOW"
	assert_success
}

@test "reusable-test-python: workflow counts use effective PR skip and passed uses aggregate" {
	require_python_yaml
	run "$PY" - "$WORKFLOW" <<'PYTEST'
import sys
import yaml

doc = yaml.safe_load(open(sys.argv[1]))
call = doc.get("on", doc.get(True))["workflow_call"]
for key in ("tests-passed", "tests-failed", "tests-total", "coverage-percent"):
    assert call["outputs"][key]["value"].startswith(
        "${{ jobs.prepare.outputs.pipeline-skip == 'true' && '0' || "
    )
# A red required check (e.g. a failed harden-runner recheck in the collect
# job, or rejected inputs) never exports passed=true (#1203, #1982); a
# skipped one (draft) exports nothing.
assert call["outputs"]["passed"]["value"] == (
    "${{ jobs.aggregate-gate.result != 'success'"
    " && jobs.aggregate-gate.outputs.passed == 'true' && 'false'"
    " || jobs.aggregate-gate.outputs.passed }}"
)
assert call["inputs"]["pipeline-skip"]["default"] is False
PYTEST
	assert_success
}

@test "reusable-test-python: ci.yml python-tests enforces a coverage floor of at least 80 over scripts/ci (#1450, #1423)" {
	run awk '
		/^  python-tests:/ { in_job = 1; next }
		/^  [a-zA-Z0-9_-]+:/ { in_job = 0 }
		in_job && /^      coverage: true$/ { cov = 1 }
		in_job && /^      coverage-threshold: (8[0-9]|9[0-9])(\.[0-9]+)?$/ { floor = 1 }
		in_job && /^      coverage-threshold: 100(\.0+)?$/ { floor = 1 }
		END { exit !(cov && floor) }
	' "${PROJECT_ROOT}/.github/workflows/ci.yml"
	assert_success
	# What the floor measures ([tool.coverage] in pyproject.toml: source,
	# branch, include_namespace_packages, omit) is checked table by table in
	# tests/python/test_coverage_config.py.
}

# =============================================================================
# Package managers (#1982): a shell-only validate-inputs job checks
# package-manager, extras and cache-mode before prepare, whose harden-runner
# pre hook downloads its agent with github.token; only a uv leg touches the
# uv cache.
# =============================================================================

@test "reusable-test-python: a shell-only job validates the package-manager inputs before prepare" {
	run awk '
		/^  validate-inputs:/ { in_job = 1; next }
		/^  [a-zA-Z0-9_-]+:/ { in_job = 0 }
		in_job && /^    permissions: \{\}$/ { none = 1 }
		in_job && /^      - name: Validate package-manager inputs$/ { validate = 1 }
		in_job && /PYTHON_PACKAGE_MANAGER: \$\{\{ inputs\.package-manager \}\}$/ { sel = 1 }
		in_job && /CACHE_MODE: \$\{\{ inputs\.cache-mode \}\}$/ { mode = 1 }
		in_job && /EXTRAS: \$\{\{ inputs\.extras \}\}$/ { extras = 1 }
		# Comment lines may name what the job avoids; code lines may not.
		in_job && !/^ *#/ && /^ +(- )?uses:|secrets\.|github\.token|checkout/ { bad = NR }
		END { exit !(none && validate && sel && mode && extras && !bad) }
	' "$WORKFLOW"
	assert_success
	run awk '
		/^  prepare:/ { in_job = 1; next }
		/^  [a-zA-Z0-9_-]+:/ { in_job = 0 }
		in_job && /^    needs: validate-inputs$/ { found = 1 }
		END { exit !found }
	' "$WORKFLOW"
	assert_success
	run grep -F "package-manager: \${{ needs.validate-inputs.outputs.package-manager }}" "$WORKFLOW"
	assert_success
}

@test "reusable-test-python: the validation step exits 2 on every rejected input" {
	local setup="${PROJECT_ROOT}/scripts/ci/actions/setup-python.sh"
	local manager
	export GITHUB_OUTPUT="${BATS_TEST_TMPDIR}/output"
	for manager in auto " " poetry PIPENV; do
		run env STEP=validate PYTHON_PACKAGE_MANAGER="$manager" EXTRAS="" CACHE_MODE=read-write bash "$setup"
		assert_failure 2
	done
	run env STEP=validate PYTHON_PACKAGE_MANAGER=pipenv EXTRAS=test CACHE_MODE=read-write bash "$setup"
	assert_failure 2
	run env STEP=validate PYTHON_PACKAGE_MANAGER=pipenv EXTRAS="" CACHE_MODE=save bash "$setup"
	assert_failure 2
	run env STEP=validate PYTHON_PACKAGE_MANAGER="" EXTRAS="" CACHE_MODE=off bash "$setup"
	assert_failure 2
	: >"$GITHUB_OUTPUT"
	run env STEP=validate PYTHON_PACKAGE_MANAGER=pipenv EXTRAS="" CACHE_MODE=restore-only bash "$setup"
	assert_success
	run cat "$GITHUB_OUTPUT"
	assert_output "package-manager=pipenv"
}

@test "reusable-test-python: the test job reads only the validated selector" {
	run _job_block test
	assert_success
	refute_output --partial "inputs.package-manager"
	refute_line --regexp "^ +PACKAGE_MANAGER:"
	# Only the Pipenv steps; the uv steps keep their environment.
	run grep -c "PYTHON_PACKAGE_MANAGER: \${{ needs.prepare.outputs.package-manager }}" "$WORKFLOW"
	assert_output 3
}

@test "reusable-test-python: only a uv leg restores, saves or prunes the uv cache" {
	local uv_guard="needs.prepare.outputs.package-manager == 'uv' && steps.py.outputs.platform != ''"
	run _job_if_expressions test
	assert_success
	local count
	count="$(grep -cF "$uv_guard" <<<"$output")"
	assert_equal "$count" 2
	# The test job never runs uv or pytest inline: every install and run goes
	# through setup-python.sh or run-pytest.sh, which dispatch on the selector.
	run _job_run_commands test
	refute_line --regexp "(^|[[:space:]])uv (run|pip|sync|cache)"
	refute_line --regexp "(^|[[:space:]])pipenv "
}

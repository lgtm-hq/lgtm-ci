#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Contract tests that Pages coverage staging/generation only runs when
# the pages-upload-gate says the upload will happen (#1311)

load "../../helpers/common"
load "../../helpers/node_cache"

# Succeeds when the named step's `if:` references the upload gate output.
# Args: workflow file, step name.
_step_if_references_gate() {
	local workflow="$1"
	local step_name="$2"
	awk -v step_name="$step_name" '
		/^      - name: / {
			in_step = ($0 == "      - name: " step_name)
			in_if = 0
		}
		in_step && /^        if:/ { in_if = 1 }
		in_step && in_if && /^        [a-z-]+:/ && !/^        if:/ { in_if = 0 }
		# The gate must be an AND-ed conjunct: either its own `&& ...` line in a
		# folded block, or `&& steps.pages-upload-gate...` on a single-line if.
		in_step && in_if && /^          && steps\.pages-upload-gate\.outputs\.should-upload == .true.$/ {
			found = 1
		}
		in_step && in_if && /^        if: .* && steps\.pages-upload-gate\.outputs\.should-upload == .true./ {
			found = 1
		}
		END { exit !found }
	' "$workflow"
}

# Succeeds when the gate step is defined before the named step within the same
# job. Step ids are job-scoped, so a gate in another job does not count.
_gate_precedes_step() {
	local workflow="$1"
	local step_name="$2"
	awk -v step_name="$step_name" '
		/^  [A-Za-z_][A-Za-z0-9_-]*:$/ { gate_seen = 0 }
		/^        id: pages-upload-gate$/ { gate_seen = 1 }
		$0 == "      - name: " step_name { if (gate_seen) ok = 1; exit }
		END { exit !ok }
	' "$workflow"
}

@test "reusable-test-node: staging step gated on pages-upload-gate" {
	run _step_if_references_gate \
		"${PROJECT_ROOT}/.github/workflows/reusable-test-node.yml" "Stage pages coverage HTML"
	assert_success
}

@test "reusable-test-node-run: staging step gated on pages-upload-gate" {
	run _step_if_references_gate \
		"${PROJECT_ROOT}/.github/workflows/reusable-test-node-run.yml" "Stage pages coverage HTML"
	assert_success
}

@test "reusable-test-node-custom: staging step gated on pages-upload-gate" {
	run _step_if_references_gate \
		"${PROJECT_ROOT}/.github/workflows/reusable-test-node-custom.yml" "Stage pages coverage HTML"
	assert_success
}

@test "reusable-rust-test: coverage HTML generation gated on pages-upload-gate" {
	run _step_if_references_gate \
		"${PROJECT_ROOT}/.github/workflows/reusable-rust-test.yml" "Generate Rust coverage HTML"
	assert_success
}

@test "reusable-rust-test-run: coverage HTML generation gated on pages-upload-gate" {
	run _step_if_references_gate \
		"${PROJECT_ROOT}/.github/workflows/reusable-rust-test-run.yml" "Generate Rust coverage HTML"
	assert_success
}

@test "reusable-test-node: gate step runs before staging" {
	run _gate_precedes_step \
		"${PROJECT_ROOT}/.github/workflows/reusable-test-node.yml" "Stage pages coverage HTML"
	assert_success
}

@test "reusable-test-node-run: gate step runs before staging" {
	run _gate_precedes_step \
		"${PROJECT_ROOT}/.github/workflows/reusable-test-node-run.yml" "Stage pages coverage HTML"
	assert_success
}

@test "reusable-test-node-custom: gate step runs before staging" {
	run _gate_precedes_step \
		"${PROJECT_ROOT}/.github/workflows/reusable-test-node-custom.yml" "Stage pages coverage HTML"
	assert_success
}

@test "reusable-rust-test: gate step runs before coverage HTML generation" {
	run _gate_precedes_step \
		"${PROJECT_ROOT}/.github/workflows/reusable-rust-test.yml" "Generate Rust coverage HTML"
	assert_success
}

@test "reusable-rust-test-run: gate step runs before coverage HTML generation" {
	run _gate_precedes_step \
		"${PROJECT_ROOT}/.github/workflows/reusable-rust-test-run.yml" "Generate Rust coverage HTML"
	assert_success
}

@test "stage-node-pages-coverage: still fails closed on missing index.html" {
	local tmp
	tmp="$(mktemp -d)"
	mkdir -p "${tmp}/coverage"
	WORKING_DIRECTORY="$tmp" PAGES_COVERAGE_SOURCE_SUBPATH="coverage" \
		PAGES_COVERAGE_STAGING_DIR="${tmp}/out" \
		run bash "${PROJECT_ROOT}/scripts/ci/actions/stage-node-pages-coverage.sh"
	rm -rf "$tmp"
	assert_failure 1
	assert_output --partial "missing index.html"
}

@test "reusable-test-node-run: read-only permissions preserve the caller's cache modes" {
	check_node_cache_contract "${PROJECT_ROOT}/.github/workflows/reusable-test-node-run.yml" test-vitest
}

@test "node Pages coverage: every cache mode including the default permits staging and upload" {
	require_python_yaml
	run "$PY" - "$PROJECT_ROOT" <<'PY'
import sys
from pathlib import Path
import yaml

root = Path(sys.argv[1])
sys.path.insert(0, str(root / "tests/helpers"))
from gha_expr import evaluate

for variant in ("", "-custom", "-run"):
    with (root / f".github/workflows/reusable-test-node{variant}.yml").open() as stream:
        workflow = yaml.load(stream, Loader=yaml.BaseLoader)
    default = workflow["on"]["workflow_call"]["inputs"]["cache-mode"]["default"]
    job = workflow["jobs"]["test" if variant == "-custom" else "test-vitest"]
    steps = {step.get("id"): step for step in job["steps"]}
    for mode in (default, "restore-only", "off"):
        context = {"inputs.cache-mode": mode, "inputs.coverage": True,
                   "inputs.upload-pages-coverage-html": True, "matrix.node-version": "22",
                   "needs.prepare.outputs.pages-coverage-node-version": "22",
                   "steps.pages-upload-gate.outputs.should-upload": "true",
                   "steps.stage-pages-coverage.outcome": "success"}
        ids = ("pages-upload-gate", "stage-pages-coverage", "pages-upload")
        print(variant.lstrip("-") or "vitest", mode, *(evaluate(steps[i]["if"], context) for i in ids))
PY
	assert_success
	local variant mode
	for variant in vitest custom run; do
		for mode in read-write restore-only off; do
			assert_line "$variant $mode True True True"
		done
	done
}

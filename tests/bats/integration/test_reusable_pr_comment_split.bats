#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Contract tests for split publish-summary/report reusables (#231, #281)

load "../../helpers/common"

_lint_only_has_no_pr_permissions() {
	local workflow="$1"
	run awk '
		/^jobs:/ { in_jobs = 1 }
		in_jobs && /^[^ ]/ && !/^jobs:/ { in_jobs = 0 }
		in_jobs && /pull-requests:/ { found = 1; exit }
		END { exit found }
	' "$workflow"
}

_orchestrator_delegates_publish() {
	local workflow="$1"
	local publish_reusable="$2"
	run awk -v reusable="$publish_reusable" '
		/^  publish(-[a-z0-9-]+)?:/ { in_publish = 1 }
		/^  [a-zA-Z0-9_-]+:/ && !/^  publish(-[a-z0-9-]+)?:/ {
			in_publish = 0
		}
		in_publish && $0 ~ "uses: \\./\\.github/workflows/" reusable {
			found = 1
			exit
		}
		END { exit !found }
	' "$workflow"
}

_aggregate_requires_prepare_success() {
	local workflow="$1"
	local aggregate_job="$2"
	run awk -v aggregate_job="$aggregate_job" '
		$0 ~ "^  " aggregate_job ":" { in_aggregate = 1 }
		/^  [a-zA-Z0-9_-]+:/ && $0 !~ "^  " aggregate_job ":" { in_aggregate = 0 }
		in_aggregate && /always\(\)/ { always_found = 1 }
		in_aggregate && /needs\.prepare\.result == .success./ { prepare_gate = 1 }
		END {
			if (!prepare_gate) exit 1
			if (!always_found) exit 1
		}
	' "$workflow"
}


@test "reusable-quality-lint: no pull-requests permission" {
	run _lint_only_has_no_pr_permissions \
		"${PROJECT_ROOT}/.github/workflows/reusable-quality-lint.yml"
	assert_success
}

@test "ci.yml: calls reusable-quality-lint directly" {
	run awk '
		/^  quality:/ { in_job = 1 }
		/^  [a-zA-Z0-9_-]+:/ && !/^  quality:/ { in_job = 0 }
		in_job && /uses: \.\/\.github\/workflows\/reusable-quality-lint\.yml/ { found = 1; exit }
		END { exit !found }
	' "${PROJECT_ROOT}/.github/workflows/ci.yml"
	assert_success
}

@test "ci.yml: calls reusable-publish-quality-summary directly" {
	run awk '
		/^  publish-quality-summary:/ { in_job = 1 }
		/^  [a-zA-Z0-9_-]+:/ && !/^  publish-quality-summary:/ { in_job = 0 }
		in_job && /uses: \.\/\.github\/workflows\/reusable-publish-quality-summary\.yml/ { found = 1; exit }
		END { exit !found }
	' "${PROJECT_ROOT}/.github/workflows/ci.yml"
	assert_success
}

@test "reusable-quality.yml removed in favor of split reusables" {
	run test ! -f "${PROJECT_ROOT}/.github/workflows/reusable-quality.yml"
	assert_success
}

@test "reusable-coverage: coverage job has no pull-requests permission" {
	run awk '
		/^  coverage:/ { in_job = 1 }
		/^  [a-zA-Z0-9_-]+:/ && !/^  coverage:/ { in_job = 0 }
		in_job && /pull-requests:/ { found = 1; exit }
		END { exit found }
	' "${PROJECT_ROOT}/.github/workflows/reusable-coverage.yml"
	assert_success
}

@test "reusable-coverage: delegates test summary to reusable-publish-test-summary" {
	run _orchestrator_delegates_publish \
		"${PROJECT_ROOT}/.github/workflows/reusable-coverage.yml" \
		"reusable-publish-test-summary.yml"
	assert_success
}

@test "reusable-validate: validate job has no pull-requests permission" {
	run awk '
		/^  validate:/ { in_job = 1 }
		/^  [a-zA-Z0-9_-]+:/ && !/^  validate:/ { in_job = 0 }
		in_job && /pull-requests:/ { found = 1; exit }
		END { exit found }
	' "${PROJECT_ROOT}/.github/workflows/reusable-validate.yml"
	assert_success
}

@test "reusable-validate: delegates report publish to reusable-publish-artifact-report" {
	run _orchestrator_delegates_publish \
		"${PROJECT_ROOT}/.github/workflows/reusable-validate.yml" \
		"reusable-publish-artifact-report.yml"
	assert_success
}

@test "reusable-link-check: link-check job has no pull-requests permission" {
	run awk '
		/^  link-check:/ { in_job = 1 }
		/^  [a-zA-Z0-9_-]+:/ && !/^  link-check:/ { in_job = 0 }
		in_job && /pull-requests:/ { found = 1; exit }
		END { exit found }
	' "${PROJECT_ROOT}/.github/workflows/reusable-link-check.yml"
	assert_success
}

@test "reusable-link-check: delegates report publish to reusable-publish-artifact-report" {
	run _orchestrator_delegates_publish \
		"${PROJECT_ROOT}/.github/workflows/reusable-link-check.yml" \
		"reusable-publish-artifact-report.yml"
	assert_success
}

@test "reusable-rust-test: does not use reusable-publish-artifact-report for PR summaries and reports" {
	run grep -q 'reusable-publish-artifact-report.yml' \
		"${PROJECT_ROOT}/.github/workflows/reusable-rust-test.yml"
	assert_failure
}

@test "reusable-rust-test: delegates test summary to reusable-publish-test-summary" {
	run _orchestrator_delegates_publish \
		"${PROJECT_ROOT}/.github/workflows/reusable-rust-test.yml" \
		"reusable-publish-test-summary.yml"
	assert_success
}

@test "reusable-test-node: delegates coverage publish to reusable-publish-test-summary" {
	run _orchestrator_delegates_publish \
		"${PROJECT_ROOT}/.github/workflows/reusable-test-node.yml" \
		"reusable-publish-test-summary.yml"
	assert_success
}

@test "reusable-test-node: has single publish-test-summary job when coverage enabled" {
	run awk '
		/^  publish-test-summary:/ { count++ }
		/^  publish-test-summary-coverage:/ { legacy = 1 }
		END {
			if (legacy) exit 1
			if (count != 1) exit 1
		}
	' "${PROJECT_ROOT}/.github/workflows/reusable-test-node.yml"
	assert_success
}

@test "reusable-test-node: publish-test-summary is not gated on !coverage" {
	run awk '
		/^  publish-test-summary:/ { in_job = 1 }
		/^  [a-zA-Z0-9_-]+:/ && !/^  publish-test-summary:/ { in_job = 0 }
		in_job && /!inputs\.coverage/ { found = 1; exit }
		END { exit found }
	' "${PROJECT_ROOT}/.github/workflows/reusable-test-node.yml"
	assert_success
}

@test "reusable-test-node-custom: has single publish-test-summary job" {
	run awk '
		/^  publish-test-summary:/ { count++ }
		/^  publish-test-summary-coverage:/ { legacy = 1 }
		END {
			if (legacy) exit 1
			if (count != 1) exit 1
		}
	' "${PROJECT_ROOT}/.github/workflows/reusable-test-node-custom.yml"
	assert_success
}

@test "reusable-test-python: delegates test summary to reusable-publish-test-summary" {
	run _orchestrator_delegates_publish \
		"${PROJECT_ROOT}/.github/workflows/reusable-test-python.yml" \
		"reusable-publish-test-summary.yml"
	assert_success
}

@test "reusable-test-node: does not reference removed coverage-pr-comment input" {
	run grep -q 'coverage-pr-comment' \
		"${PROJECT_ROOT}/.github/workflows/reusable-test-node.yml"
	assert_failure
}

@test "reusable-publish-quality-summary: grants pull-requests write on publish job only" {
	run awk '
		/^  publish-quality-summary:/ { in_job = 1 }
		/^  [a-zA-Z0-9_-]+:/ && !/^  publish-quality-summary:/ { in_job = 0 }
		in_job && /pull-requests: write/ { found = 1; exit }
		END { exit !found }
	' "${PROJECT_ROOT}/.github/workflows/reusable-publish-quality-summary.yml"
	assert_success
}

@test "reusable-publish-test-summary: uses generate-test-summary or coverage composite" {
	run test -f "${PROJECT_ROOT}/.github/workflows/reusable-publish-test-summary.yml"
	assert_success
	# #1080: the totals summary is rendered from results.v1 documents by
	# render-test-summary.sh, which delegates the markdown to generate-test-summary.sh.
	run grep -q 'render-test-summary\.sh' \
		"${PROJECT_ROOT}/.github/workflows/reusable-publish-test-summary.yml"
	assert_success
	run grep -q 'generate-coverage-comment' \
		"${PROJECT_ROOT}/.github/workflows/reusable-publish-test-summary.yml"
	assert_success
}

@test "reusable-publish-test-summary: threads coverage-enabled into generator" {
	run grep -q 'coverage-enabled:' \
		"${PROJECT_ROOT}/.github/workflows/reusable-publish-test-summary.yml"
	assert_success
	# Off when the rich table is posted, which carries the coverage (#1787).
	run grep -q "COVERAGE_ENABLED: \${{ inputs.coverage-enabled && steps.rich-coverage.outcome != 'success' }}" \
		"${PROJECT_ROOT}/.github/workflows/reusable-publish-test-summary.yml"
	assert_success
}

@test "language test reusables: pass coverage-enabled from inputs.coverage" {
	local workflow
	for workflow in \
		reusable-test-python.yml \
		reusable-test-node.yml \
		reusable-test-node-custom.yml \
		reusable-rust-test.yml \
		reusable-test-shell.yml; do
		run grep -q 'coverage-enabled: \${{ inputs.coverage }}' \
			"${PROJECT_ROOT}/.github/workflows/${workflow}"
		assert_success
	done
}

@test "reusable-publish-test-summary: tolerates missing coverage artifact" {
	run grep -q 'id: download-coverage' \
		"${PROJECT_ROOT}/.github/workflows/reusable-publish-test-summary.yml"
	assert_success
	run grep -q 'continue-on-error: true' \
		"${PROJECT_ROOT}/.github/workflows/reusable-publish-test-summary.yml"
	assert_success
	# One step reads the tolerated download's outcome and whether the report
	# is there (#1775); the comment path follows its answer. The conclusion,
	# success even for a failed download, selects nothing.
	run grep -c 'DOWNLOAD_OUTCOME: ${{ steps.download-coverage.outcome }}' \
		"${PROJECT_ROOT}/.github/workflows/reusable-publish-test-summary.yml"
	assert_output "1"
	run grep -c "steps.coverage-report.outputs.available == 'true'" \
		"${PROJECT_ROOT}/.github/workflows/reusable-publish-test-summary.yml"
	assert_output "1"
	# The results are checked and the test summary rendered whatever the
	# check says (#1787); the composer decides which comment is posted.
	run grep -c "steps.coverage-report.outputs.available != 'true'" \
		"${PROJECT_ROOT}/.github/workflows/reusable-publish-test-summary.yml"
	assert_output "0"
	run grep -c "steps.compose.outputs.mode == " \
		"${PROJECT_ROOT}/.github/workflows/reusable-publish-test-summary.yml"
	assert_output "3"
	run grep -c 'steps.download-coverage.conclusion' \
		"${PROJECT_ROOT}/.github/workflows/reusable-publish-test-summary.yml"
	assert_output "0"
}

@test "reusable-security-audit: security-audit job has no pull-requests permission" {
	run awk '
		/^  security-audit:/ { in_job = 1 }
		/^  [a-zA-Z0-9_-]+:/ && !/^  security-audit:/ { in_job = 0 }
		in_job && /pull-requests:/ { found = 1; exit }
		END { exit found }
	' "${PROJECT_ROOT}/.github/workflows/reusable-security-audit.yml"
	assert_success
}

@test "reusable-publish-security-audit-comment: declares pull-requests write" {
	run awk '
		/^  publish-security-audit-comment:/ { in_job = 1 }
		/^  [a-zA-Z0-9_-]+:/ && !/^  publish-security-audit-comment:/ { in_job = 0 }
		in_job && /pull-requests: write/ { found = 1; exit }
		END { exit !found }
	' "${PROJECT_ROOT}/.github/workflows/reusable-publish-security-audit-comment.yml"
	assert_success
}

@test "reusable-rust-test: aggregate requires prepare success" {
	run _aggregate_requires_prepare_success \
		"${PROJECT_ROOT}/.github/workflows/reusable-rust-test.yml" \
		"aggregate"
	assert_success
}

@test "reusable-test-python: aggregate requires prepare success" {
	run _aggregate_requires_prepare_success \
		"${PROJECT_ROOT}/.github/workflows/reusable-test-python.yml" \
		"aggregate"
	assert_success
}

@test "reusable-test-node: aggregate-tests requires prepare success" {
	run _aggregate_requires_prepare_success \
		"${PROJECT_ROOT}/.github/workflows/reusable-test-node.yml" \
		"aggregate-tests"
	assert_success
}

@test "reusable-test-node-custom: aggregate-tests requires prepare success" {
	run _aggregate_requires_prepare_success \
		"${PROJECT_ROOT}/.github/workflows/reusable-test-node-custom.yml" \
		"aggregate-tests"
	assert_success
}

@test "reusable-test-node: publish-test-summary skips when aggregate-tests skipped" {
	run awk '
		/^  publish-test-summary:/ { in_publish = 1 }
		/^  [a-zA-Z0-9_-]+:/ && !/^  publish-test-summary:/ { in_publish = 0 }
		in_publish && /needs\.aggregate-tests\.result != .skipped./ { found = 1; exit }
		END { exit !found }
	' "${PROJECT_ROOT}/.github/workflows/reusable-test-node.yml"
	assert_success
}

@test "reusable-test-node-custom: publish-test-summary skips when aggregate-tests skipped" {
	run awk '
		/^  publish-test-summary:/ { in_publish = 1 }
		/^  [a-zA-Z0-9_-]+:/ && !/^  publish-test-summary:/ { in_publish = 0 }
		in_publish && /needs\.aggregate-tests\.result != .skipped./ { found = 1; exit }
		END { exit !found }
	' "${PROJECT_ROOT}/.github/workflows/reusable-test-node-custom.yml"
	assert_success
}

@test "facades of a comment-history publisher declare and forward comment-history (#1365)" {
	run python3 "${PROJECT_ROOT}/scripts/ci/workflows/validate_comment_history_facades.py" \
		"${PROJECT_ROOT}/.github/workflows"
	assert_success
}

@test "every comment poster and wrapper declares and forwards comment-fields (#1677)" {
	run python3 "${PROJECT_ROOT}/scripts/ci/workflows/validate_comment_fields_forwarding.py" \
		"${PROJECT_ROOT}"
	assert_success
}

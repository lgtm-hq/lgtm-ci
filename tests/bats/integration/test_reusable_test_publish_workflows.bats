#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Contract tests for publish workflows that reuse lgtm-ci tooling

load "../../helpers/common"

# The producers must not have kept a Pages publisher behind. A
# leftover job would keep pages/id-token/actions:write in their caller unions
# no matter what its `if:` says.
@test "coverage and e2e-matrix: no Pages publisher survives in the producers" {
	local workflow
	for workflow in reusable-coverage.yml reusable-test-e2e-matrix.yml; do
		run grep -q 'actions/publish-test-results' \
			"${PROJECT_ROOT}/.github/workflows/${workflow}"
		assert_failure
		run grep -q 'name: github-pages' \
			"${PROJECT_ROOT}/.github/workflows/${workflow}"
		assert_failure
		run grep -q 'group: pages-' \
			"${PROJECT_ROOT}/.github/workflows/${workflow}"
		assert_failure
	done
}

@test "reusable-deploy-pages: shares the Pages concurrency group with publishers" {
	local workflow="${PROJECT_ROOT}/.github/workflows/reusable-deploy-pages.yml"
	run grep -q 'group: pages-${{ github.repository }}-${{ github.ref }}' "$workflow"
	assert_success
	run grep -q 'cancel-in-progress: false' "$workflow"
	assert_success
}

#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Contract tests for publish workflows that reuse lgtm-ci tooling

load "../../helpers/common"

_publish_pages_contract_ok() {
	local workflow="$1"
	awk '
		/^  publish:/ { in_publish = 1 }
		in_publish && /name: github-pages/ { env = 1 }
		in_publish && /id-token: write/ { id_token = 1 }
		in_publish && /contents: read/ { contents_read = 1 }
		in_publish && /group: pages-\$\{\{ github.repository \}\}-\$\{\{ github.ref \}\}/ {
			concurrency = 1
		}
		END { exit !(env && id_token && contents_read && concurrency) }
	' "$workflow"
}

_publish_no_contents_write_ok() {
	local workflow="$1"
	awk '
		/^  publish:/ { in_publish = 1 }
		in_publish && /contents: write/ { exit 1 }
		END { exit 0 }
	' "$workflow"
}

@test "publish-test-results: uses official GitHub Pages actions" {
	local action="${PROJECT_ROOT}/.github/actions/publish-test-results/action.yml"
	run grep -E 'peaceiris|actions-gh-pages' "$action"
	assert_failure
	run grep -q 'actions/configure-pages@' "$action"
	assert_success
	run grep -q 'actions/upload-pages-artifact@' "$action"
	assert_success
	run grep -q 'actions/deploy-pages@' "$action"
	assert_success
}

@test "publish-test-results: no legacy gh-pages branch inputs" {
	local action="${PROJECT_ROOT}/.github/actions/publish-test-results/action.yml"
	run grep -qE 'target-branch|keep-history|retention-days' "$action"
	assert_failure
}

@test "reusable-publish-test-results-pages: publish job uses official Pages contract" {
	local workflow="${PROJECT_ROOT}/.github/workflows/reusable-publish-test-results-pages.yml"
	run _publish_pages_contract_ok "$workflow"
	assert_success
	run _publish_no_contents_write_ok "$workflow"
	assert_success
	run grep -q './.lgtm-ci-tooling/.github/actions/publish-test-results' "$workflow"
	assert_success
}

# The inverse: the producers must not have kept a Pages publisher behind. A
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

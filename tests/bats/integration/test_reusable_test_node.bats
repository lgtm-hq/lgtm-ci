#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Contract tests for reusable-test-node Vitest workflow

load "../../helpers/common"
load "../../helpers/node_cache"

WORKFLOW="${PROJECT_ROOT}/.github/workflows/reusable-test-node.yml"

@test "reusable-test-node: vitest job name uses job-name input" {
	run awk '
		/^  test-vitest:/ { in_job = 1 }
		/^  [a-zA-Z0-9_-]+:/ && !/^  test-vitest:/ { in_job = 0 }
		in_job && /^    name: \$\{\{ inputs\.job-name \}\}$/ { found = 1 }
		END { exit !found }
	' "$WORKFLOW"
	assert_success
}

@test "reusable-test-node: does not define test-command input or custom job" {
	run grep -q '^      test-command:$' "$WORKFLOW"
	assert_failure
	run grep -q 'test-custom:' "$WORKFLOW"
	assert_failure
}

@test "reusable-test-node: exposes pages coverage HTML inputs and staging script" {
	run grep -q 'upload-pages-coverage-html' "$WORKFLOW"
	assert_success
	run grep -q 'stage-node-pages-coverage.sh' "$WORKFLOW"
	assert_success
	run grep -q 'pages-coverage-node-version' "$WORKFLOW"
	assert_success
	run grep -q 'pages-coverage-status:' "$WORKFLOW"
	assert_success
	run grep -q 'record-pages-coverage-upload-status.sh' "$WORKFLOW"
	assert_success
	run grep -q 'pages-upload-outcome:' "$WORKFLOW"
	assert_success
	run grep -q 'PAGES_UPLOAD_OUTCOME:' "$WORKFLOW"
	assert_success
}

@test "reusable-test-node: gates pages upload on successful staging" {
	run grep -Fq "steps.stage-pages-coverage.outcome == 'success'" "$WORKFLOW"
	assert_success
}

@test "reusable-test-node: stages node-coverage artifact preserving working-directory prefix" {
	run awk '
		/^  test-vitest:/ { in_job = 1 }
		/^  [a-zA-Z0-9_-]+:/ && !/^  test-vitest:/ { in_job = 0 }
		in_job && /Stage coverage for test summary/ {
			in_step = 1
			script = 0
			env_wd = 0
			env_cov = 0
			env_coverage = 0
		}
		in_job && in_step && /stage-node-coverage-test-summary\.sh/ { script = 1 }
		in_job && in_step && /WORKING_DIRECTORY:/ { env_wd = 1 }
		in_job && in_step && /COVERAGE_SUMMARY_FILE:/ { env_cov = 1 }
		in_job && in_step && /COVERAGE: \$\{\{ inputs\.coverage \}\}/ { env_coverage = 1 }
		END { exit !(script && env_wd && env_cov && env_coverage) }
	' "$WORKFLOW"
	assert_success
}

@test "reusable-test-node: node-coverage artifact upload uses staged directory" {
	run awk '
		/^  test-vitest:/ { in_job = 1 }
		/^  [a-zA-Z0-9_-]+:/ && !/^  test-vitest:/ { in_job = 0 }
		in_job && /Upload coverage for test summary/ { in_upload = 1 }
		in_job && in_upload && /path: node-coverage-staged\// { dir = 1 }
		in_job && in_upload && /path: \$\{\{ inputs\.working-directory \}\}\/\$\{\{ inputs\.coverage-summary-file \}\}/ {
			single = 1
		}
		END { exit !(dir && !single) }
	' "$WORKFLOW"
	assert_success
}

@test "reusable-test-node: publish-test-summary coverage-file matches node-coverage staged layout" {
	run awk '
		/^  test-vitest:/ { in_job = 1 }
		/^  [a-zA-Z0-9_-]+:/ && !/^  test-vitest:/ { in_job = 0 }
		in_job && /Stage coverage for test summary/ {
			in_stage = 1
			script = 0
			env_wd = 0
			env_cov = 0
			env_coverage = 0
		}
		in_job && in_stage && /stage-node-coverage-test-summary\.sh/ { script = 1 }
		in_job && in_stage && /WORKING_DIRECTORY:/ { env_wd = 1 }
		in_job && in_stage && /COVERAGE_SUMMARY_FILE:/ { env_cov = 1 }
		in_job && in_stage && /COVERAGE: \$\{\{ inputs\.coverage \}\}/ { env_coverage = 1 }
		/^  publish-test-summary:/ { in_publish = 1 }
		/^  [a-zA-Z0-9_-]+:/ && !/^  publish-test-summary:/ {
			in_publish = 0
			in_cov = 0
		}
		in_publish && /coverage-file:/ { in_cov = 1 }
		in_publish && in_cov && /inputs\.working-directory/ && /inputs\.coverage-summary-file/ {
			publish = 1
		}
		END { exit !(script && env_wd && env_cov && env_coverage && publish) }
	' "$WORKFLOW"
	assert_success
}

@test "reusable-test-node: publish-test-summary rejects bare coverage-summary-file path" {
	run awk '
		/^  publish-test-summary:/ { in_publish = 1 }
		/^  [a-zA-Z0-9_-]+:/ && !/^  publish-test-summary:/ { in_publish = 0 }
		in_publish && /^      coverage-file: \$\{\{ inputs\.coverage-summary-file \}\}$/ {
			bare = 1
		}
		END { exit bare }
	' "$WORKFLOW"
	assert_success
}

# The aggregate job waits for the matrix artifact listing before aggregating
# (#803): the wait step must precede aggregation, carry the token, take its
# count from the prepare job, fill the pattern with the matrix key, and the
# one-shot download-artifact step must be gone.
@test "reusable-test-node: aggregate waits for the matrix artifact count before aggregating" {
	run awk '
		/^  aggregate-tests:/ { in_job = 1 }
		/^  [a-zA-Z0-9_-]+:/ && !/^  aggregate-tests:/ { in_job = 0 }
		in_job && /wait-for-artifacts\.sh/ { wait = NR }
		in_job && /aggregate-results\.sh/ { agg = NR }
		in_job && /GH_TOKEN: \$\{\{ github\.token \}\}/ { token = 1 }
		in_job && /EXPECTED_COUNT: \$\{\{ needs\.prepare\.outputs\.matrix-count \}\}/ { count = 1 }
		in_job && /MATRIX_KEY: node-version$/ { key = 1 }
		in_job && /DOWNLOAD_DIR: node-results$/ { dir = 1 }
		in_job && /"\$\{ARTIFACT_PREFIX\}-results-\*"/ { pattern = 1 }
		in_job && /actions\/download-artifact@/ { dl = 1 }
		in_job && /^ *actions: read$/ { scope = 1 }
		END { exit !(wait && agg && wait < agg && token && count && key && dir && pattern && scope && !dl) }
	' "$WORKFLOW"
	assert_success
	run grep -F "matrix-count: \${{ steps.matrix.outputs.matrix-count }}" "$WORKFLOW"
	assert_success
}

@test "reusable-test-node: cache modes preserve frozen installs and restrict every cache writer" {
	check_node_cache_contract "$WORKFLOW" test-vitest
}

@test "reusable-test-node: cache-mode rejects unknown and case-folded values before setup" {
	local mode validator="${PROJECT_ROOT}/scripts/ci/actions/validate-cache-mode.sh"
	for mode in read-write restore-only off; do
		run env CACHE_MODE="$mode" bash "$validator"
		assert_success
	done
	for mode in '' invalid READ-WRITE 'off ' $'restore-only\nother'; do
		run env CACHE_MODE="$mode" bash "$validator"
		assert_failure 1
		assert_output --partial 'cache-mode must be read-write, restore-only or off'
	done
}

# The resolver runs in the checkout root even for a nested test project.
_run_npm_cache_resolver() {
	: >"$BATS_TEST_TMPDIR/output"
	run env GITHUB_WORKSPACE="$BATS_TEST_TMPDIR" GITHUB_OUTPUT="$BATS_TEST_TMPDIR/output" \
		RUNNER_OS=Linux PATH="$BATS_TEST_TMPDIR:$PATH" \
		bash "${PROJECT_ROOT}/scripts/ci/actions/resolve-npm-cache.sh"
}

@test "reusable-test-node: npm restore uses setup-node metadata, lock priority and binary digest" {
	local lock digest arch package
	arch=$(node -p 'process.arch')
	cat >"$BATS_TEST_TMPDIR/npm" <<'STUB'
#!/usr/bin/env bash
[[ "$*" == "config get cache" && "$PWD" == "$GITHUB_WORKSPACE" ]] || exit 1
echo "/example/cache path"
STUB
	chmod +x "$BATS_TEST_TMPDIR/npm"
	# Add in reverse priority. Each new lock must supersede all earlier ones.
	for lock in yarn.lock npm-shrinkwrap.json package-lock.json; do
		printf '%s' "$lock" >"$BATS_TEST_TMPDIR/$lock"
		digest=$(printf '%s' "$lock" | openssl dgst -sha256 -binary | openssl dgst -sha256 | awk '{print $NF}')
		for package in '{"packageManager":"npm@10"}' \
			'{"devEngines":{"packageManager":{"name":"npm"}}}' \
			'{"devEngines":{"packageManager":[{"name":"pnpm"},{"name":"^npm@10"}]}}'; do
			printf '%s' "$package" >"$BATS_TEST_TMPDIR/package.json"
			_run_npm_cache_resolver
			assert_success
			assert_equal "$(cat "$BATS_TEST_TMPDIR/output")" "path=/example/cache path
key=node-cache-Linux-$arch-npm-$digest"
		done
	done
}

@test "reusable-test-node: no npm restore on missing lock, unrelated manager or unavailable path" {
	local package
	printf '%s\n' '#!/usr/bin/env bash' 'touch "$GITHUB_WORKSPACE/queried"' 'exit 1' >"$BATS_TEST_TMPDIR/npm"
	chmod +x "$BATS_TEST_TMPDIR/npm"
	echo '{"packageManager":"npm"}' >"$BATS_TEST_TMPDIR/package.json"
	_run_npm_cache_resolver
	assert_success
	assert_equal "$(cat "$BATS_TEST_TMPDIR/output")" ""
	touch "$BATS_TEST_TMPDIR/package-lock.json"
	for package in invalid '{}' '{"packageManager":"pnpm"}' '{"packageManager":"bun"}' '{"packageManager":"yarn"}'; do
		printf '%s' "$package" >"$BATS_TEST_TMPDIR/package.json"
		_run_npm_cache_resolver
		assert_success
		assert_equal "$(cat "$BATS_TEST_TMPDIR/output")" ""
	done
	assert_file_not_exists "$BATS_TEST_TMPDIR/queried"
	echo '{"packageManager":"npm"}' >"$BATS_TEST_TMPDIR/package.json"
	_run_npm_cache_resolver
	assert_success
	assert_output --partial 'skipping restore'
	assert_equal "$(cat "$BATS_TEST_TMPDIR/output")" ""
}

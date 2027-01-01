#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Regression tests for stage-node-coverage.sh matrix layout

load "../../../helpers/common"

setup() {
	setup_temp_dir
	cd "$BATS_TEST_TMPDIR" || return 1
	export SCRIPT="$PROJECT_ROOT/scripts/ci/actions/stage-node-coverage.sh"
}

teardown() {
	teardown_temp_dir
}

@test "stage-node-coverage: keeps matrix-specific nested layout" {
	mkdir -p apps/web/coverage
	echo '{}' >apps/web/coverage/coverage-summary.json
	echo '{}' >apps/web/vitest-results.json

	NODE_VERSION=22 WORKING_DIRECTORY=apps/web run bash "$SCRIPT"
	assert_success
	assert_file_exists node-coverage-22/apps/web/coverage/coverage-summary.json
	# The test results are not coverage, and a site can be public (#2196).
	run find node-coverage-22 -name vitest-results.json
	assert_output ""
	run test ! -e pages-coverage-html
	assert_success
}

@test "stage-node-coverage: clears pre-existing files in staging directory" {
	mkdir -p node-coverage-22/stale apps/web/coverage
	echo 'secret' >node-coverage-22/stale/leaked.txt
	echo '{}' >apps/web/coverage/coverage-summary.json

	NODE_VERSION=22 WORKING_DIRECTORY=apps/web run bash "$SCRIPT"
	assert_success
	assert_file_exists node-coverage-22/apps/web/coverage/coverage-summary.json
	run test ! -e node-coverage-22/stale/leaked.txt
	assert_success

	# Without coverage/, stale staged output is removed and only an empty staging dir remains.
	rm -rf apps/web/coverage
	NODE_VERSION=22 WORKING_DIRECTORY=apps/web run bash "$SCRIPT"
	assert_success
	run find node-coverage-22 -type f
	assert_output ""
}

@test "stage-node-coverage: skips project coverage folder without summary or under custom path" {
	mkdir -p apps/web/coverage
	echo "export const x = 1;" >apps/web/coverage/index.js

	NODE_VERSION=22 WORKING_DIRECTORY=apps/web run bash "$SCRIPT"
	assert_success
	run find node-coverage-22 -type f
	assert_output ""

	# Even with a summary file in coverage/, a custom COVERAGE_SUMMARY_FILE skips coverage/.
	echo "{}" >apps/web/coverage/coverage-summary.json
	NODE_VERSION=22 WORKING_DIRECTORY=apps/web COVERAGE_SUMMARY_FILE=src/out/coverage-summary.json run bash "$SCRIPT"
	assert_success
	run find node-coverage-22 -type f
	assert_output ""
}

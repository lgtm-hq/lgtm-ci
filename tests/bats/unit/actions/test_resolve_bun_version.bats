#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Unit tests for scripts/ci/actions/resolve-bun-version.sh (#1779)
#
# The prepare job of the Node test facades resolves the Bun version the test
# job hands to setup-bun: bun-version, bun-version-file or the pinned
# default, always an exact X.Y.Z, and refuses everything else before any
# test job starts.

load "../../../helpers/common"

SCRIPT="${PROJECT_ROOT}/scripts/ci/actions/resolve-bun-version.sh"
DEFAULT="1.4.4"

setup() {
	setup_temp_dir
	scrub_ci_step_env
	WORK="${BATS_TEST_TMPDIR}/work"
	mkdir -p "$WORK"
	echo '{"packageManager":"bun@1.3.5"}' >"$WORK/package.json"
}

teardown() {
	teardown_temp_dir
}

# resolve PACKAGE_MANAGER REQUESTED_VERSION REQUESTED_VERSION_FILE [DEFAULT_BUN_VERSION]
resolve() {
	: >"$GITHUB_OUTPUT"
	run bash -c 'cd "$1" && PACKAGE_MANAGER="$2" REQUESTED_VERSION="$3" REQUESTED_VERSION_FILE="$4" \
		DEFAULT_BUN_VERSION="$5" bash "$0"' \
		"$SCRIPT" "$WORK" "$1" "$2" "$3" "${4-$DEFAULT}"
}

written() {
	cat "$GITHUB_OUTPUT"
}

refused() {
	assert_failure
	assert_output --partial "$1"
	run written
	assert_output ""
}

@test "resolve-bun-version: no input gives the pinned default, as before #1779" {
	resolve bun "" ""
	assert_success
	assert_output --partial "Bun ${DEFAULT} (from the pinned default)"
	run written
	assert_output "version=${DEFAULT}"
}

@test "resolve-bun-version: no input with another package manager still resolves" {
	for pm in npm pnpm ""; do
		resolve "$pm" "" ""
		assert_success
		run written
		assert_output "version=${DEFAULT}"
	done
}

@test "resolve-bun-version: bun-version selects the version" {
	resolve bun 1.2.20 ""
	assert_success
	assert_output --partial "Bun 1.2.20 (from bun-version)"
	run written
	assert_output "version=1.2.20"
}

@test "resolve-bun-version: bun-version-file selects the version the file names" {
	resolve bun "" package.json
	assert_success
	run written
	assert_output "version=1.3.5"
}

@test "resolve-bun-version: bun-version-file errors carry the facade input name" {
	resolve bun "" .bun-version
	refused "::error title=bun-version-file refused::'.bun-version' is not a regular file"
	refute_output --partial "hook-bun-version-file"
}

@test "resolve-bun-version: both inputs together are refused" {
	resolve bun 1.3.5 package.json
	refused "::error title=bun-version refused::set bun-version or bun-version-file, not both"
}

@test "resolve-bun-version: a Bun input without package-manager bun is refused" {
	for pm in npm pnpm ""; do
		resolve "$pm" 1.3.5 ""
		refused "apply only with package-manager: bun"
		resolve "$pm" "" package.json
		refused "apply only with package-manager: bun"
	done
}

@test "resolve-bun-version: a range, an alias or a malformed value is refused" {
	local value
	for value in latest canary '^1.3.5' '1.x' '>=1.2' 1.3 v1.3.5 '1.3.5+sha512.abc' \
		' 1.3.5' '1.3.5 ' 01.3.5 1.3.5.1; do
		resolve bun "$value" ""
		assert_output --partial "which is not an exact version X.Y.Z"
		refused "::error title=bun-version refused::bun-version names"
	done
}

@test "resolve-bun-version: a newline in bun-version is escaped, never a command" {
	resolve bun $'1.3.5\n::warning::forged' ""
	refute_line "::warning::forged"
	assert_equal "${#lines[@]}" 1
	refused "bun-version names '1.3.5\\n::warning::forged'"
}

@test "resolve-bun-version: a malformed file is refused before setup" {
	echo '{"packageManager":"bun@^1.3.0"}' >"$WORK/package.json"
	resolve bun "" package.json
	refused "not an exact version"
	echo '{"packageManager": ' >"$WORK/package.json"
	resolve bun "" package.json
	refused "not valid JSON"
}

@test "resolve-bun-version: a file outside the checkout is refused" {
	resolve bun "" ../package.json
	refused "has an empty, . or .. segment"
}

@test "resolve-bun-version: a default that is not exact fails as unreadable" {
	for value in "" latest 1.4; do
		resolve bun "" "" "$value"
		refused "::error title=default Bun version unreadable::the default"
	done
}

@test "resolve-bun-version: fails without GITHUB_OUTPUT" {
	run env -u GITHUB_OUTPUT PACKAGE_MANAGER=bun bash "$SCRIPT"
	assert_failure
	assert_output --partial "GITHUB_OUTPUT is required"
}

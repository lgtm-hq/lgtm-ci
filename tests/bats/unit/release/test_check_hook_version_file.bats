#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Unit tests for scripts/ci/release/check-hook-version-file.sh (#1753)
#
# The version-update-hook job runs the script after its checkout and before
# setup-bun reads hook-bun-version-file: the file must be a regular file
# inside the checkout, reached without a symlink.

load "../../../helpers/common"

SCRIPT="${PROJECT_ROOT}/scripts/ci/release/check-hook-version-file.sh"

setup() {
	setup_temp_dir
	WORK="${BATS_TEST_TMPDIR}/work"
	mkdir -p "$WORK/web"
	echo '{"packageManager":"bun@1.3.5"}' >"$WORK/package.json"
	echo '{"packageManager":"bun@1.3.5"}' >"$WORK/web/package.json"
	echo '{}' >"${BATS_TEST_TMPDIR}/outside.json"
}

teardown() {
	teardown_temp_dir
}

check() {
	: >"${BATS_TEST_TMPDIR}/output"
	run bash -c 'cd "$1" && VERSION_FILE="$2" GITHUB_OUTPUT="$3" bash "$0"' \
		"$SCRIPT" "$WORK" "$1" "${BATS_TEST_TMPDIR}/output"
}

# The version the step wrote to GITHUB_OUTPUT.
written_version() {
	cat "${BATS_TEST_TMPDIR}/output"
}

@test "check-hook-version-file: fails without VERSION_FILE" {
	run env -u VERSION_FILE bash "$SCRIPT"
	assert_failure
	assert_output --partial "VERSION_FILE is required"
}

@test "check-hook-version-file: accepts a regular file at the root" {
	check package.json
	assert_success
	assert_output --partial "package.json is a regular file in the checkout"
}

@test "check-hook-version-file: accepts a regular file in a subdirectory" {
	check web/package.json
	assert_success
}

@test "check-hook-version-file: refuses a missing file" {
	check .bun-version
	assert_failure
	assert_output --partial "::error title=hook-bun-version-file refused::"
	assert_output --partial "not a regular file"
}

@test "check-hook-version-file: refuses a directory" {
	mkdir "$WORK/.bun-version"
	check .bun-version
	assert_failure
	assert_output --partial "not a regular file"
}

@test "check-hook-version-file: refuses a symlinked file" {
	ln -s "${BATS_TEST_TMPDIR}/outside.json" "$WORK/linked/package.json" 2>/dev/null ||
		{
			mkdir -p "$WORK/linked"
			ln -s "${BATS_TEST_TMPDIR}/outside.json" "$WORK/linked/package.json"
		}
	check linked/package.json
	assert_failure
	assert_output --partial "symlink"
}

@test "check-hook-version-file: refuses a symlink inside the checkout too" {
	ln -s package.json "$WORK/.bun-version"
	check .bun-version
	assert_failure
	assert_output --partial "symlink"
}

@test "check-hook-version-file: refuses a symlinked directory on the way" {
	mkdir -p "${BATS_TEST_TMPDIR}/elsewhere"
	echo '{}' >"${BATS_TEST_TMPDIR}/elsewhere/package.json"
	ln -s "${BATS_TEST_TMPDIR}/elsewhere" "$WORK/out"
	check out/package.json
	assert_failure
	assert_output --partial "symlink"
}

@test "check-hook-version-file: refuses .. and absolute paths" {
	check ../outside.json
	assert_failure
	assert_output --partial "hook-bun-version-file refused"
	check "${BATS_TEST_TMPDIR}/outside.json"
	assert_failure
	assert_output --partial "hook-bun-version-file refused"
}

@test "check-hook-version-file: refuses a . segment" {
	check ./package.json
	assert_failure
}

# --- fix round 1: the file must yield an exact version (Sol 4 / Opus S3) -------
# The reader (scripts/ci/release/read_bun_version.py) follows setup-bun's
# readVersionFromFile at the pinned commit for each supported file name.

@test "check-hook-version-file: package.json packageManager gives the exact version" {
	check package.json
	assert_success
	run written_version
	assert_output "version=1.3.5"
}

@test "check-hook-version-file: package.json engines.bun when packageManager is not bun" {
	echo '{"packageManager":"pnpm@9.1.0","engines":{"bun":"1.2.20"}}' >"$WORK/package.json"
	check package.json
	assert_success
	run written_version
	assert_output "version=1.2.20"
}

@test "check-hook-version-file: .bun-version gives the exact version" {
	printf '1.3.5\n' >"$WORK/.bun-version"
	check .bun-version
	assert_success
	run written_version
	assert_output "version=1.3.5"
}

@test "check-hook-version-file: .bumrc gives the exact version" {
	printf ' 1.3.5 \n' >"$WORK/.bumrc"
	check .bumrc
	assert_success
	run written_version
	assert_output "version=1.3.5"
}

@test "check-hook-version-file: .tool-versions gives the bun line" {
	printf 'nodejs 24.11.1\nbun 1.3.5\n' >"$WORK/.tool-versions"
	check .tool-versions
	assert_success
	run written_version
	assert_output "version=1.3.5"
}

refused_version() {
	assert_failure
	assert_output --partial "::error title=hook-bun-version-file refused::"
	assert_output --partial "$1"
	run written_version
	assert_output ""
}

@test "check-hook-version-file: refuses a package.json with no Bun version" {
	echo '{}' >"$WORK/package.json"
	check package.json
	refused_version "no Bun version"
}

@test "check-hook-version-file: refuses packageManager bun@latest" {
	echo '{"packageManager":"bun@latest"}' >"$WORK/package.json"
	check package.json
	refused_version "not an exact version"
}

@test "check-hook-version-file: refuses packageManager with a range" {
	echo '{"packageManager":"bun@^1.0.0"}' >"$WORK/package.json"
	check package.json
	refused_version "not an exact version"
}

@test "check-hook-version-file: refuses packageManager with a hash suffix" {
	echo '{"packageManager":"bun@1.3.5+sha512.abc"}' >"$WORK/package.json"
	check package.json
	refused_version "not an exact version"
}

@test "check-hook-version-file: refuses an engines.bun range" {
	echo '{"engines":{"bun":">=1.2"}}' >"$WORK/package.json"
	check package.json
	refused_version "not an exact version"
}

@test "check-hook-version-file: refuses malformed JSON" {
	echo '{"packageManager": ' >"$WORK/package.json"
	check package.json
	refused_version "not valid JSON"
}

@test "check-hook-version-file: refuses a non-string packageManager" {
	echo '{"packageManager":1}' >"$WORK/package.json"
	check package.json
	refused_version "no Bun version"
}

@test "check-hook-version-file: refuses an empty .bun-version" {
	: >"$WORK/.bun-version"
	check .bun-version
	refused_version "no Bun version"
}

@test "check-hook-version-file: refuses a v-prefixed .bun-version" {
	printf 'v1.3.5\n' >"$WORK/.bun-version"
	check .bun-version
	refused_version "not an exact version"
}

@test "check-hook-version-file: refuses a .tool-versions alias" {
	printf 'bun latest\n' >"$WORK/.tool-versions"
	check .tool-versions
	refused_version "not an exact version"
}

@test "check-hook-version-file: refuses a .tool-versions without bun" {
	printf 'nodejs 24.11.1\n' >"$WORK/.tool-versions"
	check .tool-versions
	refused_version "no Bun version"
}

@test "check-hook-version-file: refuses a .bumrc range" {
	printf '1.x\n' >"$WORK/.bumrc"
	check .bumrc
	refused_version "not an exact version"
}

# --- final fixes: trim and whitespace exactly as setup-bun's JavaScript ---------
# JavaScript's trim() and \s cover WhiteSpace and LineTerminator (U+FEFF
# included) but not U+0085 or U+001C-U+001F; Python's str.strip() and \s
# differ on both sides. JSON.parse also refuses NaN and Infinity.

@test "check-hook-version-file: U+0085 around the version is not trimmed (JS trim keeps it)" {
	printf '\302\2051.3.5\302\205' >"$WORK/.bun-version"
	check .bun-version
	refused_version "not an exact version"
}

@test "check-hook-version-file: a trailing U+001C is not trimmed" {
	printf '1.3.5\034' >"$WORK/.bumrc"
	check .bumrc
	refused_version "not an exact version"
}

@test "check-hook-version-file: U+0085 after bun in .tool-versions is not whitespace" {
	printf 'bun\302\2051.3.5\n' >"$WORK/.tool-versions"
	check .tool-versions
	refused_version "not an exact version"
}

@test "check-hook-version-file: a BOM around the version is trimmed, as JS trim does" {
	printf '\357\273\2771.3.5\n' >"$WORK/.bun-version"
	check .bun-version
	assert_success
	run written_version
	assert_output "version=1.3.5"
}

@test "check-hook-version-file: NaN in package.json is not JSON" {
	echo '{"packageManager":"bun@1.3.5","x":NaN}' >"$WORK/package.json"
	check package.json
	refused_version "not valid JSON"
}

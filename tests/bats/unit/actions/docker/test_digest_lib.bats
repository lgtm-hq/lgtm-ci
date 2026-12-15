#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Verify the staging image record shared by smoke and health checks.

load "../../../../helpers/common"

setup() {
	# shellcheck source=../../../../../scripts/ci/lib/actions.sh
	source "${PROJECT_ROOT}/scripts/ci/lib/actions.sh"
	# shellcheck source=../../../../../scripts/ci/actions/docker/digest-lib.sh
	source "${PROJECT_ROOT}/scripts/ci/actions/docker/digest-lib.sh"
	record="$BATS_TEST_TMPDIR/digest.txt"
	image="registry.example:5000/org/app"
	printf -v digest 'sha256:%064d' 1
}

@test "digest-lib.sh: returns the exact immutable reference without its record terminator" {
	printf '%s@%s\n' "$image" "$digest" >"$record"
	read_staging_image "$record" "$image" >"$BATS_TEST_TMPDIR/ref"
	printf '%s@%s' "$image" "$digest" | cmp - "$BATS_TEST_TMPDIR/ref"
}

@test "digest-lib.sh: rejects missing and empty records" {
	run read_staging_image "$record" "$image"
	assert_failure
	assert_output --partial "DIGEST_FILE missing or empty"
	: >"$record"
	run read_staging_image "$record" "$image"
	assert_failure
	assert_output --partial "DIGEST_FILE missing or empty"
}

@test "digest-lib.sh: rejects bare digests, extra separators and invalid hashes" {
	local invalid
	for invalid in "$digest" "$image@@$digest" "$image@${digest%?}" "$image@${digest}0" "$image@${digest%?}G"; do
		printf '%s\n' "$invalid" >"$record"
		run read_staging_image "$record" "$image"
		assert_failure
		assert_output --partial "Invalid digest record"
	done
}

@test "digest-lib.sh: rejects missing newlines, trailing records and embedded NULs" {
	local format
	for format in "" "\nextra\n" "\0\n"; do
		printf '%s@%s%b' "$image" "$digest" "$format" >"$record"
		run read_staging_image "$record" "$image"
		assert_failure
		assert_output --partial "Invalid digest record"
	done
}

@test "digest-lib.sh: mismatch diagnostics show both identities and escape unsafe characters" {
	printf 'registry.example:5000/org/other%%25@%s\n' "$digest" >"$record"
	run read_staging_image "$record" "$image"$'\n\033'
	assert_failure
	assert_output --partial "Staging image mismatch: expected ${image}??, recorded registry.example:5000/org/other?25"
}

@test "digest-lib.sh: log identities preserve safe punctuation and stop at 512 bytes" {
	local prefix
	printf -v prefix '%0500d' 0
	run _digest_identity_for_log "${prefix}a.b_c-d:5/xy"$'\r\nextra'
	assert_success
	assert_output "${prefix}a.b_c-d:5/xy"
}

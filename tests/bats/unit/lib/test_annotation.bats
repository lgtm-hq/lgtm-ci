#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Tests for scripts/ci/lib/annotation.sh

load "../../../helpers/common"

setup() {
	source "$LIB_DIR/annotation.sh"
}

@test "github_annotation encodes percent before CR and LF and preserves message punctuation" {
	run github_annotation $'::notice::a%0A\r\nb:c,d\\n'
	assert_success
	assert_output '::notice::a%250A%0D%0Ab:c,d\n'
}

@test "github_annotation joins multiple arguments and preserves an empty argument" {
	run github_annotation '::warning::one' '' 'three'
	assert_success
	assert_output '::warning::one  three'
}

@test "github_annotation_property escapes command separators and line breaks" {
	run github_annotation_property $'a%0D:b,c\r\n'
	assert_success
	assert_output 'a%250D%3Ab%2Cc%0D%0A'
}

@test "github_annotation encodes a variable title exactly once and keeps message data separate" {
	run github_annotation --title $'a,b::%0A\n' warning 'one:' 'two,%'
	assert_success
	assert_output '::warning title=a%2Cb%3A%3A%250A%0A::one: two,%25'
}

@test "rs_fail cannot introduce another property through its title" {
	source "$LIB_DIR/release_state.sh"
	run rs_fail 'a,file=b::c' 'test,1:2'
	assert_failure
	assert_output '::error title=a%2Cfile=b%3A%3Ac::test,1:2'
}

# Replay $1 (printf %b escapes) through github_replay_untrusted with stderr
# captured byte for byte in replay.out; sets TOKEN from the first line.
replay_bytes() {
	printf '%b' "$1" | github_replay_untrusted "${2:-test}" 2>"$BATS_TEST_TMPDIR/replay.out"
	TOKEN="$(head -n 1 "$BATS_TEST_TMPDIR/replay.out")"
	TOKEN="${TOKEN#::stop-commands::}"
}

@test "github_replay_untrusted wraps text in a random stop-commands token, byte for byte (#1820)" {
	replay_bytes '::error::x\n::add-mask::y\n' audit
	[[ "$TOKEN" =~ ^audit-[0-9a-f]{32}$ ]]
	printf '::stop-commands::%s\n::error::x\n::add-mask::y\n::%s::\n' "$TOKEN" "$TOKEN" \
		>"$BATS_TEST_TMPDIR/expected"
	cmp "$BATS_TEST_TMPDIR/expected" "$BATS_TEST_TMPDIR/replay.out"
	local first="$TOKEN"
	replay_bytes 'x\n' audit
	[[ "$TOKEN" != "$first" ]]
}

@test "github_replay_untrusted puts the resume token on its own line after text without a final line feed (#1820)" {
	replay_bytes '::warning::no final line feed' test
	printf '::stop-commands::%s\n::warning::no final line feed\n::%s::\n' "$TOKEN" "$TOKEN" \
		>"$BATS_TEST_TMPDIR/expected"
	cmp "$BATS_TEST_TMPDIR/expected" "$BATS_TEST_TMPDIR/replay.out"
}

@test "github_replay_untrusted keeps a trailing NUL or CR off the resume line (#1820)" {
	local ending
	for ending in '\0' '\r'; do
		replay_bytes "x${ending}" test
		run tail -n 1 "$BATS_TEST_TMPDIR/replay.out"
		assert_output "::${TOKEN}::"
	done
}

@test "github_replay_untrusted on empty input prints only the two markers (#1820)" {
	replay_bytes '' test
	printf '::stop-commands::%s\n::%s::\n' "$TOKEN" "$TOKEN" >"$BATS_TEST_TMPDIR/expected"
	cmp "$BATS_TEST_TMPDIR/expected" "$BATS_TEST_TMPDIR/replay.out"
}

@test "github_replay_untrusted withholds the text when no random token can be made (#1820)" {
	mkdir -p "$BATS_TEST_TMPDIR/bin"
	printf '#!/usr/bin/env bash\nexit 1\n' >"$BATS_TEST_TMPDIR/bin/od"
	chmod +x "$BATS_TEST_TMPDIR/bin/od"
	PATH="$BATS_TEST_TMPDIR/bin:$PATH" replay_bytes '::error::x\n' test
	run cat "$BATS_TEST_TMPDIR/replay.out"
	assert_output "[WARN] untrusted output withheld: no random token for stop-commands"
}

@test "request_failure keeps the exit status even if sed fails" {
	env() { return 1; }
	run request_failure 7 <<<"do not print"
	assert_success
	assert_output "exit 7"
}

@test "with_request_errors does not report success when stdout is closed" {
	run bash -c 'source "$1"; with_request_errors true >&-' _ "$LIB_DIR/annotation.sh"
	assert_failure
}

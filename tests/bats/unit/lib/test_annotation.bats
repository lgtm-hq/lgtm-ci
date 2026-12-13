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

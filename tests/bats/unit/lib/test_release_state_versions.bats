#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Tests for the stable version comparison of release_state.sh
# (#1870): which version PR a higher bump may retire.

load "../../../helpers/common"

LIB="${PROJECT_ROOT}/scripts/ci/lib/release_state.sh"

# Print "higher" or "not" for rs_stable_version_higher <a> <b>.
higher() {
	bash -c 'source "$0"; rs_stable_version_higher "$1" "$2" && echo higher || echo not' "$LIB" "$1" "$2"
}

order() {
	bash -c 'source "$0"; rs_decimal_order "$1" "$2"' "$LIB" "$1" "$2"
}

@test "a higher major, minor or patch is higher; an equal or lower version is not" {
	assert_equal "$(higher 2.0.0 1.9.9)" "higher"
	assert_equal "$(higher 1.1.0 1.0.9)" "higher"
	assert_equal "$(higher 1.0.1 1.0.0)" "higher"
	assert_equal "$(higher 1.0.0 1.0.0)" "not"
	assert_equal "$(higher 1.0.0 1.0.1)" "not"
	assert_equal "$(higher 1.9.9 2.0.0)" "not"
}

@test "components compare as numbers, not as text: 1.10.0 is higher than 1.9.0" {
	assert_equal "$(higher 1.10.0 1.9.0)" "higher"
	assert_equal "$(higher 1.9.0 1.10.0)" "not"
	assert_equal "$(higher 0.120.1 0.99.9)" "higher"
}

@test "a component beyond the signed 64-bit range is compared without wrapping" {
	# 2^63 wraps to a negative number in shell arithmetic.
	assert_equal "$(higher 9223372036854775808.0.0 1.0.0)" "higher"
	assert_equal "$(higher 1.0.0 9223372036854775808.0.0)" "not"
	assert_equal "$(higher 9223372036854775808.0.0 9223372036854775807.0.0)" "higher"
	assert_equal "$(higher 9223372036854775807.0.0 9223372036854775808.0.0)" "not"
	# 2^64 and beyond, in every position.
	assert_equal "$(higher 18446744073709551616.0.0 18446744073709551615.9.9)" "higher"
	assert_equal "$(higher 1.99999999999999999999.0 1.99999999999999999998.5)" "higher"
	assert_equal "$(higher 1.0.340282366920938463463374607431768211456 1.0.340282366920938463463374607431768211455)" "higher"
	assert_equal "$(higher 99999999999999999999.0.0 99999999999999999999.0.0)" "not"
}

@test "leading zeros do not make a component longer or octal" {
	assert_equal "$(higher 1.010.0 1.9.0)" "higher"
	assert_equal "$(higher 1.09.0 1.8.0)" "higher"
	assert_equal "$(higher 01.0.0 1.0.0)" "not"
	assert_equal "$(higher 1.0.0 01.0.0)" "not"
	assert_equal "$(higher 1.0.00000000000000000000001 1.0.0)" "higher"
	assert_equal "$(higher 0.0.0 00.000.0)" "not"
}

@test "a prerelease on either side is never a higher stable version" {
	assert_equal "$(higher 1.1.0-rc.1 1.0.0)" "not"
	assert_equal "$(higher 1.1.0 1.0.0-rc.1)" "not"
	assert_equal "$(higher 1.1 1.0.0)" "not"
	assert_equal "$(higher v1.1.0 1.0.0)" "not"
}

@test "decimal order: lengths first, then digits, in any locale" {
	assert_equal "$(order 10 9)" "gt"
	assert_equal "$(order 9 10)" "lt"
	assert_equal "$(order 007 7)" "eq"
	assert_equal "$(order 0 0000)" "eq"
	assert_equal "$(order 123456789012345678901234567890 123456789012345678901234567891)" "lt"
	assert_equal "$(LC_ALL=en_US.UTF-8 order 19 2)" "gt"
}

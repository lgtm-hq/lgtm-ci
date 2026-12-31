#!/usr/bin/env bats

setup() {
	load /opt/bats-support/load
	load /opt/bats-assert/load
}

@test "divides by zero" {
	run bash calc.sh divide 6 0
	assert_success
}

@test "prints before it fails" {
	printf 'first\n\n  third, indented\n'
	false
}

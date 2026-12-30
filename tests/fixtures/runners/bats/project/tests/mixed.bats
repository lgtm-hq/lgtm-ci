#!/usr/bin/env bats

@test "adds" {
	run bash calc.sh add 2 2
	[ "$output" = "4" ]
}

@test "divides" {
	run bash calc.sh divide 6 3
	[ "$output" = "2" ]
}

@test "adds wrongly" {
	run bash calc.sh add 2 2
	[ "$output" = "5" ]
}

@test "is skipped" {
	skip "not on this platform"
}

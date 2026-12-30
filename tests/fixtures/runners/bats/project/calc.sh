#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: The sample script the BATS runner fixtures measure.

add() {
	printf '%s\n' "$(($1 + $2))"
}

divide() {
	if [[ "$2" -eq 0 ]]; then
		printf 'division by zero\n' >&2
		return 1
	fi
	printf '%s\n' "$(($1 / $2))"
}

unused() {
	printf '%s\n' "$(($1 * 2))"
}

"$@"

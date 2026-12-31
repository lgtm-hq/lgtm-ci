#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Ask the reader of every report and gate (#2123) about a coverage file.
#
# Usage: load "<path>/helpers/coverage_reader"
#        read_coverage FILE   (prints percent=<figure> and readable=<exit code>)

read_coverage() {
	local file="$1" told rc=0
	told="$(mktemp "${BATS_TEST_TMPDIR}/figures.XXXXXX")"
	GITHUB_OUTPUT="$told" COVERAGE_FILES="$file" COVERAGE_PERCENT="" \
		python3 -I "${PROJECT_ROOT}/scripts/ci/actions/results_report.py" coverage >/dev/null || rc=$?
	sed -n 's/^coverage-percent=/percent=/p' "$told"
	echo "readable=${rc}"
}

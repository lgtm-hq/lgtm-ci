#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Stage Node.js coverage artifacts under a matrix-specific directory.
#
# Only the folder coverage/, as the tool wrote it: the artifact can become a public
# site, and the test results have an artifact of their own, the record (#2196).

set -euo pipefail

: "${NODE_VERSION:?NODE_VERSION is required}"
: "${WORKING_DIRECTORY:=.}"

target_dir="node-coverage-${NODE_VERSION}"
dest_dir="${target_dir}/${WORKING_DIRECTORY}"
rm -rf "$target_dir"
mkdir -p "$dest_dir"

if [[ "${COVERAGE_SUMMARY_FILE-coverage/coverage-summary.json}" == "coverage/coverage-summary.json" && -f "${WORKING_DIRECTORY}/coverage/coverage-summary.json" ]]; then
	cp -R "${WORKING_DIRECTORY}/coverage" "$dest_dir/"
fi

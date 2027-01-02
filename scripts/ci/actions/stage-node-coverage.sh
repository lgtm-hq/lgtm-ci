#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Stage Node.js coverage artifacts under a matrix-specific directory.
#
# Only the folder coverage/, as the tool wrote it: the artifact can become a public
# site, and the test results have an artifact of their own, the record (#2196).

set -euo pipefail

: "${NODE_VERSION:?NODE_VERSION is required}"
: "${WORKING_DIRECTORY:=.}"

target_dir="${STAGE_DIR:-node-coverage-${NODE_VERSION}}"
python3 -I -c 'import os,sys;t=os.path.realpath(sys.argv[1]);sys.exit(f"Refusing to delete staging dir overlapping workspace: {sys.argv[1]}" if any(os.path.commonpath([t,os.path.realpath(p)])==t for p in (".",sys.argv[2])) else 0)' "$target_dir" "$WORKING_DIRECTORY"
dest_dir="${target_dir}/${WORKING_DIRECTORY}"
rm -rf "$target_dir"
mkdir -p "$dest_dir"

summary="${COVERAGE_SUMMARY_FILE-coverage/coverage-summary.json}"
while [[ "$summary" == ./* ]]; do summary="${summary#./}"; done
if [[ "$summary" == "coverage/coverage-summary.json" && -f "${WORKING_DIRECTORY}/coverage/coverage-summary.json" ]]; then
	cp -R "${WORKING_DIRECTORY}/coverage" "$dest_dir/"
elif [[ "$summary" != "coverage/coverage-summary.json" && -d "${WORKING_DIRECTORY}/coverage" ]]; then
	echo "Warning: coverage/ not staged because coverage-summary-file names another path"
fi

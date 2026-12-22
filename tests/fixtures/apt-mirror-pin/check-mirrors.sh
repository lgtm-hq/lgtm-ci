#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Fail unless the runner's apt mirror list is exactly the pinned list (#1993)
#
# Run by apt-mirror-pin-self-test.yml before `playwright install --with-deps`.
# The self-test allows the Ubuntu hosts on :80 only, as the failing caller
# did, so after checkout-and-harden's pin the list must be lgtm-ci's header
# then exactly http://azure.archive.ubuntu.com/ubuntu at priority 1 and
# http://archive.ubuntu.com/ubuntu at priority 2, whichever cloud the runner
# is in. The image's own Azure list (http://azure.archive.ubuntu.com/ubuntu/
# with no lgtm-ci header) fails, so a skipped pin cannot pass.
# Usage: check-mirrors.sh [mirror-file]

set -euo pipefail

mirror_file="${1:-/etc/apt/apt-mirrors.txt}"
expected_header='# Egress-allowed Ubuntu archive hosts, in priority order (#1664).'
expected=(
	$'http://azure.archive.ubuntu.com/ubuntu\tpriority:1'
	$'http://archive.ubuntu.com/ubuntu\tpriority:2'
)

if [[ ! -f "$mirror_file" ]]; then
	echo "::error title=apt mirror not pinned::$mirror_file is missing"
	exit 1
fi

header=""
entries=()
while IFS= read -r line || [[ -n "$line" ]]; do
	if [[ -z "${line//[[:space:]]/}" ]]; then
		continue
	fi
	if [[ "$line" == \#* ]]; then
		[[ -z "$header" ]] && header="$line"
		continue
	fi
	entries+=("$line")
done <"$mirror_file"

if [[ "$header" != "$expected_header" ]]; then
	echo "::error title=apt mirror not pinned::$mirror_file lacks lgtm-ci's pinned-list header"
	exit 1
fi
if [[ "${#entries[@]}" -ne "${#expected[@]}" ]]; then
	echo "::error title=apt mirror not pinned::$mirror_file has ${#entries[@]} entries, expected ${#expected[@]}"
	exit 1
fi
for i in "${!expected[@]}"; do
	if [[ "${entries[$i]}" != "${expected[$i]}" ]]; then
		echo "::error title=apt mirror not pinned::$mirror_file entry $((i + 1)) is not '${expected[$i]}'"
		exit 1
	fi
done
echo "apt mirror list is exactly the pinned list:"
cat "$mirror_file"

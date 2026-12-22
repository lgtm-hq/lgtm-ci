#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Fail unless the runner's apt mirror list names only allowed hosts (#1993)
#
# Run by apt-mirror-pin-self-test.yml before `playwright install --with-deps`.
# The self-test allows the Ubuntu hosts on :80 only, as the failing caller
# did, so after checkout-and-harden's pin the list may name only
# http://azure.archive.ubuntu.com and http://archive.ubuntu.com, whichever
# cloud the runner is in. Usage: check-mirrors.sh [mirror-file]

set -euo pipefail

mirror_file="${1:-/etc/apt/apt-mirrors.txt}"
allowed='^http://(azure\.)?archive\.ubuntu\.com/ubuntu/?$'
found=0
while IFS=$'\t' read -r uri _ || [[ -n "$uri" ]]; do
	[[ -z "${uri// /}" || "$uri" == \#* ]] && continue
	found=1
	if [[ ! "$uri" =~ $allowed ]]; then
		echo "::error title=apt mirror not pinned::$mirror_file names $uri"
		exit 1
	fi
done <"$mirror_file"
if [[ "$found" -eq 0 ]]; then
	echo "::error title=apt mirror not pinned::$mirror_file names no mirror"
	exit 1
fi
echo "apt mirror list names only allowed hosts:"
cat "$mirror_file"

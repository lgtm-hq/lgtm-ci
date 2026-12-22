#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Point the runner's apt mirror list at the Ubuntu hosts egress allows (#1993)
#
# GitHub's Ubuntu images read every Ubuntu suite through
# mirror+file:/etc/apt/apt-mirrors.txt, whose hosts depend on the cloud the
# runner lands in: azure.archive.ubuntu.com on Azure, a regional
# *.ec2.archive.ubuntu.com mirror then archive/security on :443 on AWS. Under
# block-mode egress, an apt call outside lgtm-ci's apt helper (a caller's
# `playwright install --with-deps`) then fails on some runners only. This
# step rewrites that one file to the allowed archive hosts, so every later apt
# call in the job uses them. lib/apt_pin.py decides: only when harden-runner's
# agent configuration proves block mode, and only to the hosts its allow list
# names. Anything else leaves the file as it is, with one [apt] log line.
#
# The checkout-and-harden composite runs this on GitHub-hosted Linux runners
# only; a self-hosted runner's apt configuration is its owner's.
#
# Optional environment variables:
#   LGTM_CI_APT_KEEP_MIRRORS - true, yes or 1 skips the rewrite (as for the
#     apt helper)
#   APT_MIRROR_FILE - the mirror list (default /etc/apt/apt-mirrors.txt; tests)
#   APT_PIN_SUDO - command prefix for the install (default sudo unless root;
#     tests)

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LIB_DIR="$SCRIPT_DIR/../lib"
mirror_file="${APT_MIRROR_FILE:-/etc/apt/apt-mirrors.txt}"

keep="$(printf '%s' "${LGTM_CI_APT_KEEP_MIRRORS:-}" | tr '[:upper:]' '[:lower:]')"
case "$keep" in
true | yes | 1)
	echo "[apt] apt mirror list left as it is: LGTM_CI_APT_KEEP_MIRRORS is set"
	exit 0
	;;
esac

if [[ ! -e "$mirror_file" ]]; then
	echo "[apt] apt mirror list left as it is: no $mirror_file on this runner"
	exit 0
fi

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

rc=0
python3 -I "$LIB_DIR/apt_pin.py" --mirror-file "$mirror_file" \
	--output "$work/apt-mirrors.txt" || rc=$?
case "$rc" in
0) ;;
3) exit 0 ;;
*)
	echo "::error title=apt mirror pin failed::apt_pin.py exited $rc"
	exit "$rc"
	;;
esac

if [[ -n "${APT_PIN_SUDO+set}" ]]; then
	read -r -a sudo_cmd <<<"$APT_PIN_SUDO"
elif [[ "$(id -u)" -eq 0 ]]; then
	sudo_cmd=()
else
	sudo_cmd=(sudo -n)
fi

# install(1) unlinks the old file before writing the new one, so a symlink
# at the destination is replaced, not followed; the file stays 0644 and owned
# by the user that installs it (root on a runner).
"${sudo_cmd[@]}" install -m 0644 "$work/apt-mirrors.txt" "$mirror_file"

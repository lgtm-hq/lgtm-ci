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
# agent configuration proves block mode, only when every entry of the list
# is a stock Ubuntu archive mirror, and only to the hosts the allow list
# names. Anything else leaves the file as it is, with one [apt] log line.
#
# The checkout-and-harden composite runs this on GitHub-hosted Linux runners
# only; a self-hosted runner's apt configuration is its owner's.
#
# The list is written as root, always to /etc/apt/apt-mirrors.txt: a new
# list is staged in /etc/apt (mode 0644) and renamed over the old one, so a
# failed write leaves the old list in place. A failure to stage or rename
# fails the step (docs/contract/apt.md#runner-mirror-list-pin).
#
# Optional environment variables:
#   LGTM_CI_APT_KEEP_MIRRORS - true, yes or 1 skips the rewrite (as for the
#     apt helper)
#   APT_PIN_TEST_MODE - tests only: non-empty writes APT_MIRROR_FILE as the
#     calling user, never through sudo
#   APT_MIRROR_FILE - tests only: the mirror list in APT_PIN_TEST_MODE;
#     ignored otherwise

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LIB_DIR="$SCRIPT_DIR/../lib"
readonly SYSTEM_MIRROR_FILE=/etc/apt/apt-mirrors.txt

sudo_cmd=()
if [[ -n "${APT_PIN_TEST_MODE:-}" ]]; then
	mirror_file="${APT_MIRROR_FILE:?APT_PIN_TEST_MODE needs APT_MIRROR_FILE}"
else
	mirror_file="$SYSTEM_MIRROR_FILE"
	if [[ -n "${APT_MIRROR_FILE:-}" ]]; then
		echo "::warning title=apt mirror pin::APT_MIRROR_FILE is ignored outside APT_PIN_TEST_MODE"
	fi
	if [[ "$(id -u)" -ne 0 ]]; then
		sudo_cmd=(sudo -n)
	fi
fi

# Run a command as the list's owner: root through sudo in production, the
# calling user in test mode.
as_owner() {
	if ((${#sudo_cmd[@]})); then
		"${sudo_cmd[@]}" "$@"
	else
		"$@"
	fi
}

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
staged=""
cleanup() {
	rm -rf "$work"
	if [[ -n "$staged" ]]; then
		as_owner rm -f -- "$staged" || true
	fi
}
trap cleanup EXIT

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

fail_install() {
	echo "::error title=apt mirror pin failed::could not $1; $mirror_file is unchanged"
	exit 1
}

# GNU and uutils mv take -T, so a directory or a symlink to one at the
# destination is replaced, never moved into; rename(2) never follows a
# symlink at the destination.
mv_args=(-f)
if mv --version >/dev/null 2>&1; then
	mv_args+=(-T)
fi

list_dir="$(dirname "$mirror_file")"
staged="$(as_owner mktemp "$list_dir/.apt-mirrors.txt.XXXXXX")" ||
	fail_install "stage the new list in $list_dir"
as_owner cp -- "$work/apt-mirrors.txt" "$staged" ||
	fail_install "write the staged list"
as_owner chmod 0644 "$staged" || fail_install "set the staged list's mode"
as_owner mv "${mv_args[@]}" -- "$staged" "$mirror_file" ||
	fail_install "rename the staged list over it"
staged=""

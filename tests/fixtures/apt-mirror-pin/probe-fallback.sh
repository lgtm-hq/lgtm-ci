#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Prove apt falls back past a refused first mirror under block-mode egress (#1993)
#
# Run by apt-mirror-pin-self-test.yml after check-mirrors.sh. The self-test
# allows the Ubuntu hosts on :80 only, so harden-runner refuses
# https://archive.ubuntu.com (:443). This probe first proves that refusal,
# then runs a private `apt-get update` of the -security pocket through a
# mirror list whose priority-1 entry is that refused host and whose
# priority-2 entry is the allowed http://azure.archive.ubuntu.com. The update
# must succeed and fetch the pocket's InRelease from the fallback: the same
# apt mirror fallback a pinned list relies on when one allowed host refuses.
# The runner's own apt state is not touched.

set -euo pipefail

refused='https://archive.ubuntu.com/ubuntu'
fallback='http://azure.archive.ubuntu.com/ubuntu'
keyring=/usr/share/keyrings/ubuntu-archive-keyring.gpg

# shellcheck source=/dev/null
. /etc/os-release
codename="${VERSION_CODENAME:?no VERSION_CODENAME in /etc/os-release}"

work="$(mktemp -d)"
trap 'sudo -n rm -rf "$work"' EXIT

if curl -sS --max-time 15 -o /dev/null "$refused/dists/$codename-security/Release" 2>/dev/null; then
	echo "::error title=apt fallback probe::$refused is reachable; the probe needs it refused"
	exit 1
fi
echo "refused as expected: $refused"

printf '%s\tpriority:1\n%s\tpriority:2\n' "$refused" "$fallback" >"$work/mirrors.txt"
printf 'deb [arch=amd64 signed-by=%s] mirror+file:%s %s-security main\n' \
	"$keyring" "$work/mirrors.txt" "$codename" >"$work/sources.list"
mkdir -p "$work/parts" "$work/lists/partial" "$work/cache/archives/partial"

sudo -n apt-get update --error-on=any \
	-o Dir::Etc::sourcelist="$work/sources.list" \
	-o Dir::Etc::sourceparts="$work/parts" \
	-o Dir::State::Lists="$work/lists" \
	-o Dir::Cache="$work/cache" \
	-o APT::Sandbox::User=root \
	-o Acquire::Languages=none \
	-o Acquire::Retries=0 \
	-o Acquire::http::Timeout=20 \
	-o Acquire::https::Timeout=20

if ! compgen -G "$work/lists/*${codename}-security_InRelease" >/dev/null; then
	echo "::error title=apt fallback probe::no $codename-security InRelease fetched through $fallback"
	exit 1
fi
echo "apt fell back from $refused to $fallback for $codename-security"

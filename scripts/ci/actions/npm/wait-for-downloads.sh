#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Gate the final public npm package on its predecessors (#2071).
# Arguments are triples of name, version and optional transparency log index.
set -euo pipefail

# shellcheck source=../../lib/log.sh
source "$(dirname "${BASH_SOURCE[0]}")/../../lib/log.sh"
# shellcheck source=../../lib/annotation.sh
source "$(dirname "${BASH_SOURCE[0]}")/../../lib/annotation.sh"

# The clock normally binds first. Tests and callers can cap rounds sooner.
max_attempts=${DOWNLOAD_ATTEMPTS:-45}
if (($# == 0 || $# % 3 != 0)) || [[ ! "$max_attempts" =~ ^[1-9][0-9]*$ ]]; then
	log_error "Expected package triples and a positive download attempt limit"
	exit 1
fi
start=$SECONDS
deadline=$((start + 1200))
registry=https://registry.npmjs.org
scratch=$(mktemp -d)
trap 'rm -rf "$scratch"' EXIT

download() {
	local stage=$1 url=$2 limit=$3 status
	shift 3
	local left=$((deadline - SECONDS))
	reason="$stage deadline reached"
	((left > 0)) || return 1
	if ((left > 90)); then left=90; fi
	# No curlrc, npm credentials or redirects. Only accept a complete GET.
	reason="$stage output unavailable"
	: >"$scratch/$stage" || return 1
	if status=$(curl --disable --silent --globoff --proto '=https' \
		--connect-timeout 10 --max-time "$left" --max-filesize "$limit" "$@" \
		--output "$scratch/$stage" --write-out '%{http_code}' --url "$url"); then
		reason="$stage HTTP $status"
		[[ "$status" == 200 && -s "$scratch/$stage" ]]
	else
		reason="$stage curl exit $?"
		return 1
	fi
}

ready() {
	local name=$1 version=$2 integrity actual
	# Match npm's semver.clean for accepted prefixes and build metadata.
	version=$(sed -E 's/^[[:space:]]*[=v]*//; s/[[:space:]]+$//; s/[+].*$//' <<<"$version") || return 1
	local tarball="$registry/$name/-/${name##*/}-$version.tgz"
	download metadata "$registry/${name//\//%2f}" 33554432 \
		--header 'Accept: application/vnd.npm.install-v1+json' || return 1
	# Check the installer's view. Never follow a registry-supplied URL.
	reason="missing or mismatched installer metadata"
	integrity=$(jq -er --arg name "$name" --arg version "$version" --arg url "$tarball" '
		.versions[$version] | select(.name == $name and .version == $version and .dist.tarball == $url)
		| .dist.integrity | select(type == "string" and startswith("sha512-"))
	' "$scratch/metadata" 2>/dev/null) || return 1
	download tarball "$tarball" 536870912 || return 1
	reason="tarball integrity mismatch"
	actual=$(openssl dgst -sha512 -binary "$scratch/tarball" | openssl base64 -A) || return 1
	[[ "$integrity" == "sha512-$actual" ]] || return 1
	reason="deadline reached"
	((SECONDS <= deadline))
}

# Each package keeps its own count: the shared clock can expire during a
# transfer, partway through a round, or during the final sleep.
declare -a names versions indices attempts reasons pending
while (($#)); do
	names+=("$1")
	versions+=("$2")
	indices+=("$3")
	attempts+=(0)
	reasons+=("deadline before first request")
	pending+=("$((${#names[@]} - 1))")
	shift 3
done
round=1
delay=5
while ((SECONDS < deadline)); do
	waiting=()
	for i in "${pending[@]}"; do
		if ((SECONDS < deadline)); then
			attempts[i]=$((attempts[i] + 1))
			if ready "${names[i]}" "${versions[i]}"; then
				log_info "$(date -u +%FT%TZ) ${names[i]}@${versions[i]} downloadable after $((SECONDS - start))s (attempt ${attempts[i]})"
				continue
			fi
			reasons[i]=$reason
		fi
		waiting+=("$i")
	done
	if ((${#waiting[@]} == 0)); then exit 0; fi
	pending=("${waiting[@]}")
	left=$((deadline - SECONDS))
	if ((left <= 0 || round >= max_attempts)); then break; fi
	log_info "Waiting for ${#pending[@]} npm downloads after $((SECONDS - start))s"
	if ((delay > left)); then delay=$left; fi
	sleep "$delay"
	round=$((round + 1))
	delay=$((delay * 2))
	if ((delay > 30)); then delay=30; fi
done

for i in "${pending[@]}"; do
	unit=attempts
	if ((attempts[i] == 1)); then unit=attempt; fi
	github_annotation "::error::${names[i]}@${versions[i]} download not ready after ${attempts[i]} $unit ($((SECONDS - start))s), logIndex=${indices[i]:-unavailable}. Last result: ${reasons[i]}. Final package untouched."
done
exit 1

#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Simulate installer metadata and the subsequent download without network I/O.
set -euo pipefail

[[ "$1" == "--disable" && " $* " == *" --max-time "* ]] || exit 99
while (($#)); do
	case "$1" in
	--disable | --silent | --globoff) ;;
	--proto)
		[[ "$2" == '=https' ]] || exit 99
		shift
		;;
	--header)
		[[ "$2" == 'Accept: application/vnd.npm.install-v1+json' ]] || exit 99
		shift
		;;
	--max-time)
		(($2 > 0 && $2 <= 90)) || exit 99
		shift
		;;
	--connect-timeout | --max-filesize | --write-out) shift ;;
	--output)
		dest="$2"; shift
		;;
	--url)
		url="$2"; shift
		;;
	*) exit 99 ;;
	esac
	shift
done
printf 'GET %s\n' "$url" >>"$CALLS"
base=https://registry.npmjs.org
case "$url" in
"$base"/@lgtm-hq%2fpkg-platform-[abc])
	if [[ "${FAULT:-}" == delayed && ! -e "$CALLS.once" ]]; then
		touch "$CALLS.once"
		echo 429
		exit 0
	fi
	name="@lgtm-hq/pkg-platform-${url: -1}"
	hash=$(printf 'package' | openssl dgst -sha512 -binary | openssl base64 -A)
	tarball="$base/$name/-/${name##*/}-1.2.3.tgz"
	if [[ "${FAULT:-}" == foreign ]]; then tarball="https://example.invalid/a.tgz"; fi
	jq -n --arg name "$name" --arg integrity "sha512-$hash" --arg tarball "$tarball" \
		'{versions:{"1.2.3":{name:$name,version:"1.2.3",dist:{integrity:$integrity,tarball:$tarball}}}}' >"$dest"
	;;
"$base"/@lgtm-hq/pkg-platform-?/-/*.tgz)
	if [[ "$url" == *platform-a* ]]; then
		case "${FAULT:-}" in
		late)
			if [[ ! -e "$CALLS.once" ]]; then
				touch "$CALLS.once"
				echo 404; exit 0
			fi
			;;
		transport) exit 28 ;;
		redirect)
			echo 302; exit 0
			;;
		corrupt)
			printf 'damaged' >"$dest"
			echo 200; exit 0
			;;
		missing)
			echo 404; exit 0
			;;
		esac
	fi
	printf 'package' >"$dest"
	;;
*) exit 99 ;;
esac
echo 200

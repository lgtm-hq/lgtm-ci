#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Validate push receipts and report incomplete Docker publications.

# shellcheck source=../../lib/annotation.sh
source "$(dirname "${BASH_SOURCE[0]}")/../../lib/annotation.sh"

valid_manifest_digest() {
	[[ "$1" =~ ^sha256:[0-9a-f]{64}$ ]]
}

# Both steps must select the same first nonblank tag.
push_tags() {
	local tag
	while IFS= read -r tag; do
		tag="${tag#"${tag%%[![:space:]]*}"}"
		tag="${tag%"${tag##*[![:space:]]}"}"
		[[ -n "$tag" ]] || continue
		printf '%s\n' "$tag"
	done < <(printf '%s\n' "$1" | tr ',' '\n')
}

# The tag and the repository of an image reference. A colon before the last
# slash is a registry port, and Docker reads a missing tag as latest.
image_tag() {
	local last="${1##*/}"
	if [[ "$last" == *:* ]]; then printf '%s' "${last##*:}"; else printf 'latest'; fi
}
image_repository() {
	if [[ "${1##*/}" == *:* ]]; then printf '%s' "${1%:*}"; else printf '%s' "$1"; fi
}

# Why a registry call failed, in fixed words. Annotations are public and
# registry text can hold credentials, so its own words never go into one.
registry_reason() {
	local text
	text="$(LC_ALL=C tr '[:upper:]' '[:lower:]' <"$1")"
	case "$text" in
	*"no basic auth"* | *unauthorized* | *"authentication required"* | *"incorrect username"*)
		echo "The registry did not accept the login."
		;;
	*denied* | *forbidden* | *"expected scopes"* | *"insufficient_scope"*)
		echo "The registry denied access. The token may lack a scope or the right to this image."
		;;
	*toomanyrequests* | *"too many requests"* | *"rate limit"*)
		echo "The registry's rate limit was reached."
		;;
	*"manifest unknown"* | *"name unknown"* | *"not found"* | *"does not exist"*)
		echo "The registry does not know this image or tag."
		;;
	*x509* | *certificate* | *"tls:"* | *"server gave http response"*)
		echo "The secure connection to the registry failed."
		;;
	*timeout* | *"timed out"* | *"deadline exceeded"*)
		echo "The registry did not answer in time."
		;;
	*"no such host"* | *"connection refused"* | *"connection reset"* | *"dial tcp"* | *eof*)
		echo "The registry could not be reached."
		;;
	*"internal server error"* | *"bad gateway"* | *"service unavailable"* | *unavailable*)
		echo "The registry reported a server error."
		;;
	*) echo "The registry gave no known reason; see the log lines above." ;;
	esac
}

# Print at most 12 lines of registry output to the log. A line that may hold
# a credential is hidden as a whole, addresses lose everything but the word
# URL, and no line can act as a workflow command.
registry_log() {
	LC_ALL=C tr -cd '\11\12\40-\176' <"$1" | LC_ALL=C awk '
		NR > 12 { exit }
		{
			gsub(/[A-Za-z][A-Za-z0-9+.-]*:\/\/[^[:space:]]*/, "[URL]")
			test = tolower($0)
			gsub(/sha(256|512)?[:-][0-9a-f]+/, "", test)
			if (test ~ /auth|bearer|basic|cookie|pass|pwd|secret|token|credential|signature|api[-_]?key|private|=|@/ || long_run(test)) {
				print "[line hidden: it may hold a credential]"
				next
			}
			gsub(/::/, ": :")
			gsub(/##\[/, "# #[")
			print substr($0, 1, 512)
		}
		function long_run(text) {
			while (match(text, /[a-z0-9_+\/-]+/)) {
				if (RLENGTH >= 32 && substr(text, RSTART, RLENGTH) ~ /[0-9]/ && substr(text, RSTART, RLENGTH) !~ /\//) return 1
				text = substr(text, RSTART + RLENGTH)
			}
			return 0
		}
	'
}

# The mutable tag is for identification only. Recovery must use the original.
publication_error() {
	local tag="$1" reason="$2" digest="${3:-}" recovery
	recovery="Recover and verify the original image from this run"
	if valid_manifest_digest "$digest"; then
		recovery+=" ($(image_repository "$tag")@$digest)"
	fi
	github_annotation "::error::Published $tag without verified signature or attestations. $reason" \
		"$recovery before completing missing evidence. Do not rebuild or move tags." \
		"If recovery or verification fails, apply tier 3. Record the incident, leave this release incomplete and cut a new patch version."
	exit 1
}

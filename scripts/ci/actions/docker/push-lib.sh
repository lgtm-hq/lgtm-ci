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

# Registry errors can include signed URLs, authorization headers and tokens.
# Hide those values and keep the words around them, which hold the cause.
# Print at most 12 lines that cannot act as workflow commands.
registry_diagnostic() {
	LC_ALL=C awk '
		function hide(word,   run, rest) {
			if (word ~ /[a-zA-Z][a-zA-Z0-9+.-]*:\/\//) {
				sub(/\/\/[^\/@]*@/, "//", word)
				sub(/[?#].*/, "?[redacted]", word)
				return word
			}
			if (match(tolower(word), /(password|passwd|secret|token|signature|sig|api[-_]?key|credential|cookie)["\047]?=/) ||
				match(tolower(word), /["\047](password|passwd|secret|[a-z_]*token|signature|api[-_]?key|credential)["\047]:/))
				return substr(word, 1, RSTART + RLENGTH - 1) "[redacted]"
			# A digest or a commit tag is public; any other long mixed run is not.
			rest = word
			gsub(/sha(256|512)?[:-][0-9a-f]+/, "", rest)
			while (match(rest, /[A-Za-z0-9_+=-]+/)) {
				run = substr(rest, RSTART, RLENGTH)
				if (length(run) >= 32 && run ~ /[0-9]/ && (run !~ /[^0-9a-f]/ || (run ~ /[A-Z]/ && run ~ /[a-z]/)))
					return "[redacted]"
				rest = substr(rest, RSTART + RLENGTH)
			}
			return word
		}
		NR > 12 { exit }
		{
			gsub(/\r/, "")
			if (match(tolower($0), /(authorization|cookie)["\047]?[[:space:]]*[:=]/))
				$0 = substr($0, 1, RSTART + RLENGTH - 1) " [redacted]"
			line = ""
			for (n = 1; n <= NF; n++) {
				word = hide($n)
				if (n > 1 && tolower($(n - 1)) ~ /^(bearer|basic|password:|passwd:|secret:)$/) word = "[redacted]"
				line = line (n > 1 ? " " : "") word
			}
			gsub(/##\[/, "# #[", line)
			sub(/^::/, ": :", line)
			print substr(line, 1, 512)
		}
	' "$1"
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

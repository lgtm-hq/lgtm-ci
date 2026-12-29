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

# Registry errors can include signed URLs, authorization headers and tokens.
# Keep the status and reason, withhold sensitive lines, and bound the annotation.
registry_diagnostic() {
	LC_ALL=C awk '
		NR > 12 { exit }
		{
			gsub(/https?:\/\/[^[:space:]"]+/, "[URL]")
			gsub(/##\[/, "# #[")
			gsub(/failed to fetch (anonymous |oauth )?token:/, "registry authentication failed:")
			if (tolower($0) ~ /authorization|bearer[[:space:]]|basic[[:space:]]|cookie|password|passwd|secret|token|api[-_]?key|@|[?]|=/ ||
			    $0 ~ /[A-Za-z0-9_+-]{32,}/) {
				print "[redacted]"
			} else {
				print substr($0, 1, 512)
			}
		}
	' "$1"
}

# The mutable tag is for identification only. Recovery must use the original.
publication_error() {
	local tag="$1" reason="$2" digest="${3:-}" recovery
	recovery="Recover and verify the original image from this run"
	if valid_manifest_digest "$digest"; then
		recovery+=" (${tag%:*}@$digest)"
	fi
	github_annotation "::error::Published $tag without verified signature or attestations. $reason" \
		"$recovery before completing missing evidence. Do not rebuild or move tags." \
		"If recovery or verification fails, apply tier 3. Record the incident, leave this release incomplete and cut a new patch version."
	exit 1
}

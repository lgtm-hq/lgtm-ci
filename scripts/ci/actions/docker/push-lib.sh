#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Validate push receipts and report incomplete Docker publications.

# shellcheck source=../../lib/annotation.sh
source "$(dirname "${BASH_SOURCE[0]}")/../../lib/annotation.sh"

valid_manifest_digest() {
	[[ "$1" =~ ^sha256:[0-9a-f]{64}$ ]]
}

# Keep the original order and inspect each tag once. Validate the whole
# list before the first push so an invalid later tag cannot strand an image.
push_tags() {
	printf '%s\n' "$1" | tr ',' '\n' | awk '
		{ sub(/^[[:space:]]+/, ""); sub(/[[:space:]]+$/, "") }
		/^[-]|[@?]/ { exit 1 }
		length && !seen[$0]++' || die "Invalid image tag"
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
	# Leave out words with a slash: an image or path name is not a cause.
	text="$(LC_ALL=C tr '[:upper:]' '[:lower:]' <"$1" | LC_ALL=C sed -E 's#[^[:space:]]*/[^[:space:]]*##g')"
	# The first match wins: faults on the runner, then exact causes, then the
	# general words that many different errors share.
	case "$text" in
	*"error getting credentials"* | *"executable file not found"* | *"credential helper"*)
		echo "Docker on the runner could not read its login (credential helper)."
		;;
	*"tag does not exist"* | *"image does not exist locally"* | *"no such image"*)
		echo "The image is missing on the runner, so there was nothing to push."
		;;
	*"token has expired"* | *"token is expired"*)
		echo "The registry login has expired."
		;;
	*"is immutable"* | *"immutable tag"* | *"cannot be overwritten"*)
		echo "The registry does not allow this tag to be replaced."
		;;
	*"entity too large"* | *"payload too large"* | *"http 413"*)
		echo "The registry, or a proxy in front of it, refused an upload of this size."
		;;
	*toomanyrequests* | *"too many requests"* | *"rate limit"*)
		echo "The registry's rate limit was reached."
		;;
	*"exceed the configured"* | *"storage quota"* | *"quota exceeded"* | *"quota has been exceeded"*)
		echo "The registry's storage limit was reached."
		;;
	*"no space left"*)
		echo "A disk is full, on the runner or at the registry."
		;;
	*"insufficient scope"* | *insufficient_scope* | *"expected scopes"* | *"insufficient permission"*)
		echo "The registry denied access. The token may lack a scope for this image."
		;;
	*"no basic auth"* | *unauthorized* | *"authentication required"* | *"incorrect username"*)
		echo "The registry did not accept the login."
		;;
	*denied* | *forbidden*)
		echo "The registry denied access to this image."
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
	*"no such host"* | *"connection refused"* | *"connection reset"* | *"dial tcp"* | *": eof" | *": eof"$'\n'* | *"unexpected eof"*)
		echo "The registry could not be reached."
		;;
	*"internal server error"* | *"bad gateway"* | *"service unavailable"* | *unavailable*)
		echo "The registry reported a server error."
		;;
	*) echo "The registry gave no known reason. The job log shows the lines that are safe to show." ;;
	esac
}

# Print at most 12 lines of registry output to the log. A line that may hold
# a credential is hidden as a whole, addresses lose everything but the word
# URL, and no line can act as a workflow command.
registry_log() {
	LC_ALL=C tr -cd '\11\12\40-\176' <"$1" | LC_ALL=C awk '
		# Read on after the limit: closing the pipe early would fail the step.
		NR > 12 { next }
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
report_publication() {
	local tag="$1" reason="$2" digest="${3:-}" recovery
	recovery="Recover and verify the original image from this run"
	if valid_manifest_digest "$digest"; then
		recovery+=" ($(image_repository "$tag")@$digest)"
	fi
	local message="Published $tag without verified signature or attestations. $reason"
	if [[ ${4:-} == moved ]]; then
		message="$tag moved, probably by a newer run. $reason"
	fi
	github_annotation "::error::$message" \
		"$recovery before completing missing evidence. Do not rebuild or move tags." \
		"If recovery or verification fails, apply tier 3. Record the incident, leave this release incomplete and cut a new patch version."
}

publication_error() {
	report_publication "$@"
	exit 1
}

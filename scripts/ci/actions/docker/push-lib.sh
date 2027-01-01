#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Validate push receipts, report incomplete Docker publications, and read
#          from a registry that gives a wrong answer now and then.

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
	# Leave out words with a slash: an image or path name is not a cause. The colon
	# behind an address stays, because Go's transport errors begin with it.
	text="$(LC_ALL=C tr '[:upper:]' '[:lower:]' <"$1" |
		LC_ALL=C sed -E -e 's#[^[:space:]]*/[^[:space:]]*:([[:space:]]|$)#:\1#g' -e 's#[^[:space:]]*/[^[:space:]]*##g')"
	# Docker names a status by its number, with or without the words for it.
	if [[ "$text" =~ status[^0-9]*[^0-9]([45][0-9][0-9])([^0-9]|$) ]]; then text+=" http ${BASH_REMATCH[1]}"; fi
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
	*toomanyrequests* | *"http 429"* | *"too many requests"* | *"rate limit"*)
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
	*"no basic auth"* | *"http 401"* | *unauthorized* | *"authentication required"* | *"incorrect username"*)
		echo "The registry did not accept the login."
		;;
	*denied* | *"http 403"* | *forbidden*)
		echo "The registry denied access to this image."
		;;
	*"manifest unknown"* | *"http 404"* | *"name unknown"* | *"not found"* | *"does not exist"*)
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
	*"http 5"[0-9][0-9]* | *"internal server error"* | *"bad gateway"* | *"service unavailable"* | *unavailable*)
		echo "The registry reported a server error."
		;;
	*) echo "The registry gave no known reason. The job log shows the lines that are safe to show." ;;
	esac
}

# Tell whether a registry error may be wrong or pass by itself: "not found", a server
# error, or no answer.
registry_may_recover() {
	[[ "$(registry_reason "$1")" =~ "does not know this"|"server error"|"answer in time"|"not be reached" ]]
}

# Read from the registry. Ask again after 2, 4, 8 and 16 seconds, so 30 for a read, when it
# says "not found", has a server error or gives no answer: at times it says so about an
# image that is there (#2192). Everything else, such as denied access, fails at once.
# Only for an image that has to be there. Where "not found" is a normal answer, call
# docker itself. Never for a command that writes: a tag may be somebody else's by then.
# A function that is given as the command returns 75 to be asked again.
# The last answer goes to the log, and its cause, in fixed words, into REGISTRY_SAID.
# Usage: registry_read COMMAND...
registry_read() {
	local errors wait status
	errors=$(mktemp)
	for wait in 2 4 8 16 0; do
		status=0
		"$@" 2>"$errors" || status=$?
		REGISTRY_SAID=$(registry_reason "$errors")
		((status != 0 && wait != 0)) || break
		((status == 75)) || registry_may_recover "$errors" || break
		((status != 75)) || REGISTRY_SAID="The registry gave another answer than expected."
		log_warn "$REGISTRY_SAID Asking again in ${wait}s."
		sleep "$wait"
	done
	registry_log "$errors" >&2
	rm -f "$errors"
	return "$status"
}

# The same, with an annotation when it fails.
# Usage: registry_step "What failed" COMMAND...
registry_step() {
	local status=0
	registry_read "${@:2}" || status=$?
	((status == 0)) || github_annotation "::error::$1 (exit $status). $REGISTRY_SAID"
	return "$status"
}

# Read the digest behind an image reference into `digest`.
read_digest() {
	digest=$(docker buildx imagetools inspect "$1" --format '{{.Manifest.Digest}}') || return
	valid_manifest_digest "$digest" || return 75
}

# Hold a tag to the digest that this run published. A registry can answer from an old
# copy for a moment. Asking again (75) is safe: only that digest is ever accepted. Sets
# the caller's reason and state.
tag_has_digest() {
	local digest status=0
	reason="" state=""
	read_digest "$1" || status=$?
	((status == 0 || status == 75)) || return "$status"
	[[ "$digest" != "$2" ]] || return 0
	reason="Registry returned an invalid digest."
	((status != 0)) || state=moved reason="The tag points to another image ($digest)."
	return 75
}

# Print the tag that belongs to this build alone: that of its version, else that of its
# commit, else the first. Every other tag may move on to a newer build at any time.
own_tag() {
	awk -v version="${VERSION_TAG:-}" 'NR == 1 { own = $0 } { name = $0; sub(/.*:/, "", name) }
		version != "" ? name == version : name ~ /^sha-[0-9a-f]+$/ { own = $0; exit } END { print own }' <<<"$1"
}

# End the step unless the registry shows the published digest behind a tag.
verify_tag() {
	local tag="$1" expected="$2" reason="" state=""
	valid_manifest_digest "$expected" || publication_error "$tag" "Missing or invalid push digest."
	registry_read tag_has_digest "$tag" "$expected" && return
	publication_error "$tag" "${reason:-Registry lookup failed (exit $?). $REGISTRY_SAID}" "$expected" "$state"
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

# The joined image may be there or not. Its parts are kept for a day.
unconfirmed_image() { github_annotation "::error::The registry did not confirm the joined image: $1 does not show $2." "Start this job again within a day of the build. Until then the images of all platforms are there, and nothing has to be built." && exit 1; }
note_moved_tag() { github_annotation "::notice title=tag moved::$1 does not show the image of this run ($2), probably because of a newer one."; }

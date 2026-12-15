#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Validate the single immutable reference written by record-digest.sh
# before either registry check pulls it. Source after lib/actions.sh.

# Keep untrusted artifact data out of runner commands and terminal escapes.
_digest_identity_for_log() {
	local LC_ALL=C value="${1:0:512}"
	printf '%s' "${value//[!a-zA-Z0-9._:\/-]/?}"
}

read_staging_image() {
	local LC_ALL=C file="$1" expected="$2" record="" recorded digest
	[[ -f "$file" && -s "$file" ]] || die "DIGEST_FILE missing or empty: ${file}"

	# Require exactly one newline-terminated reference. Compare the bytes too:
	# Bash read can silently discard NULs, and a second line must fail closed.
	IFS= read -r -n 4096 record <"$file" || true
	recorded=${record%%@*}
	digest=${record#*@}
	if [[ "$record" != *@* || "$recorded" =~ [[:space:][:cntrl:]] ||
		! "$digest" =~ ^sha256:[0-9a-f]{64}$ ]] ||
		! printf '%s\n' "$record" | cmp -s - "$file"; then
		die "Invalid digest record for $(_digest_identity_for_log "$expected") (recorded: $(_digest_identity_for_log "$recorded"))"
	fi
	if [[ "$recorded" != "$expected" ]]; then
		die "Staging image mismatch: expected $(_digest_identity_for_log "$expected"), recorded $(_digest_identity_for_log "$recorded")"
	fi
	printf '%s@%s' "$expected" "$digest"
}

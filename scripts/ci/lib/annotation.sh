#!/usr/bin/env bash
# SPDX-License-Identifier: MIT

# Encode percent first so a literal %0A stays text when the runner decodes it.
_github_annotation_data() {
	local text="$1" pct='%'
	text="${text//"$pct"/%25}"
	text="${text//$'\r'/%0D}"
	printf '%s' "${text//$'\n'/%0A}"
}

# Property values must also escape the command and property separators.
github_annotation_property() {
	local value
	value="$(_github_annotation_data "$1")"
	value="${value//:/%3A}"
	printf '%s' "${value//,/%2C}"
}

# Supply a fixed command prefix, or pass a variable title separately:
#   github_annotation "::notice::$message"
#   github_annotation --title "$title" warning "$message"
github_annotation() {
	local IFS=' '
	local prefix=''
	if [[ "${1-}" == --title ]]; then
		prefix="::$3 title=$(github_annotation_property "$2")::"
		shift 3
	fi
	printf '%s%s\n' "$prefix" "$(_github_annotation_data "$*")"
}
export -f _github_annotation_data github_annotation_property github_annotation

# Print untrusted text read from stdin (a tool's output, which can quote the
# caller's inputs or the repository under check) to stderr between
# "::stop-commands::<token>" and "::<token>::", so no line of it acts as a
# runner command. The token is the label plus 32 random hex digits, so the
# text cannot end the block early. The text passes through byte for byte;
# when it does not end in a line feed one is added, so the resume line always
# starts a line of its own. Returns non-zero only when stdin cannot be read.
#   github_replay_untrusted vuln-suppressions <"$log"
github_replay_untrusted() {
	local label="${1:-untrusted}" random token copy status=0
	random="$(od -An -N16 -tx1 /dev/urandom 2>/dev/null | tr -d ' \n')" || random=""
	if [[ ! "$random" =~ ^[0-9a-f]{32}$ ]]; then
		# A token the text could guess is no guard: withhold the text.
		cat >/dev/null || true
		printf '%s\n' "[WARN] untrusted output withheld: no random token for stop-commands" >&2
		return 0
	fi
	token="${label}-${random}"
	printf '::stop-commands::%s\n' "$token" >&2
	if ! copy="$(mktemp 2>/dev/null)"; then
		# No copy to inspect: always break the line before the resume token.
		cat >&2 || status=$?
		printf '\n::%s::\n' "$token" >&2
		return "$status"
	fi
	cat >"$copy" || status=$?
	cat "$copy" >&2
	if [[ -s "$copy" && "$(tail -c 1 "$copy" | od -An -tx1 | tr -d ' \n')" != 0a ]]; then
		printf '\n' >&2
	fi
	printf '::%s::\n' "$token" >&2
	rm -f "$copy"
	return "$status"
}
export -f github_replay_untrusted

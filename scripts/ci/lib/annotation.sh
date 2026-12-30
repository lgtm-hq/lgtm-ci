#!/usr/bin/env bash
# SPDX-License-Identifier: MIT

# Encode percent first so a literal %0A stays text when the runner decodes it.
_github_annotation_data() {
	local text="$1" pct='%'
	text="${text//"$pct"/%25}"
	text="${text//$'\r'/%0D}"
	printf '%s' "${text//$'\n'/%0A}"
}

# Match workflow_command.py. Redact before cutting, even in long URLs. A usage
# error names its cause first, a failed request names it last: keep both ends.
request_detail() {
	local text
	# env: setting LC_ALL inside Bash itself can crash its child on macOS.
	text=$(env LC_ALL=C sed -E \
		-e 's,([A-Za-z][A-Za-z0-9+.-]*://)([^[:space:]"/?#@<>]*@)?(\[[0-9A-Fa-f:.]*(%[A-Za-z0-9]*)?\]?|([A-Za-z0-9._-]|[^ -~[:cntrl:]])+)([^[:space:]"<>]*[^][:space:]"<>:)'"'"'])?,\1\3/…,g' \
		-e 's%((gh[a-z]_|github_pat_)[A-Za-z0-9_]+|([Bb]earer|[Bb]asic)[[:blank:]]+[^[:space:],]+|eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+)%***%g' 2>/dev/null) || text=""
	if ((${#text} > 300)); then text="${text:0:100} … ${text: -200}"; fi
	printf '%s' "$text"
}

request_failure() {
	local detail
	detail=$(request_detail) || detail=""
	printf 'exit %s%s\n' "$1" "${detail:+: $detail}" || true
}

# Pass stdout (including binary artifacts) straight through on the original fd.
# Only stderr is captured. Wait for the command and return its own status.
with_request_errors() {
	local detail status=0
	# A closed stdout fails here: the command did not run.
	{ detail=$("$@" 2>&1 >&3); } 3>&1 || status=$?
	if [[ -n "$detail" || "$status" != 0 ]]; then
		detail=$(request_failure "$status" <<<"$detail")
		printf '%s\n' "${detail//$'\n'/ }" >&2
	fi
	return "$status"
}
export -f request_detail request_failure with_request_errors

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

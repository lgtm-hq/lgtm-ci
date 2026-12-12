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

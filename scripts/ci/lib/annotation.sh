#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Print one workflow command. Keep the command and properties fixed and
# interpolate data into its message. Encode percent first so %0A stays text.
github_annotation() {
	local IFS=' '
	local text="$*" pct='%'
	text="${text//"$pct"/%25}"
	text="${text//$'\r'/%0D}"
	printf '%s\n' "${text//$'\n'/%0A}"
}
export -f github_annotation

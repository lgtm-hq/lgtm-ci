#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Make the junit-artifact download lay out one directory per artifact
#          whatever the number of matches (#1959).
#
# actions/download-artifact (v8.0.2) with `pattern:` and `merge-multiple: false`
# extracts into one <path>/<artifact-name> directory per artifact only when
# two or more artifacts match; a single match is extracted straight into
# <path>, so its artifact name is lost and its folders read as legs. This
# script writes a sentinel file and gives it a random artifact name, and
# composes the download pattern "{<junit-artifact>,<sentinel>}". The workflow
# uploads the sentinel before the download, so every download matches at least
# two artifacts when the caller's pattern matches one or more, and exactly one
# (the sentinel, extracted into <path>) when it matches none.
# The report (lib/report/adopt.py) reads JUNIT_SENTINEL to tell the two apart and
# leaves the sentinel out of the jobs. No permission or egress host is added: the
# upload uses the same Actions artifact service as the download.
#
# Leading and trailing blanks of the input are trimmed, and a blank input is
# refused as empty.
#
# The caller's pattern keeps its minimatch meaning inside the braces: its
# top-level commas are escaped. Patterns whose meaning would change, or that
# could name a "." or ".." directory, are refused: a leading "!" (negation)
# or "#" (comment), unbalanced braces, a trailing backslash, an alternative
# starting with ".", or a control character.
#
# Environment:
#   JUNIT_ARTIFACT  the junit-artifact input (required)
#   RUNNER_TEMP     the runner's temporary directory (required)
#   GITHUB_OUTPUT   receives name=<sentinel artifact name>, path=<sentinel
#                   file> and pattern=<download pattern>
#   GITHUB_RUN_ID, GITHUB_RUN_ATTEMPT  part of the sentinel name when numeric
# Exits 1 on a refused pattern or a missing RUNNER_TEMP or GITHUB_OUTPUT.

set -euo pipefail

# shellcheck source=../lib/github/output.sh
source "$(dirname "${BASH_SOURCE[0]}")/../lib/github/output.sh"

# The file inside the sentinel artifact; lib/report/adopt.py knows it too.
readonly SENTINEL_FILE="lgtm-ci-junit-sentinel"

refuse() {
	echo "::error title=invalid junit-artifact::$1" >&2
	exit 1
}

# Leading and trailing blanks are dropped first, as download-artifact's own
# input reading trims them; inside the braces they would stay part of the name.
pattern="${JUNIT_ARTIFACT:-}"
pattern="${pattern#"${pattern%%[![:blank:]]*}"}"
pattern="${pattern%"${pattern##*[![:blank:]]}"}"
[[ -n "$pattern" ]] || refuse "junit-artifact is empty"
if [[ -z "${RUNNER_TEMP:-}" || ! -d "$RUNNER_TEMP" ]]; then
	echo "::error title=junit download sentinel::RUNNER_TEMP is not a directory" >&2
	exit 1
fi
if [[ -z "${GITHUB_OUTPUT:-}" ]]; then
	echo "::error title=junit download sentinel::GITHUB_OUTPUT is not set" >&2
	exit 1
fi
[[ "$pattern" != *[[:cntrl:]]* ]] || refuse "junit-artifact holds a control character"
case "$pattern" in
'!'* | '#'*) refuse "junit-artifact must not start with ! or #" ;;
esac

# One pass over the pattern: track brace depth (escaped characters are
# literal), escape top-level commas, and refuse an alternative that starts
# with "." (the start of the pattern or of a brace alternative).
escaped=""
depth=0
at_start=1
index=0
length=${#pattern}
while ((index < length)); do
	char="${pattern:index:1}"
	index=$((index + 1))
	if [[ "$char" == "\\" ]]; then
		((index < length)) || refuse "junit-artifact ends with a backslash"
		escaped+="${char}${pattern:index:1}"
		index=$((index + 1))
		at_start=0
		continue
	fi
	if ((at_start)) && [[ "$char" == '.' ]]; then
		refuse "junit-artifact must not match a name starting with ."
	fi
	at_start=0
	case "$char" in
	'{')
		depth=$((depth + 1))
		at_start=1
		;;
	'}')
		((depth > 0)) || refuse "junit-artifact has unbalanced braces"
		depth=$((depth - 1))
		;;
	',')
		if ((depth == 0)); then
			char='\,'
		else
			at_start=1
		fi
		;;
	esac
	escaped+="$char"
done
((depth == 0)) || refuse "junit-artifact has unbalanced braces"

run_id="${GITHUB_RUN_ID:-}"
[[ "$run_id" =~ ^[0-9]{1,20}$ ]] || run_id=0
attempt="${GITHUB_RUN_ATTEMPT:-}"
[[ "$attempt" =~ ^[0-9]{1,10}$ ]] || attempt=0
random="$(od -An -N16 -tx1 /dev/urandom | tr -d ' \n')"
[[ "$random" =~ ^[0-9a-f]{32}$ ]] || {
	echo "::error title=junit download sentinel::could not read /dev/urandom" >&2
	exit 1
}
name="${SENTINEL_FILE}-${run_id}-${attempt}-${random}"

dir="$(mktemp -d "${RUNNER_TEMP%/}/junit-sentinel.XXXXXXXX")"
printf '%s\n' "$name" >"${dir}/${SENTINEL_FILE}"

set_github_output name "$name"
set_github_output path "${dir}/${SENTINEL_FILE}"
set_github_output pattern "{${escaped},${name}}"

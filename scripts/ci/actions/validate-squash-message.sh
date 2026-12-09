#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Lint a composed squash-merge message with the repository's own commitlint
#          config, using the commitlint in the pinned py-lintro image (#1797)
#
# The message is built by compose_squash_message.py. commitlint reads it on stdin, so
# its own ignores (merge, revert, fixup, squash) and config resolution apply. The
# repository is mounted read-only and the container has no network and no capabilities:
# a commitlint config is code from the pull request.
#
# Required environment variables:
#   MESSAGE_FILE   File holding the composed message
#   LINTRO_IMAGE   Pinned ghcr.io/lgtm-hq/py-lintro reference (public: pulled anonymously)
#   GITHUB_OUTPUT  GitHub Actions output file
#
# Optional environment variables:
#   WORKSPACE      Repository checkout to mount at /code (default: current directory)
#
# Outputs:
#   status  passed | failed | skipped | config-error | image-error
#   error   Multi-line report for the failure comment; empty unless the check failed
#
# Exit status: 0 for passed and skipped; 1 for failed, config-error and image-error.
#
# commitlint exits 1 both for a lint verdict and when it cannot load its config, so
# the report decides: a verdict always ends in "found N problems, M warnings".

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE:-$0}")" && pwd)"
LIB_DIR="$SCRIPT_DIR/../lib"

# shellcheck source=../lib/log.sh
source "$LIB_DIR/log.sh"
# shellcheck source=../lib/github/output.sh
source "$LIB_DIR/github/output.sh"

: "${MESSAGE_FILE:?MESSAGE_FILE is required}"
: "${LINTRO_IMAGE:?LINTRO_IMAGE is required}"
: "${GITHUB_OUTPUT:?GITHUB_OUTPUT is required}"
: "${WORKSPACE:=$(pwd)}"

readonly COMMITLINT_NO_RULES_EXIT=9
readonly MAX_REPORT_CHARS=4000
readonly SUMMARY_RE='found [0-9]+ problems?, [0-9]+ warnings?'

# Print text with every line indented, so nothing from the pull request can start a
# log line with "::" and run as a workflow command.
show() {
	local line
	while IFS= read -r line; do
		printf '    %s\n' "$line" >&2
	done <<<"$1"
}

# finish STATUS [ERROR]: write the outputs and exit for that status.
finish() {
	local status="$1" error="${2:-}"
	set_github_output status "$status"
	set_github_output_multiline error "$error"
	case "$status" in
	passed | skipped) exit 0 ;;
	*) exit 1 ;;
	esac
}

# True when package.json has a top-level "commitlint" key. A dependency that is named
# commitlint is not one. An unreadable file counts as a yes, so commitlint decides.
package_json_has_commitlint() {
	local file="$1"
	if command -v python3 >/dev/null 2>&1; then
		python3 -I -c 'import json, sys
try:
    with open(sys.argv[1], encoding="utf-8") as handle:
        data = json.load(handle)
except (OSError, ValueError):
    sys.exit(0)
sys.exit(0 if not isinstance(data, dict) or "commitlint" in data else 1)' "$file"
		return
	fi
	grep -Eq '^[[:space:]]{0,2}"commitlint"[[:space:]]*:' "$file"
}

# True when the checkout has a commitlint configuration anywhere commitlint looks:
# commitlint.config.*, .commitlintrc*, or a "commitlint" key in package.json or
# package.yaml. The patterns are broader than lintro's native-config list so a new
# file extension is never skipped by mistake; commitlint's own exit 9 stays the last
# word.
has_commitlint_config() {
	local root="$1" file
	for file in "$root"/commitlint.config.* "$root"/.commitlintrc*; do
		[[ -e "$file" ]] && return 0
	done
	if [[ -f "$root/package.json" ]] && package_json_has_commitlint "$root/package.json"; then
		return 0
	fi
	if [[ -f "$root/package.yaml" ]] && grep -Eq '^commitlint[[:space:]]*:' "$root/package.yaml"; then
		return 0
	fi
	return 1
}

[[ -s "$MESSAGE_FILE" ]] || {
	echo "::error title=no squash message::MESSAGE_FILE '${MESSAGE_FILE}' is missing or empty"
	finish config-error "The squash message to check was not composed."
}

if ! has_commitlint_config "$WORKSPACE"; then
	echo "::notice title=squash message not checked::no commitlint config in the repository;" \
		"skipping, as lintro does without one"
	finish skipped
fi

log_info "Pulling ${LINTRO_IMAGE}"
if ! pull_output="$(docker pull "$LINTRO_IMAGE" 2>&1)"; then
	show "$pull_output"
	echo "::error title=lintro image not pulled::cannot pull ${LINTRO_IMAGE}; the egress" \
		"preset must allow ghcr.io and pkg-containers.githubusercontent.com (github-packages)"
	finish image-error "The lintro image could not be pulled, so the squash message was not checked."
fi

# commitlint is resolved through the image PATH, never by absolute path: a launcher
# placed ahead of bun's copy there is how the image resolves bundled presets.
report_file="$(mktemp "${RUNNER_TEMP:-${TMPDIR:-/tmp}}/commitlint-squash.XXXXXX")"
trap 'rm -f "$report_file"' EXIT
declare -a docker_args=(
	docker run --rm -i
	--network none --cap-drop ALL --security-opt no-new-privileges
	--user "$(id -u):$(id -g)"
	-e HOME=/tmp -e NO_COLOR=1
	-v "${WORKSPACE}:/code:ro" -w /code
	--entrypoint commitlint
	"$LINTRO_IMAGE"
)
log_info "Running commitlint on the squash message"
set +e
"${docker_args[@]}" <"$MESSAGE_FILE" >"$report_file" 2>&1
exit_code=$?
set -e
full_report="$(<"$report_file")"
# Classify on the whole report; only what is shown and sent on is bounded.
report="${full_report:0:MAX_REPORT_CHARS}"

if [[ "$exit_code" -eq 0 ]]; then
	[[ -z "$report" ]] || show "$report"
	log_success "The squash message passes the repository's commitlint config"
	finish passed
fi

if [[ "$exit_code" -eq "$COMMITLINT_NO_RULES_EXIT" ]] ||
	{ grep -q 'Please add rules' <<<"$full_report" && ! grep -Eq "$SUMMARY_RE" <<<"$full_report"; }; then
	echo "::notice title=squash message not checked::commitlint found no rules in the" \
		"repository's config; skipping, as lintro does"
	finish skipped
fi

show "$report"
if [[ "$exit_code" -eq 1 ]] && grep -Eq "$SUMMARY_RE" <<<"$full_report"; then
	echo "::error title=squash message fails commitlint::the message the squash merge will" \
		"produce fails this repository's commitlint config"
	finish failed "$report"
fi

# Anything else is commitlint failing to run, not a verdict on the message: a config
# that does not parse, a preset that does not resolve, a crash, a signal.
detail="$(grep -E -m3 'Cannot find module|ResolveMessage|Error|not found' <<<"$full_report" || true)"
echo "::error title=commitlint config failed to load::commitlint exited ${exit_code} without" \
	"a verdict. This is not a lint result for the squash message."
finish config-error "commitlint exited ${exit_code} before it could check the message (a config or preset that did not load, not a lint verdict). Configs that extend @commitlint/config-conventional or name a parserPreset need a py-lintro image that resolves them without node_modules; until the pinned image has that fix the check cannot run for them.

${detail}"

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
#   WORKSPACE           Repository checkout to mount at /code (default: current directory)
#   EXTRA_MESSAGE_FILE  A second message to lint with the first: the single commit's
#                       message of the title-only fallback (empty or missing: none)
#   PULL_ATTEMPTS       Tries for the image pull (default 3)
#   PULL_RETRY_DELAY    Seconds before the second try, doubled for each later one (default 5)
#
# Outputs:
#   status  passed | failed | skipped | config-error | image-error
#   error   Multi-line report for the failure comment; empty unless the check failed
#
# Exit status: 0 for passed and skipped; 1 for failed, config-error and image-error.
#
# commitlint exits 1 both for a lint verdict and when it cannot load its config, so
# the report decides: a verdict always ends in "found N problems, M warnings". The
# report echoes the whole message first, and the pull request writes that message, so
# only commitlint's own tail counts: the summary must be one of the last two non-empty
# lines (before "Get help"), which nothing echoed can reach. It exits 9 when the
# config has no rules, which is the only skip besides no config.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE:-$0}")" && pwd)"
LIB_DIR="$SCRIPT_DIR/../lib"

# shellcheck source=../lib/log.sh
source "$LIB_DIR/log.sh"
# shellcheck source=../lib/github/output.sh
source "$LIB_DIR/github/output.sh"
# shellcheck source=../lib/commitlint_config.sh
source "$LIB_DIR/commitlint_config.sh"

: "${MESSAGE_FILE:?MESSAGE_FILE is required}"
: "${LINTRO_IMAGE:?LINTRO_IMAGE is required}"
: "${GITHUB_OUTPUT:?GITHUB_OUTPUT is required}"
: "${WORKSPACE:=$(pwd)}"
: "${EXTRA_MESSAGE_FILE:=}"
: "${PULL_ATTEMPTS:=3}"
: "${PULL_RETRY_DELAY:=5}"

readonly COMMITLINT_NO_RULES_EXIT=9
readonly MAX_REPORT_CHARS=4000
readonly SUMMARY_RE='^[^[:alnum:]]* +found [0-9]+ problems?, [0-9]+ warnings?$'

# is_lint_verdict REPORT: true when commitlint itself wrote the closing summary line.
is_lint_verdict() {
	local tail_lines
	tail_lines="$(grep -v '^[[:space:]]*$' <<<"$1" | tail -n 2)"
	grep -Eq "$SUMMARY_RE" <<<"$tail_lines"
}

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

# pull_image: docker pull with a small retry, because a registry or the network can fail
# for a moment and a red required check for that is noise. Sets pull_output and
# pull_tries. Returns 1 when every try failed.
pull_image() {
	local delay="$PULL_RETRY_DELAY"
	pull_tries=0
	while ((pull_tries < PULL_ATTEMPTS)); do
		pull_tries=$((pull_tries + 1))
		if pull_output="$(docker pull "$LINTRO_IMAGE" 2>&1)"; then
			return 0
		fi
		show "$pull_output"
		if ((pull_tries < PULL_ATTEMPTS)); then
			log_warn "Pull attempt ${pull_tries} of ${PULL_ATTEMPTS} failed; retrying in ${delay}s"
			sleep "$delay"
			delay=$((delay * 2))
		fi
	done
	return 1
}

# lint_message FILE: run commitlint on FILE and set lint_exit and lint_report (the whole
# report; only what is shown and sent on is bounded).
lint_message() {
	local file="$1" report_file
	report_file="$(mktemp "${RUNNER_TEMP:-${TMPDIR:-/tmp}}/commitlint-squash.XXXXXX")"
	set +e
	"${docker_args[@]}" <"$file" >"$report_file" 2>&1
	lint_exit=$?
	set -e
	lint_report="$(<"$report_file")"
	rm -f "$report_file"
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

declare -a messages=("$MESSAGE_FILE")
declare -a labels=("")
if [[ -n "$EXTRA_MESSAGE_FILE" && -s "$EXTRA_MESSAGE_FILE" ]]; then
	messages+=("$EXTRA_MESSAGE_FILE")
	labels=("Message with the pull request title:" "Message with the commit's title (a one-commit squash can use it):")
fi
report_limit=$((MAX_REPORT_CHARS / ${#messages[@]}))

log_info "Pulling ${LINTRO_IMAGE}"
if ! pull_image; then
	last_line="$(tail -n 1 <<<"$pull_output")"
	echo "::error title=lintro image not pulled::cannot pull ${LINTRO_IMAGE} after ${pull_tries}" \
		"tries; with egress blocked the preset must allow ghcr.io and" \
		"pkg-containers.githubusercontent.com (github-packages)"
	finish image-error "The lintro image could not be pulled after ${pull_tries} tries, so the squash message was not checked. This is not a verdict on the pull request: a registry or network failure, or an egress allow-list without ghcr.io and pkg-containers.githubusercontent.com (the github-packages preset).

${last_line}"
fi

# commitlint is resolved through the image PATH, never by absolute path: a launcher
# placed ahead of bun's copy there is how the image resolves bundled presets.
declare -a docker_args=(
	docker run --rm -i
	--network none --cap-drop ALL --security-opt no-new-privileges
	--user "$(id -u):$(id -g)"
	-e HOME=/tmp -e NO_COLOR=1
	-v "${WORKSPACE}:/code:ro" -w /code
	--entrypoint commitlint
	"$LINTRO_IMAGE"
)

failed_report=""
for index in "${!messages[@]}"; do
	log_info "Running commitlint on the squash message${labels[$index]:+ (${labels[$index]%:})}"
	lint_message "${messages[$index]}"
	# Classify on the whole report; only what is shown and sent on is bounded.
	report="${lint_report:0:report_limit}"

	if [[ "$lint_exit" -eq 0 ]]; then
		[[ -z "$report" ]] || show "$report"
		continue
	fi

	# Only commitlint's own exit code says there are no rules: its report echoes the
	# message, which comes from the pull request, so no text in it can decide a skip.
	if [[ "$lint_exit" -eq "$COMMITLINT_NO_RULES_EXIT" ]]; then
		echo "::notice title=squash message not checked::commitlint found no rules in the" \
			"repository's config; skipping, as lintro does"
		finish skipped
	fi

	show "$report"
	if [[ "$lint_exit" -eq 1 ]] && is_lint_verdict "$lint_report"; then
		failed_report+="${failed_report:+$'\n\n'}${labels[$index]:+${labels[$index]}$'\n'}${report}"
		continue
	fi

	# Anything else is commitlint failing to run, not a verdict on the message: a config
	# that does not parse, a preset that does not resolve, a crash, a signal.
	detail="$(grep -E -m3 'Cannot find module|ResolveMessage|Error|not found' <<<"$lint_report" || true)"
	echo "::error title=commitlint config failed to load::commitlint exited ${lint_exit} without" \
		"a verdict. This is not a lint result for the squash message."
	finish config-error "commitlint exited ${lint_exit} before it could check the message (a config or preset that did not load, not a lint verdict). Configs that extend @commitlint/config-conventional or name a parserPreset need a py-lintro image that resolves them without node_modules; until the pinned image has that fix the check cannot run for them.

${detail}"
done

if [[ -n "$failed_report" ]]; then
	echo "::error title=squash message fails commitlint::the message the squash merge will" \
		"produce fails this repository's commitlint config"
	finish failed "$failed_report"
fi
log_success "The squash message passes the repository's commitlint config"
finish passed

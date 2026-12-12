#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Unit tests for validate-squash-message.sh (#1797). A fake docker replays
#          commitlint reports captured from the pinned py-lintro image
#          (tests/fixtures/commitlint-squash/), so each outcome is the real shape.

load "../../../helpers/common"

SCRIPT="${PROJECT_ROOT}/scripts/ci/actions/validate-squash-message.sh"
FIXTURES="${PROJECT_ROOT}/tests/fixtures/commitlint-squash"
IMAGE="ghcr.io/lgtm-hq/py-lintro@sha256:2e6ac13a21326a959081717a8e81542d806c2c92eaf51755c09930804c7a4f76"

setup() {
	export GITHUB_OUTPUT="${BATS_TEST_TMPDIR}/github_output"
	: >"$GITHUB_OUTPUT"
	export WS="${BATS_TEST_TMPDIR}/ws"
	mkdir -p "$WS"
	export MSG="${BATS_TEST_TMPDIR}/message.txt"
	printf 'feat: x (#1)\n\nBody.\n' >"$MSG"
	export FAKE_CALLS="${BATS_TEST_TMPDIR}/docker_calls"
	export FAKE_STDIN="${BATS_TEST_TMPDIR}/docker_stdin"
	: >"$FAKE_CALLS"
	export PULL_RETRY_DELAY=0
	mkdir -p "${BATS_TEST_TMPDIR}/bin"
	cat >"${BATS_TEST_TMPDIR}/bin/docker" <<'EOF'
#!/usr/bin/env bash
printf '%s\n' "$*" >>"$FAKE_CALLS"
count() { # count NAME: how many times this subcommand has run, including now
	local file="${FAKE_CALLS}.$1"
	local n=0
	[[ ! -f "$file" ]] || n="$(<"$file")"
	n=$((n + 1))
	printf '%s' "$n" >"$file"
	printf '%s' "$n"
}
case "$1" in
pull)
	n="$(count pull)"
	# FAKE_PULL_FAIL=1 fails every pull; FAKE_PULL_FAILS=N fails the first N.
	if [[ -n "${FAKE_PULL_FAIL:-}" || "$n" -le "${FAKE_PULL_FAILS:-0}" ]]; then
		echo "denied: ghcr.io" >&2
		exit 1
	fi
	echo "digest: sha256:fake"
	;;
run)
	n="$(count run)"
	cat >"${FAKE_STDIN}.${n}"
	cp "${FAKE_STDIN}.${n}" "$FAKE_STDIN"
	# The second run (the extra message) may have its own report and exit status.
	if [[ "$n" -ge 2 && -n "${FAKE_EXIT_2:-}" ]]; then
		[[ -z "${FAKE_REPORT_2:-}" ]] || cat "$FAKE_REPORT_2"
		exit "$FAKE_EXIT_2"
	fi
	[[ -z "${FAKE_REPORT:-}" ]] || cat "$FAKE_REPORT"
	exit "${FAKE_EXIT:-0}"
	;;
esac
EOF
	chmod +x "${BATS_TEST_TMPDIR}/bin/docker"
	export PATH="${BATS_TEST_TMPDIR}/bin:${PATH}"
	# A repository with a self-contained commitlint config by default.
	printf 'rules:\n  type-empty: [2, never]\n' >"$WS/.commitlintrc.yaml"
}

# run_script [VAR=value ...]: run the script with the common environment.
run_script() {
	run env MESSAGE_FILE="$MSG" LINTRO_IMAGE="$IMAGE" WORKSPACE="$WS" "$@" bash "$SCRIPT"
}

status_of() {
	grep -E '^status=' "$GITHUB_OUTPUT" | tail -1 | cut -d= -f2-
}

@test "validate-squash-message: requires the message, the image and the output file" {
	run env -u MESSAGE_FILE LINTRO_IMAGE="$IMAGE" GITHUB_OUTPUT="$GITHUB_OUTPUT" bash "$SCRIPT"
	assert_failure
	assert_output --partial "MESSAGE_FILE is required"
	run env MESSAGE_FILE="$MSG" GITHUB_OUTPUT="$GITHUB_OUTPUT" bash "$SCRIPT"
	assert_failure
	assert_output --partial "LINTRO_IMAGE is required"
}

@test "validate-squash-message: no commitlint config skips with a notice and never starts docker" {
	rm "$WS/.commitlintrc.yaml"
	run_script
	assert_success
	assert_output --partial "::notice title=squash message not checked::no commitlint config"
	assert_equal "$(status_of)" "skipped"
	assert_equal "$(wc -c <"$FAKE_CALLS" | tr -d ' ')" "0"
}

@test "validate-squash-message: each commitlint config location is found" {
	local name
	for name in commitlint.config.js commitlint.config.mjs commitlint.config.ts .commitlintrc .commitlintrc.json .commitlintrc.yml .commitlintrc.cjs; do
		rm -f "$WS"/.commitlintrc* "$WS"/commitlint.config.*
		: >"$WS/$name"
		: >"$GITHUB_OUTPUT"
		run_script
		assert_success
		assert_equal "$(status_of)" "passed"
	done
	rm -f "$WS"/.commitlintrc* "$WS"/commitlint.config.*
	printf '{"name":"x","commitlint":{"rules":{}}}\n' >"$WS/package.json"
	run_script
	assert_equal "$(status_of)" "passed"
	rm "$WS/package.json"
	printf 'name: x\ncommitlint:\n  rules: {}\n' >"$WS/package.yaml"
	run_script
	assert_equal "$(status_of)" "passed"
}

@test "validate-squash-message: a package.json that only depends on commitlint is no config" {
	rm "$WS/.commitlintrc.yaml"
	printf '{"devDependencies":{"@commitlint/cli":"^21.0.0","commitlint":"^21.0.0"}}\n' >"$WS/package.json"
	run_script
	assert_success
	assert_equal "$(status_of)" "skipped"
}

@test "validate-squash-message: a passing message is passed and reaches commitlint on stdin" {
	run_script
	assert_success
	assert_equal "$(status_of)" "passed"
	run cat "$FAKE_STDIN"
	assert_output "$(cat "$MSG")"
}

@test "validate-squash-message: runs commitlint isolated, read-only and by PATH name" {
	run_script
	assert_success
	run grep '^run ' "$FAKE_CALLS"
	assert_output --partial "--network none"
	assert_output --partial "--cap-drop ALL"
	assert_output --partial "--security-opt no-new-privileges"
	assert_output --partial "-v ${WS}:/code:ro"
	assert_output --partial "--entrypoint commitlint"
	refute_output --partial "/opt/bun"
	assert_output --partial "$IMAGE"
}

@test "validate-squash-message: pulls the pinned image without logging in" {
	run_script
	run grep '^pull ' "$FAKE_CALLS"
	assert_output "pull $IMAGE"
	run grep -c 'login' "$FAKE_CALLS"
	assert_output "0"
}

@test "validate-squash-message: a lint failure fails with the report as the error" {
	run_script FAKE_REPORT="$FIXTURES/fail-type-empty.txt" FAKE_EXIT=1
	assert_failure
	assert_output --partial "::error title=squash message fails commitlint"
	refute_output --partial "config failed to load"
	assert_equal "$(status_of)" "failed"
	run grep -F 'type may not be empty [type-empty]' "$GITHUB_OUTPUT"
	assert_success
}

@test "validate-squash-message: a long body line is a lint failure naming the rule" {
	run_script FAKE_REPORT="$FIXTURES/fail-body-line.txt" FAKE_EXIT=1
	assert_failure
	assert_equal "$(status_of)" "failed"
	run grep -F '[body-max-line-length]' "$GITHUB_OUTPUT"
	assert_success
}

@test "validate-squash-message: warnings alone do not fail" {
	run_script FAKE_REPORT="$FIXTURES/warn-only.txt" FAKE_EXIT=0
	assert_success
	assert_output --partial "subject-case"
	assert_equal "$(status_of)" "passed"
}

@test "validate-squash-message: commitlint exit 9 (no rules) is a skip, as in lintro" {
	run_script FAKE_REPORT="$FIXTURES/no-rules.txt" FAKE_EXIT=9
	assert_success
	assert_output --partial "found no rules"
	assert_equal "$(status_of)" "skipped"
}

@test "validate-squash-message: the 'Please add rules' text alone is not a skip, only exit 9 is" {
	printf '✖   Please add rules to your `commitlint.config.js`\n' >"${BATS_TEST_TMPDIR}/rules.txt"
	run_script FAKE_REPORT="${BATS_TEST_TMPDIR}/rules.txt" FAKE_EXIT=1
	assert_failure
	assert_equal "$(status_of)" "config-error"
}

@test "validate-squash-message: pull request text that says 'Please add rules' cannot turn a crash into a skip" {
	# commitlint crashed (exit 1, no summary) and its report echoes the message, which
	# the pull request wrote.
	printf '⧗   --- input ---\nfeat: x (#1)\n\nPlease add rules\n\nResolveMessage: Cannot find module\n' \
		>"${BATS_TEST_TMPDIR}/spoof.txt"
	run_script FAKE_REPORT="${BATS_TEST_TMPDIR}/spoof.txt" FAKE_EXIT=1
	assert_failure
	assert_equal "$(status_of)" "config-error"
	refute_output --partial "found no rules"
	# The same text with commitlint's own exit 9 is still a skip.
	: >"$GITHUB_OUTPUT"
	run_script FAKE_REPORT="${BATS_TEST_TMPDIR}/spoof.txt" FAKE_EXIT=9
	assert_success
	assert_equal "$(status_of)" "skipped"
}

@test "validate-squash-message: a summary line written by the pull request cannot turn a crash into a verdict" {
	# The report echoes the message, so a body line can copy commitlint's summary
	# exactly; only commitlint's own closing lines may decide that it is a verdict.
	printf '⧗   --- input ---\nfeat: x (#1)\n\n✖   found 1 problems, 0 warnings\n\nResolveMessage: Cannot find module\n      at <anonymous> (cli.js:142:15)\n\nBun v1.4.4 (Linux arm64)\n' \
		>"${BATS_TEST_TMPDIR}/spoof-summary.txt"
	run_script FAKE_REPORT="${BATS_TEST_TMPDIR}/spoof-summary.txt" FAKE_EXIT=1
	assert_failure
	assert_equal "$(status_of)" "config-error"
	refute_output --partial "fails commitlint::"
}

@test "validate-squash-message: a config that does not load is its own error, not a lint verdict" {
	run_script FAKE_REPORT="$FIXTURES/load-missing-module.txt" FAKE_EXIT=1
	assert_failure
	assert_output --partial "::error title=commitlint config failed to load"
	refute_output --partial "fails commitlint::"
	assert_equal "$(status_of)" "config-error"
	run grep -F "not a lint verdict" "$GITHUB_OUTPUT"
	assert_success
	run grep -F "Cannot find module 'conventional-changelog-conventionalcommits'" "$GITHUB_OUTPUT"
	assert_success
	run grep -F "without node_modules" "$GITHUB_OUTPUT"
	assert_success
}

@test "validate-squash-message: an unknown rule in the config is a load error" {
	run_script FAKE_REPORT="$FIXTURES/load-unknown-rule.txt" FAKE_EXIT=1
	assert_failure
	assert_equal "$(status_of)" "config-error"
}

@test "validate-squash-message: a crash or signal exit is a load error, never a pass" {
	run_script FAKE_EXIT=137
	assert_failure
	assert_equal "$(status_of)" "config-error"
	assert_output --partial "exited 137"
}

@test "validate-squash-message: an image that cannot be pulled fails with the egress hint after three tries" {
	run_script FAKE_PULL_FAIL=1
	assert_failure
	assert_equal "$(status_of)" "image-error"
	assert_output --partial "github-packages"
	assert_output --partial "after 3 tries"
	run grep -c '^pull ' "$FAKE_CALLS"
	assert_output "3"
	run grep -c '^run ' "$FAKE_CALLS"
	assert_output "0"
	run grep -F "not a verdict on the pull request" "$GITHUB_OUTPUT"
	assert_success
	run grep -F "denied: ghcr.io" "$GITHUB_OUTPUT"
	assert_success
}

@test "validate-squash-message: a pull that fails once and then works is retried and passes" {
	run_script FAKE_PULL_FAILS=1
	assert_success
	assert_equal "$(status_of)" "passed"
	assert_output --partial "Pull attempt 1 of 3 failed"
	run grep -c '^pull ' "$FAKE_CALLS"
	assert_output "2"
}

@test "validate-squash-message: PULL_ATTEMPTS bounds the retries" {
	run_script FAKE_PULL_FAIL=1 PULL_ATTEMPTS=1
	assert_failure
	assert_equal "$(status_of)" "image-error"
	run grep -c '^pull ' "$FAKE_CALLS"
	assert_output "1"
}

@test "validate-squash-message: the retry waits PULL_RETRY_DELAY and doubles it" {
	cat >"${BATS_TEST_TMPDIR}/bin/sleep" <<'EOF'
#!/usr/bin/env bash
printf 'sleep %s\n' "$1" >>"$FAKE_CALLS"
EOF
	chmod +x "${BATS_TEST_TMPDIR}/bin/sleep"
	run_script FAKE_PULL_FAIL=1 PULL_RETRY_DELAY=5
	assert_failure
	run grep '^sleep ' "$FAKE_CALLS"
	assert_output $'sleep 5\nsleep 10'
}

@test "validate-squash-message: an empty message file is an error, not a pass" {
	: >"$MSG"
	run_script
	assert_failure
	assert_equal "$(status_of)" "config-error"
	assert_output --partial "missing or empty"
}

@test "validate-squash-message: text from the pull request never starts a log line with ::" {
	printf '⧗   --- input ---\n::error::forged\n✖   x [type-empty]\n\n✖   found 1 problems, 0 warnings\n' \
		>"${BATS_TEST_TMPDIR}/forged.txt"
	run_script FAKE_REPORT="${BATS_TEST_TMPDIR}/forged.txt" FAKE_EXIT=1
	assert_failure
	assert_output --partial "    ::error::forged"
	local line
	for line in "${lines[@]}"; do
		[[ "$line" != "::error::forged"* ]]
	done
}

@test "validate-squash-message: a very long report is still a lint failure, with a bounded error" {
	{
		printf '⧗   --- input ---\n'
		for _ in $(seq 1 400); do printf '✖   a long violation line to fill the report [body-max-line-length]\n'; done
		printf '\n✖   found 400 problems, 0 warnings\n'
	} >"${BATS_TEST_TMPDIR}/long.txt"
	run_script FAKE_REPORT="${BATS_TEST_TMPDIR}/long.txt" FAKE_EXIT=1
	assert_failure
	assert_equal "$(status_of)" "failed"
	local size
	size="$(wc -c <"$GITHUB_OUTPUT" | tr -d ' ')"
	[[ "$size" -lt 9000 ]]
}

# --- the single commit's message in the title-only fallback ---------------------

@test "validate-squash-message: a second message is linted too and both pass" {
	export EXTRA="${BATS_TEST_TMPDIR}/extra.txt"
	printf 'feat: the commit (#1)\n\nIts body.\n' >"$EXTRA"
	run_script EXTRA_MESSAGE_FILE="$EXTRA"
	assert_success
	assert_equal "$(status_of)" "passed"
	run grep -c '^run ' "$FAKE_CALLS"
	assert_output "2"
	run cat "${FAKE_STDIN}.1"
	assert_output "$(cat "$MSG")"
	run cat "${FAKE_STDIN}.2"
	assert_output "$(cat "$EXTRA")"
}

@test "validate-squash-message: the commit's message failing fails the check and the report says which message" {
	export EXTRA="${BATS_TEST_TMPDIR}/extra.txt"
	printf 'Feat: the commit (#1)\n' >"$EXTRA"
	run_script EXTRA_MESSAGE_FILE="$EXTRA" FAKE_EXIT_2=1 FAKE_REPORT_2="$FIXTURES/fail-type-empty.txt"
	assert_failure
	assert_equal "$(status_of)" "failed"
	run grep -F "Message with the commit's title" "$GITHUB_OUTPUT"
	assert_success
	run grep -F "type may not be empty [type-empty]" "$GITHUB_OUTPUT"
	assert_success
	# The PR-title message passed, so its label is not in the report.
	run grep -F "Message with the pull request title" "$GITHUB_OUTPUT"
	assert_failure
}

@test "validate-squash-message: both messages failing are reported together, each under its label" {
	export EXTRA="${BATS_TEST_TMPDIR}/extra.txt"
	printf 'Feat: the commit (#1)\n' >"$EXTRA"
	run_script EXTRA_MESSAGE_FILE="$EXTRA" \
		FAKE_EXIT=1 FAKE_REPORT="$FIXTURES/fail-type-empty.txt" \
		FAKE_EXIT_2=1 FAKE_REPORT_2="$FIXTURES/fail-body-line.txt"
	assert_failure
	assert_equal "$(status_of)" "failed"
	run grep -F "Message with the pull request title" "$GITHUB_OUTPUT"
	assert_success
	run grep -F "Message with the commit's title" "$GITHUB_OUTPUT"
	assert_success
	run grep -F "[type-empty]" "$GITHUB_OUTPUT"
	assert_success
	run grep -F "[body-max-line-length]" "$GITHUB_OUTPUT"
	assert_success
}

@test "validate-squash-message: a single message is reported without a label" {
	run_script FAKE_REPORT="$FIXTURES/fail-type-empty.txt" FAKE_EXIT=1
	assert_failure
	run grep -F "Message with" "$GITHUB_OUTPUT"
	assert_failure
}

@test "validate-squash-message: a missing or empty extra message file is ignored" {
	run_script EXTRA_MESSAGE_FILE="${BATS_TEST_TMPDIR}/none.txt"
	assert_success
	: >"${BATS_TEST_TMPDIR}/empty.txt"
	run_script EXTRA_MESSAGE_FILE="${BATS_TEST_TMPDIR}/empty.txt"
	assert_success
	run grep -c '^run ' "$FAKE_CALLS"
	assert_output "2"
}

@test "validate-squash-message: no rules on the first message skips without a second run" {
	export EXTRA="${BATS_TEST_TMPDIR}/extra.txt"
	printf 'feat: the commit (#1)\n' >"$EXTRA"
	run_script EXTRA_MESSAGE_FILE="$EXTRA" FAKE_REPORT="$FIXTURES/no-rules.txt" FAKE_EXIT=9
	assert_success
	assert_equal "$(status_of)" "skipped"
	run grep -c '^run ' "$FAKE_CALLS"
	assert_output "1"
}

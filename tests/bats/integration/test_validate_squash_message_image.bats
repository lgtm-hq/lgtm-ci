#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: validate-squash-message.sh against the real pinned py-lintro image (#1797).
#
# The unit tests replay captured reports; these run the real commitlint in the real
# image, so they prove the verdicts themselves. They pull a large image, so they run
# only when asked:
#
#   LGTM_CI_TEST_LINTRO_IMAGE=1 bats tests/bats/integration/test_validate_squash_message_image.bats
#
# They need a reachable Docker daemon and ghcr.io; the repositories are temporary
# directories mounted read-only into the container, as in the workflow. Where Docker
# does not share the temporary directory (Docker Desktop on macOS), point
# LGTM_CI_TEST_WORKDIR at a directory under your home that it does share.

load "../../helpers/common"

SCRIPT="${PROJECT_ROOT}/scripts/ci/actions/validate-squash-message.sh"
WORKFLOW="${PROJECT_ROOT}/.github/workflows/reusable-semantic-pr-title.yml"

setup() {
	if [[ "${LGTM_CI_TEST_LINTRO_IMAGE:-}" != 1 ]]; then
		skip "set LGTM_CI_TEST_LINTRO_IMAGE=1 to run commitlint in the real image"
	fi
	command -v docker >/dev/null 2>&1 || skip "docker is not installed"
	IMAGE="$(grep -oE 'ghcr\.io/lgtm-hq/py-lintro@sha256:[0-9a-f]{64}' "$WORKFLOW" | head -1)"
	export IMAGE
	export GITHUB_OUTPUT="${BATS_TEST_TMPDIR}/github_output"
	: >"$GITHUB_OUTPUT"
	export WS="${LGTM_CI_TEST_WORKDIR:-$BATS_TEST_TMPDIR}/squash-ws-${BATS_TEST_NUMBER}"
	rm -rf "$WS"
	mkdir -p "$WS"
	printf 'probe\n' >"$WS/.mount-probe"
	# Docker Desktop shares only some host paths; an unshared one mounts empty and
	# every verdict below would be about an empty repository.
	run docker run --rm --entrypoint sh -v "$WS:/code:ro" "$IMAGE" -c 'ls -A /code'
	[[ "$output" == *.mount-probe* ]] ||
		skip "docker cannot see ${WS}; set LGTM_CI_TEST_WORKDIR to a directory it shares"
	rm -f "$WS/.mount-probe"
	export MSG="${BATS_TEST_TMPDIR}/message.txt"
}

teardown() {
	[[ -z "${WS:-}" ]] || rm -rf "$WS"
}

# check MESSAGE: run the script on MESSAGE for the repository in $WS.
check() {
	printf '%s\n' "$1" >"$MSG"
	: >"$GITHUB_OUTPUT"
	run env MESSAGE_FILE="$MSG" LINTRO_IMAGE="$IMAGE" WORKSPACE="$WS" bash "$SCRIPT"
}

status_of() {
	grep -E '^status=' "$GITHUB_OUTPUT" | tail -1 | cut -d= -f2-
}

# A body line over 100 characters.
long_line() {
	printf 'a%.0s' $(seq 1 120)
}

write_self_contained() {
	cat >"$WS/.commitlintrc.yaml" <<'EOF'
rules:
  type-enum: [2, always, [feat, fix, chore, docs]]
  type-empty: [2, never]
  subject-empty: [2, never]
EOF
}

write_with_parser_preset() {
	cat >"$WS/.commitlintrc.yaml" <<'EOF'
parserPreset:
  parserOpts:
    headerPattern: '^(\w*)(?:\((.*)\))?(!)?: (.*)$'
    headerCorrespondence: [type, scope, breaking, subject]
rules:
  type-enum: [2, always, [feat, fix, chore, docs]]
  type-empty: [2, never]
  subject-empty: [2, never]
  body-max-line-length: [2, always, 100]
EOF
}

@test "image: a '!' title fails under a self-contained config without a parserPreset (the ai-skills case)" {
	write_self_contained
	check 'chore(vendors)!: bump x (#1)'
	assert_failure
	assert_equal "$(status_of)" "failed"
	assert_output --partial "type may not be empty [type-empty]"
}

@test "image: the same '!' title passes when the config has a parserPreset that accepts it" {
	write_with_parser_preset
	check 'chore(vendors)!: bump x (#1)'
	assert_success
	assert_equal "$(status_of)" "passed"
}

@test "image: a body line over 100 characters fails body-max-line-length when the message has a body" {
	write_with_parser_preset
	check "feat: x (#1)

$(long_line)"
	assert_failure
	assert_equal "$(status_of)" "failed"
	assert_output --partial "[body-max-line-length]"
}

@test "image: the same config passes the title alone (the title-only fallback message)" {
	write_with_parser_preset
	check 'feat: x (#1)'
	assert_success
	assert_equal "$(status_of)" "passed"
}

@test "image: commitlint's own ignores apply to merge, revert and fixup messages" {
	write_with_parser_preset
	local message
	for message in 'Merge pull request #1 from a/b' 'Revert "feat: x"' 'fixup! feat: x'; do
		check "$message"
		assert_success
		assert_equal "$(status_of)" "passed"
	done
}

@test "image: no commitlint config is skipped" {
	printf 'x\n' >"$WS/README"
	check 'feat: x (#1)'
	assert_success
	assert_equal "$(status_of)" "skipped"
}

@test "image: a config that extends config-conventional gives a real verdict" {
	printf 'extends: ["@commitlint/config-conventional"]\n' >"$WS/.commitlintrc.yaml"
	check 'feat: add x (#1)'
	assert_success
	assert_equal "$(status_of)" "passed"
	check 'Feat: Bad Subject.'
	assert_failure
	assert_equal "$(status_of)" "failed"
}

@test "image: a parserPreset named by package does not resolve and is a load error, not a verdict" {
	cat >"$WS/.commitlintrc.yaml" <<'EOF'
parserPreset: conventional-changelog-conventionalcommits
rules:
  type-empty: [2, never]
EOF
	check 'feat: x (#1)'
	assert_failure
	assert_equal "$(status_of)" "config-error"
	assert_output --partial "::error title=commitlint config failed to load"
}

@test "image: a config with an unknown rule is a load error" {
	printf 'rules:\n  no-such-rule: [2, always]\n' >"$WS/.commitlintrc.yaml"
	check 'feat: x (#1)'
	assert_failure
	assert_equal "$(status_of)" "config-error"
}

@test "image: a config without rules exits 9 and is skipped, even when the message says 'Please add rules'" {
	printf 'rules: {}\n' >"$WS/.commitlintrc.yaml"
	check 'feat: x (#1)'
	assert_success
	assert_equal "$(status_of)" "skipped"
	check 'feat: Please add rules (#1)'
	assert_success
	assert_equal "$(status_of)" "skipped"
}

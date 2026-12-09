#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Tests for scripts/ci/release/record-prepared-tree.sh (#910, fix
# round 1, Sol 2 and Sol should-fix 1): the tree of the prepared changes is
# built from objects without filters or hooks, and the real index and work
# tree are left untouched.

load "../../../helpers/common"
load "../../../helpers/github_env"
load "../../../helpers/release_state"

SCRIPT="${PROJECT_ROOT}/scripts/ci/release/record-prepared-tree.sh"

setup() {
	setup_temp_dir
	setup_github_env
	rs_setup_world
	MARK="${BATS_TEST_TMPDIR}/probe-marker"
}

teardown() {
	teardown_github_env
	teardown_temp_dir
}

run_record() {
	run bash -c 'cd "$RS_WORK" && "$0" 2>&1' "$SCRIPT"
}

# The tree `git add -A` would commit, computed in a throwaway copy.
expected_tree() {
	rm -rf "${BATS_TEST_TMPDIR}/copy"
	cp -R "$RS_WORK" "${BATS_TEST_TMPDIR}/copy"
	rm -rf "${BATS_TEST_TMPDIR}/copy/.lgtm-ci-tooling"
	git -C "${BATS_TEST_TMPDIR}/copy" -c core.hooksPath=/dev/null add -A
	git -C "${BATS_TEST_TMPDIR}/copy" write-tree
}

@test "matches the tree git add -A would commit: change, new file, deletion, exec bit, symlink, ignored file" {
	echo "release 1.1.0" >"${RS_WORK}/CHANGELOG.md"
	echo "changed" >"${RS_WORK}/file.txt"
	printf '#!/bin/sh\n' >"${RS_WORK}/run.sh"
	chmod +x "${RS_WORK}/run.sh"
	ln -s file.txt "${RS_WORK}/link"
	echo "ignored.log" >"${RS_WORK}/.gitignore"
	echo "noise" >"${RS_WORK}/ignored.log"
	mkdir -p "${RS_WORK}/.lgtm-ci-tooling" && echo tool >"${RS_WORK}/.lgtm-ci-tooling/x"
	local want
	want="$(expected_tree)"
	run_record
	assert_success
	assert_line "tree=${want}"
	assert_equal "$(get_github_output tree)" "$want"
}

@test "a deleted tracked file is left out" {
	rm "${RS_WORK}/file.txt"
	local want
	want="$(expected_tree)"
	run_record
	assert_success
	assert_line "tree=${want}"
}

@test "Sol should-fix 1: the real index and the work tree are byte-identical afterwards" {
	echo "release 1.1.0" >"${RS_WORK}/CHANGELOG.md"
	echo "staged" >"${RS_WORK}/file.txt"
	git -C "$RS_WORK" add file.txt
	echo "unstaged on top" >"${RS_WORK}/file.txt"
	local index_before status_before
	index_before="$(shasum "${RS_WORK}/.git/index")"
	status_before="$(git -C "$RS_WORK" status --porcelain=v2)"
	run_record
	assert_success
	assert_equal "$(shasum "${RS_WORK}/.git/index")" "$index_before"
	assert_equal "$(git -C "$RS_WORK" status --porcelain=v2)" "$status_before"
	assert_equal "$(cat "${RS_WORK}/file.txt")" "unstaged on top"
}

@test "Sol 2 probe: a configured clean filter selected by .gitattributes never runs" {
	git -C "$RS_WORK" config filter.probe.clean "sh -c 'env >\"${MARK}\"; cat'"
	git -C "$RS_WORK" config filter.probe.process "sh -c 'env >\"${MARK}\"'"
	echo "* filter=probe" >"${RS_WORK}/.gitattributes"
	echo "release 1.1.0" >"${RS_WORK}/CHANGELOG.md"
	GH_TOKEN=synthetic-token run_record
	# Fix round 2 (Sol D): git's own conversions are applied, so a configured
	# filter driver is refused before git add can start it.
	assert_failure
	assert_output --partial "::error title=git filter configured::"
	assert_file_not_exists "$MARK"
}

@test "fix round 2: a filter attribute without a configured driver is a no-op, not a program" {
	echo "* filter=probe" >"${RS_WORK}/.gitattributes"
	echo "release 1.1.0" >"${RS_WORK}/CHANGELOG.md"
	run_record
	assert_success
	assert_file_not_exists "$MARK"
}

@test "Sol 2 probe: hooks never run" {
	for hook in reference-transaction post-index-change pre-commit; do
		printf '#!/usr/bin/env bash\nenv >"%s"\n' "$MARK" >"${RS_WORK}/.git/hooks/${hook}"
		chmod +x "${RS_WORK}/.git/hooks/${hook}"
	done
	echo "x" >"${RS_WORK}/CHANGELOG.md"
	run_record
	assert_success
	assert_file_not_exists "$MARK"
}

@test "credential probe: no git call sees a token variable" {
	mkdir -p "${BATS_TEST_TMPDIR}/spy"
	cat >"${BATS_TEST_TMPDIR}/spy/git" <<'SPY'
#!/usr/bin/env bash
printf '%s|%s\n' "${GH_TOKEN:-}" "$*" >>"$BATS_TEST_TMPDIR/git-calls.log"
exec "$REAL_GIT" "$@"
SPY
	chmod +x "${BATS_TEST_TMPDIR}/spy/git"
	echo "x" >"${RS_WORK}/CHANGELOG.md"
	run env REAL_GIT="$(command -v git)" PATH="${BATS_TEST_TMPDIR}/spy:$PATH" GH_TOKEN=synthetic \
		bash -c 'cd "$RS_WORK" && "$0" 2>&1' "$SCRIPT"
	assert_success
	run grep -c '^synthetic' "${BATS_TEST_TMPDIR}/git-calls.log"
	assert_output "0"
}

@test "fix round 2 (Sol D): built-in text/eol conversion is applied (eol=crlf, working tree CRLF)" {
	rs_land_crlf_attributes
	run od -c "${RS_WORK}/file.txt"
	assert_output --partial '\r'
	local want
	want="$(git -C "$RS_WORK" rev-parse 'HEAD^{tree}')"
	run_record
	assert_success
	assert_line "tree=${want}"
}

@test "final fixes (Opus H1): GIT_CONFIG pointing at another file cannot hide a filter from the refusal" {
	git -C "$RS_WORK" config filter.probe.clean "sh -c 'env >\"${MARK}\"; cat'"
	echo "* filter=probe" >"${RS_WORK}/.gitattributes"
	echo "release 1.1.0" >"${RS_WORK}/CHANGELOG.md"
	: >"${BATS_TEST_TMPDIR}/empty.cfg"
	GIT_CONFIG="${BATS_TEST_TMPDIR}/empty.cfg" run_record
	assert_failure
	assert_output --partial "::error title=git filter configured::"
	assert_file_not_exists "$MARK"
}

# The tree recorded must equal HEAD plus the prepared change, with the tooling
# directory left out, whatever the caller's .gitignore says about it.
assert_tooling_left_out() {
	local want tree
	want="$(expected_tree)"
	run_record
	assert_success
	assert_line "tree=${want}"
	tree="$(get_github_output tree)"
	assert_equal "$tree" "$want"
	run git -C "$RS_WORK" ls-tree -r --name-only "$tree"
	assert_success
	refute_output --partial ".lgtm-ci-tooling"
	assert_output --partial "CHANGELOG.md"
}

# A git that fails every call whose arguments include <subcommand>.
# Usage: spy_failing_git <subcommand>
spy_failing_git() {
	mkdir -p "${BATS_TEST_TMPDIR}/spy"
	cat >"${BATS_TEST_TMPDIR}/spy/git" <<'SPY'
#!/usr/bin/env bash
for arg in "$@"; do
	if [[ "$arg" == "$FAIL_SUBCOMMAND" ]]; then
		echo "fatal: simulated ${FAIL_SUBCOMMAND} failure" >&2
		exit 128
	fi
done
exec "$REAL_GIT" "$@"
SPY
	chmod +x "${BATS_TEST_TMPDIR}/spy/git"
	run env REAL_GIT="$(command -v git)" FAIL_SUBCOMMAND="$1" PATH="${BATS_TEST_TMPDIR}/spy:$PATH" \
		bash -c 'cd "$RS_WORK" && "$0" 2>&1' "$SCRIPT"
}

@test "tooling directory gitignored by the caller: the tree is recorded and omits it" {
	printf '/.lgtm-ci-tooling/\n' >"${RS_WORK}/.gitignore"
	echo "release 1.1.0" >"${RS_WORK}/CHANGELOG.md"
	mkdir -p "${RS_WORK}/.lgtm-ci-tooling/scripts" && echo tool >"${RS_WORK}/.lgtm-ci-tooling/scripts/x"
	assert_tooling_left_out
	refute_output --partial "ignored by one of your .gitignore files"
}

@test "tooling directory gitignored by a bare name, a slash or a glob: the tree is recorded and omits it" {
	local pattern
	for pattern in ".lgtm-ci-tooling" ".lgtm-ci-tooling/" ".lgtm-*"; do
		: >"$GITHUB_OUTPUT"
		printf '%s\n' "$pattern" >"${RS_WORK}/.gitignore"
		echo "release 1.1.0" >"${RS_WORK}/CHANGELOG.md"
		mkdir -p "${RS_WORK}/.lgtm-ci-tooling" && echo tool >"${RS_WORK}/.lgtm-ci-tooling/x"
		assert_tooling_left_out
	done
}

@test "tooling directory not gitignored: the tree is recorded and omits it" {
	echo "release 1.1.0" >"${RS_WORK}/CHANGELOG.md"
	mkdir -p "${RS_WORK}/.lgtm-ci-tooling/scripts" && echo tool >"${RS_WORK}/.lgtm-ci-tooling/scripts/x"
	assert_tooling_left_out
}

@test "a .gitignore negation cannot let the tooling directory back into the tree" {
	printf '*\n!*/\n!CHANGELOG.md\n!/.lgtm-ci-tooling/**\n' >"${RS_WORK}/.gitignore"
	echo "release 1.1.0" >"${RS_WORK}/CHANGELOG.md"
	mkdir -p "${RS_WORK}/.lgtm-ci-tooling" && echo tool >"${RS_WORK}/.lgtm-ci-tooling/x"
	run_record
	assert_success
	run git -C "$RS_WORK" ls-tree -r --name-only "$(get_github_output tree)"
	refute_output --partial ".lgtm-ci-tooling"
}

@test "no tooling directory at all: the tree is recorded" {
	echo "release 1.1.0" >"${RS_WORK}/CHANGELOG.md"
	local want
	want="$(expected_tree)"
	run_record
	assert_success
	assert_line "tree=${want}"
}

@test "a genuine staging failure still fails, with the staging reason" {
	printf '/.lgtm-ci-tooling/\n' >"${RS_WORK}/.gitignore"
	echo "x" >"${RS_WORK}/CHANGELOG.md"
	mkdir -p "${RS_WORK}/.lgtm-ci-tooling" && echo tool >"${RS_WORK}/.lgtm-ci-tooling/x"
	spy_failing_git add
	assert_failure
	assert_output --partial "simulated add failure"
	assert_output --partial "could not stage the prepared files in the temporary index"
	assert_equal "$(get_github_output tree)" ""
}

@test "a failure dropping the tooling directory from the temporary index is reported" {
	echo "x" >"${RS_WORK}/CHANGELOG.md"
	spy_failing_git rm
	assert_failure
	assert_output --partial "could not drop the tooling directory from the temporary index"
	assert_equal "$(get_github_output tree)" ""
}

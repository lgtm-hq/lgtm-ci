#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Unit tests for scripts/ci/release/check-version-update-diff-scope.sh

load "../../../helpers/common"
load "../../../helpers/mocks"

SCRIPT="${PROJECT_ROOT}/scripts/ci/release/check-version-update-diff-scope.sh"

setup() {
	setup_temp_dir
	setup_mock_git_repo
	(
		cd "$MOCK_GIT_REPO" || exit 1
		mkdir -p .github/workflows src
		echo "name: ci" >.github/workflows/ci.yml
		echo "1.0.0" >src/version.txt
		git add -A
		git commit -q -m "chore: seed"
	)
}

teardown() {
	teardown_temp_dir
}

# Produce a diff of the given edit (a shell snippet run inside the repo).
diff_of() {
	local snippet="$1"
	local out="${BATS_TEST_TMPDIR}/change.diff"
	(
		cd "$MOCK_GIT_REPO" || exit 1
		eval "$snippet"
		git add -A
		git diff --cached --binary >"$out"
		git reset -q --hard
		git clean -qfd
	)
	printf '%s\n' "$out"
}

@test "check-version-update-diff-scope: fails without DIFF_PATH" {
	run env -u DIFF_PATH bash "$SCRIPT"
	assert_failure
	assert_output --partial "DIFF_PATH is required"
}

@test "check-version-update-diff-scope: fails when the diff file is missing" {
	run env DIFF_PATH="${BATS_TEST_TMPDIR}/nope.diff" bash "$SCRIPT"
	assert_failure
	assert_output --partial "diff not found"
}

@test "check-version-update-diff-scope: accepts an empty diff" {
	: >"${BATS_TEST_TMPDIR}/empty.diff"
	run env DIFF_PATH="${BATS_TEST_TMPDIR}/empty.diff" bash "$SCRIPT"
	assert_success
	assert_output --partial "empty"
}

@test "check-version-update-diff-scope: accepts edits, new files and renames inside the repo" {
	local diff
	diff="$(diff_of 'echo 2.0.0 >src/version.txt; echo new >src/extra.txt; git mv README.md docs.md')"
	run env DIFF_PATH="$diff" bash "$SCRIPT"
	assert_success
	assert_output --partial "in scope (4 path(s))"
}

@test "check-version-update-diff-scope: rejects edits under .github/workflows" {
	local diff
	diff="$(diff_of 'echo 2.0.0 >src/version.txt; echo tampered >.github/workflows/ci.yml')"
	run env DIFF_PATH="$diff" bash "$SCRIPT"
	assert_failure
	assert_output --partial "::error title=version-update-script out of scope::.github/workflows/ci.yml"
	assert_output --partial "refusing to apply"
}

@test "check-version-update-diff-scope: rejects a new file under .github/workflows" {
	local diff
	diff="$(diff_of 'echo x >.github/workflows/new.yml')"
	run env DIFF_PATH="$diff" bash "$SCRIPT"
	assert_failure
	assert_output --partial ".github/workflows/new.yml"
}

@test "check-version-update-diff-scope: rejects a rename out of .github/workflows" {
	local diff
	diff="$(diff_of 'git mv .github/workflows/ci.yml src/ci.yml')"
	run env DIFF_PATH="$diff" bash "$SCRIPT"
	assert_failure
	assert_output --partial ".github/workflows/ci.yml"
}

@test "check-version-update-diff-scope: decodes a C-quoted rename source before checking it" {
	local diff
	diff="$(diff_of 'git mv .github/workflows/ci.yml src/ci.yml')"
	# A workflow name with a non-ASCII byte is C-quoted by git; the decoded
	# path still starts with .github/ and must be rejected.
	sed 's#^rename from .github/workflows/ci.yml$#rename from ".github/workflows/ci\\303\\251.yml"#' "$diff" \
		>"${BATS_TEST_TMPDIR}/quoted.diff"
	run grep -c '^rename from "' "${BATS_TEST_TMPDIR}/quoted.diff"
	assert_output "1"
	run env DIFF_PATH="${BATS_TEST_TMPDIR}/quoted.diff" bash "$SCRIPT"
	assert_failure
	assert_output --partial ".github/workflows/cié.yml"
}

@test "check-version-update-diff-scope: a C-quoted in-scope rename source is accepted" {
	local diff
	diff="$(diff_of 'git mv README.md docs.md')"
	# Tab, quote, backslash and octal escapes all decode to ordinary bytes.
	sed 's#^rename from README.md$#rename from "src/re\\tad\\"me\\\\\\303\\251.md"#' "$diff" \
		>"${BATS_TEST_TMPDIR}/quoted-ok.diff"
	run grep -c '^rename from "' "${BATS_TEST_TMPDIR}/quoted-ok.diff"
	assert_output "1"
	run env DIFF_PATH="${BATS_TEST_TMPDIR}/quoted-ok.diff" bash "$SCRIPT"
	assert_success
	assert_output --partial "in scope (2 path(s))"
}

@test "check-version-update-diff-scope: an unknown escape in a quoted source is rejected" {
	local diff
	diff="$(diff_of 'git mv README.md docs.md')"
	sed 's#^rename from README.md$#rename from "src/bad\\qname.md"#' "$diff" >"${BATS_TEST_TMPDIR}/quoted-bad.diff"
	run env DIFF_PATH="${BATS_TEST_TMPDIR}/quoted-bad.diff" bash "$SCRIPT"
	assert_failure
	assert_output --partial "unknown escape"
}

@test "check-version-update-diff-scope: rejects case variants of protected paths" {
	local diff
	diff="$(diff_of 'echo 2.0.0 >src/version.txt')"
	sed 's#src/version.txt#.GitHub/Workflows/evil.yml#g' "$diff" >"${BATS_TEST_TMPDIR}/case1.diff"
	run env DIFF_PATH="${BATS_TEST_TMPDIR}/case1.diff" bash "$SCRIPT"
	assert_failure
	assert_output --partial ".GitHub/Workflows/evil.yml"
	sed 's#src/version.txt#.LGTM-CI-TOOLING/scripts/ci/release/x.sh#g' "$diff" >"${BATS_TEST_TMPDIR}/case2.diff"
	run env DIFF_PATH="${BATS_TEST_TMPDIR}/case2.diff" bash "$SCRIPT"
	assert_failure
	assert_output --partial "tooling checkout"
}

@test "check-version-update-diff-scope: rejects composite actions and CODEOWNERS under .github" {
	local diff
	diff="$(diff_of 'mkdir -p .github/actions/a; echo x >.github/actions/a/action.yml; echo "* @me" >.github/CODEOWNERS')"
	run env DIFF_PATH="$diff" bash "$SCRIPT"
	assert_failure
	assert_output --partial ".github/actions/a/action.yml"
	assert_output --partial ".github/CODEOWNERS"
}

@test "check-version-update-diff-scope: rejects symlinks" {
	local diff
	diff="$(diff_of 'ln -s /etc/passwd src/link')"
	run grep -c "120000" "$diff"
	assert_output "1"
	run env DIFF_PATH="$diff" bash "$SCRIPT"
	assert_failure
	assert_output --partial "symlinks and gitlinks are not allowed"
}

@test "check-version-update-diff-scope: rejects the tooling checkout" {
	local diff
	diff="$(diff_of 'echo 2.0.0 >src/version.txt')"
	sed 's#src/version.txt#.lgtm-ci-tooling/scripts/ci/release/x.sh#g' "$diff" >"${BATS_TEST_TMPDIR}/tooling.diff"
	run env DIFF_PATH="${BATS_TEST_TMPDIR}/tooling.diff" bash "$SCRIPT"
	assert_failure
	assert_output --partial "lgtm-ci tooling checkout is not caller content"
}

@test "check-version-update-diff-scope: rejects paths escaping the repository" {
	local diff
	diff="$(diff_of 'echo 2.0.0 >src/version.txt')"
	sed 's#src/version.txt#../escape.txt#g' "$diff" >"${BATS_TEST_TMPDIR}/escape.diff"
	run env DIFF_PATH="${BATS_TEST_TMPDIR}/escape.diff" bash "$SCRIPT"
	assert_failure
	assert_output --partial "escapes the repository"
}

@test "check-version-update-diff-scope: rejects git metadata" {
	local diff
	diff="$(diff_of 'echo 2.0.0 >src/version.txt')"
	sed 's#src/version.txt#.git/hooks/pre-commit#g' "$diff" >"${BATS_TEST_TMPDIR}/git.diff"
	run env DIFF_PATH="${BATS_TEST_TMPDIR}/git.diff" bash "$SCRIPT"
	assert_failure
	assert_output --partial "git metadata"
}

@test "check-version-update-diff-scope: rejects content git cannot parse" {
	echo "not a patch" >"${BATS_TEST_TMPDIR}/garbage.diff"
	run env DIFF_PATH="${BATS_TEST_TMPDIR}/garbage.diff" bash "$SCRIPT"
	assert_failure
	assert_output --partial "could not parse"
}

# --- #1753: caller-declared path list and caps ---------------------------------

# A path list is enforced only together with both caps (fix round 1): the
# workflow always passes them with a list.
CAPS="HOOK_MAX_DIFF_BYTES=4194304 HOOK_MAX_DIFF_FILES=50"

@test "check-version-update-diff-scope: without the #1753 inputs the output is unchanged (golden)" {
	local diff
	diff="$(diff_of 'echo 2.0.0 >src/version.txt; echo new >src/extra.txt')"
	run env -u HOOK_ALLOWED_PATHS -u HOOK_MAX_DIFF_BYTES -u HOOK_MAX_DIFF_FILES \
		DIFF_PATH="$diff" bash "$SCRIPT"
	assert_success
	# The exact bytes main prints, colour codes included. Written as escapes: a
	# file holding raw escape bytes makes a pull request's diff unreadable to tools.
	assert_output "$(printf '\033[0;34m[INFO]\033[0m version-update diff in scope (2 path(s))')"
}

@test "check-version-update-diff-scope: accepts a diff inside the path list" {
	local diff
	diff="$(diff_of 'echo 2.0.0 >src/version.txt; echo new >src/extra.txt')"
	run env DIFF_PATH="$diff" $CAPS HOOK_ALLOWED_PATHS=$'src/version.txt\nsrc/extra.txt\nREADME.md\n' \
		HOOK_MAX_DIFF_BYTES=4194304 HOOK_MAX_DIFF_FILES=50 bash "$SCRIPT"
	assert_success
	assert_output --partial "in scope (2 path(s))"
}

@test "check-version-update-diff-scope: refuses one path outside the path list" {
	local diff
	diff="$(diff_of 'echo 2.0.0 >src/version.txt; echo new >src/extra.txt')"
	run env DIFF_PATH="$diff" $CAPS HOOK_ALLOWED_PATHS="src/version.txt" bash "$SCRIPT"
	assert_failure
	assert_output --partial "::error title=version-update-script out of scope::src/extra.txt - not in hook-allowed-paths"
	assert_output --partial "refusing to apply"
}

@test "check-version-update-diff-scope: the path list is exact (no prefix, case-sensitive)" {
	local diff
	diff="$(diff_of 'echo 2.0.0 >src/version.txt')"
	run env DIFF_PATH="$diff" $CAPS HOOK_ALLOWED_PATHS="src" bash "$SCRIPT"
	assert_failure
	assert_output --partial "src/version.txt - not in hook-allowed-paths"
	run env DIFF_PATH="$diff" $CAPS HOOK_ALLOWED_PATHS="SRC/version.txt" bash "$SCRIPT"
	assert_failure
}

@test "check-version-update-diff-scope: a rename into the list needs its source listed" {
	local diff
	diff="$(diff_of 'git mv README.md src/readme.md')"
	run env DIFF_PATH="$diff" $CAPS HOOK_ALLOWED_PATHS="src/readme.md" bash "$SCRIPT"
	assert_failure
	assert_output --partial "README.md - not in hook-allowed-paths"
	run env DIFF_PATH="$diff" $CAPS HOOK_ALLOWED_PATHS=$'src/readme.md\nREADME.md' bash "$SCRIPT"
	assert_success
}

@test "check-version-update-diff-scope: a rename out of the list is refused" {
	local diff
	diff="$(diff_of 'git mv src/version.txt elsewhere.txt')"
	run env DIFF_PATH="$diff" $CAPS HOOK_ALLOWED_PATHS="src/version.txt" bash "$SCRIPT"
	assert_failure
	assert_output --partial "elsewhere.txt - not in hook-allowed-paths"
}

@test "check-version-update-diff-scope: a deleted file must be on the list" {
	local diff
	diff="$(diff_of 'git rm -q src/version.txt')"
	run env DIFF_PATH="$diff" $CAPS HOOK_ALLOWED_PATHS="README.md" bash "$SCRIPT"
	assert_failure
	assert_output --partial "src/version.txt - not in hook-allowed-paths"
	run env DIFF_PATH="$diff" $CAPS HOOK_ALLOWED_PATHS="src/version.txt" bash "$SCRIPT"
	assert_success
}

@test "check-version-update-diff-scope: the existing scope rules still apply to a listed path" {
	local diff
	diff="$(diff_of 'echo tampered >.github/workflows/ci.yml')"
	run env DIFF_PATH="$diff" $CAPS HOOK_ALLOWED_PATHS=".github/workflows/ci.yml" bash "$SCRIPT"
	assert_failure
	assert_output --partial ".github/ is out of scope"
}

@test "check-version-update-diff-scope: refuses a diff over the byte cap before parsing it" {
	local diff size
	diff="$(diff_of 'echo 2.0.0 >src/version.txt')"
	size="$(wc -c <"$diff" | tr -d ' ')"
	run env DIFF_PATH="$diff" HOOK_MAX_DIFF_BYTES="$((size - 1))" bash "$SCRIPT"
	assert_failure
	assert_output --partial "::error title=version-update diff too large::"
	run env DIFF_PATH="$diff" HOOK_MAX_DIFF_BYTES="$size" bash "$SCRIPT"
	assert_success
}

@test "check-version-update-diff-scope: refuses a diff over the file cap" {
	local diff
	diff="$(diff_of 'echo 2.0.0 >src/version.txt; echo a >a.txt; echo b >b.txt')"
	run env DIFF_PATH="$diff" HOOK_MAX_DIFF_FILES=2 bash "$SCRIPT"
	assert_failure
	assert_output --partial "::error title=version-update diff too large::3 files"
	run env DIFF_PATH="$diff" HOOK_MAX_DIFF_FILES=3 bash "$SCRIPT"
	assert_success
}

@test "check-version-update-diff-scope: a rename counts both of its paths against the file cap" {
	local diff
	diff="$(diff_of 'git mv README.md docs.md')"
	run env DIFF_PATH="$diff" HOOK_MAX_DIFF_FILES=1 bash "$SCRIPT"
	assert_failure
	assert_output --partial "2 files"
}

@test "check-version-update-diff-scope: an unreadable cap fails closed" {
	local diff value
	diff="$(diff_of 'echo 2.0.0 >src/version.txt')"
	for value in " " abc 0 -1 1.5 16777217; do
		run env DIFF_PATH="$diff" HOOK_MAX_DIFF_BYTES="$value" bash "$SCRIPT"
		assert_failure
		assert_output --partial "::error title=hook-max-diff-bytes unreadable::"
	done
	for value in " " abc 0 501; do
		run env DIFF_PATH="$diff" HOOK_MAX_DIFF_FILES="$value" bash "$SCRIPT"
		assert_failure
		assert_output --partial "::error title=hook-max-diff-files unreadable::"
	done
}

@test "check-version-update-diff-scope: an empty diff passes the path list and caps" {
	: >"${BATS_TEST_TMPDIR}/empty.diff"
	run env DIFF_PATH="${BATS_TEST_TMPDIR}/empty.diff" HOOK_ALLOWED_PATHS="x" \
		HOOK_MAX_DIFF_BYTES=1 HOOK_MAX_DIFF_FILES=1 bash "$SCRIPT"
	assert_success
}

# --- fix round 1 ---------------------------------------------------------------

@test "check-version-update-diff-scope: a supplied list of blank lines fails closed (Sol 1 / Opus M1)" {
	local diff
	diff="$(diff_of 'echo 2.0.0 >src/version.txt')"
	run env DIFF_PATH="$diff" $CAPS HOOK_ALLOWED_PATHS=$'\n' bash "$SCRIPT"
	assert_failure
	assert_output --partial "::error title=hook-allowed-paths unreadable::"
	run env DIFF_PATH="$diff" $CAPS HOOK_ALLOWED_PATHS=$'\n\n' bash "$SCRIPT"
	assert_failure
	assert_output --partial "::error title=hook-allowed-paths unreadable::"
}

@test "check-version-update-diff-scope: a path list without both caps fails closed" {
	local diff
	diff="$(diff_of 'echo 2.0.0 >src/version.txt')"
	run env DIFF_PATH="$diff" HOOK_ALLOWED_PATHS=src/version.txt bash "$SCRIPT"
	assert_failure
	assert_output --partial "::error title=hook caps unreadable::"
	run env DIFF_PATH="$diff" HOOK_MAX_DIFF_BYTES=4194304 HOOK_ALLOWED_PATHS=src/version.txt bash "$SCRIPT"
	assert_failure
	assert_output --partial "::error title=hook caps unreadable::"
}

@test "check-version-update-diff-scope: empty caps mean no cap, as before #1753 (Sol 3 / Opus M2)" {
	local diff
	diff="$(diff_of 'for i in $(seq 1 51); do echo "$i" >"f$i.txt"; done')"
	run env DIFF_PATH="$diff" HOOK_MAX_DIFF_BYTES="" HOOK_MAX_DIFF_FILES="" HOOK_ALLOWED_PATHS="" bash "$SCRIPT"
	assert_success
	assert_output --partial "in scope (51 path(s))"
}

@test "check-version-update-diff-scope: with a list, a path with a control byte is refused (Sol 2)" {
	local diff
	diff="$(diff_of 'echo x >"$(printf "a\tb.txt")"')"
	run env DIFF_PATH="$diff" $CAPS HOOK_ALLOWED_PATHS="a" bash "$SCRIPT"
	assert_failure
	assert_output --partial "control character"
}

@test "check-version-update-diff-scope: with caps, a binary patch is refused before parsing (Sol 5 / Opus S1)" {
	local diff
	# 50 MB of zeros: a git binary patch of a few hundred KB.
	diff="$(diff_of 'head -c 50000000 /dev/zero >zeros.bin')"
	run grep -c '^GIT binary patch$' "$diff"
	assert_output "1"
	[[ "$(wc -c <"$diff")" -lt 4194304 ]]
	run env DIFF_PATH="$diff" $CAPS HOOK_ALLOWED_PATHS=zeros.bin bash "$SCRIPT"
	assert_failure
	assert_output --partial "::error title=version-update diff refused::"
	assert_output --partial "binary"
	run env DIFF_PATH="$diff" $CAPS bash "$SCRIPT"
	assert_failure
	assert_output --partial "binary"
}

@test "check-version-update-diff-scope: without caps a binary patch keeps the old path" {
	local diff
	diff="$(diff_of 'printf "\000\001\002" >small.bin')"
	run grep -c '^GIT binary patch$' "$diff"
	assert_output "1"
	run env DIFF_PATH="$diff" bash "$SCRIPT"
	assert_success
}

@test "check-version-update-diff-scope: with caps, a binary marker without data is refused" {
	local diff
	diff="$(diff_of 'printf "\000\001\002" >small.bin')"
	(cd "$MOCK_GIT_REPO" && printf "\000\001\002" >small.bin && git add -A && git diff --cached >"${BATS_TEST_TMPDIR}/nobin.diff" && git reset -q --hard && git clean -qfd)
	run grep -c '^Binary files ' "${BATS_TEST_TMPDIR}/nobin.diff"
	assert_output "1"
	run env DIFF_PATH="${BATS_TEST_TMPDIR}/nobin.diff" $CAPS bash "$SCRIPT"
	assert_failure
	assert_output --partial "binary"
}

@test "check-version-update-diff-scope: a long single-line text change is accepted under the caps" {
	local diff
	# Minified bundles and source maps are text with very long lines.
	diff="$(diff_of 'head -c 1500000 /dev/zero | tr "\0" "a" >bundle.min.js')"
	run grep -c '^GIT binary patch$' "$diff"
	assert_output "0"
	run env DIFF_PATH="$diff" $CAPS HOOK_ALLOWED_PATHS=bundle.min.js bash "$SCRIPT"
	assert_success
}

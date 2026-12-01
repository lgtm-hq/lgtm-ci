#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Unit tests for scripts/ci/release/apply-version-update-changes.sh

load "../../../helpers/common"
load "../../../helpers/mocks"

SCRIPT="${PROJECT_ROOT}/scripts/ci/release/apply-version-update-changes.sh"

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

run_apply() {
	local diff="$1"
	run bash -c "cd '$MOCK_GIT_REPO' && DIFF_PATH='$diff' bash '$SCRIPT' 2>&1"
}

@test "apply-version-update-changes: fails without DIFF_PATH" {
	run env -u DIFF_PATH bash "$SCRIPT"
	assert_failure
	assert_output --partial "DIFF_PATH is required"
}

@test "apply-version-update-changes: fails when the artifact is missing" {
	run_apply "${BATS_TEST_TMPDIR}/missing.diff"
	assert_failure
	assert_output --partial "version-update diff not found"
}

@test "apply-version-update-changes: empty diff is a no-op" {
	: >"${BATS_TEST_TMPDIR}/empty.diff"
	run_apply "${BATS_TEST_TMPDIR}/empty.diff"
	assert_success
	assert_output --partial "nothing to apply"
	run git -C "$MOCK_GIT_REPO" status --porcelain
	assert_output ""
}

@test "apply-version-update-changes: applies an in-scope diff to the working tree" {
	local diff
	diff="$(diff_of 'echo 2.0.0 >src/version.txt; echo new >src/extra.txt')"
	run_apply "$diff"
	assert_success
	assert_output --partial "Applied version-update-script changes"
	run cat "$MOCK_GIT_REPO/src/version.txt"
	assert_output "2.0.0"
	assert_file_exists "$MOCK_GIT_REPO/src/extra.txt"
	# New files are registered (intent-to-add), not left untracked, so the
	# version-file change gate counts them.
	run git -C "$MOCK_GIT_REPO" status --porcelain -- src/extra.txt
	assert_output " A src/extra.txt"
}

@test "apply-version-update-changes: refuses a diff built for another version" {
	local diff
	diff="$(diff_of 'echo 2.0.0 >src/version.txt')"
	run bash -c "cd '$MOCK_GIT_REPO' && DIFF_PATH='$diff' NEXT_VERSION=2.1.0 EXPECTED_NEXT_VERSION=2.0.0 bash '$SCRIPT' 2>&1"
	assert_failure
	assert_output --partial "version drift"
	run cat "$MOCK_GIT_REPO/src/version.txt"
	assert_output "1.0.0"
}

@test "apply-version-update-changes: applies when the versions agree" {
	local diff
	diff="$(diff_of 'echo 2.0.0 >src/version.txt')"
	run bash -c "cd '$MOCK_GIT_REPO' && DIFF_PATH='$diff' NEXT_VERSION=2.0.0 EXPECTED_NEXT_VERSION=2.0.0 bash '$SCRIPT' 2>&1"
	assert_success
}

@test "apply-version-update-changes: refuses a diff touching .github/workflows before applying" {
	local diff
	diff="$(diff_of 'echo 2.0.0 >src/version.txt; echo tampered >.github/workflows/ci.yml')"
	run_apply "$diff"
	assert_failure
	assert_output --partial ".github/workflows/ci.yml"
	# Nothing was applied, not even the in-scope part.
	run cat "$MOCK_GIT_REPO/src/version.txt"
	assert_output "1.0.0"
	run git -C "$MOCK_GIT_REPO" status --porcelain
	assert_output ""
}

@test "apply-version-update-changes: refuses a diff that does not apply cleanly" {
	local diff
	diff="$(diff_of 'echo 2.0.0 >src/version.txt')"
	echo "9.9.9" >"$MOCK_GIT_REPO/src/version.txt"
	run_apply "$diff"
	assert_failure
	assert_output --partial "does not apply cleanly"
}

# =============================================================================
# #910 final fixes (Opus F1): only a hook diff built in this run attempt
# =============================================================================

@test "final fixes (Opus F1): a diff left by an earlier attempt is refused when the hook did not run in this attempt" {
	local diff
	diff="$(diff_of 'echo 1.1.0 >src/version.txt')"
	run bash -c "cd '$MOCK_GIT_REPO' && DIFF_PATH='$diff' HOOK_RESULT=skipped bash '$SCRIPT' 2>&1"
	assert_failure
	assert_output --partial "::error title=hook not run in this attempt::"
	run cat "${MOCK_GIT_REPO}/src/version.txt"
	assert_output "1.0.0"
}

@test "final fixes (Opus F1): a diff from a hook that succeeded in this attempt is applied" {
	local diff
	diff="$(diff_of 'echo 1.1.0 >src/version.txt')"
	run bash -c "cd '$MOCK_GIT_REPO' && DIFF_PATH='$diff' HOOK_RESULT=success bash '$SCRIPT' 2>&1"
	assert_success
	run cat "${MOCK_GIT_REPO}/src/version.txt"
	assert_output "1.1.0"
}

@test "apply-version-update-changes: refuses a path outside hook-allowed-paths before applying (#1753)" {
	local diff
	diff="$(diff_of 'echo 2.0.0 >src/version.txt; echo x >src/other.txt')"
	run bash -c "cd '$MOCK_GIT_REPO' && HOOK_ALLOWED_PATHS='src/version.txt' HOOK_MAX_DIFF_BYTES=4194304 HOOK_MAX_DIFF_FILES=50 DIFF_PATH='$diff' bash '$SCRIPT' 2>&1"
	assert_failure
	assert_output --partial "src/other.txt - not in hook-allowed-paths"
	# Nothing reached the working tree.
	run cat "${MOCK_GIT_REPO}/src/version.txt"
	assert_output "1.0.0"
	[[ ! -e "${MOCK_GIT_REPO}/src/other.txt" ]]
}

@test "apply-version-update-changes: refuses a diff over the file cap before applying (#1753)" {
	local diff
	diff="$(diff_of 'echo 2.0.0 >src/version.txt; echo x >src/other.txt')"
	run bash -c "cd '$MOCK_GIT_REPO' && HOOK_MAX_DIFF_FILES=1 DIFF_PATH='$diff' bash '$SCRIPT' 2>&1"
	assert_failure
	assert_output --partial "version-update diff too large"
	run cat "${MOCK_GIT_REPO}/src/version.txt"
	assert_output "1.0.0"
}

@test "apply-version-update-changes: applies a diff inside hook-allowed-paths and the caps (#1753)" {
	local diff
	diff="$(diff_of 'echo 2.0.0 >src/version.txt')"
	run bash -c "cd '$MOCK_GIT_REPO' && HOOK_ALLOWED_PATHS='src/version.txt' HOOK_MAX_DIFF_BYTES=4194304 HOOK_MAX_DIFF_FILES=50 DIFF_PATH='$diff' bash '$SCRIPT' 2>&1"
	assert_success
	run cat "${MOCK_GIT_REPO}/src/version.txt"
	assert_output "2.0.0"
}

# --- fix round 1 ---------------------------------------------------------------

# The caps the workflow passes with a path list.
CAPS=(HOOK_MAX_DIFF_BYTES=4194304 HOOK_MAX_DIFF_FILES=50)

# Commit one extra file (a name with control bytes is passed as is).
seed_file() {
	local name="$1"
	(
		cd "$MOCK_GIT_REPO" || exit 1
		printf 'before\n' >"$name"
		git add -A
		git commit -q -m "chore: seed $RANDOM"
	)
}

# A rename (or, with -C, a copy) of NAME to destination.txt, as git writes it.
moved_diff() {
	local name="$1" mode="$2" out="${BATS_TEST_TMPDIR}/moved.diff"
	(
		cd "$MOCK_GIT_REPO" || exit 1
		if [[ "$mode" == copy ]]; then
			cp -- "$name" destination.txt
			printf 'more\n' >>destination.txt
			git add -A
			git diff --cached --binary -C --find-copies-harder >"$out"
		else
			git mv -- "$name" destination.txt
			git diff --cached --binary -M >"$out"
		fi
		git reset -q --hard
		git clean -qfd
	)
	printf '%s\n' "$out"
}

apply_with_list() {
	local diff="$1" list="$2"
	run env -C "$MOCK_GIT_REPO" "${CAPS[@]}" HOOK_ALLOWED_PATHS="$list" DIFF_PATH="$diff" bash "$SCRIPT"
}

@test "fix round 1 (Sol 1): an LF-only path list never applies an unlisted file" {
	local diff
	seed_file outside.txt
	diff="$(diff_of 'echo poisoned >outside.txt')"
	apply_with_list "$diff" $'\n\n'
	assert_failure
	run cat "${MOCK_GIT_REPO}/outside.txt"
	assert_output "before"
}

@test "fix round 1 (Sol 2): a rename source with a C-escaped newline is checked as itself" {
	local diff
	seed_file "$(printf 'out\nside.txt')"
	diff="$(moved_diff "$(printf 'out\nside.txt')" rename)"
	run grep -c '^rename from "out\\nside.txt"$' "$diff"
	assert_output "1"
	apply_with_list "$diff" $'outside.txt\ndestination.txt'
	assert_failure
	[[ -e "${MOCK_GIT_REPO}/$(printf 'out\nside.txt')" ]]
	[[ ! -e "${MOCK_GIT_REPO}/destination.txt" ]]
}

@test "fix round 1 (Sol 2): a rename source with an octal \\012 newline is checked as itself" {
	local diff
	seed_file "$(printf 'out\nside.txt')"
	diff="$(moved_diff "$(printf 'out\nside.txt')" rename)"
	sed 's#^rename from "out\\nside.txt"$#rename from "out\\012side.txt"#' "$diff" >"${BATS_TEST_TMPDIR}/octal.diff"
	run grep -c '^rename from "out\\012side.txt"$' "${BATS_TEST_TMPDIR}/octal.diff"
	assert_output "1"
	apply_with_list "${BATS_TEST_TMPDIR}/octal.diff" $'outside.txt\ndestination.txt'
	assert_failure
	[[ -e "${MOCK_GIT_REPO}/$(printf 'out\nside.txt')" ]]
}

@test "fix round 1 (Sol 2): a rename source ending in a newline is checked as itself" {
	local diff name
	name="outside.txt"$'\n'
	seed_file "$name"
	diff="$(moved_diff "$name" rename)"
	run grep -c '^rename from "outside.txt\\n"$' "$diff"
	assert_output "1"
	apply_with_list "$diff" $'outside.txt\ndestination.txt'
	assert_failure
	[[ -e "${MOCK_GIT_REPO}/${name}" ]]
}

@test "fix round 1 (Sol 2): a copy source with a newline is checked as itself" {
	local diff
	seed_file "$(printf 'out\nside.txt')"
	diff="$(moved_diff "$(printf 'out\nside.txt')" copy)"
	run grep -c '^copy from "out\\nside.txt"$' "$diff"
	assert_output "1"
	apply_with_list "$diff" $'outside.txt\ndestination.txt'
	assert_failure
	[[ ! -e "${MOCK_GIT_REPO}/destination.txt" ]]
}

@test "fix round 1 (Sol 2): without a list, a newline-named rename applies as before" {
	local diff
	seed_file "$(printf 'out\nside.txt')"
	diff="$(moved_diff "$(printf 'out\nside.txt')" rename)"
	run env -C "$MOCK_GIT_REPO" DIFF_PATH="$diff" bash "$SCRIPT"
	assert_success
	[[ -e "${MOCK_GIT_REPO}/destination.txt" ]]
}

@test "fix round 1 (Sol 3 / Opus M2): a default caller's 51-file hook diff applies uncapped" {
	local diff
	diff="$(diff_of 'for i in $(seq 1 51); do echo "$i" >"f$i.txt"; done')"
	# What the workflow passes when no #1753 input is set: empty values.
	run env -C "$MOCK_GIT_REPO" HOOK_ALLOWED_PATHS="" HOOK_MAX_DIFF_BYTES="" HOOK_MAX_DIFF_FILES="" \
		DIFF_PATH="$diff" bash "$SCRIPT"
	assert_success
	[[ -e "${MOCK_GIT_REPO}/f51.txt" ]]
}

# --- final fixes ------------------------------------------------------------------

# A binary patch of N zero bytes into NAME, as git writes it.
binary_diff() {
	local name="$1" size="$2" out="${BATS_TEST_TMPDIR}/binary.diff"
	(
		cd "$MOCK_GIT_REPO" || exit 1
		head -c "$size" /dev/zero >"$name"
		git add -A
		git diff --cached --binary >"$out"
		git reset -q --hard
		git clean -qfd
	)
	printf '%s\n' "$out"
}

@test "final (Sol must-fix): a binary marker with trailing SP, TAB or CR is refused before git" {
	local diff suffix variant
	diff="$(binary_diff zeros.bin 5000000)"
	for suffix in ' ' $'\t' $'\r' ' trailing words'; do
		variant="${BATS_TEST_TMPDIR}/variant.diff"
		awk -v s="$suffix" '$0 == "GIT binary patch" { print $0 s; next } { print }' "$diff" >"$variant"
		run grep -c '^GIT binary patch$' "$variant"
		assert_output "0"
		apply_with_list "$variant" zeros.bin
		assert_failure
		assert_output --partial "::error title=version-update diff refused::"
		assert_output --partial "binary"
		[[ ! -e "${MOCK_GIT_REPO}/zeros.bin" ]]
	done
}

@test "final (Opus N1): a \\000 escape in a rename source is refused as unreadable" {
	local diff="${BATS_TEST_TMPDIR}/nul.diff"
	seed_file CHANGELOG
	printf '%s\n' \
		'diff --git a/CHANGELOG b/notes.txt' \
		'similarity index 100%' \
		'rename from "CHANGELOG\000.md"' \
		'rename to notes.txt' >"$diff"
	apply_with_list "$diff" $'CHANGELOG.md\nnotes.txt'
	assert_failure
	assert_output --partial "unreadable"
	[[ -e "${MOCK_GIT_REPO}/CHANGELOG" ]]
	[[ ! -e "${MOCK_GIT_REPO}/notes.txt" ]]
	# Every caller: git never writes \000, so no legitimate diff carries it.
	run env -C "$MOCK_GIT_REPO" DIFF_PATH="$diff" bash "$SCRIPT"
	assert_failure
	[[ -e "${MOCK_GIT_REPO}/CHANGELOG" ]]
}

@test "final (Opus N1): octal escapes outside \\001-\\377 are refused" {
	local diff="${BATS_TEST_TMPDIR}/oct.diff" escape
	seed_file CHANGELOG
	for escape in '\400' '\477' '\08' '\1' '\12'; do
		printf '%s\n' \
			'diff --git a/CHANGELOG b/notes.txt' \
			'similarity index 100%' \
			"rename from \"CHANGELOG${escape}x.md\"" \
			'rename to notes.txt' >"$diff"
		run env -C "$MOCK_GIT_REPO" DIFF_PATH="$diff" bash "$SCRIPT"
		assert_failure
		[[ -e "${MOCK_GIT_REPO}/CHANGELOG" ]]
	done
}

@test "final (Opus N2 / Sol): with caps, one copy of a large file is refused" {
	local diff
	(
		cd "$MOCK_GIT_REPO" || exit 1
		head -c 8388609 /dev/zero | tr '\0' 'a' >source.txt
		git add -A
		git commit -q -m "chore: seed large"
	)
	# A 100%-similarity copy: no hunk, a patch of about 100 bytes.
	diff="${BATS_TEST_TMPDIR}/copy.diff"
	(
		cd "$MOCK_GIT_REPO" || exit 1
		cp source.txt destination.txt
		git add -A
		git diff --cached --binary -C --find-copies-harder >"$diff"
		git reset -q --hard
		git clean -qfd
	)
	run grep -c '^copy from source.txt$' "$diff"
	assert_output "1"
	[[ "$(wc -c <"$diff")" -lt 65536 ]]
	run env -C "$MOCK_GIT_REPO" HOOK_MAX_DIFF_BYTES=65536 HOOK_MAX_DIFF_FILES=2 \
		HOOK_ALLOWED_PATHS=$'source.txt\ndestination.txt' DIFF_PATH="$diff" bash "$SCRIPT"
	assert_failure
	assert_output --partial "::error title=version-update diff refused::"
	assert_output --partial "copies"
	[[ ! -e "${MOCK_GIT_REPO}/destination.txt" ]]
}

@test "final (Opus N2): with caps, many hunk-less copies are refused" {
	local diff="${BATS_TEST_TMPDIR}/copies.diff" i list="bundle.min.js"
	(
		cd "$MOCK_GIT_REPO" || exit 1
		head -c 200000 /dev/zero | tr '\0' 'b' >bundle.min.js
		git add -A
		git commit -q -m "chore: seed bundle"
	)
	: >"$diff"
	for i in $(seq 1 49); do
		printf '%s\n' "diff --git a/bundle.min.js b/c$i.js" 'similarity index 100%' \
			'copy from bundle.min.js' "copy to c$i.js" >>"$diff"
		list+=$'\n'"c$i.js"
	done
	apply_with_list "$diff" "$list"
	assert_failure
	assert_output --partial "copies"
	[[ ! -e "${MOCK_GIT_REPO}/c1.js" ]]
}

@test "final (Opus N2): without caps a copy keeps the old path" {
	local diff
	seed_file original.txt
	diff="$(moved_diff original.txt copy)"
	run grep -c '^copy from original.txt$' "$diff"
	assert_output "1"
	run env -C "$MOCK_GIT_REPO" DIFF_PATH="$diff" bash "$SCRIPT"
	assert_success
	[[ -e "${MOCK_GIT_REPO}/destination.txt" ]]
}

@test "final (Opus N2): with caps, a rename with an edit is still accepted" {
	local diff
	seed_file original.txt
	(
		cd "$MOCK_GIT_REPO" || exit 1
		git mv original.txt destination.txt
		printf 'after\n' >>destination.txt
		git add -A
		git diff --cached -M --binary >"${BATS_TEST_TMPDIR}/renamed.diff"
		git reset -q --hard
		git clean -qfd
	)
	diff="${BATS_TEST_TMPDIR}/renamed.diff"
	run grep -c '^rename from original.txt$' "$diff"
	assert_output "1"
	apply_with_list "$diff" $'original.txt\ndestination.txt'
	assert_success
	[[ -e "${MOCK_GIT_REPO}/destination.txt" ]]
}

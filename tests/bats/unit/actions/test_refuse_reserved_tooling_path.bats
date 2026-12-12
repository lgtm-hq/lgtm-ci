#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Unit tests for .github/actions/checkout-and-harden/refuse-reserved-tooling-path.sh (#1830)

load "../../../helpers/common"

SCRIPT="${PROJECT_ROOT}/.github/actions/checkout-and-harden/refuse-reserved-tooling-path.sh"

setup() {
	REPO="${BATS_TEST_TMPDIR}/repo"
	mkdir -p "$REPO"
	git -C "$REPO" init -q
	echo readme >"$REPO/README.md"
	commit_all "clean"
	CLEAN_SHA="$(git -C "$REPO" rev-parse HEAD)"
	export RUNNER_TEMP="$BATS_TEST_TMPDIR"
}

commit_all() {
	git -C "$REPO" add -A
	git -C "$REPO" -c user.name=t -c user.email=t@example.com \
		-c commit.gpgsign=false commit -q --allow-empty -m "$1"
}

# Runs the script from the repository root, as the workflow steps do.
run_check() {
	run bash -c 'cd "$1" && shift && exec env "$@"' _ "$REPO" "$@" bash "$SCRIPT"
}

@test "refuse-reserved-tooling-path: passes a commit that tracks nothing there" {
	run_check
	assert_success
	assert_output "commit ${CLEAN_SHA} tracks nothing under .lgtm-ci-tooling"
}

@test "refuse-reserved-tooling-path: fails on a file, naming it, the fix and the docs" {
	mkdir -p "$REPO/.lgtm-ci-tooling"
	echo x >"$REPO/.lgtm-ci-tooling/notes.txt"
	commit_all "file"
	run_check
	assert_equal "$status" 2
	assert_output --partial "::error title=reserved tooling path::commit $(git -C "$REPO" rev-parse HEAD)"
	assert_output --partial "tracks 1 path(s) under .lgtm-ci-tooling"
	assert_output --partial "reserved for the lgtm-ci tooling checkout: .lgtm-ci-tooling/notes.txt."
	assert_output --partial "add /.lgtm-ci-tooling/ to .gitignore; ignoring alone does not untrack a file"
	assert_output --partial "docs/workflow-contract.md#reserved-tooling-path"
	[[ "$(grep -c '::error' <<<"$output")" == "1" ]]
}

@test "refuse-reserved-tooling-path: names every nested file in one message" {
	mkdir -p "$REPO/.lgtm-ci-tooling/scripts/ci"
	echo a >"$REPO/.lgtm-ci-tooling/scripts/ci/a.sh"
	echo b >"$REPO/.lgtm-ci-tooling/b.txt"
	commit_all "nested"
	run_check
	assert_equal "$status" 2
	assert_output --partial "tracks 2 path(s)"
	assert_output --partial ".lgtm-ci-tooling/b.txt, .lgtm-ci-tooling/scripts/ci/a.sh."
}

@test "refuse-reserved-tooling-path: fails on a gitlink and labels it" {
	# What a job that stages everything after the tooling checkout records.
	git clone -q "$REPO" "$REPO/.lgtm-ci-tooling"
	commit_all "gitlink" 2>/dev/null
	[[ "$(git -C "$REPO" ls-tree HEAD -- .lgtm-ci-tooling)" == 160000\ commit\ * ]]
	run_check
	assert_equal "$status" 2
	assert_output --partial "under .lgtm-ci-tooling, which is reserved for the lgtm-ci tooling checkout: .lgtm-ci-tooling (gitlink)."
	assert_output --partial "git rm --cached for a gitlink"
}

@test "refuse-reserved-tooling-path: fails on a file or link at the path itself" {
	ln -s README.md "$REPO/.lgtm-ci-tooling"
	commit_all "link"
	run_check
	assert_equal "$status" 2
	assert_output --partial "checkout: .lgtm-ci-tooling."
}

@test "refuse-reserved-tooling-path: ignores a sibling that only shares the prefix" {
	echo x >"$REPO/.lgtm-ci-tooling-notes"
	mkdir -p "$REPO/docs/.lgtm-ci-tooling"
	echo y >"$REPO/docs/.lgtm-ci-tooling/z"
	commit_all "siblings"
	run_check
	assert_success
	assert_output --partial "tracks nothing under .lgtm-ci-tooling"
}

@test "refuse-reserved-tooling-path: passes a gitignored, untracked tooling checkout" {
	echo "/.lgtm-ci-tooling/" >"$REPO/.gitignore"
	commit_all "ignore"
	mkdir -p "$REPO/.lgtm-ci-tooling/scripts"
	echo tool >"$REPO/.lgtm-ci-tooling/scripts/tool.sh"
	run_check
	assert_success
	assert_output --partial "tracks nothing under .lgtm-ci-tooling"
}

@test "refuse-reserved-tooling-path: passes lgtm-ci's own layout, a nested tooling repository" {
	git clone -q "$REPO" "$REPO/.lgtm-ci-tooling"
	echo ".lgtm-ci-tooling/" >>"$REPO/.git/info/exclude"
	run_check
	assert_success
	assert_output --partial "commit ${CLEAN_SHA} tracks nothing"
}

@test "refuse-reserved-tooling-path: reads the tree, so a removed work-tree copy still fails" {
	mkdir -p "$REPO/.lgtm-ci-tooling"
	echo x >"$REPO/.lgtm-ci-tooling/notes.txt"
	commit_all "file"
	rm -rf "$REPO/.lgtm-ci-tooling"
	run_check
	assert_equal "$status" 2
	assert_output --partial ".lgtm-ci-tooling/notes.txt"
}

@test "refuse-reserved-tooling-path: checks COMMIT, a release base other than HEAD" {
	mkdir -p "$REPO/.lgtm-ci-tooling"
	echo x >"$REPO/.lgtm-ci-tooling/base.txt"
	commit_all "base"
	local base
	base="$(git -C "$REPO" rev-parse HEAD)"
	git -C "$REPO" checkout -q --detach "$CLEAN_SHA"
	run_check
	assert_success
	run_check COMMIT="$base"
	assert_equal "$status" 2
	assert_output --partial "::error title=reserved tooling path::commit ${base}"
	assert_output --partial ".lgtm-ci-tooling/base.txt"
}

@test "refuse-reserved-tooling-path: passes a clean release base while HEAD tracks files" {
	mkdir -p "$REPO/.lgtm-ci-tooling"
	echo x >"$REPO/.lgtm-ci-tooling/head.txt"
	commit_all "head"
	run_check COMMIT="$CLEAN_SHA"
	assert_success
}

@test "refuse-reserved-tooling-path: escapes a path so it stays on one annotation line" {
	mkdir -p "$REPO/.lgtm-ci-tooling"
	printf 'x' >"$REPO/.lgtm-ci-tooling/a%b"
	printf 'x' >"$REPO/.lgtm-ci-tooling/c"$'\n'"d"
	commit_all "odd names"
	run_check
	assert_equal "$status" 2
	assert_output --partial ".lgtm-ci-tooling/a%25b"
	assert_output --partial ".lgtm-ci-tooling/c%0Ad"
	[[ "$(grep -c '' <<<"$output")" == "1" ]]
}

@test "refuse-reserved-tooling-path: refuses a COMMIT that is set but empty" {
	run_check COMMIT=
	assert_equal "$status" 1
	assert_output "::error title=reserved tooling path::COMMIT '' is neither HEAD nor a full commit SHA"
}

@test "refuse-reserved-tooling-path: refuses a COMMIT that is not HEAD or a full SHA" {
	run_check COMMIT=main
	assert_equal "$status" 1
	assert_output --partial "COMMIT 'main' is neither HEAD nor a full commit SHA"
	run_check COMMIT="--output=x"
	assert_equal "$status" 1
}

@test "refuse-reserved-tooling-path: fails on a commit the repository does not hold" {
	run_check COMMIT=0123456789abcdef0123456789abcdef01234567
	assert_equal "$status" 1
	assert_output "::error title=reserved tooling path::cannot read commit 0123456789abcdef0123456789abcdef01234567"
}

@test "refuse-reserved-tooling-path: does nothing outside a git work tree" {
	local plain="${BATS_TEST_TMPDIR}/plain"
	mkdir -p "$plain/.lgtm-ci-tooling"
	run bash -c 'cd "$1" && exec bash "$2"' _ "$plain" "$SCRIPT"
	assert_success
	assert_output "not at the top of a git work tree; nothing to check under .lgtm-ci-tooling"
}

@test "refuse-reserved-tooling-path: does nothing below the top of a work tree" {
	mkdir -p "$REPO/sub/.lgtm-ci-tooling"
	echo x >"$REPO/sub/.lgtm-ci-tooling/f"
	commit_all "sub"
	run bash -c 'cd "$1" && exec bash "$2"' _ "$REPO/sub" "$SCRIPT"
	assert_success
	assert_output --partial "not at the top of a git work tree"
}

@test "refuse-reserved-tooling-path: does nothing before the first commit" {
	local fresh="${BATS_TEST_TMPDIR}/fresh"
	git init -q "$fresh"
	run bash -c 'cd "$1" && exec bash "$2"' _ "$fresh" "$SCRIPT"
	assert_success
	assert_output "HEAD has no commit yet; nothing to check under .lgtm-ci-tooling"
}

@test "refuse-reserved-tooling-path: fails when the tree cannot be listed" {
	mkdir -p "$REPO/.lgtm-ci-tooling"
	echo x >"$REPO/.lgtm-ci-tooling/f"
	commit_all "file"
	local tree
	tree="$(git -C "$REPO" rev-parse 'HEAD^{tree}')"
	rm -f "$REPO/.git/objects/${tree:0:2}/${tree:2}"
	run_check
	assert_equal "$status" 1
	assert_output --partial "::error title=reserved tooling path::cannot list commit"
}

@test "refuse-reserved-tooling-path: fails when the reserved directory cannot be listed" {
	mkdir -p "$REPO/.lgtm-ci-tooling"
	echo x >"$REPO/.lgtm-ci-tooling/f"
	commit_all "file"
	local tree
	tree="$(git -C "$REPO" rev-parse 'HEAD:.lgtm-ci-tooling')"
	rm -f "$REPO/.git/objects/${tree:0:2}/${tree:2}"
	run_check
	assert_equal "$status" 1
	assert_output --partial "::error title=reserved tooling path::cannot list .lgtm-ci-tooling in commit"
}

# Commits the index as it stands, without adding the work tree.
commit_index() {
	git -C "$REPO" -c user.name=t -c user.email=t@example.com \
		-c commit.gpgsign=false commit -q -m "$1"
}

@test "refuse-reserved-tooling-path: fails on a directory that differs only in case" {
	mkdir -p "$REPO/.LGTM-CI-Tooling/sub"
	echo x >"$REPO/.LGTM-CI-Tooling/sub/f.txt"
	commit_all "case dir"
	run_check
	assert_equal "$status" 2
	assert_output --partial "checkout: .LGTM-CI-Tooling/sub/f.txt."
}

@test "refuse-reserved-tooling-path: fails on a file that differs only in case" {
	echo x >"$REPO/.Lgtm-Ci-Tooling"
	commit_all "case file"
	run_check
	assert_equal "$status" 2
	assert_output --partial "checkout: .Lgtm-Ci-Tooling."
}

@test "refuse-reserved-tooling-path: fails on a gitlink that differs only in case" {
	git -C "$REPO" update-index --add --cacheinfo \
		"160000,0123456789abcdef0123456789abcdef01234567,.LGTM-ci-tooling"
	commit_index "case gitlink"
	run_check
	assert_equal "$status" 2
	assert_output --partial "checkout: .LGTM-ci-tooling (gitlink)."
}

@test "refuse-reserved-tooling-path: names every case variant a case-sensitive tree holds" {
	local blob
	blob="$(echo x | git -C "$REPO" hash-object -w --stdin)"
	git -C "$REPO" update-index --add --cacheinfo "100644,${blob},.lgtm-ci-tooling/a"
	git -C "$REPO" update-index --add --cacheinfo "100644,${blob},.LGTM-CI-TOOLING/b"
	commit_index "two variants"
	run_check
	assert_equal "$status" 2
	assert_output --partial "tracks 2 path(s)"
	assert_output --partial ".LGTM-CI-TOOLING/b"
	assert_output --partial ".lgtm-ci-tooling/a"
}

@test "refuse-reserved-tooling-path: passes a name of the same length that is not the path" {
	echo x >"$REPO/.lgtm-ci-toolinX"
	echo y >"$REPO/xlgtm-ci-tooling"
	commit_all "near names"
	run_check
	assert_success
	assert_output --partial "tracks nothing under .lgtm-ci-tooling"
}

@test "refuse-reserved-tooling-path: fails on a link to a directory and leaves it untouched" {
	mkdir -p "$REPO/docs"
	echo guide >"$REPO/docs/guide.md"
	ln -s docs "$REPO/.lgtm-ci-tooling"
	commit_all "link to docs"
	run_check
	assert_equal "$status" 2
	assert_output --partial "checkout: .lgtm-ci-tooling."
	assert_equal "$(cat "$REPO/docs/guide.md")" "guide"
	assert_equal "$(git -C "$REPO" status --porcelain)" ""
}

@test "refuse-reserved-tooling-path: fails on a link to the repository and leaves .git in place" {
	ln -s . "$REPO/.lgtm-ci-tooling"
	commit_all "link to root"
	run_check
	assert_equal "$status" 2
	assert_output --partial "checkout: .lgtm-ci-tooling."
	assert_dir_exists "$REPO/.git"
	assert_equal "$(git -C "$REPO" status --porcelain)" ""
}

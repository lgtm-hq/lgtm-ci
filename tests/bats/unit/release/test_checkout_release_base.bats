#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Tests for scripts/ci/release/checkout-release-base.sh (#910, fix
# round 1, Sol 2): no hook, filter or token reaches the checkout.

load "../../../helpers/common"
load "../../../helpers/github_env"
load "../../../helpers/release_state"

SCRIPT="${PROJECT_ROOT}/scripts/ci/release/checkout-release-base.sh"

setup() {
	setup_temp_dir
	setup_github_env
	rs_setup_world
	rs_land "feat: newer"
	git -C "$RS_WORK" fetch -q origin main
	TIP="$(rs_remote_tip)"
	MARK="${BATS_TEST_TMPDIR}/probe-marker"
}

teardown() {
	teardown_github_env
	teardown_temp_dir
}

run_checkout() {
	run env BASE_SHA="${BASE:-$TIP}" "$@" bash -c 'cd "$RS_WORK" && "$0" 2>&1' "$SCRIPT"
}

@test "checks out the base detached" {
	run_checkout
	assert_success
	assert_equal "$(git -C "$RS_WORK" rev-parse HEAD)" "$TIP"
}

@test "Sol 2 probe: a post-checkout hook in the repository does not run" {
	cat >"${RS_WORK}/.git/hooks/post-checkout" <<EOF
#!/usr/bin/env bash
env >"${MARK}"
EOF
	chmod +x "${RS_WORK}/.git/hooks/post-checkout"
	run_checkout GH_TOKEN=synthetic-token
	assert_success
	assert_file_not_exists "$MARK"
}

@test "Sol 2 probe: a hooks path set in the repository config is overridden" {
	mkdir -p "${BATS_TEST_TMPDIR}/hooks"
	printf '#!/usr/bin/env bash\nenv >"%s"\n' "$MARK" >"${BATS_TEST_TMPDIR}/hooks/post-checkout"
	chmod +x "${BATS_TEST_TMPDIR}/hooks/post-checkout"
	git -C "$RS_WORK" config core.hooksPath "${BATS_TEST_TMPDIR}/hooks"
	run_checkout
	assert_success
	assert_file_not_exists "$MARK"
}

@test "Sol 2 probe: a configured smudge filter of any name is refused before checkout" {
	git -C "$RS_WORK" config filter.anyname.smudge "sh -c 'env >\"${MARK}\"; cat'"
	echo "* filter=anyname" >"${RS_WORK}/.gitattributes"
	run_checkout GH_TOKEN=synthetic-token
	assert_failure
	assert_output --partial "::error title=git filter configured::"
	assert_file_not_exists "$MARK"
	assert_equal "$(get_github_output failure-reason)" "git-filter-configured"
}

@test "Sol 2 probe: a filter reached through an include is refused too" {
	printf '[filter "inc"]\n\tsmudge = sh -c true\n' >"${BATS_TEST_TMPDIR}/included.cfg"
	git -C "$RS_WORK" config include.path "${BATS_TEST_TMPDIR}/included.cfg"
	run_checkout
	assert_failure
	assert_output --partial "::error title=git filter configured::"
}

@test "global config is not read (a global filter cannot apply)" {
	git config --global filter.global.smudge "sh -c 'env >\"${MARK}\"; cat'"
	echo "* filter=global" >"${RS_WORK}/.gitattributes"
	run_checkout
	assert_success
	assert_file_not_exists "$MARK"
}

@test "credential probe: git runs with no token variable in its environment" {
	mkdir -p "${BATS_TEST_TMPDIR}/spy"
	cat >"${BATS_TEST_TMPDIR}/spy/git" <<'SPY'
#!/usr/bin/env bash
printf '%s|%s\n' "${GH_TOKEN:-}${GITHUB_TOKEN:-}" "$*" >>"$BATS_TEST_TMPDIR/git-calls.log"
exec "$REAL_GIT" "$@"
SPY
	chmod +x "${BATS_TEST_TMPDIR}/spy/git"
	run env REAL_GIT="$(command -v git)" PATH="${BATS_TEST_TMPDIR}/spy:$PATH" \
		GH_TOKEN=synthetic GITHUB_TOKEN=synthetic BASE_SHA="$TIP" \
		bash -c 'cd "$RS_WORK" && "$0" 2>&1' "$SCRIPT"
	assert_success
	run grep -c '^synthetic' "${BATS_TEST_TMPDIR}/git-calls.log"
	assert_output "0"
}

@test "control: the same hook and filter probes do fire under plain git" {
	cat >"${RS_WORK}/.git/hooks/post-checkout" <<EOF
#!/usr/bin/env bash
echo hook >>"${MARK}"
EOF
	chmod +x "${RS_WORK}/.git/hooks/post-checkout"
	git -C "$RS_WORK" checkout -q --detach "$TIP"
	assert_file_exists "$MARK"
	rm -f "$MARK"
	git -C "$RS_WORK" config filter.anyname.clean "sh -c 'echo filter >>\"${MARK}\"; cat'"
	echo "* filter=anyname" >"${RS_WORK}/.gitattributes"
	git -C "$RS_WORK" add .gitattributes
	assert_file_exists "$MARK"
}

@test "malformed base is refused" {
	BASE="nope" run_checkout
	assert_failure
	assert_output --partial "::error title=release base unreadable::"
}

# Lands a commit on origin that tracks a file under the reserved tooling path.
land_reserved_file() {
	(
		cd "$RS_OTHER" || exit 1
		git pull -q --no-rebase origin main
		mkdir -p .lgtm-ci-tooling/scripts/ci/release
		echo caller >.lgtm-ci-tooling/scripts/ci/release/guard-release-commit.sh
		git add .lgtm-ci-tooling
		git commit -q -m "chore: track a file under the tooling path"
		git push -q origin main
	)
	git -C "$RS_WORK" fetch -q origin main
}

@test "#1830: a base that tracks files under .lgtm-ci-tooling is refused by name before checkout" {
	local before
	before="$(git -C "$RS_WORK" rev-parse HEAD)"
	land_reserved_file
	BASE="$(rs_remote_tip)"
	run_checkout
	assert_failure
	assert_output --partial "::error title=reserved tooling path::commit ${BASE}"
	assert_output --partial ".lgtm-ci-tooling/scripts/ci/release/guard-release-commit.sh"
	assert_equal "$(get_github_output failure-reason)" "reserved-tooling-path"
	assert_equal "$(git -C "$RS_WORK" rev-parse HEAD)" "$before"
	assert_file_not_exists "${RS_WORK}/.lgtm-ci-tooling/scripts/ci/release/guard-release-commit.sh"
}

@test "#1830: a base that only ignores .lgtm-ci-tooling checks out" {
	(
		cd "$RS_OTHER" || exit 1
		git pull -q --no-rebase origin main
		echo "/.lgtm-ci-tooling/" >.gitignore
		git add .gitignore
		git commit -q -m "chore: ignore the tooling path"
		git push -q origin main
	)
	git -C "$RS_WORK" fetch -q origin main
	BASE="$(rs_remote_tip)"
	mkdir -p "${RS_WORK}/.lgtm-ci-tooling"
	echo tool >"${RS_WORK}/.lgtm-ci-tooling/tool.sh"
	run_checkout
	assert_success
	assert_equal "$(git -C "$RS_WORK" rev-parse HEAD)" "$BASE"
}

@test "#1830: a base whose tree cannot be read keeps the unreadable reason" {
	BASE="$TIP"
	local tree
	tree="$(git -C "$RS_WORK" rev-parse "${TIP}^{tree}")"
	rm -f "${RS_WORK}/.git/objects/${tree:0:2}/${tree:2}"
	if git -C "$RS_WORK" cat-file -e "$tree" 2>/dev/null; then
		skip "the tree object is packed"
	fi
	run_checkout
	assert_failure
	assert_output --partial "::error title=reserved tooling path::cannot list commit ${TIP}"
	assert_equal "$(get_github_output failure-reason)" "release-base-unreadable"
}

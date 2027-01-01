#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Tests for scripts/ci/release/revalidate-version-pr.sh (#910)
#
# A real bare origin with clones holds the branch and tag states; a stub gh
# holds the API states. Cases refer to the #910 consumer-side cases.

load "../../../helpers/common"
load "../../../helpers/github_env"
load "../../../helpers/release_state"

SCRIPT="${PROJECT_ROOT}/scripts/ci/release/revalidate-version-pr.sh"

setup() {
	setup_temp_dir
	setup_github_env
	rs_setup_world release
	BASE="$(rs_remote_tip)"
	# The prepared release changes, uncommitted, as create-pull-request sees them.
	echo "release 1.1.0" >"${RS_WORK}/CHANGELOG.md"
	# Recorded by the token-free step before revalidation (fix round 1).
	TREE="$(rs_prepared_tree)"
}

teardown() {
	teardown_github_env
	teardown_temp_dir
}

run_revalidate() {
	run env REPO="$RS_REPO" DEFAULT_BRANCH=main BASE_SHA="$BASE" PREPARED_TREE="$TREE" NEXT_VERSION=1.1.0 \
		TAG_PREFIX=v BRANCH_PREFIX=release/v BRANCH=release/v1.1.0 RELEASE_AUTHOR="$RS_BOT" "$@" \
		bash -c 'cd "$RS_WORK" && "$0" 2>&1' "$SCRIPT"
}

@test "case 1 ordinary: main is the base, nothing released, no PR: publish" {
	run_revalidate
	assert_success
	assert_line "publish=true"
	assert_line "outcome=publish"
	assert_line "pr-number="
}

@test "case 16 repeat run: own PR with the same base and tree is a green no-op naming that PR" {
	local head
	head="$(rs_push_release_branch 1.1.0 "$BASE")"
	rs_set_pulls "$(rs_pr_json 42 release/v1.1.0 "$head")"
	run_revalidate
	assert_success
	assert_line "publish=false"
	assert_line "outcome=unchanged"
	assert_line "pr-number=42"
}

@test "case 17 own PR on an older base: updated, not a second PR" {
	local head
	head="$(rs_push_release_branch 1.1.0 v1.0.0)"
	rs_set_pulls "$(rs_pr_json 42 release/v1.1.0 "$head")"
	run_revalidate
	assert_success
	assert_line "publish=true"
	assert_line "pr-number=42"
}

@test "case 17 own PR on the same base with different content: updated" {
	local head
	head="$(rs_push_release_branch 1.1.0 "$BASE" "older changelog")"
	rs_set_pulls "$(rs_pr_json 42 release/v1.1.0 "$head")"
	run_revalidate
	assert_success
	assert_line "publish=true"
	assert_line "pr-number=42"
}

@test "case 14 tag for the version exists on main == base: green no-op; the tag is mirrored locally, no remote tag is created or moved" {
	rs_land_tag v1.1.0 "$BASE"
	local remote_tags_before
	remote_tags_before="$(git -C "$RS_REMOTE" show-ref --tags)"
	run_revalidate
	assert_success
	assert_line "publish=false"
	assert_line "outcome=already-tagged"
	# Fix round 1 (Sol should-fix 3): the honest claim. The local tag is a
	# mirror of origin's; origin's tags are exactly as before.
	assert_equal "$(git -C "$RS_WORK" rev-parse 'v1.1.0^{commit}')" "$BASE"
	assert_equal "$(git -C "$RS_REMOTE" show-ref --tags)" "$remote_tags_before"
}

@test "case 14 tag for the version on a commit without the base fails red" {
	(cd "$RS_OTHER" && git checkout -q --detach v1.0.0 && git commit -q --allow-empty -m side &&
		git tag v1.1.0 && git push -q origin v1.1.0 && git checkout -q main)
	run_revalidate
	assert_failure
	assert_output --partial "::error title=version tagged elsewhere::"
	assert_output --partial "Re-run all jobs of this run"
}

@test "case 15 the one release commit for the version landed after the base: green no-op" {
	rs_land "chore(release): version 1.1.0 (#7)"
	run_revalidate
	assert_success
	assert_line "publish=false"
	assert_line "outcome=already-released"
}

@test "case 15 a release commit for the version already in the base, untagged: red, re-run once tagged" {
	rs_land "chore(release): version 1.1.0"
	rs_land "feat: change A"
	BASE="$(rs_remote_tip)"
	git -C "$RS_WORK" fetch -q origin main && git -C "$RS_WORK" checkout -q --detach FETCH_HEAD
	run_revalidate
	assert_failure
	assert_output --partial "::error title=release pending::"
	assert_output --partial "once v1.1.0 exists"
}

@test "case 21 main moved by an ordinary commit after compute: fail closed, nothing published" {
	rs_land "feat: landed during the run"
	run_revalidate
	assert_failure
	assert_output --partial "::error title=default branch moved::main moved from ${BASE}"
	assert_output --partial "Re-run all jobs of this run"
	refute_output --partial "publish=true"
}

@test "case 21 two release commits for the version landed after the base: red, not a no-op" {
	rs_land "chore(release): version 1.1.0"
	rs_land "chore(release): version 1.1.0"
	run_revalidate
	assert_failure
	assert_output --partial "::error title=default branch moved::"
}

@test "default branch rewritten so the base is gone: red" {
	(cd "$RS_OTHER" && git fetch -q origin && git reset -q --hard v1.0.0 &&
		git commit -q --allow-empty -m "feat: rewritten" && git push -q -f origin main)
	run_revalidate
	assert_failure
	assert_output --partial "::error title=default branch rewritten::"
}

@test "case 12 remote unreadable: red, never 'not moved'" {
	git -C "$RS_WORK" remote set-url origin "${BATS_TEST_TMPDIR}/missing.git"
	run_revalidate
	assert_failure
	assert_output --partial "::error title=remote unreadable::"
}

@test "case 19 two own version PRs: fail closed" {
	rs_set_pulls "$(rs_pr_json 42 release/v1.1.0 "$BASE")" "$(rs_pr_json 43 release/v1.1.1 "$BASE")"
	run_revalidate
	assert_failure
	assert_output --partial "::error title=several version PRs open::"
}

@test "case 19 own PR for another version opened meanwhile: fail closed" {
	rs_set_pulls "$(rs_pr_json 43 release/v1.0.1 "$BASE")"
	run_revalidate
	assert_failure
	assert_output --partial "::error title=other version PR open::"
}

@test "case 20 open-PR lookup fails: red, never 'no PR'" {
	echo 1 >"$RS_GH/pulls.rc"
	run_revalidate
	assert_failure
	assert_output --partial "::error title=pull request lookup failed::"
	refute_output --partial "publish="
}

@test "case 22 release branch name not matching the version: rejected" {
	run_revalidate BRANCH=release/v1.2.0
	assert_failure
	assert_output --partial "::error title=release branch mismatch::"
}

@test "case 22 malformed next version: rejected" {
	run_revalidate NEXT_VERSION=v1.1 BRANCH=release/vv1.1
	assert_failure
	assert_output --partial "::error title=malformed next version::"
}

@test "workspace not on the base: refused" {
	run_revalidate BASE_SHA="$(git -C "$RS_WORK" rev-parse v1.0.0)"
	assert_failure
	assert_output --partial "::error title=release base mismatch::"
}

@test "fix round 1 (Sol should-fix 1): the tree comparison is reached and the real index is byte-identical" {
	local head index_before
	head="$(rs_push_release_branch 1.1.0 "$BASE")"
	rs_set_pulls "$(rs_pr_json 42 release/v1.1.0 "$head")"
	git -C "$RS_WORK" add CHANGELOG.md
	echo "unstaged" >>"${RS_WORK}/CHANGELOG.md"
	index_before="$(shasum "${RS_WORK}/.git/index")"
	TREE="$(rs_prepared_tree)"
	run_revalidate
	# Reaching the comparison: the PR's tree differs (unstaged line), so the
	# outcome is an update of #42, which only the tree comparison decides.
	assert_success
	assert_line "publish=true"
	assert_line "pr-number=42"
	assert_equal "$(shasum "${RS_WORK}/.git/index")" "$index_before"
}

# --- fix round 1 -------------------------------------------------------------

@test "fix round 1 (Sol 4, Opus M2): a release commit merged from a side branch cut before the base is not 'already released'" {
	local side
	side="$(rs_land_side_merge v1.0.0 "chore(release): version 1.1.0")"
	run git -C "$RS_REMOTE" merge-base --is-ancestor "$BASE" "$side"
	assert_failure
	run_revalidate
	assert_failure
	assert_output --partial "::error title=default branch moved::"
	refute_output --partial "already-released"
}

@test "fix round 1 (Sol 4): a release commit on a side branch cut after the base and merged is 'already released'" {
	rs_land_side_merge "$BASE" "chore(release): version 1.1.0" >/dev/null
	run_revalidate
	assert_success
	assert_line "outcome=already-released"
}

@test "fix round 1 (Sol 6): a release tag pointing at a blob fails red, never 'no tag'" {
	(cd "$RS_OTHER" && git tag v1.1.0 "$(git hash-object -w file.txt)" && git push -q origin v1.1.0)
	run_revalidate
	assert_failure
	assert_output --partial "::error title=release tag unreadable::"
	refute_output --partial "publish=true"
}

@test "fix round 1 (Sol 6): a failing release-history read fails red" {
	mkdir -p "${BATS_TEST_TMPDIR}/shim"
	cat >"${BATS_TEST_TMPDIR}/shim/git" <<'SHIM'
#!/usr/bin/env bash
for arg in "$@"; do
	[[ "$arg" == "--format=%H %s" ]] && { echo "fatal: simulated" >&2; exit 128; }
done
exec "$REAL_GIT" "$@"
SHIM
	chmod +x "${BATS_TEST_TMPDIR}/shim/git"
	run_revalidate REAL_GIT="$(command -v git)" PATH="${BATS_TEST_TMPDIR}/shim:$PATH"
	assert_failure
	assert_output --partial "::error title=history unreadable::"
	refute_output --partial "publish=true"
}

@test "fix round 1 (Sol 7): a human PR on the exact release branch into main is a red stop before any write" {
	rs_set_pulls "$(rs_pr_json 9 release/v1.1.0 "$BASE" octo-human)"
	run_revalidate
	assert_failure
	assert_output --partial "::error title=release branch occupied::pull request #9 by octo-human"
	run cat "$RS_GH/calls.log"
	refute_output --partial "pr merge"
	refute_output --partial "pr close"
}

@test "#2219 a PR from the release branch into another base stops the run, whoever opened it" {
	local head by
	head="$(rs_push_release_branch 1.1.0 v1.0.0 "an earlier run")"
	for by in octo-human "$RS_BOT"; do
		rs_set_pulls "$(rs_pr_json 9 release/v1.1.0 "$head" "$by" "$RS_REPO" stable)"
		run_revalidate
		assert_failure
		assert_output --partial "::error title=release branch occupied::pull request #9 by ${by} is open from release/v1.1.0 into stable"
		refute_output --partial "publish=true"
	done
	assert_equal "$(git -C "$RS_REMOTE" rev-parse release/v1.1.0)" "$head"
	# The list asks for the branch and not for a base.
	run grep -F "pulls?state=open&head=acme%3Arelease%2Fv1.1.0&" "$RS_GH/calls.log"
	assert_success
}

@test "fix round 1 (Sol 7): a fork PR with the same branch name is not a collision" {
	rs_set_pulls "$(rs_pr_json 9 release/v1.1.0 "$BASE" octo-human someone/widget)"
	run_revalidate
	assert_success
	assert_line "publish=true"
}

@test "fix round 1 (Sol 1, Opus S4): auto-merge on a stale own PR is turned off and read back before it is updated" {
	local head
	head="$(rs_push_release_branch 1.1.0 v1.0.0)"
	rs_set_pulls "$(rs_pr_json 42 release/v1.1.0 "$head")"
	rs_pr_json 42 release/v1.1.0 "$head" "$RS_BOT" "$RS_REPO" main on >"$RS_GH/pr-42.json"
	run_revalidate
	assert_success
	assert_line "publish=true"
	run cat "$RS_GH/calls.log"
	assert_output --partial "pr merge 42 --repo ${RS_REPO} --disable-auto"
	assert_equal "$(jq -r '.auto_merge' "$RS_GH/pr-42.json")" "null"
}

@test "fix round 1 (Sol 1): auto-merge that stays on blocks the update" {
	local head
	head="$(rs_push_release_branch 1.1.0 v1.0.0)"
	rs_set_pulls "$(rs_pr_json 42 release/v1.1.0 "$head")"
	rs_pr_json 42 release/v1.1.0 "$head" "$RS_BOT" "$RS_REPO" main on >"$RS_GH/pr-42.json"
	touch "$RS_GH/sticky-auto"
	run_revalidate
	assert_failure
	assert_output --partial "::error title=auto-merge still on::"
	refute_output --partial "publish=true"
}

@test "fix round 1 (decision 1): a missing auto_merge field is an error, not 'off'" {
	local head
	head="$(rs_push_release_branch 1.1.0 v1.0.0)"
	rs_set_pulls "$(rs_pr_json 42 release/v1.1.0 "$head")"
	rs_pr_json 42 release/v1.1.0 "$head" | jq 'del(.auto_merge)' >"$RS_GH/pr-42.json"
	run_revalidate
	assert_failure
	assert_output --partial "::error title=version PR unreadable::"
}

@test "fix round 1 (consumer point 4): a PR left stale with auto-merge off is refreshed by the next run" {
	local head
	head="$(rs_push_release_branch 1.1.0 v1.0.0)"
	rs_set_pulls "$(rs_pr_json 42 release/v1.1.0 "$head")"
	rs_pr_json 42 release/v1.1.0 "$head" >"$RS_GH/pr-42.json"
	run_revalidate
	assert_success
	assert_line "publish=true"
	assert_line "pr-number=42"
	assert_line "pr-head=${head}"
}

@test "fix round 1: an unchanged own PR reports its head for the post-publication binding" {
	local head
	head="$(rs_push_release_branch 1.1.0 "$BASE")"
	rs_set_pulls "$(rs_pr_json 42 release/v1.1.0 "$head")"
	run_revalidate
	assert_success
	assert_line "outcome=unchanged"
	assert_line "pr-head=${head}"
	run cat "$RS_GH/calls.log"
	refute_output --partial "pr merge"
}

@test "fix round 1: a malformed prepared tree is refused" {
	TREE="nope" run_revalidate
	assert_failure
	assert_output --partial "::error title=prepared tree unreadable::"
}

# --- fix round 2 (Sol B, Opus M1): no red exit leaves an own PR's auto-merge on

own_pr_auto_on() {
	# $1 number, $2 head ref, $3 head sha
	rs_pr_json "$1" "$2" "$3" "$RS_BOT" "$RS_REPO" main on >"$RS_GH/pr-$1.json"
}

@test "fix round 2 (Sol B): release branch unreadable after the list: red, auto-merge off" {
	local head
	head="$(rs_push_release_branch 1.1.0 v1.0.0)"
	rs_set_pulls "$(rs_pr_json 42 release/v1.1.0 "$head")"
	own_pr_auto_on 42 release/v1.1.0 "$head"
	git -C "$RS_REMOTE" update-ref -d refs/heads/release/v1.1.0
	run_revalidate
	assert_failure
	assert_output --partial "::error title=release branch unreadable::"
	assert_equal "$(jq -r '.auto_merge' "$RS_GH/pr-42.json")" "null"
}

@test "fix round 2 (Sol B): default branch moved with an own PR whose auto-merge is on: red, auto-merge off" {
	local head
	head="$(rs_push_release_branch 1.1.0 "$BASE")"
	rs_set_pulls "$(rs_pr_json 42 release/v1.1.0 "$head")"
	own_pr_auto_on 42 release/v1.1.0 "$head"
	rs_land "feat: moved while hook ran"
	run_revalidate
	assert_failure
	assert_output --partial "::error title=default branch moved::"
	assert_equal "$(jq -r '.auto_merge' "$RS_GH/pr-42.json")" "null"
}

@test "fix round 2 (Opus M1 probe A): own PR for another version: red, auto-merge off, close (not merge) instruction" {
	rs_set_pulls "$(rs_pr_json 43 release/v1.0.1 "$BASE")"
	own_pr_auto_on 43 release/v1.0.1 "$BASE"
	run_revalidate
	assert_failure
	assert_output --partial "::error title=other version PR open::"
	assert_output --partial "auto-merge was turned off on #43; close #43"
	refute_output --partial "Merge #43"
	run cat "$RS_GH/calls.log"
	assert_output --partial "pr merge 43 --repo ${RS_REPO} --disable-auto"
	assert_equal "$(jq -r '.auto_merge' "$RS_GH/pr-43.json")" "null"
}

@test "fix round 2 (Opus M1 probe B): own PR whose branch differs from the API head: red, auto-merge off" {
	local head
	head="$(rs_push_release_branch 1.1.0 v1.0.0)"
	# By a person: the workflow's own commit there is a missed push (#2219).
	rs_commit_json "$head" "chore(release): version 1.1.0" alice >"$RS_GH/commit-${head}.json"
	rs_set_pulls "$(rs_pr_json 42 release/v1.1.0 "$BASE")"
	own_pr_auto_on 42 release/v1.1.0 "$BASE"
	run_revalidate RS_RETRY_DELAY=0
	assert_failure
	assert_output --partial "::error title=release branch moved::"
	assert_equal "$(jq -r '.auto_merge' "$RS_GH/pr-42.json")" "null"
}

# GitHub missed a push (#2219): own PR 42 stays at its earlier commit, with
# auto-merge on, and the branch is at a later one. Sets BEHIND and HEAD.
missed_push() {
	BEHIND="$(rs_push_release_branch 1.1.0 v1.0.0 "an earlier run")"
	HEAD="$(rs_push_release_branch 1.1.0 "$BASE" "the push GitHub missed")"
	rs_set_pulls "$(rs_pr_json 42 release/v1.1.0 "$BEHIND")"
	own_pr_auto_on 42 release/v1.1.0 "$BEHIND"
}

# Stand in for the wait: what happens while the step sleeps is <script>.
during_the_wait() {
	printf '#!/usr/bin/env bash\necho "$1" >>"$RS_GH/waited"\n%s\n' "$1" >"${BATS_TEST_TMPDIR}/bin/sleep"
	chmod +x "${BATS_TEST_TMPDIR}/bin/sleep"
}

@test "#2219 a PR that stays behind its branch is closed with a word, and its replacement may be published" {
	missed_push
	during_the_wait ""
	run_revalidate GITHUB_RUN_ID=555
	assert_success
	assert_line "publish=true"
	assert_line "pr-number="
	assert_line "superseded-pr=42"
	assert_line "superseded-version=1.1.0"
	assert_line "expected-head=${HEAD}"
	assert_equal "$(cat "$RS_GH/waited")" "30"
	assert_equal "$(jq -r '[.state, (.merged | tostring), (.auto_merge | tostring)] | join(" ")' "$RS_GH/pr-42.json")" "closed false null"
	assert_equal "$(git -C "$RS_REMOTE" rev-parse release/v1.1.0)" "$HEAD"
	run grep -F "pr close 42 " "$RS_GH/calls.log"
	assert_output --partial "GitHub missed a push to \`release/v1.1.0\`. The branch is at ${HEAD}, and this pull request stayed at ${BEHIND}"
	assert_output --partial "/actions/runs/555"
	# A later step finds this comment by its first line too (#2241).
	assert_equal "$(jq -r '.[].body' "$RS_GH/comments-42.json" | head -1)" "<!-- lgtm-ci:version-pr-closed -->"
}

@test "#2219 with supersede the new PR is published from exactly the head that was proven" {
	missed_push
	run_revalidate RS_RETRY_DELAY=0 BUMP_CHANGE=supersede
	assert_success
	assert_line "superseded-pr=42"
	assert_line "expected-head=${HEAD}"
}

@test "#2219 a PR that catches up during the wait is refreshed, not replaced" {
	missed_push
	during_the_wait "sed -i.bak 's/${BEHIND}/${HEAD}/' \"\$RS_GH/pulls.json\" \"\$RS_GH/pr-42.json\""
	run_revalidate
	assert_success
	assert_line "pr-number=42"
	assert_line "pr-head=${HEAD}"
	refute_output --partial "superseded-pr="
	run grep -c "^pr close" "$RS_GH/calls.log"
	assert_output "0"
}

@test "#2219 a branch that moves during the wait is red, and nothing is closed" {
	missed_push
	during_the_wait 'git -C "$RS_REMOTE" update-ref refs/heads/release/v1.1.0 main'
	run_revalidate
	assert_failure
	assert_output --partial "release/v1.1.0 changed while version PR #42 was read."
	assert_output --partial "Re-run all jobs of this run"
	assert_equal "$(jq -r '[.state, (.auto_merge | tostring)] | join(" ")' "$RS_GH/pr-42.json")" "open null"
}

@test "#2219 anybody else's commit on the branch is red, says what helps, and nothing is closed" {
	missed_push
	rs_commit_json "$HEAD" "chore(release): version 1.1.0" "$RS_BOT" alice >"$RS_GH/commit-${HEAD}.json"
	run_revalidate RS_RETRY_DELAY=0
	assert_failure
	assert_output --partial "::error title=release branch moved::branch release/v1.1.0 exists at ${HEAD} while version PR #42 is at ${BEHIND}"
	# GitHub refuses to delete the branch of an open PR, so closing comes first.
	assert_output --partial "Move anything the branch holds elsewhere, close that pull request, then delete or rename the branch, then re-run all jobs"
	refute_output --partial "Delete or rename the branch ("
	assert_equal "$(jq -r '[.state, (.auto_merge | tostring)] | join(" ")' "$RS_GH/pr-42.json")" "open null"
	assert_equal "$(git -C "$RS_REMOTE" rev-parse release/v1.1.0)" "$HEAD"
}

# A person pushes right before read <n> of PR 42: the branch has their commit,
# and with "both" GitHub shows it on the PR as well. Sets PERSON.
push_before_read() {
	PERSON="$(rs_push_release_branch 1.1.0 "$BASE" "a person's change")"
	git -C "$RS_REMOTE" update-ref refs/heads/release/v1.1.0 "$HEAD"
	rs_commit_json "$PERSON" "fix: by hand" alice alice >"$RS_GH/commit-${PERSON}.json"
	mv "${BATS_TEST_TMPDIR}/bin/gh" "${BATS_TEST_TMPDIR}/bin/gh-real"
	cat >"${BATS_TEST_TMPDIR}/bin/gh" <<-EOF
		#!/usr/bin/env bash
		if [[ "\$*" == "api repos/${RS_REPO}/pulls/42" ]]; then
			n=\$((\$(cat "$RS_GH/n" 2>/dev/null || echo 0) + 1))
			echo "\$n" >"$RS_GH/n"
			if ((n == $1)) && ! grep -q "^pr close" "$RS_GH/calls.log"; then
				git -C "$RS_REMOTE" update-ref refs/heads/release/v1.1.0 $PERSON
				[[ "$2" != both ]] || sed -i.bak 's/$BEHIND/$PERSON/' "$RS_GH/pulls.json" "$RS_GH/pr-42.json"
				touch "$RS_GH/pushed"
			fi
		fi
		exec gh-real "\$@"
	EOF
	chmod +x "${BATS_TEST_TMPDIR}/bin/gh"
}

@test "#2219 a person's push before any read of the PR: it is not closed and nothing is published" {
	local read shown pushed=0
	missed_push
	for shown in branch both; do
		for read in 1 2 3 4 5; do
			rm -f "$RS_GH"/{n,pushed,pr-42.reads,calls.log} "${BATS_TEST_TMPDIR}/bin/gh-real"
			rs_stub_gh
			missed_push
			push_before_read "$read" "$shown"
			run_revalidate RS_RETRY_DELAY=0
			# The later reads come after the closing.
			[[ -f "$RS_GH/pushed" ]] || continue
			pushed=$((pushed + 1))
			echo "push before read ${read}, seen on: ${shown}" >&2
			assert_failure
			refute_output --partial "publish=true"
			run grep "^pr close" "$RS_GH/calls.log"
			refute_output
		done
	done
	# Both reads around the hold, and the last one before the closing.
	((pushed >= 6))
}

@test "#2219 a release tagged during the wait: the PR stays open and nothing is published" {
	missed_push
	local baseline
	baseline="$(rs_record_baseline)"
	during_the_wait 'git -C "$RS_REMOTE" tag v1.0.1 main'
	run_revalidate BUMP_CHANGE=supersede PUBLISH_GUARD=true RELEASE_BASELINE="$baseline"
	assert_failure
	assert_output --partial "::error title=release baseline changed::"
	refute_output --partial "publish=true"
	assert_equal "$(jq -r '[.state, (.auto_merge | tostring)] | join(" ")' "$RS_GH/pr-42.json")" "open null"
}

@test "#2219 a commit on the default branch during the wait: nothing is closed or published" {
	missed_push
	during_the_wait 'git -C "$RS_OTHER" commit -q --allow-empty -m "fix: meanwhile" && git -C "$RS_OTHER" push -q origin main'
	run_revalidate
	assert_failure
	assert_output --partial "::error title=default branch moved::"
	assert_equal "$(jq -r .state "$RS_GH/pr-42.json")" "open"
}

@test "#2219 a draft that stayed behind is not replaced by a PR that could merge" {
	local bump draft
	for bump in refuse supersede; do
		# Without the field nothing is known, and that is no "not a draft".
		for draft in '.draft = true' 'del(.draft)'; do
			missed_push
			jq "$draft" "$RS_GH/pr-42.json" >"$RS_GH/tmp" && mv "$RS_GH/tmp" "$RS_GH/pr-42.json"
			run_revalidate RS_RETRY_DELAY=0 BUMP_CHANGE="$bump"
			assert_failure
			assert_output --partial "::error title=version PR is a draft::version PR #42 is a draft"
			assert_output --partial "Mark it as ready for review, or close it"
			refute_output --partial "publish=true"
			assert_equal "$(jq -r '[.state, (.auto_merge | tostring)] | join(" ")' "$RS_GH/pr-42.json")" "open null"
		done
	done
}

@test "#2219 a draft: a PR that becomes one before any read is never closed after that read" {
	local after seen=0 reads
	for after in 1 2 3 4; do
		rm -f "$RS_GH"/{pr-42.reads,calls.log}
		missed_push
		jq '.draft = true | .auto_merge = null' "$RS_GH/pr-42.json" >"$RS_GH/pr-42.next.json"
		echo "$after" >"$RS_GH/pr-42.swap-after"
		run_revalidate RS_RETRY_DELAY=0
		echo "draft after read ${after}" >&2
		reads="$(sed '/^pr close/,$d' "$RS_GH/calls.log" | grep -c "pulls/42$")"
		# The read that showed the draft came after the closing.
		((reads > after)) || continue
		seen=$((seen + 1))
		assert_failure
		assert_output --partial "::error title=version PR is a draft::"
		refute_output --partial "publish=true"
		run grep "^pr close" "$RS_GH/calls.log"
		refute_output
	done
	# After the first read, and right before the closing.
	((seen >= 2))
}

@test "#2219 a draft is not closed when the default branch is called ready" {
	missed_push
	git -C "$RS_REMOTE" branch ready main
	rs_pr_json 42 release/v1.1.0 "$BEHIND" "$RS_BOT" "$RS_REPO" ready | jq '.draft = true' >"$RS_GH/pr-42.json"
	rs_set_pulls "$(cat "$RS_GH/pr-42.json")"
	run_revalidate RS_RETRY_DELAY=0 DEFAULT_BRANCH=ready
	assert_failure
	assert_output --partial "::error title=version PR is a draft::"
	refute_output --partial "publish=true"
	assert_equal "$(jq -r .state "$RS_GH/pr-42.json")" "open"
}

@test "#2219 a PR in the merge queue is not closed" {
	missed_push
	jq -n '{data: {repository: {pullRequest: {number: 42, mergeQueueEntry: {position: 1, state: "QUEUED"}}}}}' \
		>"$RS_GH/queue-42.json"
	run_revalidate RS_RETRY_DELAY=0
	assert_failure
	assert_output --partial "::error title=version PR queued::"
	run grep -c "^pr close" "$RS_GH/calls.log"
	assert_output "0"
}

@test "fix round 2 (Opus M1 probe C): two own PRs: both held off, red" {
	rs_set_pulls "$(rs_pr_json 42 release/v1.1.0 "$BASE")" "$(rs_pr_json 43 release/v1.1.1 "$BASE")"
	own_pr_auto_on 42 release/v1.1.0 "$BASE"
	own_pr_auto_on 43 release/v1.1.1 "$BASE"
	run_revalidate
	assert_failure
	assert_output --partial "::error title=several version PRs open::"
	assert_equal "$(jq -r '.auto_merge' "$RS_GH/pr-42.json")" "null"
	assert_equal "$(jq -r '.auto_merge' "$RS_GH/pr-43.json")" "null"
}

@test "fix round 2: an unchanged own PR keeps its auto-merge (positive no-op untouched)" {
	local head
	head="$(rs_push_release_branch 1.1.0 "$BASE")"
	rs_set_pulls "$(rs_pr_json 42 release/v1.1.0 "$head")"
	own_pr_auto_on 42 release/v1.1.0 "$head"
	run_revalidate
	assert_success
	assert_line "outcome=unchanged"
	assert_equal "$(jq -r '.auto_merge.merge_method' "$RS_GH/pr-42.json")" "squash"
}

# --- fix round 2 (Sol C): never change a PR that is no longer the workflow's own

@test "fix round 2 (Sol C): listed into main but the detail says develop: left untouched, red" {
	local head
	head="$(rs_push_release_branch 1.1.0 v1.0.0)"
	rs_set_pulls "$(rs_pr_json 42 release/v1.1.0 "$head")"
	rs_pr_json 42 release/v1.1.0 "$head" "$RS_BOT" "$RS_REPO" develop on >"$RS_GH/pr-42.json"
	run_revalidate
	assert_failure
	assert_output --partial "::error title=not the workflow's own PR::"
	refute_output --partial "publish=true"
	run cat "$RS_GH/calls.log"
	refute_output --partial "--disable-auto"
	assert_equal "$(jq -r '.auto_merge.merge_method' "$RS_GH/pr-42.json")" "squash"
}

@test "fix round 2 (Sol C): a PR whose detail shows another author is not held either" {
	rs_set_pulls "$(rs_pr_json 43 release/v1.0.1 "$BASE")"
	rs_pr_json 43 release/v1.0.1 "$BASE" octo-human "$RS_REPO" main on >"$RS_GH/pr-43.json"
	run_revalidate
	assert_failure
	run cat "$RS_GH/calls.log"
	refute_output --partial "--disable-auto"
	assert_equal "$(jq -r '.auto_merge.merge_method' "$RS_GH/pr-43.json")" "squash"
}

# --- fix round 2 (Sol D): built-in line-ending conversion keeps equivalence

@test "fix round 2 (Sol D): with '*.txt text eol=crlf' an equivalent own PR is unchanged" {
	rs_land_crlf_attributes
	BASE="$(rs_remote_tip)"
	# The checked-out file has CRLF bytes; its committed blob is LF.
	run od -c "${RS_WORK}/file.txt"
	assert_output --partial '\r'
	echo "release 1.1.0" >"${RS_WORK}/CHANGELOG.md"
	TREE="$(rs_prepared_tree)"
	local head
	head="$(rs_push_release_branch 1.1.0 "$BASE")"
	rs_set_pulls "$(rs_pr_json 42 release/v1.1.0 "$head")"
	rs_pr_json 42 release/v1.1.0 "$head" "$RS_BOT" "$RS_REPO" main on >"$RS_GH/pr-42.json"
	run_revalidate
	assert_success
	assert_line "outcome=unchanged"
	# Unchanged, so the workflow passes REFUSE_QUEUED=false: a queued PR is a
	# green no-op (merge-queue strict tests), and auto-merge is left as is.
	assert_line "publish=false"
	assert_equal "$(jq -r '.auto_merge.merge_method' "$RS_GH/pr-42.json")" "squash"
}

# --- final fixes ---------------------------------------------------------------

# The value GitHub keeps for a step output written several times: the last.
last_failure_reason() {
	sed -n 's/^failure-reason=//p' "$GITHUB_OUTPUT" | tail -n 1
}

@test "final fixes (item 7): when the trap's own hold fails, the original reason stays first and the second is appended" {
	local head
	head="$(rs_push_release_branch 1.1.0 "$BASE")"
	rs_set_pulls "$(rs_pr_json 42 release/v1.1.0 "$head")"
	own_pr_auto_on 42 release/v1.1.0 "$head"
	touch "$RS_GH/sticky-auto"
	rs_land "feat: moved while hook ran"
	run_revalidate
	assert_failure
	assert_output --partial "::error title=default branch moved::"
	assert_output --partial "::error title=auto-merge still on::"
	assert_equal "$(last_failure_reason)" "default-branch-moved, then auto-merge-still-on"
}

@test "final fixes (Opus T2): a TERM while revalidation reads the remote still turns the own PR's auto-merge off" {
	local head
	head="$(rs_push_release_branch 1.1.0 "$BASE")"
	rs_set_pulls "$(rs_pr_json 42 release/v1.1.0 "$head")"
	own_pr_auto_on 42 release/v1.1.0 "$head"
	mkdir -p "${BATS_TEST_TMPDIR}/slow"
	cat >"${BATS_TEST_TMPDIR}/slow/git" <<'SLOW'
#!/usr/bin/env bash
for arg in "$@"; do
	if [[ "$arg" == "ls-remote" ]]; then
		echo "$$" >"$BATS_TEST_TMPDIR/in-ls-remote"
		exec sleep 30
	fi
done
exec "$REAL_GIT" "$@"
SLOW
	chmod +x "${BATS_TEST_TMPDIR}/slow/git"
	(
		cd "$RS_WORK" &&
			exec env REPO="$RS_REPO" DEFAULT_BRANCH=main BASE_SHA="$BASE" PREPARED_TREE="$TREE" \
				NEXT_VERSION=1.1.0 TAG_PREFIX=v BRANCH_PREFIX=release/v BRANCH=release/v1.1.0 \
				RELEASE_AUTHOR="$RS_BOT" REAL_GIT="$(command -v git)" PATH="${BATS_TEST_TMPDIR}/slow:$PATH" "$SCRIPT"
	) >"${BATS_TEST_TMPDIR}/revalidate.log" 2>&1 &
	local pid=$! i
	for i in $(seq 1 100); do
		[[ -s "${BATS_TEST_TMPDIR}/in-ls-remote" ]] && break
		sleep 0.1
	done
	assert_file_exists "${BATS_TEST_TMPDIR}/in-ls-remote"
	# The script first, while it waits for the blocked remote read: without
	# its TERM trap bash dies here and never holds. Then the blocked child.
	kill -TERM "$pid" 2>/dev/null || true
	sleep 0.5
	kill -TERM "$(cat "${BATS_TEST_TMPDIR}/in-ls-remote")" 2>/dev/null || true
	pkill -TERM -P "$pid" 2>/dev/null || true
	wait "$pid" || true
	assert_equal "$(jq -r '.auto_merge' "$RS_GH/pr-42.json")" "null"
}

@test "final fixes (Opus T2): TERM reaching the blocked child first, then the script, does not abort the hold" {
	local head
	head="$(rs_push_release_branch 1.1.0 "$BASE")"
	rs_set_pulls "$(rs_pr_json 42 release/v1.1.0 "$head")"
	own_pr_auto_on 42 release/v1.1.0 "$head"
	mkdir -p "${BATS_TEST_TMPDIR}/slow"
	cat >"${BATS_TEST_TMPDIR}/slow/git" <<'SLOW'
#!/usr/bin/env bash
for arg in "$@"; do
	if [[ "$arg" == "ls-remote" ]]; then
		echo "$$" >"$BATS_TEST_TMPDIR/in-ls-remote"
		exec sleep 30
	fi
done
exec "$REAL_GIT" "$@"
SLOW
	chmod +x "${BATS_TEST_TMPDIR}/slow/git"
	(
		cd "$RS_WORK" &&
			exec env REPO="$RS_REPO" DEFAULT_BRANCH=main BASE_SHA="$BASE" PREPARED_TREE="$TREE" \
				NEXT_VERSION=1.1.0 TAG_PREFIX=v BRANCH_PREFIX=release/v BRANCH=release/v1.1.0 \
				RELEASE_AUTHOR="$RS_BOT" REAL_GIT="$(command -v git)" PATH="${BATS_TEST_TMPDIR}/slow:$PATH" "$SCRIPT"
	) >"${BATS_TEST_TMPDIR}/revalidate.log" 2>&1 &
	local pid=$! i
	for i in $(seq 1 100); do
		[[ -s "${BATS_TEST_TMPDIR}/in-ls-remote" ]] && break
		sleep 0.1
	done
	assert_file_exists "${BATS_TEST_TMPDIR}/in-ls-remote"
	# Children first, then the script, back to back: the failed read starts
	# the EXIT hold while the script's TERM is still pending. Without the
	# guard in the hold, that pending TERM aborts it before its first call.
	pkill -TERM -P "$pid" 2>/dev/null || true
	kill -TERM "$(cat "${BATS_TEST_TMPDIR}/in-ls-remote")" 2>/dev/null || true
	kill -TERM "$pid" 2>/dev/null || true
	wait "$pid" || true
	assert_equal "$(jq -r '.auto_merge' "$RS_GH/pr-42.json")" "null"
}

@test "#2064 run 51856038560: after version 0.44.125 was computed, only a proven successor avoids the rerun" {
	rs_land "fix: merged while preparing"
	run_revalidate NEXT_VERSION=0.44.125 BRANCH=release/v0.44.125
	assert_failure
	assert_output --partial "main moved from $BASE to $(rs_remote_tip) after version 0.44.125 was computed. Nothing was published. Re-run all jobs of this run (not only the failed jobs): it recomputes on the current main tip."
	rs_newer_push "$BASE"
	run_revalidate NEXT_VERSION=0.44.125 BRANCH=release/v0.44.125
	assert_success
	assert_line "publish=false"
	assert_line "outcome=handover"
	assert_line "pr-number="
	assert_output --partial "/actions/runs/12346"
	assert_file_not_exists "$RS_GH/token-leaked"
}

@test "#2064 ambiguous, stale, unrelated or inactive runs never take over" {
	rs_land "feat: concurrent push"
	local change
	for change in '.workflow_id = 89' '.path = ".github/workflows/other.yml"' '.head_branch = "dev"' \
		'.event = "workflow_dispatch"' '.run_number = 1' '.run_attempt = 2' '.run_number = "2"' '.id = 12345' \
		'.head_repository.full_name = "fork/widget"' '.status = "waiting"' '.status = "completed"' \
		'.conclusion = "cancelled"' 'del(.conclusion)' ".head_sha = \"$BASE\"" 'del(.id)'; do
		rs_newer_push "$BASE"
		jq ".workflow_runs[0] |= ($change)" "$RS_GH/runs.json" >"$RS_GH/tmp"
		mv "$RS_GH/tmp" "$RS_GH/runs.json"
		run_revalidate
		assert_failure
		assert_output --partial "default branch moved"
		refute_output --partial "outcome=handover"
	done
}

@test "#2064 an escaped, split or commented expression in the caller's inputs is not a static release path" {
	local caller="$RS_OTHER/.github/workflows/version.yml" line
	cp "$caller" "$BATS_TEST_TMPDIR/caller.yml"
	# The last two are split by an escaped line break, LF and CRLF.
	# shellcheck disable=SC2016 # literal workflow expressions
	for line in '      tag-prefix: "\u0024{{ github.actor }}"' '      # ${{ github.actor }}' \
		$'      tag-prefix: "$\\\n        {{ github.actor }}"' \
		$'      tag-prefix: "$\\\r\n        {{ github.actor }}"'; do
		cp "$BATS_TEST_TMPDIR/caller.yml" "$caller"
		printf '%s\n' "$line" >>"$caller"
		git -C "$RS_OTHER" commit -qam 'ci: dynamic input'
		git -C "$RS_OTHER" push -q origin main
		BASE="$(rs_remote_tip)"
		rs_sync_work
		rs_land "fix: concurrent push"
		rs_newer_push "$BASE"
		run_revalidate
		assert_failure
		refute_output --partial "outcome=handover"
	done
}

# The <n>th YAML example in docs/guides/<file> that calls the version PR
# workflow, with its <sha> placeholder filled in, below the usual header.
# Usage: guide_caller <file> <n>
guide_caller() {
	# shellcheck disable=SC2016 # a literal workflow expression
	printf '%s\n' 'name: Release Version PR' 'on:' '  push:' '    branches: [main]' 'concurrency:' \
		'  group: release-version-pr-${{ github.repository }}' '  cancel-in-progress: false' \
		'permissions:' '  contents: read'
	awk -v want="$2" '
		/^```yaml$/ { block = ""; inside = 1; next }
		/^```$/ && inside {
			inside = 0
			if (block ~ /reusable-release-version-pr\.yml@<sha>/ && ++seen == want) { found = 1; printf "%s", block; exit }
		}
		inside && /^jobs:$/ { block = "" }
		inside { block = block $0 "\n" }
		END { exit !found }
	' "${PROJECT_ROOT}/docs/guides/$1" | sed "s/<sha>/$(printf '1%.0s' {1..40})/"
}

# Make stdin the caller on both sides of a concurrent push, then revalidate.
revalidate_with_caller() {
	cat >"$RS_OTHER/.github/workflows/version.yml"
	git -C "$RS_OTHER" commit -qam 'ci: caller'
	git -C "$RS_OTHER" push -q origin main
	BASE="$(rs_remote_tip)"
	rs_sync_work
	rs_land "fix: concurrent push"
	rs_newer_push "$BASE"
	run_revalidate
}

@test "#2110 the single-job callers of the release guides, with secrets: inherit, hand over" {
	local example caller
	for example in "release.md 1" "release-examples.md 2"; do
		# shellcheck disable=SC2086 # a file name and a number
		caller="$(guide_caller $example)"
		assert_equal "$(grep -c '^    secrets: inherit$' <<<"$caller")" 1
		revalidate_with_caller <<<"$caller"
		assert_success
		assert_line "outcome=handover"
	done
	revalidate_with_caller <<<"${caller/secrets: inherit/secrets: inherit # the App key}"
	assert_success
	assert_line "outcome=handover"
}

# Usage: refuse_callers <caller>...
refuse_callers() {
	local caller
	for caller in "$@"; do
		assert_not_equal "$caller" ""
		revalidate_with_caller <<<"$caller"
		assert_failure
		assert_output --partial "default branch moved"
		refute_output --partial "outcome=handover"
	done
}

@test "#2110 secrets: inherit excuses no second job, condition or expression in the inputs" {
	# shellcheck disable=SC2016 # a literal workflow expression
	local caller expression='${{ github.actor }}'
	caller="$(guide_caller release.md 1)"
	assert_equal "$(grep -c 'prerelease-tag: rc.1$' <<<"$caller")" 1
	# First the guides' own two-job example and the window example, whose
	# urgent-release input is an expression.
	refuse_callers "$(guide_caller release-examples.md 1)" "$(guide_caller release-window.md 1)" \
		"$caller"$'\n    if: false' "$caller"$'\n    strategy: {}' \
		"$caller"$'\n  other:\n    runs-on: ubuntu-latest' "${caller/rc.1/$expression}"
}

@test "#2110 only the plain line secrets: inherit is accepted, no other spelling" {
	# shellcheck disable=SC2016 # literal workflow expressions
	local caller line expression='${{ github.actor }}' all='secrets: ${{ secrets }}'
	local -a callers=()
	caller="$(guide_caller release.md 1)"
	for line in 'secrets: "inherit"' 'secrets: Inherit' 'secrets: inherited' 'secrets:  inherit' \
		'secrets: inherit#x' 'secrets: &all inherit' 'secrets: !!str inherit' $'secrets: inherit\r' \
		'secrets: {}' "$all" "secrets: inherit # $expression" $'secrets: inherit\n      token: x'; do
		callers+=("${caller/secrets: inherit/"$line"}")
	done
	refuse_callers "${callers[@]}"
}

@test "#2110 an input that is a YAML alias is not a static release path" {
	# shellcheck disable=SC2016 # a literal workflow expression
	local caller line anchor='env: &env\n  BUMP: &bump ${{ github.actor }}\njobs:'
	local -a callers=()
	caller="$(guide_caller release.md 1)"
	# Quoted replacements: from bash 5.2 on, a bare & is the matched text.
	caller="${caller/jobs:/"$(printf '%b' "$anchor")"}"
	assert_equal "$(grep -cE '^env: &env$|^  BUMP: &bump ' <<<"$caller")" 2
	for line in 'prerelease-tag: *bump' $'prerelease-tag:\t*bump' $'prerelease-tag:\n        *bump' \
		$'prerelease-tag: # note\n       \t*bump' '{"prerelease-tag":*bump}' '{prerelease-tag: "a",<<: *env}' \
		'<<: *env' '<< : [*env]' $'<< :\n        - *env' $'? <<\n      : [*env]' $'? *bump\n      : rc.1'; do
		callers+=("${caller/prerelease-tag: rc.1/"$line"}")
	done
	refuse_callers "${callers[@]}"
	# Neither the unused anchors nor other special characters in a value matter.
	line='"a && b * c d*"'
	caller="${caller/rc.1/"$line"}"
	assert_equal "$(grep -cF "$line" <<<"$caller")" 1
	revalidate_with_caller <<<"$caller"
	assert_success
	assert_line "outcome=handover"
}

@test "#2064 a waiting, queued or running newer push can take over" {
	rs_land "fix: concurrent push"
	local state
	for state in pending queued in_progress; do
		rs_newer_push "$BASE"
		jq --arg state "$state" '.status = $state' "$RS_GH/newer.json" >"$RS_GH/tmp"
		mv "$RS_GH/tmp" "$RS_GH/newer.json"
		jq -s '{workflow_runs: .}' "$RS_GH/newer.json" "$RS_GH/current.json" >"$RS_GH/runs.json"
		run_revalidate
		assert_success
		assert_line "outcome=handover"
	done
}

@test "#2064 a failed lookup, malformed response or cancellation during handover stays red" {
	rs_land "fix: concurrent push"
	rs_newer_push "$BASE"
	echo 'actions/workflows/88/runs|2' >"$RS_GH/flaky"
	run_revalidate
	assert_failure
	assert_equal "$(cat "$RS_GH/flaky.1")" 2
	echo '{}' >"$RS_GH/newer.json"
	run_revalidate
	assert_failure
	jq '.workflow_runs[0] | .status = "completed" | .conclusion = "cancelled"' "$RS_GH/runs.json" >"$RS_GH/newer.json"
	run_revalidate
	assert_failure
}

@test "#2064 a changed caller or skipped release tip is not a successor" {
	rs_land "chore(release): version 2.0.0"
	rs_newer_push "$BASE"
	run_revalidate
	assert_failure
	echo '    if: false' >>"$RS_OTHER/.github/workflows/version.yml"
	git -C "$RS_OTHER" commit -qam 'ci: change release path'
	git -C "$RS_OTHER" push -q origin main
	rs_newer_push "$BASE"
	run_revalidate
	assert_failure
}

@test "#2064 a manual run hands over to nobody, though the same runs as pushes would do" {
	rs_land "fix: concurrent push"
	rs_newer_push "$BASE"
	run_revalidate
	assert_success
	assert_line "outcome=handover"
	# Everything else stays valid: both runs are now manual runs.
	local file
	for file in current newer; do
		jq '.event = "workflow_dispatch"' "$RS_GH/$file.json" >"$RS_GH/tmp"
		mv "$RS_GH/tmp" "$RS_GH/$file.json"
	done
	jq -s '{workflow_runs: .}' "$RS_GH/newer.json" "$RS_GH/current.json" >"$RS_GH/runs.json"
	run_revalidate GITHUB_EVENT_NAME=workflow_dispatch
	assert_failure
	assert_output --partial "default branch moved"
	refute_output --partial "outcome=handover"
}

@test "#2064 a running push takes over only with the earlier PR still present and held" {
	local head
	head="$(rs_push_release_branch 1.1.0 "$BASE")"
	rs_land "feat: concurrent push"
	rs_newer_push "$BASE"
	jq '.status = "in_progress"' "$RS_GH/newer.json" >"$RS_GH/tmp"
	mv "$RS_GH/tmp" "$RS_GH/newer.json"
	jq -s '{workflow_runs: .}' "$RS_GH/newer.json" >"$RS_GH/runs.json"
	run_revalidate KNOWN_PR=42
	assert_failure
	rs_set_pulls "$(rs_pr_json 42 release/v1.1.0 "$head" "$RS_BOT" "$RS_REPO" main on)"
	run_revalidate KNOWN_PR=42
	assert_success
	assert_line "publish=false"
	assert_line "outcome=handover"
	assert_equal "$(jq -r '.auto_merge' "$RS_GH/pr-42.json")" null
	assert_equal "$(grep -c 'api graphql' "$RS_GH/calls.log")" 2
	run grep -Fx 'handover-run=12346' "$GITHUB_OUTPUT"
	assert_success
}

# --- #2064: a release commit without a tag, for a caller without an opt-in ----

# 1.0.1 is merged and never tagged; a feature follows. Sets RELEASE and BASE.
untagged_release_then_feature() {
	rs_land "chore(release): version 1.0.1 (#41)"
	RELEASE="$(rs_remote_tip)"
	rs_land "feat: after the release"
	rs_sync_work
	BASE="$(rs_remote_tip)"
	TREE="$(rs_prepared_tree)"
}

@test "#2064 an untagged release of another version is named with a link, and the run goes on" {
	untagged_release_then_feature
	run_revalidate
	assert_success
	assert_line "publish=true"
	assert_output --partial "::warning title=release without a tag::v1.0.1 (${RELEASE})"
	assert_output --partial "docs/contract/release-state.md#release-commit-without-a-tag"
	run cat "$GITHUB_OUTPUT"
	assert_line "untagged-releases=v1.0.1 (${RELEASE})"
}

@test "#2064 an untagged release behind the newest release tag is not reported again" {
	rs_land "chore(release): version 1.0.1 (#41)"
	rs_land "chore(release): version 1.0.2 (#42)"
	rs_land_tag v1.0.2
	rs_land "feat: after both"
	rs_sync_work
	BASE="$(rs_remote_tip)"
	TREE="$(rs_prepared_tree)"
	run_revalidate
	assert_success
	assert_line "publish=true"
	refute_output --partial "release without a tag"
}

@test "#2064 another tag family's release is not reported" {
	untagged_release_then_feature
	jq -n '[{number: 41, head: {ref: "release/cli/v1.0.1"}}]' >"$RS_GH/commit-pulls.json"
	run_revalidate
	assert_success
	refute_output --partial "release without a tag"
	run cat "$GITHUB_OUTPUT"
	refute_output --partial "untagged-releases"
}

@test "#2064 when GitHub does not say whose release it is, it is reported with that doubt" {
	untagged_release_then_feature
	echo 1 >"$RS_GH/commit-pulls.rc"
	run_revalidate
	assert_success
	assert_line "publish=true"
	assert_output --partial "::warning title=release without a tag::v1.0.1 (${RELEASE})"
	assert_output --partial "could not be read"
	refute_output --partial "::error"
	run cat "$GITHUB_OUTPUT"
	refute_output --partial "failure-reason"
}

@test "#2064 the red answers for an untagged release link to recovery" {
	local link="docs/contract/release-state.md#release-commit-without-a-tag" baseline
	untagged_release_then_feature
	baseline="v1.0.0@$(git -C "$RS_WORK" rev-parse 'v1.0.0^{commit}')"
	run_revalidate PUBLISH_GUARD=true RELEASE_BASELINE="$baseline"
	assert_failure
	assert_output --partial "::error title=publish in flight::"
	assert_output --partial "$link"
	run_revalidate NEXT_VERSION=1.0.1 BRANCH=release/v1.0.1
	assert_failure
	assert_output --partial "::error title=release pending::"
	assert_output --partial "$link"
}

@test "#2219 the PR is closed during the wait: red for every caller, and the branch is left alone" {
	local bump
	for bump in refuse supersede; do
		missed_push
		during_the_wait "echo '[]' >\"\$RS_GH/pulls.json\""
		run_revalidate BUMP_CHANGE="$bump"
		assert_failure
		assert_output --partial "::error title=version PR not open::version PR #42 was closed, merged or replaced while this run waited"
		refute_output --partial "publish=true"
		assert_equal "$(git -C "$RS_REMOTE" rev-parse release/v1.1.0)" "$HEAD"
	done
}

@test "#2219 a release tagged during the wait stops every caller" {
	local bump guard baseline
	baseline="$(rs_record_baseline)"
	for bump in refuse supersede; do
		missed_push
		git -C "$RS_REMOTE" tag -d v1.0.1 >/dev/null 2>&1 || true
		git -C "$RS_WORK" tag -d v1.0.1 >/dev/null 2>&1 || true
		during_the_wait 'git -C "$RS_REMOTE" tag v1.0.1 main'
		guard="$([[ "$bump" == supersede ]] && echo true || echo false)"
		run_revalidate BUMP_CHANGE="$bump" PUBLISH_GUARD="$guard" RELEASE_BASELINE="$baseline" CALCULATION_BASELINE="$baseline"
		assert_failure
		assert_output --partial "::error title=release baseline changed::"
		assert_equal "$(jq -r .state "$RS_GH/pr-42.json")" "open"
	done
}

@test "#2219 a family with another prefix: each tag is compared with itself" {
	rs_land_tag cli-v3.0.0
	rs_sync_work
	local family calculation
	family="cli-v3.0.0@$(rs_remote_tip)"
	calculation="v1.0.0@$(git -C "$RS_REMOTE" rev-parse 'v1.0.0^{commit}')"
	run_revalidate TAG_PREFIX=cli-v BRANCH_PREFIX=release/cli-v BRANCH=release/cli-v1.1.0 \
		RELEASE_BASELINE="$family" CALCULATION_BASELINE="$calculation"
	assert_success
	assert_line "publish=true"
	git -C "$RS_REMOTE" tag v1.0.5 main
	run_revalidate TAG_PREFIX=cli-v BRANCH_PREFIX=release/cli-v BRANCH=release/cli-v1.1.0 \
		RELEASE_BASELINE="$family" CALCULATION_BASELINE="$calculation"
	assert_failure
	assert_output --partial "::error title=release baseline changed::version 1.1.0 was computed from release ${calculation}"
}

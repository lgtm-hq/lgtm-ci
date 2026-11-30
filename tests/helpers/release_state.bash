#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Real git remotes and a stub gh for the #910 release-state tests
#
# rs_setup_world builds:
#   $RS_REMOTE - bare "origin" with branch main, tag v1.0.0 on the first
#                commit, then one ordinary commit "feat: base change"
#   $RS_WORK   - the run's checkout (clone of origin, detached at main)
#   $RS_OTHER  - a second clone that lands commits and tags on origin
# and a stub gh on PATH driven by files under $RS_GH:
#   pulls.json / pulls.rc - reply and exit code of the open-PR list
#   pr-<n>.json           - reply of `gh api repos/<repo>/pulls/<n>`
#   sticky-auto           - when present, --disable-auto leaves auto_merge on
#   calls.log             - every gh invocation, one per line

RS_REPO="acme/widget"
RS_BOT="release-app[bot]"

rs_git_env() {
	export GIT_CONFIG_GLOBAL="${BATS_TEST_TMPDIR}/gitconfig"
	export GIT_CONFIG_NOSYSTEM=1
	git config --global user.email "test@test.com"
	git config --global user.name "Test User"
	git config --global commit.gpgsign false
	git config --global tag.gpgsign false
	git config --global init.defaultBranch main
	git config --global advice.detachedHead false
}

rs_setup_world() {
	rs_git_env
	RS_REMOTE="${BATS_TEST_TMPDIR}/origin.git"
	RS_WORK="${BATS_TEST_TMPDIR}/work"
	RS_OTHER="${BATS_TEST_TMPDIR}/other"
	RS_GH="${BATS_TEST_TMPDIR}/gh-stub"
	export RS_REMOTE RS_WORK RS_OTHER RS_GH RS_REPO RS_BOT
	git init -q --bare "$RS_REMOTE"
	git clone -q "$RS_REMOTE" "$RS_OTHER" 2>/dev/null
	(
		cd "$RS_OTHER" || exit 1
		echo one >file.txt
		git add file.txt
		git commit -q -m "feat: first"
		git tag v1.0.0
		git commit -q --allow-empty -m "feat: base change"
		git push -q origin main --tags
	)
	git clone -q "$RS_REMOTE" "$RS_WORK"
	git -C "$RS_WORK" checkout -q --detach main
	rs_stub_gh
}

# Land an ordinary or release commit on origin from the other clone.
# Usage: rs_land "<subject>"
rs_land() {
	(
		cd "$RS_OTHER" || exit 1
		git pull -q --no-rebase origin main
		git commit -q --allow-empty -m "$1"
		git push -q origin main
	)
}

# Tag a commit on origin. Usage: rs_land_tag <tag> [rev]
rs_land_tag() {
	(
		cd "$RS_OTHER" || exit 1
		git fetch -q origin
		git tag "$1" "${2:-origin/main}"
		git push -q origin "$1"
	)
}

# Print the SHA of origin/main.
rs_remote_tip() {
	git -C "$RS_REMOTE" rev-parse main
}

rs_stub_gh() {
	mkdir -p "$RS_GH" "${BATS_TEST_TMPDIR}/bin"
	echo '[]' >"$RS_GH/pulls.json"
	echo 0 >"$RS_GH/pulls.rc"
	: >"$RS_GH/calls.log"
	cat >"${BATS_TEST_TMPDIR}/bin/gh" <<'STUB'
#!/usr/bin/env bash
echo "$*" >>"$RS_GH/calls.log"
# A gh warning on stderr must never reach the parsed JSON.
[[ -f "$RS_GH/stderr-noise" ]] && echo "A new release of gh is available" >&2
case "$*" in
"api --paginate repos/"*"/pulls?state=open"*)
	cat "$RS_GH/pulls.json"
	exit "$(cat "$RS_GH/pulls.rc")"
	;;
"api repos/"*"/pulls/"*)
	all="$*"
	n="${all##*/}"
	# Without a detail file, the list entry is the detail.
	if [[ ! -f "$RS_GH/pr-$n.json" ]]; then
		jq -e --argjson n "$n" 'map(select(.number == $n)) | first' "$RS_GH/pulls.json" \
			>"$RS_GH/pr-$n.json" 2>/dev/null || { rm -f "$RS_GH/pr-$n.json"; echo "HTTP 404" >&2; exit 1; }
	fi
	cat "$RS_GH/pr-$n.json"
	# A retarget between reads: pr-<n>.next.json replaces the reply after the
	# first read, or after the read count in pr-<n>.swap-after.
	reads=$(($(cat "$RS_GH/pr-$n.reads" 2>/dev/null || echo 0) + 1))
	echo "$reads" >"$RS_GH/pr-$n.reads"
	if [[ -f "$RS_GH/pr-$n.next.json" && "$reads" -ge "$(cat "$RS_GH/pr-$n.swap-after" 2>/dev/null || echo 1)" ]]; then
		mv "$RS_GH/pr-$n.next.json" "$RS_GH/pr-$n.json"
	fi
	;;
"pr merge "*"--disable-auto"*)
	n="$(cut -d' ' -f3 <<<"$*")"
	if [[ ! -f "$RS_GH/sticky-auto" ]]; then
		jq '.auto_merge = null' "$RS_GH/pr-$n.json" >"$RS_GH/tmp" && mv "$RS_GH/tmp" "$RS_GH/pr-$n.json"
	fi
	;;
"pr close "*) exit "$(cat "$RS_GH/close.rc" 2>/dev/null || echo 0)" ;;
*) echo "unexpected gh call: $*" >&2; exit 99 ;;
esac
STUB
	chmod +x "${BATS_TEST_TMPDIR}/bin/gh"
	export PATH="${BATS_TEST_TMPDIR}/bin:$PATH"
}

# Print one pull request object.
# Usage: rs_pr_json <number> <head-ref> <head-sha> [author] [head-repo] [base] [auto]
rs_pr_json() {
	jq -n --argjson n "$1" --arg ref "$2" --arg sha "$3" \
		--arg author "${4:-$RS_BOT}" --arg repo "${5:-$RS_REPO}" \
		--arg base "${6:-main}" --arg auto "${7:-off}" '{
		number: $n, state: "open", merged: false, user: {login: $author},
		head: {ref: $ref, sha: $sha, repo: {full_name: $repo}},
		base: {ref: $base},
		auto_merge: (if $auto == "on" then {merge_method: "squash"} else null end)
	}'
}

# Set the open-PR list from rs_pr_json objects. Usage: rs_set_pulls <obj>...
rs_set_pulls() {
	printf '%s\n' "$@" | jq -s '.' >"$RS_GH/pulls.json"
}

# Push a release branch for <version> on origin whose commit has parent
# <parent> and the content of the worktree at <parent> plus a CHANGELOG
# line. Prints the head SHA.
# Usage: rs_push_release_branch <version> <parent> [content]
rs_push_release_branch() {
	(
		cd "$RS_OTHER" || exit 1
		git fetch -q origin
		git checkout -q --detach "$2"
		printf '%s\n' "${3:-release $1}" >CHANGELOG.md
		git add CHANGELOG.md
		git commit -q -m "chore(release): version $1"
		git push -q -f origin "HEAD:refs/heads/release/v$1"
		git rev-parse HEAD
		git checkout -q main
	)
}

# Merge-DAG history: from <fork-point>, commit "<subject>" on a side branch,
# then merge it into main with a merge commit (no fast-forward) and push.
# Prints the side commit's SHA.
# Usage: rs_land_side_merge <fork-point> "<subject>"
rs_land_side_merge() {
	(
		cd "$RS_OTHER" || exit 1
		git pull -q --no-rebase origin main
		git checkout -q -b side "$1"
		git commit -q --allow-empty -m "$2"
		local side
		side="$(git rev-parse HEAD)"
		git checkout -q main
		git merge -q --no-ff --no-edit side >/dev/null
		git branch -q -D side
		git push -q origin main
		printf '%s\n' "$side"
	)
}

# Run record-prepared-tree.sh in the run's checkout and print the tree.
rs_prepared_tree() {
	(cd "$RS_WORK" && GITHUB_OUTPUT=/dev/null "${PROJECT_ROOT}/scripts/ci/release/record-prepared-tree.sh" 2>/dev/null) |
		sed -n 's/^tree=//p'
}

# Land '*.txt text eol=crlf' on origin main (committed blobs stay LF; a
# checkout writes CRLF), then check it out in the run's checkout.
rs_land_crlf_attributes() {
	(
		cd "$RS_OTHER" || exit 1
		git pull -q --no-rebase origin main
		echo '*.txt text eol=crlf' >.gitattributes
		git add .gitattributes
		git commit -q -m "chore: line endings"
		git push -q origin main
	)
	rm -f "${RS_WORK}/file.txt"
	rs_sync_work
	git -C "$RS_WORK" checkout -q -- file.txt
}

# Check out the current origin main in the run's checkout with tags.
rs_sync_work() {
	git -C "$RS_WORK" fetch -q --prune origin "+refs/heads/main:refs/remotes/origin/main" "+refs/tags/*:refs/tags/*"
	git -C "$RS_WORK" checkout -q --detach origin/main
}

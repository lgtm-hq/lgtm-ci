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
#   queue-<n>.json / .rc  - reply and exit code of the merge-queue GraphQL
#                           read of PR <n> (default: not queued);
#                           queue-<n>.next.json replaces it after --disable-auto
#   disable.err           - --disable-auto fails with this message on stderr
#   disable.lost-reply    - --disable-auto takes effect, then fails once with
#                           the file's text (default: a 502)
#   flaky                 - "<substring>|<times>[|<stderr>]" lines: the first
#                           <times> calls containing <substring> fail, with
#                           <stderr> as gh's message (default: a 502; \n
#                           starts a new line)
#   commits-<n>.json / .rc - reply and exit code of the commit list of PR <n>
#                           (default: the one commit the workflow publishes,
#                           the PR head, by the release bot)
#   commit-pulls[-<sha>].json / commit-pulls.rc - reply and exit code of the
#                           pull requests of a commit (default: one PR from
#                           the release branch the commit's subject names)
#   close.rc              - exit code of `gh pr close` (non-zero: no effect)
#   close.noop            - `gh pr close` succeeds but the PR stays open
#   close.merged          - the PR merges while it is closed: it ends closed
#                           and merged
#   comment.rc            - exit code of `gh pr comment`
#   calls.log             - every gh invocation, one per line
#
# A successful `gh pr close` (#1870) marks pr-<n>.json closed and drops the
# PR from the open list, as GitHub does.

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
# Failures by call: each "<substring>|<times>[|<stderr>]" line of flaky
# makes the first <times> calls containing <substring> fail with <stderr>
# (default: gh's message for an HTTP 502).
if [[ -f "$RS_GH/flaky" ]]; then
	line_no=0
	while IFS='|' read -r pattern times message; do
		line_no=$((line_no + 1))
		[[ -n "$pattern" && "$*" == *"$pattern"* ]] || continue
		used="$(cat "$RS_GH/flaky.$line_no" 2>/dev/null || echo 0)"
		if ((used < times)); then
			echo $((used + 1)) >"$RS_GH/flaky.$line_no"
			# \n in <stderr> starts a new line, as gh prints a warning first.
			printf '%b\n' "${message:-HTTP 502: Bad Gateway (https://api.github.com/graphql)}" >&2
			exit 1
		fi
	done <"$RS_GH/flaky"
fi
# Write pr-<n>.json from the open list when a test gave no detail file.
detail_file() {
	[[ -f "$RS_GH/pr-$1.json" ]] && return 0
	jq -e --argjson n "$1" 'map(select(.number == $n)) | first' "$RS_GH/pulls.json" \
		>"$RS_GH/pr-$1.json" 2>/dev/null || { rm -f "$RS_GH/pr-$1.json"; return 1; }
}
case "$*" in
"api --paginate repos/"*"/pulls?state=open"*)
	cat "$RS_GH/pulls.json"
	exit "$(cat "$RS_GH/pulls.rc")"
	;;
"api --paginate repos/"*"/pulls/"*"/commits"*)
	all="$*"
	n="${all##*/pulls/}"
	n="${n%%/*}"
	if [[ -f "$RS_GH/commits-$n.json" ]]; then
		cat "$RS_GH/commits-$n.json"
	else
		# The one commit the workflow publishes: the PR head, by the bot,
		# with the release subject for the version in the head branch.
		detail_file "$n" || { echo "HTTP 404" >&2; exit 1; }
		jq --arg bot "$RS_BOT" '[{
			sha: .head.sha, author: {login: $bot},
			commit: {message: ("chore(release): version " + (.head.ref | sub("^.*v(?<v>[0-9]+\\.[0-9]+\\.[0-9]+.*)$"; "\(.v)")))}
		}]' "$RS_GH/pr-$n.json"
	fi
	exit "$(cat "$RS_GH/commits-$n.rc" 2>/dev/null || echo 0)"
	;;
"api repos/"*"/commits/"*"/pulls"*)
	# Pull requests of a commit (#1870): commit-pulls-<sha>.json, else
	# commit-pulls.json for any commit, else the release branch the
	# commit's subject names (this tag family's own release). A commit
	# that is not a release commit came from no pull request: [].
	all="$*"
	sha="${all##*/commits/}"
	sha="${sha%%/*}"
	if [[ -f "$RS_GH/commit-pulls-$sha.json" ]]; then
		cat "$RS_GH/commit-pulls-$sha.json"
	elif [[ -f "$RS_GH/commit-pulls.json" ]]; then
		cat "$RS_GH/commit-pulls.json"
	else
		subject="$(git -C "$RS_REMOTE" log -1 --format=%s "$sha" 2>/dev/null)"
		version="$(sed -n -E 's/^chore\(release\): version ([^ ]+).*$/\1/p' <<<"$subject")"
		if [[ -n "$version" ]]; then
			jq -n --arg ref "release/v$version" '[{number: 1, head: {ref: $ref}}]'
		else
			echo '[]'
		fi
	fi
	exit "$(cat "$RS_GH/commit-pulls.rc" 2>/dev/null || echo 0)"
	;;
"api repos/"*"/pulls/"*)
	all="$*"
	n="${all##*/}"
	# Without a detail file, the list entry is the detail.
	detail_file "$n" || { echo "HTTP 404" >&2; exit 1; }
	cat "$RS_GH/pr-$n.json"
	# A retarget between reads: pr-<n>.next.json replaces the reply after the
	# first read, or after the read count in pr-<n>.swap-after.
	reads=$(($(cat "$RS_GH/pr-$n.reads" 2>/dev/null || echo 0) + 1))
	echo "$reads" >"$RS_GH/pr-$n.reads"
	if [[ -f "$RS_GH/pr-$n.next.json" && "$reads" -ge "$(cat "$RS_GH/pr-$n.swap-after" 2>/dev/null || echo 1)" ]]; then
		mv "$RS_GH/pr-$n.next.json" "$RS_GH/pr-$n.json"
	fi
	;;
"api graphql "*)
	# Merge-queue read of one PR: queue-<n>.json and queue-<n>.rc override
	# the default reply (not queued).
	n=""
	for arg in "$@"; do [[ "$arg" == number=* ]] && n="${arg#number=}"; done
	if [[ -f "$RS_GH/queue-$n.json" ]]; then
		cat "$RS_GH/queue-$n.json"
	else
		jq -n --argjson n "$n" '{data: {repository: {pullRequest: {number: $n, mergeQueueEntry: null}}}}'
	fi
	exit "$(cat "$RS_GH/queue-$n.rc" 2>/dev/null || echo 0)"
	;;
"pr merge "*"--disable-auto"*)
	n="$(cut -d' ' -f3 <<<"$*")"
	# GitHub refuses the mutation: disable.err is its message.
	if [[ -f "$RS_GH/disable.err" ]]; then
		cat "$RS_GH/disable.err" >&2
		exit 1
	fi
	if [[ ! -f "$RS_GH/sticky-auto" ]]; then
		jq '.auto_merge = null' "$RS_GH/pr-$n.json" >"$RS_GH/tmp" && mv "$RS_GH/tmp" "$RS_GH/pr-$n.json"
	fi
	# The PR enters the merge queue right after the write.
	if [[ -f "$RS_GH/queue-$n.next.json" ]]; then
		mv "$RS_GH/queue-$n.next.json" "$RS_GH/queue-$n.json"
	fi
	# The write took effect but its reply was lost (once), with the file's
	# text as gh's message (default: a 502).
	if [[ -f "$RS_GH/disable.lost-reply" ]]; then
		lost="$(cat "$RS_GH/disable.lost-reply")"
		rm -f "$RS_GH/disable.lost-reply"
		echo "${lost:-HTTP 502: Bad Gateway (https://api.github.com/graphql)}" >&2
		exit 1
	fi
	;;
"pr close "*)
	rc="$(cat "$RS_GH/close.rc" 2>/dev/null || echo 0)"
	[[ "$rc" == 0 ]] || exit "$rc"
	[[ -f "$RS_GH/close.noop" ]] && exit 0
	n="$(cut -d' ' -f3 <<<"$*")"
	merged=false
	[[ -f "$RS_GH/close.merged" ]] && merged=true
	if detail_file "$n"; then
		jq --argjson merged "$merged" '.state = "closed" | .merged = $merged | .auto_merge = null' \
			"$RS_GH/pr-$n.json" >"$RS_GH/tmp" && mv "$RS_GH/tmp" "$RS_GH/pr-$n.json"
	fi
	jq --argjson n "$n" 'map(select(.number != $n))' "$RS_GH/pulls.json" >"$RS_GH/tmp" &&
		mv "$RS_GH/tmp" "$RS_GH/pulls.json"
	;;
"pr comment "*) exit "$(cat "$RS_GH/comment.rc" 2>/dev/null || echo 0)" ;;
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

# Stand in for the publication step (#1870): push the release branch for
# <version> on <parent> and make it open own PR <number>, replacing an
# earlier entry with that number and keeping every other open PR. Every
# staged reply for that number (detail, retarget, queue, commits) is
# cleared, so one phase's fixture never answers the next. Prints the head
# SHA.
# Usage: rs_publish_pr <number> <version> <parent> [content] [auto]
rs_publish_pr() {
	local head entry
	head="$(rs_push_release_branch "$2" "$3" "${4:-release $2}")"
	entry="$(rs_pr_json "$1" "release/v$2" "$head" "" "" "" "${5:-off}")"
	rm -f "$RS_GH/pr-$1.json" "$RS_GH/pr-$1.reads" "$RS_GH/pr-$1.next.json" \
		"$RS_GH/pr-$1.swap-after" "$RS_GH/queue-$1.json" "$RS_GH/queue-$1.next.json" \
		"$RS_GH/commits-$1.json"
	jq --argjson pr "$entry" 'map(select(.number != $pr.number)) + [$pr]' "$RS_GH/pulls.json" \
		>"$RS_GH/tmp" && mv "$RS_GH/tmp" "$RS_GH/pulls.json"
	printf '%s\n' "$head"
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

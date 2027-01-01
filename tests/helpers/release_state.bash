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
#                           the PR head, by the release bot, signed by GitHub)
#   unsigned              - when present, GitHub reports the App's commits
#                           without a signature (no web commit signing)
#   account.json / .rc    - reply and exit code for the bot's account (default:
#                           a bot with the id RS_APP_ACCOUNT_THERE)
#   events-<n>.json / .rc - reply and exit code of the event list of PR <n>
#                           (default: no events). Nothing reads it any more:
#                           the stub answers so that a test can show that
#   commit-<sha>.json / commit.read.rc - reply and exit code of one commit
#                           (default: the commit on origin as the App's own)
#   commit-pulls[-<sha>].json / commit-pulls.rc - reply and exit code of the
#                           pull requests of a commit (default: one PR from
#                           the release branch the commit's subject names);
#                           several JSON arrays in the file are several pages
#
# Publication through the API (#1870, publish-version-pr.sh) writes real
# objects to origin: blobs, the tree and a commit nothing points at; the
# script's own fetch and lease-protected branch write then run against
# origin. A pull request is opened into pulls.json (numbers from next-pr,
# default 90) or patched (patched-<n>.json); labels land in labels.json.
#   blob.corrupt / tree.corrupt - GitHub stores another object than was sent
#   commit.rc             - exit code of the commit creation (it then fails)
#   commit.date           - time of the commit GitHub creates; with it two
#                           publications of one tree build the identical commit
#   commit.verification   - what the commit creation says about the signature:
#                           a JSON value, or "absent" for a reply without it
#   on-commit             - script run on origin right after the commit was
#                           created, before the branch is written
#   create.rc             - exit code of the pull request creation
#   close.rc              - exit code of `gh pr close` (non-zero: no effect)
#   close.noop            - `gh pr close` succeeds but the PR stays open
#   close.merged          - the PR merges while it is closed: it ends closed
#                           and merged
#   comments-<n>.json     - the comments of PR <n> (default: none). Closing a PR
#                           with a comment adds one; writes change the file
#   comment.rc            - exit code of writing a comment
#   calls.log             - every gh invocation, one per line
#
# A successful `gh pr close` (#1870) marks pr-<n>.json closed and drops the
# PR from the open list, as GitHub does.

RS_REPO="acme/widget"
RS_BOT="release-app[bot]"
# The id of the bot's account. rs_commit_json gives every other login another one.
RS_APP_ACCOUNT_THERE=4242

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
	export RS_REMOTE RS_WORK RS_OTHER RS_GH RS_REPO RS_BOT RS_APP_ACCOUNT_THERE
	git init -q --bare "$RS_REMOTE"
	# As on GitHub: a commit made through the API can be fetched by its SHA
	# before any branch points at it.
	git -C "$RS_REMOTE" config uploadpack.allowAnySHA1InWant true
	git clone -q "$RS_REMOTE" "$RS_OTHER" 2>/dev/null
	(
		cd "$RS_OTHER" || exit 1
		echo one >file.txt
		if [[ "${1:-}" == release ]]; then
			mkdir -p .github/workflows
			cat >.github/workflows/version.yml <<'CALLER'
on: [push]
jobs:
  release:
    uses: example/tools/.github/workflows/reusable-release-version-pr.yml@1111111111111111111111111111111111111111
    with:
      max-bump: minor
CALLER
			git add .github/workflows/version.yml
		fi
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
echo "${*//$'\n'/ }" >>"$RS_GH/calls.log"
if [[ -f "$RS_GH/runs.json" ]]; then
	[[ -z "${RUN_LOOKUP_TOKEN:-}" ]] || touch "$RS_GH/token-leaked"
	case "$*" in
	"api repos/$RS_REPO/actions/"*)
		[[ "$GH_TOKEN" == job-read ]] || exit 97
		;;
	*) [[ "$GH_TOKEN" == release-app ]] || exit 96 ;;
	esac
fi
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
# GitHub's verification of a commit the App created: signed, or with the
# "unsigned" flag none at all (an instance without web commit signing).
signature() {
	if [[ -f "$RS_GH/unsigned" ]]; then
		echo '{"verified": false, "reason": "unsigned"}'
	else
		echo '{"verified": true, "reason": "valid"}'
	fi
}
# Add a comment of the bot to PR <n>.
add_comment() {
	local file="$RS_GH/comments-$1.json"
	[[ -f "$file" ]] || echo '[]' >"$file"
	jq --arg bot "$RS_BOT" --arg body "$2" \
		'. + [{id: (900 + length), user: {login: $bot, id: 77}, body: $body}]' "$file" >"$RS_GH/tmp" &&
		mv "$RS_GH/tmp" "$file"
}
# Write pr-<n>.json from the open list when a test gave no detail file.
detail_file() {
	[[ -f "$RS_GH/pr-$1.json" ]] && return 0
	jq -e --argjson n "$1" 'map(select(.number == $n)) | first' "$RS_GH/pulls.json" \
		>"$RS_GH/pr-$1.json" 2>/dev/null || { rm -f "$RS_GH/pr-$1.json"; return 1; }
}
case "$*" in
"api repos/$RS_REPO/actions/runs/12345") cat "$RS_GH/current.json" ;;
"api repos/$RS_REPO/actions/workflows/88/runs?"*) cat "$RS_GH/runs.json" ;;
"api repos/$RS_REPO/actions/runs/12346") cat "$RS_GH/newer.json" ;;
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
		# signed by GitHub for it (unsigned with the "unsigned" flag), with
		# the release subject for the version in the head branch.
		detail_file "$n" || { echo "HTTP 404" >&2; exit 1; }
		jq --arg bot "$RS_BOT" --argjson id "$RS_APP_ACCOUNT_THERE" --argjson signature "$(signature)" '[{
			sha: .head.sha, author: {login: $bot, id: $id}, committer: {login: $bot, id: $id},
			commit: {
				message: ("chore(release): version " + (.head.ref | sub("^.*v(?<v>[0-9]+\\.[0-9]+\\.[0-9]+.*)$"; "\(.v)"))),
				verification: $signature
			}
		}]' "$RS_GH/pr-$n.json"
	fi
	exit "$(cat "$RS_GH/commits-$n.rc" 2>/dev/null || echo 0)"
	;;
"api --paginate repos/"*"/issues/"*"/events"*)
	# GitHub's event record of a pull request: events-<n>.json, else none.
	all="$*"
	n="${all##*/issues/}"
	n="${n%%/*}"
	if [[ -f "$RS_GH/events-$n.json" ]]; then
		cat "$RS_GH/events-$n.json"
	else
		echo '[]'
	fi
	exit "$(cat "$RS_GH/events-$n.rc" 2>/dev/null || echo 0)"
	;;
"api --method POST repos/"*"/git/blobs --input "*)
	body="${*: -1}"
	sha="$(jq -r '.content' "$body" | base64 --decode | git -C "$RS_REMOTE" hash-object -w --stdin)"
	# blob.corrupt: GitHub stores something else than was sent.
	[[ -f "$RS_GH/blob.corrupt" ]] && sha="0000000000000000000000000000000000000000"
	jq -n --arg sha "$sha" '{sha: $sha}'
	;;
"api --method POST repos/"*"/git/trees --input "*)
	# base_tree plus the entries, as GitHub builds it; a null sha deletes.
	body="${*: -1}"
	export GIT_INDEX_FILE="$RS_GH/tree-index"
	rm -f "$GIT_INDEX_FILE"
	git -C "$RS_REMOTE" read-tree "$(jq -r '.base_tree' "$body")"
	# Mode 0 removes the path, as --index-info reads it.
	jq -r '.tree[]
		| (if .sha == null then "0 0000000000000000000000000000000000000000" else "\(.mode) \(.sha)" end)
			+ "\t" + .path' "$body" | git -C "$RS_REMOTE" update-index --index-info
	sha="$(git -C "$RS_REMOTE" write-tree)"
	[[ -f "$RS_GH/tree.corrupt" ]] && sha="0000000000000000000000000000000000000000"
	jq -n --arg sha "$sha" '{sha: $sha}'
	;;
"api --method POST repos/"*"/git/commits --input "*)
	# A commit nothing points at yet, signed for the App unless "unsigned".
	body="${*: -1}"
	[[ -f "$RS_GH/commit.rc" ]] && { echo "HTTP 500: Internal Server Error" >&2; exit "$(cat "$RS_GH/commit.rc")"; }
	tree="$(jq -r '.tree' "$body")"
	parent="$(jq -r '.parents[0]' "$body")"
	# commit.date pins the commit's time: two commits of one tree, parent and
	# message made in the same second are one and the same object.
	if [[ -f "$RS_GH/commit.date" ]]; then
		GIT_AUTHOR_DATE="$(cat "$RS_GH/commit.date")"
		GIT_COMMITTER_DATE="$GIT_AUTHOR_DATE"
		export GIT_AUTHOR_DATE GIT_COMMITTER_DATE
	fi
	sha="$(jq -r '.message' "$body" | GIT_AUTHOR_NAME="$RS_BOT" GIT_AUTHOR_EMAIL=bot@example.invalid \
		GIT_COMMITTER_NAME="$RS_BOT" GIT_COMMITTER_EMAIL=bot@example.invalid \
		git -C "$RS_REMOTE" commit-tree "$tree" -p "$parent")"
	echo "$sha" >>"$RS_GH/api-commits"
	# commit.verification replaces what GitHub says about the signature: any
	# JSON value, or the word "absent" for a reply without the field.
	verification="$(signature)"
	[[ -f "$RS_GH/commit.verification" ]] && verification="$(cat "$RS_GH/commit.verification")"
	if [[ "$verification" == "absent" ]]; then
		jq -n --arg sha "$sha" --arg tree "$tree" --arg parent "$parent" \
			'{sha: $sha, tree: {sha: $tree}, parents: [{sha: $parent}]}'
	else
		jq -n --arg sha "$sha" --arg tree "$tree" --arg parent "$parent" --argjson signature "$verification" \
			'{sha: $sha, tree: {sha: $tree}, parents: [{sha: $parent}], verification: $signature}'
	fi
	# on-commit: something happens on origin between the validation and the
	# branch write (a test's script; its output is not part of the reply).
	if [[ -f "$RS_GH/on-commit" ]]; then
		bash "$RS_GH/on-commit" >/dev/null 2>&1 || true
	fi
	;;
"api --method POST repos/"*"/pulls --input "*)
	# Open a pull request from the branch as it is on origin now.
	body="${*: -1}"
	[[ -f "$RS_GH/create.rc" ]] && { echo "HTTP 422: Validation Failed" >&2; exit "$(cat "$RS_GH/create.rc")"; }
	n="$(cat "$RS_GH/next-pr" 2>/dev/null || echo 90)"
	echo $((n + 1)) >"$RS_GH/next-pr"
	ref="$(jq -r '.head' "$body")"
	sha="$(git -C "$RS_REMOTE" rev-parse "refs/heads/$ref")"
	jq --argjson n "$n" --arg sha "$sha" --arg bot "$RS_BOT" --arg repo "$RS_REPO" '{
		number: $n, state: "open", merged: false, draft: false, user: {login: $bot}, title: .title, body: .body,
		head: {ref: .head, sha: $sha, repo: {full_name: $repo}}, base: {ref: .base}, auto_merge: null
	}' "$body" >"$RS_GH/created.json"
	jq --slurpfile pr "$RS_GH/created.json" '. + $pr' "$RS_GH/pulls.json" >"$RS_GH/tmp" && mv "$RS_GH/tmp" "$RS_GH/pulls.json"
	cat "$RS_GH/created.json"
	;;
"api --method PATCH repos/"*"/pulls/"*" --input "*)
	# Title and body of an open pull request; its head follows the branch.
	body="${*: -1}"
	all="$*"
	n="${all##*/pulls/}"
	n="${n%% *}"
	cp "$body" "$RS_GH/patched-$n.json"
	ref="$(jq -r --argjson n "$n" '.[] | select(.number == $n) | .head.ref' "$RS_GH/pulls.json")"
	sha="$(git -C "$RS_REMOTE" rev-parse "refs/heads/$ref")"
	jq --argjson n "$n" --arg sha "$sha" 'map(if .number == $n then .head.sha = $sha else . end)' \
		"$RS_GH/pulls.json" >"$RS_GH/tmp" && mv "$RS_GH/tmp" "$RS_GH/pulls.json"
	rm -f "$RS_GH/pr-$n.json"
	jq -n --argjson n "$n" '{number: $n}'
	;;
"api --method POST repos/"*"/issues/"*"/labels --input "*)
	body="${*: -1}"
	cp "$body" "$RS_GH/labels.json"
	echo '[]'
	;;
"api repos/"*"/commits/"*"/pulls"* | "api --paginate repos/"*"/commits/"*"/pulls"*)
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
"api repos/"*"/commits/"*)
	# One commit as GitHub reports it: commit-<sha>.json, else the commit on
	# origin as the App's own (author and committer the bot, signed by
	# GitHub unless "unsigned").
	all="$*"
	sha="${all##*/commits/}"
	if [[ -f "$RS_GH/commit-$sha.json" ]]; then
		cat "$RS_GH/commit-$sha.json"
	else
		message="$(git -C "$RS_REMOTE" log -1 --format=%B "$sha" 2>/dev/null)" || { echo "HTTP 404" >&2; exit 1; }
		parents="$(git -C "$RS_REMOTE" log -1 --format=%P "$sha")"
		jq -n --arg sha "$sha" --arg bot "$RS_BOT" --arg message "$message" --arg parents "$parents" \
			--argjson id "$RS_APP_ACCOUNT_THERE" --argjson signature "$(signature)" '{
			sha: $sha, author: {login: $bot, id: $id}, committer: {login: $bot, id: $id},
			parents: ($parents | split(" ") | map(select(length > 0) | {sha: .})),
			commit: {message: $message, verification: $signature}
		}'
	fi
	exit "$(cat "$RS_GH/commit.read.rc" 2>/dev/null || echo 0)"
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
"api graphql "*"viewer { login databaseId }"*)
	[[ ! -f "$RS_GH/viewer.refused" ]] || { echo "HTTP 403: Resource not accessible" >&2; exit 1; }
	jq -n --arg bot "$RS_BOT" '{data: {viewer: {login: $bot, databaseId: 77}}}'
	;;
"api --paginate "*"/issues/"*"/comments?per_page=100")
	all="$*"
	n="${all##*/issues/}"
	cat "$RS_GH/comments-${n%%/*}.json" 2>/dev/null || echo '[]'
	;;
"api -X POST "*"/issues/"*"/comments -f body="* | "api -X PATCH "*"/issues/comments/"*" -f body="*)
	rc="$(cat "$RS_GH/comment.rc" 2>/dev/null || echo 0)"
	[[ "$rc" == 0 ]] || exit "$rc"
	all="$*"
	if [[ "$3" == POST ]]; then
		n="${all##*/issues/}"
		add_comment "${n%%/*}" "${all#* -f body=}"
	else
		id="${all#*/issues/comments/}"
		for file in "$RS_GH"/comments-*.json; do
			jq --argjson id "${id%% *}" --arg body "${all#* -f body=}" \
				'map(if .id == $id then .body = $body else . end)' "$file" >"$RS_GH/tmp" && mv "$RS_GH/tmp" "$file"
		done
	fi
	echo '{"id": 900, "html_url": "https://github.com/comment"}'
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
	n="$3"
	merged=false
	[[ -f "$RS_GH/close.merged" ]] && merged=true
	[[ "${6:-}" != --comment ]] || add_comment "$n" "$7"
	if detail_file "$n"; then
		jq --argjson merged "$merged" '.state = "closed" | .merged = $merged | .auto_merge = null' \
			"$RS_GH/pr-$n.json" >"$RS_GH/tmp" && mv "$RS_GH/tmp" "$RS_GH/pr-$n.json"
	fi
	jq --argjson n "$n" 'map(select(.number != $n))' "$RS_GH/pulls.json" >"$RS_GH/tmp" &&
		mv "$RS_GH/tmp" "$RS_GH/pulls.json"
	;;
"api users/release-app%5Bbot%5D")
	if [[ -f "$RS_GH/account.json" ]]; then
		cat "$RS_GH/account.json"
	else
		jq -n --arg bot "$RS_BOT" --argjson id "$RS_APP_ACCOUNT_THERE" '{login: $bot, id: $id, type: "Bot"}'
	fi
	exit "$(cat "$RS_GH/account.rc" 2>/dev/null || echo 0)"
	;;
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
		number: $n, state: "open", merged: false, draft: false, user: {login: $author},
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

# Run record-release-baseline.sh in the run's checkout as it is now and print
# the baseline: what the "Record release baseline" step hands the
# revalidation. Usage: rs_record_baseline [tag-prefix] [bump]
rs_record_baseline() {
	(cd "$RS_WORK" && GITHUB_OUTPUT=/dev/null TAG_PREFIX="${1-v}" BUMP_MODE="${2:-auto-from-commits}" \
		"${PROJECT_ROOT}/scripts/ci/release/record-release-baseline.sh" 2>/dev/null) |
		sed -n 's/^baseline=//p'
}

# Print one commit object as GitHub reports it, for commits-<n>.json (inside
# an array) or commit-<sha>.json.
# Usage: rs_commit_json <sha> <message> [author] [committer] [verified] [reason] [parent]
rs_commit_json() {
	jq -n --arg sha "$1" --arg message "$2" --arg author "${3-$RS_BOT}" --arg committer "${4-$RS_BOT}" \
		--arg bot "$RS_BOT" --argjson id "$RS_APP_ACCOUNT_THERE" \
		--argjson verified "${5:-true}" --arg reason "${6:-valid}" --arg parent "${7:-}" '{
		sha: $sha,
		author: (if $author == "" then null else {login: $author, id: (if $author == $bot then $id else 7 end)} end),
		committer: (if $committer == "" then null else {login: $committer, id: (if $committer == $bot then $id else 7 end)} end),
		parents: (if $parent == "" then [] else [{sha: $parent}] end),
		commit: {message: $message, verification: {verified: $verified, reason: $reason}}
	}'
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

# Two pushes to the same caller, with separate job and App credentials. The
# newer one is "pending", as GitHub reports a run that waits in the caller's
# concurrency group behind the older one.
rs_newer_push() {
	export GITHUB_SHA="$1" GH_TOKEN=release-app RUN_LOOKUP_TOKEN=job-read RS_RETRY_DELAY=0
	jq -n --arg repo "$RS_REPO" --arg sha "$1" '{
		id: 12345, run_number: 1, run_attempt: 1, workflow_id: 88, path: ".github/workflows/version.yml",
		head_branch: "main", head_sha: $sha, event: "push", status: "in_progress",
		conclusion: null, head_repository: {full_name: $repo}
	}' >"$RS_GH/current.json"
	jq --arg sha "$(rs_remote_tip)" '.id += 1 | .run_number += 1 | .head_sha = $sha | .status = "pending"' \
		"$RS_GH/current.json" >"$RS_GH/newer.json"
	jq -s '{workflow_runs: .}' "$RS_GH/newer.json" "$RS_GH/current.json" >"$RS_GH/runs.json"
}

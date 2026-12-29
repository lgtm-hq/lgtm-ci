#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Verify manual release fixtures against the dispatched candidate (#2079).
# Sourced by external-canary.sh. Uses fixture_api, _write_summary and runs.sh.

CANARY_RELEASE_FILES=(release-version-pr.yml release-benign-hook.yml release-tamper-hook.yml)

# Cross-check the workflow-specific result against a fresh listing of
# the whole branch. Another run, or a stale snapshot, cannot free the slot.
release_list_confirms() {
	local file="${1:?}" id="${2:?}" conclusion="${3:?}" runs
	runs="$(list_canary_runs "${4:?}" "${5:?}")" || return 1
	awk -F'\t' -v f="$file" -v id="$id" -v c="$conclusion" '
		$1 == f { count++; if ($6 != id || ($2 == "completed" && $3 != c)) bad=1; if ($2 == "completed") ok=1 }
		END { if (bad || count > 1) exit 2; exit !ok }' <<<"$runs"
}

# A green workflow can skip publishing or running the hook. Check the actual
# jobs on this run and attempt. The negative must stop before publication,
# with just one failed step and the specific read-only tooling diagnostic.
release_jobs_proven() {
	local file="${1:?}" id="${2:?}" jobs job annotations
	jobs="$(release_read "${3:?}" fixture_api -X GET "repos/${FIXTURE_REPO}/actions/runs/${id}/jobs?per_page=100")" || return 1
	job="$(jq -ers --arg file "$file" --arg head "$CANARY_FIXTURE_HEAD" --argjson id "$id" '
		def one($name):
			map(select(.name == $name)) | select(length == 1) | .[0];
		def ran($name; $result):
			[.steps[] | select(.name == $name) | .conclusion] == [$result];
		select(length == 1) | .[0]
		| select((.jobs | type) == "array" and .total_count == (.jobs | length))
		| .jobs
		| select(all(.[]; .run_id == $id and .head_sha == $head and .run_attempt == 1
			and .status == "completed" and (.conclusion | IN("success","failure","skipped"))))
		| ({"release-version-pr.yml":"version-pr","release-benign-hook.yml":"version-pr-hooked",
			"release-tamper-hook.yml":"version-pr-tampered"}[$file] + " / ") as $prefix
		| one($prefix + "Create Version PR") as $pr
		| if $file == "release-tamper-hook.yml" then
			select($pr.conclusion == "skipped")
			| select((one($prefix + "Prepare version update hook")).conclusion == "success")
			| map(select(.conclusion == "failure")) | select(length == 1) | .[0]
			| select(.name == ($prefix + "Run version update hook"))
			| select(ran("Run repo-specific version update script"; "failure"))
			| select([.steps[] | select(.conclusion != "success" and .conclusion != "skipped")] | length == 1)
			| .id | select(type == "number" and . > 0 and . == floor)
		else
			select(all(.[]; .conclusion != "failure"))
			| select($pr | .conclusion == "success" and ran("Verify published version PR"; "success"))
			| select($file == "release-version-pr.yml" or
				(one($prefix + "Run version update hook") | .conclusion == "success"
					and ran("Run repo-specific version update script"; "success"))
				and ($pr | ran("Download version update changes"; "success")
					and ran("Apply version update changes"; "success")))
			| if $pr | ran("Create or update version PR"; "success")
				or ran("Publish version PR from the validated head"; "success")
				then "published" else "not_published" end
		end' <<<"$jobs")" || return 1
	[[ "$job" != published ]] || return 0
	[[ "$job" != not_published ]] || return 2
	[[ "$job" =~ ^[1-9][0-9]*$ ]] || return 1
	annotations="$(release_read "${3:?}" fixture_api -X GET "repos/${FIXTURE_REPO}/check-runs/${job}/annotations" --paginate)" || return 1
	jq -es 'select(length > 0 and all(.[]; type == "array"))
		| [.[][] | select(.annotation_level == "failure") | .message] | sort ==
		["Process completed with exit code 4.", "Version hook denied write to read-only release tooling."]' \
		<<<"$annotations" >/dev/null
}

# The fixture token has no Pull requests write. A subsequent run can refresh
# an existing version PR: name every open fixture bot version PR for review,
# without claiming ownership or closing anything. The journal survives a
# cancellation and the always-run cleanup step can repeat a failed read.
report_release_prs() {
	local pages numbers number
	[[ -n "$CANARY_STATE_DIR" ]] || return 0
	[[ -f "$CANARY_STATE_DIR/attempted" && ! -f "$CANARY_STATE_DIR/reported" ]] || return 0
	grep -qxF -e release-version-pr.yml -e release-benign-hook.yml -e release-tamper-hook.yml "$CANARY_STATE_DIR/attempted" || return 0
	if ! pages="$(fixture_api -X GET "repos/${FIXTURE_REPO}/pulls?state=open&per_page=100" --paginate)" ||
		! numbers="$(jq -ers --arg repo "$FIXTURE_REPO" --arg base "$FIXTURE_BASE_BRANCH" '
			select(length > 0 and all(.[]; type == "array"))
			| select(all(.[][]; (.user.type | type) == "string" and (.head.ref | type) == "string"
				and (.base.ref | type) == "string"))
			| [.[][] | select(.user.type == "Bot" and .head.repo.full_name == $repo
				and .base.ref == $base and (.head.ref | startswith("release/v")))
				| .number | if type == "number" and . > 0 and . == floor then tostring else error("invalid PR") end]
			| unique | join(" ")' <<<"$pages")"; then
		_write_summary "" "> ⚠️ Cannot list version PRs. Check [open fixture PRs](https://github.com/${FIXTURE_REPO}/pulls) before retrying."
		return 1
	fi
	for number in $numbers; do
		_write_summary "" "> Review [fixture version PR #${number}](https://github.com/${FIXTURE_REPO}/pull/${number}) and close it by hand if opened by this canary." || return 1
	done
	if [[ "${1:-}" == final || ! -f "$CANARY_STATE_DIR/branch" ]]; then
		: >"$CANARY_STATE_DIR/reported"
	fi
}

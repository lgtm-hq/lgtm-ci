#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Pass only when every other check on a commit has finished green.
#
# GitHub native auto-merge and the merge queue wait for REQUIRED checks only,
# so a PR can merge while non-required checks are still running or after one
# failed. This script backs a single required job that turns "all checks
# passed" into one required context: it polls the commit's workflow runs,
# check runs and commit statuses until nothing is queued or in progress and
# the set of checks has been stable for SETTLE_SECONDS, then fails on any
# conclusion other than success, skipped or neutral.
#
# What counts:
#   - Workflow runs for HEAD_SHA (any event). A run that is not completed
#     (queued, in_progress, waiting, pending, requested) keeps the gate
#     waiting, which covers jobs whose check run does not exist yet because
#     they wait on `needs:`. Newer runs of the same workflow file can
#     supersede a cancelled run and its checks. They must have at least
#     one non-skipped check and a non-skipped check for every job name
#     the cancelled run left unfinished (not success, skipped or neutral).
#     Lower-ID replacements additionally require exact
#     workflow/PR identity, immutable concurrency-group source and GitHub's
#     priority cancellation annotation (reconcile_check_supersession.py).
#     Genuine failed checks in a cancelled run always remain gated.
#     Known gap: skipped or absent jobs are not compared. If a cancelled
#     run recorded no unfinished job (even if setup passed), the default
#     can pass when a newer run only synced labels. CANCELLED_WITHOUT_JOBS=fail
#     keeps that cancellation gated until the same run is re-run. It looks at
#     the current attempt only and does not count jobs in IGNORE_PATTERN.
#     Any remaining run that concluded failure, cancelled, timed_out,
#     startup_failure or action_required fails the gate even when it left no
#     failed check run. Runs of the gate's own workflow file
#     (SELF_WORKFLOW_REF), its own run (SELF_RUN_ID) and workflows matching
#     IGNORE_PATTERN are dropped with their check runs, so concurrent gate runs
#     on one commit cannot deadlock.
#   - Check runs for HEAD_SHA, from every app. Actions check runs belong to
#     the run in their URL and are judged per run and name; re-run attempts
#     keep the run id. Retried runs bind checks to complete API job/attempt
#     membership and retain every current matrix ID. When attempts of one
#     run share a check name across several legs (matrix), older attempts'
#     non-passing legs stay gated next to the latest attempt's legs, except
#     that an older leg is retired when all of: it concluded cancelled; the
#     latest attempt has at least as many legs of that name as the older
#     attempt had (a full re-run of the matrix, not a failed-only re-run);
#     and every latest leg of that name completed with success. Older
#     failure, timed_out, action_required or other non-passing legs, fewer
#     latest legs, or any latest leg that is not success (skipped and
#     neutral included) keep the old legs gated. The leg count stands in for
#     a "matrix setup job present" proof: setup jobs have no common name or
#     shape, and proving one would need workflow sources or new API calls,
#     while complete job/attempt membership already pins the counts. Known
#     limits, both fail-closed: a dynamic matrix whose setup emits different
#     legs on the re-run is trusted like the single-leg path trusts its
#     latest attempt, and a failed-only re-run after a partly cancelled
#     matrix stays red. Each older attempt is compared with its own count,
#     so an intermediate attempt with more legs than the latest stays gated.
#     A renamed, runnerless cancellation is retired only under the audited
#     source/runner-receipt contract in reconcile_check_retries.py. Unknown
#     graphs stay closed. Other apps are judged per check suite and name.
#     Conclusions success, skipped and neutral pass; everything else
#     (failure, cancelled, timed_out, action_required, stale,
#     startup_failure, none) fails. A check run whose
#     run is unknown is kept unless it is an Actions check run named
#     SELF_CHECK_NAME or "<caller job> / SELF_CHECK_NAME". Any other job in the
#     gate's own run fails the gate: the gate must live in its own workflow
#     file, or the jobs it shares a file with would go ungated.
#   - Commit statuses (latest per context): pending keeps the gate waiting,
#     failure and error fail it, success passes.
#   - Nothing else on the commit after the settle period fails the gate unless
#     ALLOW_EMPTY is true: in a merge queue whose other workflows do not
#     trigger on merge_group, a vacuous pass would merge unchecked.
#
# Request budget: while a workflow run is still in progress only the runs
# list is fetched (one request per poll, more past 100 runs), and while that
# pending set stays unchanged the interval grows by half up to 4x
# POLL_INTERVAL; check runs and statuses are fetched once no run is pending.
# A rate-limited poll (primary or secondary limit) waits instead of counting
# as an API error, so a persistent rate limit runs into the timeout rather
# than MAX_API_ERRORS.
#
# Known limit: without retry metadata, two jobs with the same display name in
# one run still reduce to the newest ID; the run conclusion also gates them.
#
# Environment variables:
#   HEAD_SHA              - Commit to gate (required): the PR head SHA on
#                           pull_request, merge_group.head_sha on merge_group
#   GITHUB_REPOSITORY     - owner/repo (provided by GitHub Actions)
#   GH_TOKEN              - Token with checks: read, statuses: read, actions: read
#   SELF_CHECK_NAME       - This gate's job display name (default:
#                           "✅ All Checks Passed")
#   SELF_WORKFLOW_REF     - github.workflow_ref of the calling workflow; its
#                           runs on HEAD_SHA are excluded (optional)
#   SELF_RUN_ID           - github.run_id; excluded (optional)
#   IGNORE_PATTERN        - Regex (jq/Oniguruma) matched against check-run
#                           names, status contexts and workflow-run names;
#                           matches are not gated (optional)
#   TIMEOUT_SECONDS       - Wall-clock budget for the wait (default: 3300, or
#                           TIMEOUT_MINUTES*60 - TIMEOUT_MARGIN_SECONDS)
#   TIMEOUT_MINUTES       - The job's timeout-minutes; used to derive
#                           TIMEOUT_SECONDS when that is unset (optional)
#   TIMEOUT_MARGIN_SECONDS - Room left for setup steps and one last slow poll
#                           inside the job timeout (default: 180, floor of 60s
#                           for the wait). When TIMEOUT_MINUTES set the budget
#                           and nothing is pending at its end, up to 90s of
#                           this room finish the quiet period, once, ending
#                           at least 90s before the job timeout
#   SETTLE_SECONDS        - Quiet period with no pending check and no change
#                           before the verdict (default: 60)
#   POLL_INTERVAL         - Seconds between polls (default: 60)
#   MAX_API_ERRORS        - Consecutive failed API polls tolerated before the
#                           gate fails (default: 5)
#   GH_CMD_TIMEOUT        - Wall-clock bound in seconds on each gh call
#                           (default: 20)
#   ALLOW_EMPTY           - true: pass when no other check exists (default:
#                           false)
#   CANCELLED_WITHOUT_JOBS - When a cancelled run recorded no unfinished job,
#                            allow newer work to supersede it (supersede,
#                            default) or require a re-run (fail)
#   FAIL_ON_DRAFT         - true: fail at once when PR_DRAFT is true, so a
#                           draft's result can never be read as a pass after
#                           ready_for_review (default: false)
#   PR_DRAFT              - github.event.pull_request.draft (optional)
#   GITHUB_OUTPUT         - Receives status=passed|failed and exit-code
#   GITHUB_STEP_SUMMARY   - Receives the verdict table (optional)

set -euo pipefail

# The sparse tooling checkout includes scripts/ci/actions but no lib/ (#1855).
gate_annotation() {
	local text="$1" pct='%'
	text="${text//"$pct"/%25}"
	text="${text//$'\r'/%0D}"
	printf '%s\n' "${text//$'\n'/%0A}"
}

exec </dev/null

# Caller-supplied values echoed into the log stay on one line, so none can
# start a workflow command.
one_line() { printf '%s' "${1//[$'\r\n']/ }"; }

: "${HEAD_SHA:?HEAD_SHA is required}"
: "${GITHUB_REPOSITORY:?GITHUB_REPOSITORY is required}"
: "${SELF_CHECK_NAME:=✅ All Checks Passed}"
: "${SELF_WORKFLOW_REF:=}"
: "${SELF_RUN_ID:=}"
: "${IGNORE_PATTERN:=}"
: "${ALLOW_EMPTY:=false}"
: "${CANCELLED_WITHOUT_JOBS=supersede}"
if [[ "$CANCELLED_WITHOUT_JOBS" != supersede && "$CANCELLED_WITHOUT_JOBS" != fail ]]; then
	gate_annotation "::error title=all-checks-gate::CANCELLED_WITHOUT_JOBS must be supersede or fail (got '$(one_line "$CANCELLED_WITHOUT_JOBS")')"
	exit 1
fi
: "${FAIL_ON_DRAFT:=false}"
: "${PR_DRAFT:=false}"
: "${TIMEOUT_MINUTES:=}"
: "${TIMEOUT_MARGIN_SECONDS:=180}"
if [[ ! "$TIMEOUT_MARGIN_SECONDS" =~ ^[0-9]+$ ]]; then
	gate_annotation "::error title=all-checks-gate::TIMEOUT_MARGIN_SECONDS must be a non-negative integer (got '$(one_line "$TIMEOUT_MARGIN_SECONDS")')"
	exit 1
fi
# Time after the deadline that may finish a quiet period; needs a known job limit.
extra_seconds=0
if [[ -z "${TIMEOUT_SECONDS:-}" && -n "$TIMEOUT_MINUTES" ]]; then
	if [[ ! "$TIMEOUT_MINUTES" =~ ^[0-9]+$ ]]; then
		gate_annotation "::error title=all-checks-gate::TIMEOUT_MINUTES must be a non-negative integer (got '$(one_line "$TIMEOUT_MINUTES")')"
		exit 1
	fi
	# Leave the job's setup steps and the verdict room inside the job timeout,
	# so the gate reports what it was waiting on instead of being killed.
	TIMEOUT_SECONDS=$((TIMEOUT_MINUTES * 60 - TIMEOUT_MARGIN_SECONDS))
	((TIMEOUT_SECONDS >= 60)) || TIMEOUT_SECONDS=60
	# 90s stay free for the job's steps before and after this script. Without the
	# timeout command nothing bounds a slow call, so there is no extra time.
	if command -v timeout >/dev/null 2>&1; then
		extra_seconds=$((TIMEOUT_MINUTES * 60 - TIMEOUT_SECONDS - 90))
		((extra_seconds <= 90)) || extra_seconds=90
	fi
fi
: "${TIMEOUT_SECONDS:=3300}"
: "${SETTLE_SECONDS:=60}"
: "${POLL_INTERVAL:=60}"
: "${MAX_API_ERRORS:=5}"
: "${GH_CMD_TIMEOUT:=20}"

for var in TIMEOUT_SECONDS SETTLE_SECONDS POLL_INTERVAL MAX_API_ERRORS GH_CMD_TIMEOUT; do
	if [[ ! "${!var}" =~ ^[0-9]+$ ]]; then
		gate_annotation "::error title=all-checks-gate::${var} must be a non-negative integer (got '$(one_line "${!var}")')"
		exit 1
	fi
done
if ((POLL_INTERVAL < 1 || MAX_API_ERRORS < 1 || GH_CMD_TIMEOUT < 1)); then
	echo "::error title=all-checks-gate::POLL_INTERVAL, MAX_API_ERRORS and GH_CMD_TIMEOUT must be at least 1"
	exit 1
fi
if [[ ! "$HEAD_SHA" =~ ^[0-9a-f]{40}$ ]]; then
	gate_annotation "::error title=all-checks-gate::HEAD_SHA must be a 40-character commit SHA (got '$(one_line "$HEAD_SHA")')"
	exit 1
fi
if [[ -n "$IGNORE_PATTERN" ]] && ! jq -n --arg p "$IGNORE_PATTERN" '"" | test($p)' >/dev/null 2>&1; then
	gate_annotation "::error title=all-checks-gate::IGNORE_PATTERN is not a valid regex: $(one_line "$IGNORE_PATTERN")"
	exit 1
fi

# owner/repo/.github/workflows/gate.yml@refs/pull/1/merge -> .github/workflows/gate.yml
# Anything that does not reduce to a .github/ path is not this repository's
# workflow, so nothing is excluded by path (the run id still is).
SELF_WORKFLOW_PATH="${SELF_WORKFLOW_REF%%@*}"
SELF_WORKFLOW_PATH="${SELF_WORKFLOW_PATH#"${GITHUB_REPOSITORY}/"}"
if [[ "$SELF_WORKFLOW_PATH" != .github/* ]]; then
	SELF_WORKFLOW_PATH=""
fi

WORK_DIR="$(mktemp -d "${TMPDIR:-/tmp}/all-checks-gate.XXXXXX")"
trap 'rm -rf "$WORK_DIR"' EXIT

now() { date +%s; }

# Set once the extra time after the deadline has begun: when it is over.
hard_end=""

# bounded <seconds, 0 for no bound> <command...>: in the extra time a command
# also never outlasts hard_end, so the job's own limit stays out of reach.
bounded() {
	local limit="$1" left
	shift
	if [[ -n "$hard_end" ]]; then
		left=$((hard_end - $(now)))
		((left >= 1)) || return 1
		((limit > 0 && limit <= left)) || limit="$left"
	fi
	if ((limit > 0)) && command -v timeout >/dev/null 2>&1; then
		timeout "$limit" "$@"
	else
		"$@"
	fi
}

# Each gh call's stderr lands in WORK_DIR/gh.err so a failed poll can tell a
# rate limit from other errors. GH_CMD_TIMEOUT bounds a whole --paginate call.
gh_bounded() {
	bounded "$GH_CMD_TIMEOUT" gh "$@" 2>>"$WORK_DIR/gh.err"
}

# Names come from workflow files, which a fork PR controls: keep them on one
# line so nothing printed can start a workflow command.
readonly JQ_CLEAN='def clean: tostring | gsub("[\\r\\n\\t]"; " ");'

fetch_runs() {
	gh_bounded api --paginate \
		"repos/${GITHUB_REPOSITORY}/actions/runs?head_sha=${HEAD_SHA}&per_page=100" \
		--jq '.workflow_runs[] | {id, name, path, event, status, conclusion, run_attempt, head_sha, check_suite_id, referenced_workflows, workflow_id, repository, head_repository, pull_requests, created_at}' \
		>"$WORK_DIR/runs.ndjson" || return 1
	jq -s . "$WORK_DIR/runs.ndjson" >"$WORK_DIR/runs.json" || return 1
}

fetch_checks_and_statuses() {
	gh_bounded api --paginate \
		"repos/${GITHUB_REPOSITORY}/commits/${HEAD_SHA}/check-runs?filter=all&per_page=100" \
		--jq '.check_runs[] | {id, name, status, conclusion, head_sha, app: (.app.slug // ""), suite: (.check_suite.id // 0), annotations_count: (.output.annotations_count // 0), url: (.html_url // "")}' \
		>"$WORK_DIR/checks.ndjson" || return 1
	gh_bounded api --paginate \
		"repos/${GITHUB_REPOSITORY}/commits/${HEAD_SHA}/status?per_page=100" \
		--jq '.statuses[] | {context, state}' \
		>"$WORK_DIR/statuses.ndjson" || return 1
	jq -s . "$WORK_DIR/checks.ndjson" >"$WORK_DIR/checks.json" || return 1
	jq -s . "$WORK_DIR/statuses.ndjson" >"$WORK_DIR/statuses.json" || return 1
	# Attempt metadata is fetched only after workflow runs have finished. Reuse
	# the same own-workflow/ignore exclusions as the reducer before API lookups.
	jq --arg self_path "$SELF_WORKFLOW_PATH" --arg self_run "$SELF_RUN_ID" \
		--arg pat "$IGNORE_PATTERN" "${JQ_CLEAN}${JQ_RUNS}"'
		candidate_runs | map(select(.run_attempt > 1))' \
		"$WORK_DIR/runs.json" >"$WORK_DIR/retry-runs.json" || return 1
	if [[ "$(jq length "$WORK_DIR/retry-runs.json")" != 0 ]]; then
		GH_CMD_TIMEOUT="$GH_CMD_TIMEOUT" bounded 0 python3 "$(dirname "${BASH_SOURCE[0]}")/reconcile_check_retries.py" "$WORK_DIR" || return 1
	fi
	# Lower-ID peers require additional immutable identity and cancellation proof.
	jq --arg self_path "$SELF_WORKFLOW_PATH" --arg self_run "$SELF_RUN_ID" \
		--arg pat "$IGNORE_PATTERN" "${JQ_CLEAN}${JQ_RUNS}"'candidate_runs' \
		"$WORK_DIR/runs.json" >"$WORK_DIR/supersession-runs.json" || return 1
	if jq -e '. as $runs | any(.[]; . as $old | .conclusion == "cancelled" and
		any($runs[]; .path == $old.path and .id < $old.id and .conclusion == "success"))' \
		"$WORK_DIR/supersession-runs.json" >/dev/null; then
		GH_CMD_TIMEOUT="$GH_CMD_TIMEOUT" bounded 0 python3 "$(dirname "${BASH_SOURCE[0]}")/reconcile_check_supersession.py" "$WORK_DIR" || return 1
	fi
}

# Shared jq prelude: exclusions of workflow runs and dropping of superseded
# runs (ids in $superseded). $names are jq variables, not shell.
# shellcheck disable=SC2016
readonly JQ_RUNS='
	def ignored: ($pat != "") and test($pat);
	def ok: . == "success" or . == "skipped" or . == "neutral";
	def in_set($set): . as $x | $set | index([$x]) != null;
	def other_runs: map(select((.id | tostring) != $self_run)
		| select($self_path == "" or .path != $self_path));
	def ignored_runs: other_runs | map(select((.name // "") | ignored));
	def ignored_run_list: ignored_runs | map("workflow run \(.name | clean): \(.conclusion // .status | clean)");
	def candidate_runs: other_runs | map(select((.name // "") | ignored | not));
	def gated_runs($superseded): candidate_runs
		| map(select((.id | tostring) | in_set($superseded) | not));
	# $byrun maps a run id to its check runs.
	def unfinished_jobs($byrun):
		[($byrun[.id | tostring] // [])[]
			| select((.conclusion // "none") | ok | not) | .name] | unique;
	# The strict policy needs evidence from the current attempt: a job that an
	# older attempt left unfinished, or one that is ignored, says nothing about
	# the work this attempt never started. Only retried runs carry .attempt.
	def no_current_unfinished_job($byrun):
		(.run_attempt // 1) as $current
		| [($byrun[.id | tostring] // [])[]
			| select((.attempt // $current) == $current)
			| select(.name | ignored | not)
			| select((.conclusion // "none") | ok | not)] == [];
	def superseded_runs($byrun; $policy):
		[candidate_runs | group_by(.path)[] as $group
			| $group[] | select(.conclusion == "cancelled") as $old
			| select(all(($byrun[$old.id | tostring] // [])[];
				.conclusion == "cancelled" or (.conclusion | ok)))
			| [$group[] | select(.id > $old.id or .id == $old.evidence_replacement)] as $newer
			| ([$newer[] | ($byrun[.id | tostring] // [])[]
				| select(.conclusion != "skipped") | .name] | unique) as $done
			| select($done | length > 0)
			| select($policy == "supersede"
				or ($old | no_current_unfinished_job($byrun) | not))
			| ($old | unfinished_jobs($byrun)) as $need
			| select(all($need[]; in_set($done)))
			| $old.id | tostring];
	def run_lists($runs; hint):
		{pending: [$runs[] | select(.status != "completed")
			| "workflow run \(.name | clean) (\(.status))"],
		failed: [$runs[] | select(.status == "completed")
			| select((.conclusion // "none") | ok | not)
			| "workflow run \(.name | clean): \(.conclusion // "none")" + hint]};'

# {pending, failed} from the workflow runs alone (after exclusions); used
# while a run is still in progress, when check runs are not fetched.
evaluate_runs() {
	jq -c \
		--arg self_path "$SELF_WORKFLOW_PATH" \
		--arg self_run "$SELF_RUN_ID" \
		--arg pat "$IGNORE_PATTERN" "${JQ_CLEAN}${JQ_RUNS}"'
		# Without check runs nothing is known to be superseded yet.
		ignored_run_list as $ignored
		| run_lists(gated_runs([]); "")
		| .failed |= map(if endswith(": cancelled") then . + " (may be superseded)" else . end)
		| . + {passed: [], misplaced: [], fingerprint: "", ignored: $ignored}' "$WORK_DIR/runs.json"
}

# Reduce a full snapshot to {pending, failed, passed, fingerprint}.
evaluate_snapshot() {
	jq -n \
		--slurpfile runs "$WORK_DIR/runs.json" \
		--slurpfile checks "$WORK_DIR/checks.json" \
		--slurpfile statuses "$WORK_DIR/statuses.json" \
		--arg self "$SELF_CHECK_NAME" \
		--arg policy "$CANCELLED_WITHOUT_JOBS" \
		--arg self_path "$SELF_WORKFLOW_PATH" \
		--arg self_run "$SELF_RUN_ID" \
		--arg pat "$IGNORE_PATTERN" "${JQ_CLEAN}${JQ_RUNS}"'
		def is_self: . == $self or endswith(" / " + $self);
		def cancellation_hint($byrun):
			if $policy == "fail" and .conclusion == "cancelled" and no_current_unfinished_job($byrun)
			then " (no unfinished job recorded). Re-run with gh run rerun \(.id)"
			else "" end;
		($checks[0]
			| map(. + {run: ((.url | capture("/actions/runs/(?<run>[0-9]+)/") | .run) // "")})) as $all
		| ($all | map(select(.run != "")) | group_by(.run)
			| map({key: .[0].run, value: .}) | from_entries) as $byrun
		| ($runs[0] | superseded_runs($byrun; $policy)) as $superseded
		| ($runs[0] | map(.id | tostring)) as $known
		| ($runs[0] | gated_runs($superseded)) as $r
		| ($r | map(.id | tostring)) as $kept
		| ($runs[0] | ignored_runs | map(.id | tostring)) as $ignored_runs
		| ([$all[] | select($self_run != "" and .run == $self_run)
			| select(.name | is_self | not) | .name | clean]) as $misplaced
		| ($all
			# A check run of a dropped run (own, ignored, superseded) goes with
			# it; one whose run is unknown is kept unless it is this gate.
			| map(select(if .run != "" and (.run | in_set($known))
				then (.run | in_set($kept))
				else ((.app == "github-actions" and (.name | is_self)) | not) end))
			| map(select(.name | ignored | not)
				| . + {key: (if .run != "" then ["run", .run, .name]
					else [.app, (.suite | tostring), .name] end)})
			| group_by(.key) | map(
				if all(.[]; .attempt != null) then
					(max_by(.attempt).attempt) as $latest
					| ([.[] | select(.attempt == $latest)]) as $current
					| (group_by(.attempt)
						| map({key: (.[0].attempt | tostring), value: length})
						| from_entries) as $legs
					# A full re-run whose legs all succeeded retires only the
					# cancelled legs of attempts with no more legs than it.
					| (all($current[]; .status == "completed" and .conclusion == "success")) as $rerun_ok
					# Preserve every real matrix ID in an attempt. Ambiguous
					# historical matrix failures and skipped retries stay closed.
					| if (group_by(.attempt) | any(.[]; length > 1))
						or any($current[]; .conclusion == "skipped" or .conclusion == "neutral")
					then [.[] | select(.attempt == $latest
						or (((.conclusion // "none") | ok | not)
							and (($rerun_ok and .status == "completed"
								and .conclusion == "cancelled"
								and $legs[.attempt | tostring] <= ($current | length)) | not)))]
					else $current end
				else [max_by(.id)] end) | add // []) as $c
		| ($statuses[0] | map(select(.context | ignored | not))) as $s
		| run_lists($r; cancellation_hint($byrun)) as $rl
		| {
			misplaced: $misplaced,
			ignored: (($runs[0] | ignored_run_list)
				+ [$all[] | select((.run | in_set($ignored_runs)) or (.name | ignored))
					| "check \(.name | clean): \(.conclusion // .status | clean)"]
				+ [$statuses[0][] | select(.context | ignored)
					| "status \(.context | clean): \(.state | clean)"]),
			pending: (
				$rl.pending
				+ [$c[] | select(.status != "completed")
					| "check \(.name | clean) (\(.status))"]
				+ [$s[] | select(.state == "pending")
					| "status \(.context | clean) (pending)"]),
			failed: (
				$rl.failed
				+ [$c[] | select(.status == "completed")
					| select((.conclusion // "none") | ok | not)
					| "check \(.name | clean): \(.conclusion // "none")"]
				+ [$s[] | select(.state == "failure" or .state == "error")
					| "status \(.context | clean): \(.state)"]),
			passed: (
				[$c[] | select(.status == "completed" and ((.conclusion // "none") | ok))
					| "check \(.name | clean): \(.conclusion)"]
				+ [$s[] | select(.state == "success")
					| "status \(.context | clean): success"]),
			fingerprint: (
				[$r[] | "r:\(.id):\(.status):\(.conclusion)"]
				+ [$c[] | "c:\(.id):\(.status):\(.conclusion)"]
				+ [$s[] | "s:\(.context):\(.state)"]
				| sort | join(","))
		}'
}

# Seconds until the core rate limit resets when it is exhausted, else empty.
# The rate_limit endpoint does not count against the limit.
rate_limit_wait() {
	local remaining="" reset=""
	read -r remaining reset < <(gh_bounded api rate_limit \
		--jq '.resources.core | "\(.remaining) \(.reset)"' 2>/dev/null) || return 0
	[[ "$remaining" =~ ^[0-9]+$ && "$reset" =~ ^[0-9]+$ ]] || return 0
	((remaining == 0)) || return 0
	local wait_s=$((reset - $(now) + 1))
	((wait_s >= 1)) || wait_s=1
	echo "$wait_s"
}

# Secondary rate limits answer 403/429 with a message rather than an
# exhausted counter; gh prints it to stderr. The pattern also matches primary
# limit messages, which only means a 60s wait instead of the exact reset.
secondary_rate_limited() {
	grep -qiE 'rate limit|retry-after|abuse' "$WORK_DIR/gh.err" 2>/dev/null
}

# Only the two fixed verdicts can reach the output file.
write_outputs() {
	[[ -n "${GITHUB_OUTPUT:-}" ]] || return 0
	if [[ "$1" == passed ]]; then
		printf 'status=passed\nexit-code=0\n'
	else
		printf 'status=failed\nexit-code=1\n'
	fi >>"$GITHUB_OUTPUT"
}

write_summary() {
	local verdict="$1" eval_json="$2"
	print_list "Ignored (not judged)" ignored "$eval_json"
	[[ -n "${GITHUB_STEP_SUMMARY:-}" ]] || return 0
	{
		printf '%s\n' "## ${SELF_CHECK_NAME}: ${verdict}"
		echo
		printf '%s\n' "Commit \`${HEAD_SHA}\`"
		echo
		echo "| Result | Check |"
		echo "| ------ | ----- |"
		jq -r '
			def cell: gsub("\\|"; "\\|");
			(.failed[] | "| ❌ failed | \(cell) |"),
			(.pending[] | "| ⏳ pending | \(cell) |"),
			(.passed[] | "| ✅ passed | \(cell) |")' <<<"$eval_json"
		if [[ "$(jq '(.ignored // []) | length' <<<"$eval_json")" != 0 ]]; then
			echo
			echo '### Ignored (not judged)'
			echo
			jq -r '.ignored[] | "- " + gsub("\\|"; "\\|")' <<<"$eval_json"
		fi
	} >>"$GITHUB_STEP_SUMMARY"
}

print_list() {
	local label="$1" key="$2" eval_json="$3"
	local items
	items="$(jq -r --arg k "$key" '(.[$k] // [])[] | "  - " + .' <<<"$eval_json")"
	[[ -n "$items" ]] || return 0
	echo "${label}:"
	echo "$items"
}

echo "all-checks-gate: ${GITHUB_REPOSITORY}@${HEAD_SHA} (timeout ${TIMEOUT_SECONDS}s, settle ${SETTLE_SECONDS}s, poll ${POLL_INTERVAL}s)"
if [[ -n "$IGNORE_PATTERN" ]]; then
	echo "ignoring checks matching: $(one_line "$IGNORE_PATTERN")"
fi
if [[ -n "$SELF_WORKFLOW_PATH" ]]; then
	echo "excluding own workflow: $(one_line "$SELF_WORKFLOW_PATH")"
fi

if [[ "$FAIL_ON_DRAFT" == "true" && "$PR_DRAFT" == "true" ]]; then
	echo "::error title=all-checks-gate::Draft PR: not gated (fail-on-draft); marking the PR ready re-runs the gate"
	write_summary "failed (draft PR)" '{"pending":[],"failed":[],"passed":[]}'
	write_outputs failed
	exit 1
fi

start="$(now)"
deadline=$((start + TIMEOUT_SECONDS))
api_errors=0
quiet_since=""
quiet_fp=""
last_eval='{"pending":[],"failed":[],"passed":[],"fingerprint":""}'
last_report=""

# Poll interval while workflow runs are pending: back to POLL_INTERVAL when
# the pending set changes, else grows by half up to 4x POLL_INTERVAL.
pending_interval="$POLL_INTERVAL"

report_pending() {
	local count="$1" report="$2" t="$3"
	quiet_since=""
	if [[ "$report" != "$last_report" ]]; then
		echo "[$((t - start))s] waiting on ${count}: ${report}"
		last_report="$report"
		pending_interval="$POLL_INTERVAL"
	else
		pending_interval=$((pending_interval + pending_interval / 2))
		((pending_interval <= POLL_INTERVAL * 4)) || pending_interval=$((POLL_INTERVAL * 4))
	fi
}

while :; do
	sleep_for="$POLL_INTERVAL"
	poll_ok=0
	: >"$WORK_DIR/gh.err"
	if fetch_runs && runs_eval="$(evaluate_runs)"; then
		if (($(jq '.pending | length' <<<"$runs_eval") > 0)); then
			# Still running: skip the check-run and status requests this poll.
			poll_ok=1
			last_eval="$runs_eval"
			report_pending "$(jq '.pending | length' <<<"$last_eval")" \
				"$(jq -r '.pending | join("; ")' <<<"$last_eval")" "$(now)"
			sleep_for="$pending_interval"
		elif fetch_checks_and_statuses && eval_json="$(evaluate_snapshot)"; then
			poll_ok=1
			last_eval="$eval_json"
			if (($(jq '.misplaced | length' <<<"$eval_json") > 0)); then
				gate_annotation "::error title=all-checks-gate::The gate shares its workflow run with other jobs ($(jq -r '.misplaced | join(", ")' <<<"$eval_json")); call it from its own workflow file, or those jobs go ungated"
				write_summary "failed (shares its workflow run)" "$last_eval"
				write_outputs failed
				exit 1
			fi
			fp="$(jq -r .fingerprint <<<"$eval_json")"
			pending_count="$(jq '.pending | length' <<<"$eval_json")"
			t="$(now)"
			if ((pending_count > 0)); then
				report_pending "$pending_count" "$(jq -r '.pending | join("; ")' <<<"$eval_json")" "$t"
				sleep_for="$pending_interval"
			elif [[ -z "$quiet_since" || "$fp" != "$quiet_fp" ]]; then
				quiet_since="$t"
				quiet_fp="$fp"
				last_report=""
				echo "[$((t - start))s] nothing pending; settling for ${SETTLE_SECONDS}s"
			elif ((t - quiet_since >= SETTLE_SECONDS)); then
				break
			fi
		fi
	fi
	if ((poll_ok)); then
		api_errors=0
	else
		wait_s="$(rate_limit_wait)"
		if [[ -z "$wait_s" ]] && secondary_rate_limited; then
			wait_s=60
		fi
		if [[ -n "$wait_s" ]]; then
			gate_annotation "::warning title=all-checks-gate::API rate limit hit; waiting ${wait_s}s"
			if ((wait_s > POLL_INTERVAL)); then
				sleep_for="$wait_s"
			fi
		else
			api_errors=$((api_errors + 1))
			gate_annotation "::warning title=all-checks-gate::API poll failed (${api_errors}/${MAX_API_ERRORS})"
			if ((api_errors >= MAX_API_ERRORS)); then
				gate_annotation "::error title=all-checks-gate::${MAX_API_ERRORS} consecutive API polls failed; cannot verify checks"
				write_summary "failed (API errors)" "$last_eval"
				write_outputs failed
				exit 1
			fi
		fi
	fi
	# Poll once more right at the deadline rather than giving up a long
	# (backed-off) sleep early; time out only when no time is left.
	t="$(now)"
	remaining=$((deadline - t))
	# Nothing pending at the deadline: move it once, so that a quiet period that
	# still fits can finish. The last poll starts one call bound before hard_end.
	if ((remaining <= 0)) && [[ -n "$quiet_since" && -z "$hard_end" ]]; then
		last_poll=$((deadline + extra_seconds - GH_CMD_TIMEOUT))
		if ((t < last_poll && quiet_since + SETTLE_SECONDS <= last_poll)); then
			hard_end=$((deadline + extra_seconds))
			deadline="$last_poll"
			remaining=$((deadline - t))
			echo "[$((t - start))s] time limit reached with nothing pending; finishing the quiet period"
		fi
	fi
	if ((remaining <= 0)); then
		waited=$((deadline - start))
		print_list "Still pending" pending "$last_eval"
		print_list "Failed" failed "$last_eval"
		write_summary "timed out" "$last_eval"
		if [[ -n "$hard_end" && -n "$quiet_since" ]] && ((! poll_ok)); then
			gate_annotation "::error title=all-checks-gate::Timed out after ${waited}s: the last API poll failed, so the quiet period could not be confirmed; re-run the gate"
		elif [[ -n "$quiet_since" ]]; then
			gate_annotation "::error title=all-checks-gate::Timed out after ${waited}s while settling (nothing pending for under ${SETTLE_SECONDS}s); raise timeout-minutes or lower settle-seconds"
		else
			gate_annotation "::error title=all-checks-gate::Timed out after ${waited}s waiting for checks to finish"
		fi
		write_outputs failed
		exit 1
	fi
	if [[ -n "$hard_end" && -n "$quiet_since" ]] && ((poll_ok)); then
		# Poll when the quiet period ends, however long the poll interval is.
		quiet_left=$((quiet_since + SETTLE_SECONDS - t))
		((quiet_left >= 1)) || quiet_left=1
		((sleep_for <= quiet_left)) || sleep_for="$quiet_left"
	fi
	((sleep_for <= remaining)) || sleep_for="$remaining"
	sleep "$sleep_for"
done

failed_count="$(jq '.failed | length' <<<"$last_eval")"
passed_count="$(jq '.passed | length' <<<"$last_eval")"
print_list "Passed" passed "$last_eval"
if ((failed_count > 0)); then
	print_list "Failed" failed "$last_eval"
	write_summary "failed" "$last_eval"
	gate_annotation "::error title=all-checks-gate::${failed_count} check(s) did not pass"
	write_outputs failed
	exit 1
fi
if ((passed_count == 0)); then
	if [[ "$ALLOW_EMPTY" != "true" ]]; then
		write_summary "failed (no other checks)" "$last_eval"
		gate_annotation "::error title=all-checks-gate::No other checks found on ${HEAD_SHA}; check that the other workflows trigger on ${GITHUB_EVENT_NAME:-this event} (allow-empty: true accepts this)"
		write_outputs failed
		exit 1
	fi
	gate_annotation "::warning title=all-checks-gate::No other checks found on ${HEAD_SHA}; nothing to gate (allow-empty)"
fi
write_summary "passed" "$last_eval"
echo "All ${passed_count} other check(s) passed"
write_outputs passed

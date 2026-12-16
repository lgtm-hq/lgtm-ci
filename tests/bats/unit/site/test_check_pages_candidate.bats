#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Tests for scripts/ci/site/check-pages-candidate.sh, the last gate
#          before the docs site is published: a successful Site quality run
#          for the candidate is required, and the candidate is published
#          unless main contains a different version of a file the site is
#          built from, judged from both commits' full Git trees.

load "../../../helpers/common"
load "../../../helpers/mocks"

SCRIPT="${PROJECT_ROOT}/scripts/ci/site/check-pages-candidate.sh"
A="aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
B="bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
C="cccccccccccccccccccccccccccccccccccccccc"

setup() {
	setup_temp_dir
	save_path
	export FIXTURES="${BATS_TEST_TMPDIR}/gh"
	mkdir -p "$FIXTURES" "${BATS_TEST_TMPDIR}/bin"
	export GITHUB_OUTPUT="${BATS_TEST_TMPDIR}/output"
	: >"$GITHUB_OUTPUT"
	export CANDIDATE_SHA="$A" REPOSITORY="lgtm-hq/lgtm-ci" BRANCH="main" GITHUB_RUN_ATTEMPT=1
	export GH_CALLS="${BATS_TEST_TMPDIR}/gh_calls"
	: >"$GH_CALLS"
	# gh mock: answers from fixture files by endpoint, applies --jq with jq.
	cat >"${BATS_TEST_TMPDIR}/bin/gh" <<'EOF'
#!/usr/bin/env bash
printf '%s\n' "$*" >>"$GH_CALLS"
args=("$@")
filter=""
endpoint=""
for ((i = 1; i < ${#args[@]}; i++)); do
	case "${args[$i]}" in
	--jq) filter="${args[$((i + 1))]}"; i=$((i + 1)) ;;
	--paginate) echo "the gate must not rely on pagination" >&2; exit 8 ;;
	*) endpoint="${args[$i]}" ;;
	esac
done
case "$endpoint" in
*/actions/workflows/*) file="$FIXTURES/runs.json" ;;
*/git/ref/heads/*) file="$FIXTURES/ref.json" ;;
*/compare/*) file="$FIXTURES/compare.json" ;;
*/git/trees/*) sha="${endpoint##*/git/trees/}"; file="$FIXTURES/tree-${sha%%\?*}.json" ;;
*) echo "unexpected endpoint $endpoint" >&2; exit 9 ;;
esac
[[ -f "$file" ]] || { echo "no fixture for $endpoint" >&2; exit 7; }
if [[ -n "$filter" ]]; then jq -r "$filter" "$file"; else cat "$file"; fi
EOF
	chmod +x "${BATS_TEST_TMPDIR}/bin/gh"
	export PATH="${BATS_TEST_TMPDIR}/bin:$PATH"
}

teardown() {
	restore_path
	teardown_temp_dir
}

_runs() { # successful quality run for $1 with event $2
	printf '{"workflow_runs":[{"head_sha":"%s","head_branch":"main","conclusion":"success","event":"%s","head_repository":{"full_name":"lgtm-hq/lgtm-ci"}}]}\n' "$1" "$2" >"$FIXTURES/runs.json"
}
_head() { printf '{"object":{"sha":"%s"}}\n' "$1" >"$FIXTURES/ref.json"; }
_ahead() { printf '{"status":"%s","files":[]}\n' "${1:-ahead}" >"$FIXTURES/compare.json"; }
# _tree SHA [truncated] -- "path blob" pairs on stdin
_tree() {
	local sha="$1" truncated="${2:-false}"
	jq -Rn --argjson truncated "$truncated" '
		{truncated: $truncated,
		 tree: [inputs | select(length > 0) | split(" ") | {path: .[0], type: "blob", sha: .[1]}]}' \
		>"$FIXTURES/tree-${sha}.json"
}
_site_files() {
	printf '%s\n' \
		"docs/README.md 1111" \
		"docs/getting-started.md 2222" \
		"apps/site/package.json 3333" \
		"catalog/catalog.yml 4444" \
		".github/workflows/reusable-test-python.yml 5555"
}
_unrelated_files() { # $1 files, blob $2
	local i
	for ((i = 0; i < $1; i++)); do printf 'tests/python/generated_%04d.py %s\n' "$i" "$2"; done
}
_publish() { grep '^publish=' "$GITHUB_OUTPUT" || true; }

@test "check-pages-candidate: works with only the variables the deploy workflow sets" {
	# deploy-pages.yml sets CANDIDATE_SHA, REPOSITORY and GH_TOKEN; BRANCH and
	# QUALITY_WORKFLOW come from this script's defaults and must reach the
	# freshness check it hands over to.
	_runs "$A" push
	_head "$B"
	_ahead
	_site_files | _tree "$A"
	{ _site_files; printf 'README.md 9999\n'; } | _tree "$B"
	run env -u BRANCH -u QUALITY_WORKFLOW -u MODE -u CURRENT_PATHS bash "$SCRIPT"
	assert_success
	refute_output --partial "is required"
	assert_output --partial "checking it is current for main"
	assert_equal "$(_publish)" "publish=true"
	: >"$GITHUB_OUTPUT"
	_head "$A"
	run env -u BRANCH -u QUALITY_WORKFLOW bash "$SCRIPT"
	assert_success
	assert_equal "$(_publish)" "publish=true"
}

@test "check-pages-candidate: records the decision's attempt and the watched paths for the deploy" {
	_runs "$A" push
	_head "$A"
	run env GITHUB_RUN_ATTEMPT=3 bash "$SCRIPT"
	assert_success
	run grep -c '^attempt=3$' "$GITHUB_OUTPUT"
	assert_output "1"
	# The paths output is the multiline SITE_PATHS list the reusable rechecks.
	local delimiter
	delimiter="$(sed -n 's/^paths<<//p' "$GITHUB_OUTPUT")"
	[[ -n "$delimiter" ]]
	run bash -c "sed -n '/^paths<</,/^${delimiter}\$/p' \"\$GITHUB_OUTPUT\" | sed '1d;\$d'"
	assert_output "$(bash "$SCRIPT" --print-site-paths)"
}

@test "check-pages-candidate: publishes the head of main after a passed quality run" {
	_runs "$A" push
	_head "$A"
	run bash "$SCRIPT"
	assert_success
	assert_equal "$(_publish)" "publish=true"
	run grep -c "git/trees" "$GH_CALLS"
	assert_output "0"
}

@test "check-pages-candidate: a large unrelated diff does not leave the docs unpublished" {
	_runs "$A" push
	_head "$B"
	_ahead
	{ _site_files; _unrelated_files 450 aaaa; } | _tree "$A"
	{ _site_files; _unrelated_files 450 bbbb; printf 'README.md 9999\n'; } | _tree "$B"
	run bash "$SCRIPT"
	assert_success
	assert_output --partial "no site file differs from the candidate"
	assert_equal "$(_publish)" "publish=true"
}

@test "check-pages-candidate: a docs change hidden behind 450 other changed files supersedes the candidate" {
	_runs "$A" push
	_head "$B"
	_ahead
	{ _site_files; _unrelated_files 450 aaaa; } | _tree "$A"
	{ _site_files | sed 's/^docs\/getting-started.md 2222$/docs\/getting-started.md 2223/'; _unrelated_files 450 bbbb; } | _tree "$B"
	run bash "$SCRIPT"
	assert_success
	assert_output --partial "which changed docs/getting-started.md"
	assert_equal "$(_publish)" "publish=false"
}

@test "check-pages-candidate: an added or deleted site file supersedes the candidate" {
	_runs "$A" push
	_head "$B"
	_ahead
	_site_files | _tree "$A"
	{ _site_files | grep -v '^catalog/'; printf 'docs/guides/new.md 7777\n'; } | _tree "$B"
	run bash "$SCRIPT"
	assert_success
	assert_output --partial "catalog/catalog.yml docs/guides/new.md"
	assert_equal "$(_publish)" "publish=false"
}

@test "check-pages-candidate: queue order, an older run finishing last never publishes over a newer site" {
	# B passed quality after C, but C (newer, already published) changed docs.
	_runs "$B" push
	_head "$C"
	_ahead
	_site_files | _tree "$B"
	_site_files | sed 's/^docs\/README.md 1111$/docs\/README.md 1112/' | _tree "$C"
	run env CANDIDATE_SHA="$B" bash "$SCRIPT"
	assert_success
	assert_equal "$(_publish)" "publish=false"
	# C itself, queued behind B, is still published.
	: >"$GITHUB_OUTPUT"
	_runs "$C" push
	run env CANDIDATE_SHA="$C" bash "$SCRIPT"
	assert_success
	assert_equal "$(_publish)" "publish=true"
}

@test "check-pages-candidate: a truncated tree fails closed" {
	_runs "$A" push
	_head "$B"
	_ahead
	_site_files | _tree "$A"
	_site_files | _tree "$B" true
	run bash "$SCRIPT"
	assert_failure 1
	assert_output --partial "is truncated or unreadable"
	assert_equal "$(_publish)" ""
}

@test "check-pages-candidate: a main that is not ahead of the candidate supersedes it" {
	_runs "$A" workflow_dispatch
	_head "$B"
	_ahead diverged
	run bash "$SCRIPT"
	assert_success
	assert_output --partial "is not ahead of the candidate (diverged)"
	assert_equal "$(_publish)" "publish=false"
}

@test "check-pages-candidate: no successful quality run fails before reading main" {
	printf '{"workflow_runs":[]}\n' >"$FIXTURES/runs.json"
	run bash "$SCRIPT"
	assert_failure 1
	assert_output --partial "No successful site-quality.yml run on main for ${A}"
	assert_equal "$(_publish)" ""
	run grep -c "git/ref" "$GH_CALLS"
	assert_output "0"
}

@test "check-pages-candidate: a pull request run or another repository does not count" {
	_runs "$A" pull_request
	run bash "$SCRIPT"
	assert_failure 1
	printf '{"workflow_runs":[{"head_sha":"%s","head_branch":"main","conclusion":"success","event":"push","head_repository":{"full_name":"fork/lgtm-ci"}}]}\n' "$A" >"$FIXTURES/runs.json"
	run bash "$SCRIPT"
	assert_failure 1
}

@test "check-pages-candidate: rejects a short SHA and a malformed repository" {
	run env CANDIDATE_SHA=abc123 bash "$SCRIPT"
	assert_failure 1
	assert_output --partial "not a full commit SHA"
	run env REPOSITORY='a/b;rm' bash "$SCRIPT"
	assert_failure 1
	assert_output --partial "not owner/name"
}

@test "check-pages-candidate: SITE_PATHS equal the Site quality push paths" {
	local workflow="${PROJECT_ROOT}/.github/workflows/site-quality.yml"
	local expected actual
	expected="$(python3 -I -c '
import sys, yaml
doc = yaml.safe_load(open(sys.argv[1]))
on = doc.get("on", doc.get(True))
for path in on["push"]["paths"]:
    print(path.replace("**", "*"))
' "$workflow" | sort)"
	actual="$(bash "$SCRIPT" --print-site-paths | sort)"
	assert_equal "$actual" "$expected"
}

@test "deploy-pages.yml: per-candidate concurrency and the gate right before the deploy" {
	run python3 -I -c '
import sys, yaml
doc = yaml.safe_load(open(sys.argv[1]))
on = doc.get("on", doc.get(True))
concurrency = doc["concurrency"]
jobs = doc["jobs"]
assert on["workflow_run"]["workflows"] == ["Site quality"], on
assert on["workflow_run"]["types"] == ["completed"], on
assert "push" not in on, "a push must not deploy before Site quality passes"
# A late older or failed completion must not evict a newer queued deploy.
assert "workflow_run.head_sha" in concurrency["group"], concurrency
assert concurrency["cancel-in-progress"] is False, concurrency
build_if = jobs["build"]["if"]
for needed in ("conclusion == '\''success'\''", "head_branch == '\''main'\''",
               "head_repository.full_name == github.repository"):
    assert needed in build_if, needed
assert jobs["gate"]["needs"] == "build", jobs["gate"]
assert jobs["deploy"]["needs"] == ["build", "gate"], jobs["deploy"]
admit = " ".join(jobs["deploy"]["if"].split())
assert admit == ("needs.gate.outputs.publish == '\''true'\'' && "
                 "needs.gate.outputs.attempt == format('\''{0}'\'', github.run_attempt)"), admit
assert jobs["deploy"]["with"]["current-commit"] == "${{ needs.build.outputs.candidate }}"
assert jobs["deploy"]["with"]["current-paths"] == "${{ needs.gate.outputs.paths }}"
assert jobs["refuse-stale-retry"]["needs"] == ["gate", "deploy"], jobs["refuse-stale-retry"]
steps = {step.get("name"): step for step in jobs["build"]["steps"]}
assert steps["Build docs site"]["env"]["SITE_EXPECTED_CHANNEL"] == "production"
print("ok")
' "${PROJECT_ROOT}/.github/workflows/deploy-pages.yml"
	assert_success
	assert_output "ok"
}

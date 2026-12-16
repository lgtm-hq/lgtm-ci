#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Tests for scripts/ci/site/check-pages-candidate.sh, the last gate
#          before the docs site is published: a successful Site quality run
#          for the candidate is required, and the candidate is published
#          unless a later commit on main changed what the site is built from.

load "../../../helpers/common"
load "../../../helpers/mocks"

SCRIPT="${PROJECT_ROOT}/scripts/ci/site/check-pages-candidate.sh"
A="aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
B="bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"

setup() {
	setup_temp_dir
	save_path
	export FIXTURES="${BATS_TEST_TMPDIR}/gh"
	mkdir -p "$FIXTURES" "${BATS_TEST_TMPDIR}/bin"
	export GITHUB_OUTPUT="${BATS_TEST_TMPDIR}/output"
	: >"$GITHUB_OUTPUT"
	export CANDIDATE_SHA="$A" REPOSITORY="lgtm-hq/lgtm-ci" BRANCH="main"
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
	--paginate) ;;
	*) endpoint="${args[$i]}" ;;
	esac
done
case "$endpoint" in
*/actions/workflows/*) file="$FIXTURES/runs.json" ;;
*/git/ref/heads/*) file="$FIXTURES/ref.json" ;;
*/compare/*) file="$FIXTURES/compare.json" ;;
*) echo "unexpected endpoint $endpoint" >&2; exit 9 ;;
esac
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
_compare() { # status, then changed files; two pages
	local status="$1" first="$2" second="${3:-}"
	{
		printf '{"status":"%s","files":[{"filename":"%s"}]}\n' "$status" "$first"
		if [[ -n "$second" ]]; then
			printf '{"status":"%s","files":[{"filename":"%s"}]}\n' "$status" "$second"
		fi
	} >"$FIXTURES/compare.json"
}

@test "check-pages-candidate: publishes the head of main after a passed quality run" {
	_runs "$A" push
	_head "$A"
	run bash "$SCRIPT"
	assert_success
	assert_equal "$(cat "$GITHUB_OUTPUT")" "publish=true"
	refute_output --partial "compare"
}

@test "check-pages-candidate: an unrelated later push does not leave the docs unpublished" {
	_runs "$A" push
	_head "$B"
	_compare ahead "README.md" "scripts/ci/actions/run-bats-tests.sh"
	run bash "$SCRIPT"
	assert_success
	assert_output --partial "no later commit changed what the site is built from"
	assert_equal "$(cat "$GITHUB_OUTPUT")" "publish=true"
}

@test "check-pages-candidate: a later site change supersedes the candidate, on any page of the compare" {
	_runs "$A" push
	_head "$B"
	_compare ahead "README.md" "docs/getting-started.md"
	run bash "$SCRIPT"
	assert_success
	assert_output --partial "which changed docs/getting-started.md"
	assert_equal "$(cat "$GITHUB_OUTPUT")" "publish=false"
}

@test "check-pages-candidate: a renamed site file counts by its old path" {
	_runs "$A" push
	_head "$B"
	printf '{"status":"ahead","files":[{"filename":"notes/x.md","previous_filename":"docs/x.md"}]}\n' >"$FIXTURES/compare.json"
	run bash "$SCRIPT"
	assert_success
	assert_equal "$(cat "$GITHUB_OUTPUT")" "publish=false"
}

@test "check-pages-candidate: a main that is not ahead of the candidate supersedes it" {
	_runs "$A" workflow_dispatch
	_head "$B"
	_compare diverged "README.md"
	run bash "$SCRIPT"
	assert_success
	assert_output --partial "is not ahead of the candidate (diverged)"
	assert_equal "$(cat "$GITHUB_OUTPUT")" "publish=false"
}

@test "check-pages-candidate: no successful quality run fails before reading main" {
	printf '{"workflow_runs":[]}\n' >"$FIXTURES/runs.json"
	run bash "$SCRIPT"
	assert_failure 1
	assert_output --partial "No successful site-quality.yml run on main for ${A}"
	assert_equal "$(cat "$GITHUB_OUTPUT")" ""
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

#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Integration tests for check-vuln-suppressions.sh

load "../../helpers/common"
load "../../helpers/mocks"
load "../../helpers/github_env"
load "../../helpers/fake_python"
load "../../helpers/vuln_suppressions"

bats_require_minimum_version 1.5.0

SCRIPT="${PROJECT_ROOT}/scripts/ci/security/check-vuln-suppressions.sh"

setup() {
	setup_temp_dir
	save_path
	setup_github_env
	export LIB_DIR
	export BATS_TEST_TMPDIR
	export PROJECT_ROOT
	export SCRIPT
	export GH_TOKEN="fake-token"
	export GITHUB_REPOSITORY="test-org/test-repo"
	export GITHUB_SERVER_URL="https://github.com"
}

teardown() {
	restore_path
	teardown_github_env
	teardown_temp_dir
}

# osv-scanner mock for the Go toolchain tests. Each scan appends the --config
# path it got (the second-to-last argument, before ".") to probe-config-paths.
# It models how a release treats a go.mod toolchain advisory, with the real
# exit codes (1 when it reports vulnerabilities, 127 on an error):
#   needs-key       (2.4.0 and later) reports it only when the config sets
#                   ScanGoModVersion = true
#   rejects-key     (before 2.4.0) always reports it, and fails on that key as
#                   an unknown config key
#   broken          fails every scan with an unrelated error
#   rejects-broken  fails on the key, then fails the retry with an unrelated
#                   error
mock_osv_go_toolchain() {
	local behaviour="$1"
	local mock_bin="${BATS_TEST_TMPDIR}/bin"
	mkdir -p "$mock_bin"
	cat >"${mock_bin}/osv-scanner" <<EOF
#!/usr/bin/env bash
cfg="\${@: -2:1}"
printf '%s\n' "\$cfg" >>'$BATS_TEST_TMPDIR/probe-config-paths'
has_key=0
grep -qx 'ScanGoModVersion = true' "\$cfg" && has_key=1
if [[ "$behaviour" == "broken" || ("$behaviour" == "rejects-broken" && \$has_key -eq 0) ]]; then
	echo "failed to query OSV API: connection refused" >&2
	exit 127
fi
if [[ "$behaviour" == rejects-* && \$has_key -eq 1 ]]; then
	echo "unknown keys in config file: ScanGoModVersion" >&2
	exit 127
fi
if [[ "$behaviour" == "rejects-key" || \$has_key -eq 1 ]]; then
	printf '%s' '{"results":[{"source":{"path":"/repo/go.mod","type":"lockfile"},"packages":[{"package":{"name":"stdlib","version":"1.20.0","ecosystem":"Go"},"vulnerabilities":[{"id":"GO-2023-1568"}],"groups":[{"ids":["GO-2023-1568"],"aliases":["GO-2023-1568"],"max_severity":""}]}]}]}'
	exit 1
fi
printf '%s' '{"results":[]}'
EOF
	chmod +x "${mock_bin}/osv-scanner"
	if [[ ":$PATH:" != *":${mock_bin}:"* ]]; then
		export PATH="${mock_bin}:$PATH"
	fi
}

@test "vuln-suppressions: exits cleanly when config file is missing" {
	setup_mock_git_repo
	mock_gh_for_cleanup_pr
	run bash -c "
		cd '$MOCK_GIT_REPO'
		export GITHUB_WORKSPACE='$MOCK_GIT_REPO'
		export GH_TOKEN='$GH_TOKEN'
		'$SCRIPT' 2>&1
	"
	assert_success
	assert_output --partial "Nothing to check"
}

@test "vuln-suppressions: exits cleanly when all suppressions are active" {
	setup_suppression_repo
	cat >"$MOCK_GIT_REPO/.osv-scanner.toml" <<'EOF'
[[IgnoredVulns]]
id = "GHSA-active-1111"
ignoreUntil = 2099-12-31
reason = "still present"
EOF
	(
		cd "$MOCK_GIT_REPO" || exit 1
		git add .osv-scanner.toml
		git commit -q --amend --no-edit
	)

	mock_osv_probe "$(probe_json GHSA-active-1111)"

	run_check_script
	assert_success
	assert_output --partial "All suppressions are active"
}

setup_active_go_stdlib_suppression() {
	setup_suppression_repo
	cat >"$MOCK_GIT_REPO/.osv-scanner.toml" <<'EOF'
[[IgnoredVulns]]
id = "GO-2023-1568"
reason = "Go stdlib advisory"
EOF
	(
		cd "$MOCK_GIT_REPO" || exit 1
		git add .osv-scanner.toml
		git commit -q --amend --no-edit
	)
	# A regression would reach the cleanup path; fail there instead of
	# calling the real gh.
	mock_command_multi "gh" "*) exit 1;;"
}

@test "vuln-suppressions: a scanner that needs ScanGoModVersion keeps a Go toolchain suppression active" {
	setup_active_go_stdlib_suppression
	mock_osv_go_toolchain needs-key

	run_check_script
	assert_success
	assert_output --partial "All suppressions are active"
	refute_output --partial "Stale"
	refute_output --partial "rejected ScanGoModVersion"
	run wc -l <"$BATS_TEST_TMPDIR/probe-config-paths"
	assert_output --regexp '^ *1$'
}

@test "vuln-suppressions: a scanner that rejects ScanGoModVersion is probed again with an empty config" {
	setup_active_go_stdlib_suppression
	mock_osv_go_toolchain rejects-key

	run_check_script
	assert_success
	assert_output --partial "rejected ScanGoModVersion"
	assert_output --partial "All suppressions are active"
	run wc -l <"$BATS_TEST_TMPDIR/probe-config-paths"
	assert_output --regexp '^ *2$'
	run sed -n 2p "$BATS_TEST_TMPDIR/probe-config-paths"
	assert_output "/dev/null"
}

@test "vuln-suppressions: other probe failures are not retried" {
	setup_active_go_stdlib_suppression
	mock_osv_go_toolchain broken

	run_check_script -127
	assert_failure 127
	assert_output --partial "osv-scanner failed with exit code 127"
	assert_output --partial "connection refused"
	refute_output --partial "rejected ScanGoModVersion"
	run wc -l <"$BATS_TEST_TMPDIR/probe-config-paths"
	assert_output --regexp '^ *1$'
}

@test "vuln-suppressions: a failing retry fails the job" {
	setup_active_go_stdlib_suppression
	mock_osv_go_toolchain rejects-broken

	run_check_script -127
	assert_failure 127
	assert_output --partial "rejected ScanGoModVersion"
	assert_output --partial "osv-scanner failed with exit code 127"
	assert_output --partial "connection refused"
	run wc -l <"$BATS_TEST_TMPDIR/probe-config-paths"
	assert_output --regexp '^ *2$'
}

@test "vuln-suppressions: the probe config file is removed after the run" {
	local cfg
	setup_active_go_stdlib_suppression
	mock_osv_go_toolchain needs-key

	run_check_script
	assert_success
	cfg="$(head -n 1 "$BATS_TEST_TMPDIR/probe-config-paths")"
	[ -n "$cfg" ]
	[ "$cfg" != "/dev/null" ]
	[ ! -e "$cfg" ]
}

# Write a TOML with a single stale suppression and commit it.
write_stale_only_toml() {
	cat >"$MOCK_GIT_REPO/.osv-scanner.toml" <<'EOF'
[[IgnoredVulns]]
id = "GHSA-stale-2222"
ignoreUntil = 2099-12-31
reason = "resolved upstream"
EOF
	(
		cd "$MOCK_GIT_REPO" || exit 1
		git add .osv-scanner.toml
		git commit -q --amend --no-edit
	)
}

# Write a TOML with one stale and one active suppression and commit it, so the
# cleanup edits the file instead of removing it.
write_stale_and_active_toml() {
	cat >"$MOCK_GIT_REPO/.osv-scanner.toml" <<'EOF'
[[IgnoredVulns]]
id = "GHSA-stale-2222"
ignoreUntil = 2099-12-31
reason = "resolved upstream"

[[IgnoredVulns]]
id = "GHSA-active-1111"
ignoreUntil = 2099-12-31
reason = "still present"
EOF
	(
		cd "$MOCK_GIT_REPO" || exit 1
		git add .osv-scanner.toml
		git commit -q --amend --no-edit
	)
}

@test "vuln-suppressions: removes stale suppressions via cleanup PR" {
	setup_suppression_repo
	write_stale_only_toml

	mock_osv_probe '{"results":[]}'
	mock_gh_for_cleanup_pr "https://github.com/test-org/test-repo/pull/42"

	run_check_script
	assert_success
	assert_output --partial "Cleanup PR created"
	assert_output --partial "https://github.com/test-org/test-repo/pull/42"

	[[ ! -f "$MOCK_GIT_REPO/.osv-scanner.toml" ]] || ! grep -q 'GHSA-stale-2222' "$MOCK_GIT_REPO/.osv-scanner.toml"
}

@test "vuln-suppressions: commits an edited TOML through create-signed-commit reset mode" {
	setup_suppression_repo
	write_stale_and_active_toml
	local head_before
	head_before=$(git -C "$MOCK_GIT_REPO" rev-parse HEAD)

	mock_osv_probe "$(probe_json GHSA-active-1111)"
	mock_gh_for_cleanup_pr "https://github.com/test-org/test-repo/pull/50"

	run_check_script
	assert_success
	assert_output --partial "Created signed commit abc123abc123abc123abc123abc123abc123abc1"

	# Reset mode: the commit is made on a temporary branch created at the
	# default branch head, then the cleanup branch is created at the commit.
	[ "$(_commit_input | jq -r '.expectedHeadOid')" = "$BASE_SHA" ]
	[ "$(_commit_input | jq -r '.branch.repositoryNameWithOwner')" = "test-org/test-repo" ]
	[[ "$(_commit_input | jq -r '.branch.branchName')" == signed-commit-tmp/* ]]
	[ "$(_commit_input | jq -r '.message.headline')" = "chore(security): remove 1 stale vulnerability suppression (GHSA-stale-2222)" ]
	[[ "$(_commit_input | jq -r '.message.body')" == *'GHSA-stale-2222'* ]]
	[ "$(_commit_input | jq -r '.fileChanges.additions | length')" = "1" ]
	[ "$(_commit_input | jq -r '.fileChanges.additions[0].path')" = ".osv-scanner.toml" ]
	[ "$(_commit_input | jq -r '.fileChanges | has("deletions")')" = "false" ]
	_commit_input | jq -r '.fileChanges.additions[0].contents' | base64 -d | grep -q 'GHSA-active-1111'
	run bash -c "jq -r '.variables.input.fileChanges.additions[0].contents' '$MOCK_GH_GRAPHQL_PAYLOAD' | base64 -d | grep -q 'GHSA-stale-2222'"
	assert_failure

	run grep -E "git/refs -f ref=refs/heads/chore/vuln-suppression-cleanup -f sha=abc123abc123abc123abc123abc123abc123abc1" "$MOCK_GH_LOG"
	assert_success
	run grep -E "pr create --repo test-org/test-repo --head chore/vuln-suppression-cleanup --base main" "$MOCK_GH_LOG"
	assert_success

	# Nothing is committed or pushed with the git CLI.
	[ "$(git -C "$MOCK_GIT_REPO" rev-parse HEAD)" = "$head_before" ]
	run git -C "${BATS_TEST_TMPDIR}/bare.git" for-each-ref --format='%(refname)' 'refs/heads/chore/'
	assert_success
	assert_output ""
}

@test "vuln-suppressions: deletes the TOML through create-signed-commit when nothing remains" {
	setup_suppression_repo
	write_stale_only_toml

	mock_osv_probe '{"results":[]}'
	mock_gh_for_cleanup_pr "https://github.com/test-org/test-repo/pull/51"

	run_check_script
	assert_success

	[ "$(_commit_input | jq -r '.fileChanges.deletions[0].path')" = ".osv-scanner.toml" ]
	[ "$(_commit_input | jq -r '.fileChanges | has("additions")')" = "false" ]
}

@test "vuln-suppressions: aborts before any write when the default branch changed the TOML" {
	setup_suppression_repo
	write_stale_only_toml

	mock_osv_probe '{"results":[]}'
	mock_gh_for_cleanup_pr
	export MOCK_CONTENTS_SHA="0000000000000000000000000000000000000000"

	run_check_script
	assert_failure
	assert_output --partial "differs from the checked-out version"

	run grep -E "graphql|git/refs|pr create" "$MOCK_GH_LOG"
	assert_failure
}

@test "vuln-suppressions: adds each cleanup label separately after the PR exists" {
	setup_suppression_repo
	write_stale_only_toml

	mock_osv_probe '{"results":[]}'
	mock_gh_for_cleanup_pr "https://github.com/test-org/test-repo/pull/55"

	run_check_script
	assert_success

	run grep -F "pr create" "$MOCK_GH_LOG"
	assert_success
	refute_output --partial "--label"

	local pr_edit="pr edit https://github.com/test-org/test-repo/pull/55 --repo test-org/test-repo --add-label"
	grep -qxF "${pr_edit} security" "$MOCK_GH_LOG"
	grep -qxF "${pr_edit} dependencies" "$MOCK_GH_LOG"
	grep -qxF "${pr_edit} automation" "$MOCK_GH_LOG"
	run grep -F -- "--add-label security,dependencies,automation" "$MOCK_GH_LOG"
	assert_failure

	# PR is created before any label is applied.
	local create_line edit_line
	create_line=$(grep -n "pr create" "$MOCK_GH_LOG" | head -1 | cut -d: -f1)
	edit_line=$(grep -n "pr edit" "$MOCK_GH_LOG" | head -1 | cut -d: -f1)
	((create_line < edit_line))
}

@test "vuln-suppressions: a missing label still produces the PR and only warns" {
	setup_suppression_repo
	write_stale_only_toml

	mock_osv_probe '{"results":[]}'
	mock_gh_for_cleanup_pr "https://github.com/test-org/test-repo/pull/57"
	export MOCK_MISSING_LABELS="automation"

	run_check_script
	assert_success
	assert_output --partial "Could not add label 'automation'"
	assert_output --partial "Cleanup PR created"

	# The other labels are still applied and the branch is kept.
	grep -qF -- "--add-label security" "$MOCK_GH_LOG"
	grep -qF -- "--add-label dependencies" "$MOCK_GH_LOG"
	assert_no_branch_delete
}

@test "vuln-suppressions: creates unlabeled cleanup PR when labels are empty" {
	setup_suppression_repo
	write_stale_only_toml

	mock_osv_probe '{"results":[]}'
	mock_gh_for_cleanup_pr "https://github.com/test-org/test-repo/pull/56"

	run bash -c "
		cd '$MOCK_GIT_REPO'
		export GITHUB_WORKSPACE='$MOCK_GIT_REPO'
		export GH_TOKEN='$GH_TOKEN'
		export CLEANUP_PR_LABELS=''
		export PATH='$PATH'
		'$SCRIPT' 2>&1
	"
	assert_success
	assert_output --partial "Cleanup PR created"

	run grep -F "pr create" "$MOCK_GH_LOG"
	assert_success
	run grep -E -- "--label|--add-label|pr edit" "$MOCK_GH_LOG"
	assert_failure
}

# The cleanup branch was deleted only if still at this run's own commit
# (the OID the createCommitOnBranch mock returns), never unconditionally.
assert_branch_deleted_at_created_commit() {
	grep -qF -- "-f name=refs/heads/chore/vuln-suppression-cleanup -f before=abc123abc123abc123abc123abc123abc123abc1 " "$MOCK_GH_LOG"
	grep -qxF "refs/heads/chore/vuln-suppression-cleanup" "$MOCK_DELETED_REFS"
	run grep -F -- "-X DELETE repos/test-org/test-repo/git/refs/heads/chore/" "$MOCK_GH_LOG"
	assert_failure
}

# No delete of a cleanup branch was even asked for.
assert_no_branch_delete() {
	run grep -E -- "updateRefs|-X DELETE repos/test-org/test-repo/git/refs/heads/chore/" "$MOCK_GH_LOG"
	assert_failure
	[ ! -s "$MOCK_DELETED_REFS" ]
}

@test "vuln-suppressions: PR creation failure deletes the branch and exits non-zero" {
	setup_suppression_repo
	write_stale_only_toml

	mock_osv_probe '{"results":[]}'
	mock_gh_for_cleanup_pr
	export MOCK_PR_CREATE_FAIL=true

	run_check_script
	assert_failure
	assert_output --partial "Failed to create the cleanup PR"
	refute_output --partial "Cleanup PR created"

	assert_branch_deleted_at_created_commit
	run grep -F "pr edit" "$MOCK_GH_LOG"
	assert_failure

	grep -qF "Stale vulnerability suppression cleanup failed" "$GITHUB_STEP_SUMMARY"
	grep -qE 'chore/vuln-suppression-cleanup` \(deleted\)' "$GITHUB_STEP_SUMMARY"
}

# An unrecognised create error keeps a generic message that does not name the
# repository setting and suggests no blind re-run (#1802).
@test "vuln-suppressions: an unrelated PR creation error keeps a generic message and lists the stale IDs" {
	setup_suppression_repo
	write_stale_only_toml

	mock_osv_probe '{"results":[]}'
	mock_gh_for_cleanup_pr
	export MOCK_PR_CREATE_FAIL=true

	run_check_script
	assert_failure
	assert_line "::error::Creating the cleanup PR failed; the job log shows gh's error. Fix the cause it names before running the workflow again."
	refute_output --partial "Allow GitHub Actions to create and approve pull requests"
	refute_output --partial "cleanup-app-token"

	grep -qF "Creating the cleanup PR failed; the job log shows gh's error." "$GITHUB_STEP_SUMMARY"
	grep -qF -- '- `GHSA-stale-2222` (stale' "$GITHUB_STEP_SUMMARY"
	run grep -qiE 're-?run the workflow' "$GITHUB_STEP_SUMMARY"
	assert_failure
	run grep -qF "Allow GitHub Actions" "$GITHUB_STEP_SUMMARY"
	assert_failure
}

@test "vuln-suppressions: PR creation failure surfaces a compare URL when the branch cannot be deleted" {
	setup_suppression_repo
	write_stale_only_toml

	mock_osv_probe '{"results":[]}'
	mock_gh_for_cleanup_pr
	export MOCK_PR_CREATE_FAIL=true
	export MOCK_DELETE_FAIL=true

	run_check_script
	assert_failure
	assert_output --partial "Could not delete branch"
	refute_output --partial "moved after the cleanup commit"

	grep -qE 'chore/vuln-suppression-cleanup` \(left in place\)' "$GITHUB_STEP_SUMMARY"
	grep -qE 'https://github.com/test-org/test-repo/compare/main\.\.\.chore/vuln-suppression-cleanup\?expand=1' "$GITHUB_STEP_SUMMARY"
	grep -qF "The branch could not be deleted." "$GITHUB_STEP_SUMMARY"
	grep -qF -- '- `GHSA-stale-2222` (stale' "$GITHUB_STEP_SUMMARY"
}

@test "vuln-suppressions: keeps the branch when the create error cannot be checked" {
	setup_suppression_repo
	write_stale_only_toml

	mock_osv_probe '{"results":[]}'
	mock_gh_for_cleanup_pr
	export MOCK_PR_CREATE_FAIL=true
	export MOCK_PR_LIST_HEAD_FAIL=true

	run_check_script
	assert_failure
	assert_output --partial "also failed; leaving the branch in place"

	assert_no_branch_delete
	grep -qE 'chore/vuln-suppression-cleanup` \(left in place\)' "$GITHUB_STEP_SUMMARY"
	grep -qF "It could not be verified whether a PR exists" "$GITHUB_STEP_SUMMARY"
	grep -qF -- '- `GHSA-stale-2222` (stale' "$GITHUB_STEP_SUMMARY"
}

@test "vuln-suppressions: refuses an absolute suppression path before any write" {
	setup_suppression_repo
	write_stale_only_toml

	mock_osv_probe '{"results":[]}'
	mock_gh_for_cleanup_pr
	export CONFIG_PATH="$MOCK_GIT_REPO/.osv-scanner.toml"

	run_check_script
	assert_failure
	assert_output --partial "must be a plain repo-relative path"

	run grep -E "graphql|git/refs|pr create" "$MOCK_GH_LOG"
	assert_failure
}

@test "vuln-suppressions: keeps the branch when the PR exists despite a create error" {
	setup_suppression_repo
	write_stale_only_toml

	mock_osv_probe '{"results":[]}'
	mock_gh_for_cleanup_pr
	export MOCK_PR_CREATE_FAIL=true
	export MOCK_PR_AFTER_FAIL="https://github.com/test-org/test-repo/pull/58"

	run_check_script
	assert_success
	assert_output --partial "Cleanup PR created"
	refute_output --partial "::error::"

	assert_no_branch_delete
	grep -qF "pr edit https://github.com/test-org/test-repo/pull/58" "$MOCK_GH_LOG"
	run grep -qF "cleanup failed" "$GITHUB_STEP_SUMMARY"
	assert_failure
}

# What gh prints when "Allow GitHub Actions to create and approve pull
# requests" is off for the repository or its organisation.
write_refused_create_stderr() {
	export MOCK_PR_CREATE_STDERR_FILE="${BATS_TEST_TMPDIR}/pr-create.stderr"
	printf '%s\n' 'pull request create failed: GraphQL: GitHub Actions is not permitted to create or approve pull requests (createPullRequest)' >"$MOCK_PR_CREATE_STDERR_FILE"
}

@test "vuln-suppressions: a refused PR creation names the setting and the App token, and lists the stale IDs (#1802)" {
	setup_suppression_repo
	write_stale_only_toml

	mock_osv_probe '{"results":[]}'
	mock_gh_for_cleanup_pr
	export MOCK_PR_CREATE_FAIL=true
	write_refused_create_stderr

	run_check_script
	assert_failure
	assert_line --partial "::error::GitHub refused to create the cleanup PR: this repository (or its organisation) does not allow GitHub Actions to create pull requests."
	assert_output --partial '"Allow GitHub Actions to create and approve pull requests"'
	assert_output --partial '`cleanup-app-token: true`'
	refute_output --partial "Fix the cause it names"

	assert_branch_deleted_at_created_commit

	grep -qF "does not allow GitHub Actions to create pull requests" "$GITHUB_STEP_SUMMARY"
	grep -qF '"Allow GitHub Actions to create and approve pull requests"' "$GITHUB_STEP_SUMMARY"
	grep -qF '`cleanup-app-token: true`' "$GITHUB_STEP_SUMMARY"
	grep -qF "The branch was deleted." "$GITHUB_STEP_SUMMARY"
	grep -qF "### Stale entries this run would have removed" "$GITHUB_STEP_SUMMARY"
	grep -qF -- '- `GHSA-stale-2222` (stale' "$GITHUB_STEP_SUMMARY"
	run grep -qiE 're-?run|run the workflow again' "$GITHUB_STEP_SUMMARY"
	assert_failure
}

@test "vuln-suppressions: a refused PR creation with a failed lookup keeps the branch and names the cause (#1802)" {
	setup_suppression_repo
	write_stale_only_toml

	mock_osv_probe '{"results":[]}'
	mock_gh_for_cleanup_pr
	export MOCK_PR_CREATE_FAIL=true
	export MOCK_PR_LIST_HEAD_FAIL=true
	write_refused_create_stderr

	run_check_script
	assert_failure
	assert_line --partial "::error::GitHub refused to create the cleanup PR"

	assert_no_branch_delete
	grep -qF "does not allow GitHub Actions to create pull requests" "$GITHUB_STEP_SUMMARY"
	grep -qF "the branch was left in place" "$GITHUB_STEP_SUMMARY"
	grep -qF -- '- `GHSA-stale-2222` (stale' "$GITHUB_STEP_SUMMARY"
}

# The create call's stderr is untrusted: it is only replayed between
# stop-commands markers and never reaches the annotation or the job summary.
@test "vuln-suppressions: hostile PR creation stderr injects no workflow command or markup (#1802)" {
	setup_suppression_repo
	write_stale_only_toml

	mock_osv_probe '{"results":[]}'
	mock_gh_for_cleanup_pr
	export MOCK_PR_CREATE_FAIL=true
	export MOCK_PR_CREATE_STDERR_FILE="${BATS_TEST_TMPDIR}/pr-create.stderr"
	printf '%s\n' \
		'::error::INJECTED not permitted to create or approve pull requests' \
		'::add-mask::INJECTED' \
		'##[warning]INJECTED' \
		'<img src=x onerror=INJECTED> **INJECTED** [x](https://INJECTED.example)' \
		>"$MOCK_PR_CREATE_STDERR_FILE"

	run_check_script
	assert_failure
	# Recognised as the refusal: only the fixed message is used.
	assert_line --partial "::error::GitHub refused to create the cleanup PR"

	# Every INJECTED line sits between ::stop-commands::<token> and ::<token>::.
	printf '%s\n' "$output" >"${BATS_TEST_TMPDIR}/out.log"
	run awk '
		/^::stop-commands::/ { token = substr($0, 18); inside = 1; next }
		inside && $0 == "::" token "::" { inside = 0; next }
		/INJECTED/ && !inside { print "outside: " $0; bad = 1 }
		END { exit bad }
	' "${BATS_TEST_TMPDIR}/out.log"
	assert_success
	grep -qF "INJECTED" "${BATS_TEST_TMPDIR}/out.log"

	run grep -F "INJECTED" "$GITHUB_STEP_SUMMARY"
	assert_failure
	run grep -F "<img" "$GITHUB_STEP_SUMMARY"
	assert_failure
}

@test "vuln-suppressions: script never commits or pushes with the git CLI" {
	run grep -nE '(^|[[:space:];&|(])git[[:space:]]+(commit|push|checkout)([[:space:]]|$)|configure_git_ci_user' "$SCRIPT"
	assert_failure
}

@test "vuln-suppressions: flags expired-only for review without a PR and exits 1" {
	setup_suppression_repo
	cat >"$MOCK_GIT_REPO/.osv-scanner.toml" <<'EOF'
[[IgnoredVulns]]
id = "GHSA-expired-3333"
ignoreUntil = 2020-01-01
reason = "past due"
EOF
	(
		cd "$MOCK_GIT_REPO" || exit 1
		git add .osv-scanner.toml
		git commit -q --amend --no-edit
	)

	mock_osv_probe "$(probe_json GHSA-expired-3333)"
	mock_gh_for_cleanup_pr "https://github.com/test-org/test-repo/pull/43"

	run_check_script
	assert_failure
	assert_output --partial "Expired suppression(s) require manual review"
	assert_output --partial "GHSA-expired-3333 (until 2020-01-01)"
	refute_output --partial "Cleanup PR created"

	# Expired entry is left untouched in the TOML.
	grep -q 'GHSA-expired-3333' "$MOCK_GIT_REPO/.osv-scanner.toml"

	# No cleanup PR is opened for an expired-only run.
	local calls
	calls=$(cat "$BATS_TEST_TMPDIR/mock_calls_gh")
	[[ "$calls" != *"pr create"* ]]
}

@test "vuln-suppressions: removes only stale in cleanup PR, retains expired, exits 1" {
	setup_suppression_repo
	cat >"$MOCK_GIT_REPO/.osv-scanner.toml" <<'EOF'
[[IgnoredVulns]]
id = "GHSA-stale-2222"
ignoreUntil = 2099-12-31
reason = "resolved upstream"

[[IgnoredVulns]]
id = "GHSA-expired-3333"
ignoreUntil = 2020-01-01
reason = "past due"
EOF
	(
		cd "$MOCK_GIT_REPO" || exit 1
		git add .osv-scanner.toml
		git commit -q --amend --no-edit
	)

	mock_osv_probe "$(probe_json GHSA-expired-3333)"
	mock_gh_for_cleanup_pr "https://github.com/test-org/test-repo/pull/44"

	run_check_script
	assert_failure
	assert_output --partial "Cleanup PR created"
	assert_output --partial "Expired suppression(s) require manual review"

	# Stale entry removed, expired entry retained.
	run grep -q 'GHSA-stale-2222' "$MOCK_GIT_REPO/.osv-scanner.toml"
	assert_failure
	grep -q 'GHSA-expired-3333' "$MOCK_GIT_REPO/.osv-scanner.toml"
}

@test "vuln-suppressions: an open cleanup PR is updated in place, not duplicated (#1940)" {
	setup_suppression_repo
	write_stale_and_active_toml

	mock_osv_probe "$(probe_json GHSA-active-1111)"
	mock_gh_for_cleanup_pr "https://github.com/test-org/test-repo/pull/7"

	# First scheduled run: no cleanup PR yet, so one is created on the fixed branch.
	run_check_script
	assert_success
	assert_output --partial "Cleanup PR created on branch chore/vuln-suppression-cleanup"
	run grep -c "^pr create " "$MOCK_GH_LOG"
	assert_output "1"

	# Second run with the same finding: the PR from the first run is open, so
	# it is updated in place and no second PR is opened.
	git -C "$MOCK_GIT_REPO" checkout -q -- .osv-scanner.toml
	: >"$MOCK_GH_LOG"
	mock_open_prs "7:chore/vuln-suppression-cleanup"
	export MOCK_CLEANUP_BRANCH_HEAD="abc123abc123abc123abc123abc123abc123abc1"

	run_check_script
	assert_success
	assert_output --partial "Cleanup PR updated in place on branch chore/vuln-suppression-cleanup: https://github.com/test-org/test-repo/pull/7"
	run grep -F "pr create " "$MOCK_GH_LOG"
	assert_failure
	run grep -F "pr close " "$MOCK_GH_LOG"
	assert_failure
	[ "$(cat "$MOCK_PR_EDIT_TITLE")" = "chore(security): remove 1 stale vulnerability suppression (GHSA-stale-2222)" ]
	grep -qF 'GHSA-stale-2222' "$MOCK_PR_EDIT_BODY"
	# The existing branch was force-moved to the default branch head plus the edit.
	[ "$(_commit_input | jq -r '.expectedHeadOid')" = "$BASE_SHA" ]
	grep -qF -- "api -X PATCH repos/test-org/test-repo/git/refs/heads/chore/vuln-suppression-cleanup -f sha=abc123abc123abc123abc123abc123abc123abc1 -F force=true" "$MOCK_GH_LOG"
	run grep -F -- "-f ref=refs/heads/chore/vuln-suppression-cleanup" "$MOCK_GH_LOG"
	assert_failure
}

@test "vuln-suppressions: an open PR that already has the edit gets no new commit (#1940)" {
	setup_suppression_repo
	write_stale_and_active_toml

	mock_osv_probe "$(probe_json GHSA-active-1111)"
	mock_gh_for_cleanup_pr
	mock_open_prs "7:chore/vuln-suppression-cleanup"
	# The blob the edit produces: the file without the stale entry.
	export MOCK_BRANCH_BLOB
	MOCK_BRANCH_BLOB=$(printf '%s\n' '[[IgnoredVulns]]' 'id = "GHSA-active-1111"' 'ignoreUntil = 2099-12-31' 'reason = "still present"' | git hash-object --stdin)

	run_check_script
	assert_success
	assert_output --partial "already has this edit; no new commit"
	assert_output --partial "Cleanup PR updated in place"
	run grep -F " graphql " "$MOCK_GH_LOG"
	assert_failure
}

@test "vuln-suppressions: an open PR with the edit and a person's commits keeps its text (#1971)" {
	setup_suppression_repo
	write_stale_and_active_toml

	mock_osv_probe "$(probe_json GHSA-active-1111)"
	mock_gh_for_cleanup_pr
	mock_open_prs "7:chore/vuln-suppression-cleanup"
	export MOCK_BRANCH_BLOB
	MOCK_BRANCH_BLOB=$(printf '%s\n' '[[IgnoredVulns]]' 'id = "GHSA-active-1111"' 'ignoreUntil = 2099-12-31' 'reason = "still present"' | git hash-object --stdin)
	export MOCK_CLEANUP_BRANCH_HEAD="1111111111111111111111111111111111111111"
	mock_compare_commits "1111111111111111111111111111111111111111:b1:also bump a lock file"

	run_check_script
	assert_success
	assert_output --partial "the title and body of https://github.com/test-org/test-repo/pull/7 were left unchanged"
	run grep -E " graphql |^pr edit .* --title |^pr create |-X PATCH " "$MOCK_GH_LOG"
	assert_failure
	[ ! -e "$MOCK_PR_EDIT_TITLE" ]
}

@test "vuln-suppressions: an open PR with commits from a person is left unchanged (#1940)" {
	setup_suppression_repo
	write_stale_and_active_toml

	mock_osv_probe "$(probe_json GHSA-active-1111)"
	mock_gh_for_cleanup_pr
	mock_open_prs "7:chore/vuln-suppression-cleanup" "40:chore/remove-stale-vulns-20261123141240-1-1-1"
	export MOCK_CLEANUP_BRANCH_HEAD="1111111111111111111111111111111111111111"
	mock_compare_commits "1111111111111111111111111111111111111111:b1:drop a stale comment"

	run_check_script
	assert_success
	assert_output --partial "::warning::The cleanup branch chore/vuln-suppression-cleanup has commits besides the check's own"
	[ ! -e "$MOCK_GH_GRAPHQL_PAYLOAD" ]
	run grep -E "^pr edit |^pr create |-X PATCH " "$MOCK_GH_LOG"
	assert_failure
	run grep -F "pr close 40 " "$MOCK_GH_LOG"
	assert_success
}

@test "vuln-suppressions: a merge that only brings in the base does not freeze the PR (#1940)" {
	setup_suppression_repo
	write_stale_and_active_toml

	mock_osv_probe "$(probe_json GHSA-active-1111)"
	mock_gh_for_cleanup_pr
	mock_open_prs "7:chore/vuln-suppression-cleanup"
	export MOCK_CLEANUP_BRANCH_HEAD="2222222222222222222222222222222222222222"
	# GitHub's "Update branch": a web-flow merge of the cleanup commit with a
	# base commit.
	mock_compare_commits "2222222222222222222222222222222222222222:b1,base-2:Merge branch 'main' into chore/vuln-suppression-cleanup:web"

	run_check_script
	assert_success
	assert_output --partial "Cleanup PR updated in place"
	grep -qF -- "-X PATCH repos/test-org/test-repo/git/refs/heads/chore/vuln-suppression-cleanup" "$MOCK_GH_LOG"
}

@test "vuln-suppressions: a merge that brings in branch-only work protects the branch (#1940)" {
	setup_suppression_repo
	write_stale_and_active_toml

	mock_osv_probe "$(probe_json GHSA-active-1111)"
	mock_gh_for_cleanup_pr
	mock_open_prs "7:chore/vuln-suppression-cleanup"
	export MOCK_CLEANUP_BRANCH_HEAD="3333333333333333333333333333333333333333"
	mock_compare_commits "1111111111111111111111111111111111111111:b1:a change on another branch" "3333333333333333333333333333333333333333:b1,1111111111111111111111111111111111111111:Merge:web"

	run_check_script
	assert_success
	assert_output --partial "has commits besides the check's own"
	run grep -E " graphql |-X PATCH " "$MOCK_GH_LOG"
	assert_failure
}

@test "vuln-suppressions: an amended cleanup commit with the marker kept is a person's work (#1940)" {
	setup_suppression_repo
	write_stale_and_active_toml

	mock_osv_probe "$(probe_json GHSA-active-1111)"
	mock_gh_for_cleanup_pr
	mock_open_prs "7:chore/vuln-suppression-cleanup"
	export MOCK_CLEANUP_BRANCH_HEAD="1111111111111111111111111111111111111111"
	# Amended locally and force-pushed: same message, but committed by the
	# person and not verified.
	export MOCK_COMPARE_NO_BOT=true
	mock_compare_commits "1111111111111111111111111111111111111111:base:chore(security): x\\n\\nDetected by the weekly vuln-suppression-check workflow."

	run_check_script
	assert_success
	assert_output --partial "has commits besides the check's own"
	run grep -E " graphql |-X PATCH |^pr edit " "$MOCK_GH_LOG"
	assert_failure
}

@test "vuln-suppressions: a local merge of the base is a person's work (#1940)" {
	setup_suppression_repo
	write_stale_and_active_toml

	mock_osv_probe "$(probe_json GHSA-active-1111)"
	mock_gh_for_cleanup_pr
	mock_open_prs "7:chore/vuln-suppression-cleanup"
	export MOCK_CLEANUP_BRANCH_HEAD="2222222222222222222222222222222222222222"
	# Merged locally (it may hold hand edits or a conflict resolution), so it
	# is neither web-flow nor verified.
	mock_compare_commits "2222222222222222222222222222222222222222:b1,base-2:Merge branch 'main' into chore/vuln-suppression-cleanup"

	run_check_script
	assert_success
	assert_output --partial "has commits besides the check's own"
	run grep -E " graphql |-X PATCH " "$MOCK_GH_LOG"
	assert_failure
}

@test "vuln-suppressions: two commits shaped like the check's own are not rewritten (#1940)" {
	setup_suppression_repo
	write_stale_and_active_toml

	mock_osv_probe "$(probe_json GHSA-active-1111)"
	mock_gh_for_cleanup_pr
	mock_open_prs "7:chore/vuln-suppression-cleanup"
	export MOCK_CLEANUP_BRANCH_HEAD="1111111111111111111111111111111111111111"
	mock_compare_commits "1111111111111111111111111111111111111111:b1:again\\n\\nDetected by the weekly vuln-suppression-check workflow.:bot"

	run_check_script
	assert_success
	assert_output --partial "has commits besides the check's own"
	run grep -E " graphql |-X PATCH " "$MOCK_GH_LOG"
	assert_failure
}

@test "vuln-suppressions: the reset is pinned to the head the guard checked (#1940)" {
	setup_suppression_repo
	write_stale_and_active_toml

	mock_osv_probe "$(probe_json GHSA-active-1111)"
	mock_gh_for_cleanup_pr
	mock_open_prs "7:chore/vuln-suppression-cleanup"
	export MOCK_CLEANUP_BRANCH_HEAD="abc123abc123abc123abc123abc123abc123abc1"

	run_check_script
	assert_success
	grep -qF -- "compare/${BASE_SHA}...abc123abc123abc123abc123abc123abc123abc1 " "$MOCK_GH_LOG"
	assert_output --partial "Moved branch chore/vuln-suppression-cleanup from abc123abc123abc123abc123abc123abc123abc1"
}

@test "vuln-suppressions: a cleanup branch without a PR is not reset over a person's commits (#1940)" {
	setup_suppression_repo
	write_stale_only_toml

	mock_osv_probe '{"results":[]}'
	mock_gh_for_cleanup_pr
	export MOCK_CLEANUP_BRANCH_HEAD="1111111111111111111111111111111111111111"
	mock_compare_commits "1111111111111111111111111111111111111111:b1:work in progress"

	run_check_script
	assert_success
	assert_output --partial "has commits besides the check's own"
	run grep -E " graphql |^pr create |-X PATCH " "$MOCK_GH_LOG"
	assert_failure
}

@test "vuln-suppressions: nothing stale leaves a PR with a person's commits open (#1940)" {
	setup_suppression_repo
	commit_toml <<'EOF'
[[IgnoredVulns]]
id = "GHSA-active-1111"
EOF
	mock_osv_probe "$(probe_json GHSA-active-1111)"
	mock_gh_for_cleanup_pr
	mock_open_prs "7:chore/vuln-suppression-cleanup"
	export MOCK_CLEANUP_BRANCH_HEAD="1111111111111111111111111111111111111111"
	mock_compare_commits "1111111111111111111111111111111111111111:b1:keep this"

	run_check_script
	assert_success
	assert_output --partial "::warning::Cleanup PR #7 has commits besides the check's own, so it was left open"
	run grep -E "^pr close |-X DELETE | name=refs/" "$MOCK_GH_LOG"
	assert_failure
}

@test "vuln-suppressions: a fork's PR on the cleanup branch name is never used (#1940)" {
	setup_suppression_repo
	write_stale_only_toml

	mock_osv_probe '{"results":[]}'
	mock_gh_for_cleanup_pr "https://github.com/test-org/test-repo/pull/50"
	mock_open_prs "8:chore/vuln-suppression-cleanup:fork"

	run_check_script
	assert_success
	assert_output --partial "Cleanup PR created on branch chore/vuln-suppression-cleanup"
	run grep -E "^pr (edit|close) 8 |pull/8 " "$MOCK_GH_LOG"
	assert_failure
}

@test "vuln-suppressions: a second PR on the cleanup branch is closed without deleting the branch (#1940)" {
	setup_suppression_repo
	write_stale_and_active_toml

	mock_osv_probe "$(probe_json GHSA-active-1111)"
	mock_gh_for_cleanup_pr
	mock_open_prs "7:chore/vuln-suppression-cleanup" "9:chore/vuln-suppression-cleanup"

	run_check_script
	assert_success
	assert_output --partial "Cleanup PR updated in place on branch chore/vuln-suppression-cleanup: https://github.com/test-org/test-repo/pull/7"
	grep -qF "pr close 9 " "$MOCK_GH_LOG"
	run grep -F -- "name=refs/heads/chore/vuln-suppression-cleanup" "$MOCK_GH_LOG"
	assert_failure
}

@test "vuln-suppressions: superseded cleanup PRs are closed with a link and their branches deleted (#1940)" {
	setup_suppression_repo
	write_stale_only_toml

	mock_osv_probe '{"results":[]}'
	mock_gh_for_cleanup_pr "https://github.com/test-org/test-repo/pull/50"
	mock_open_prs \
		"40:chore/remove-stale-vulns-20261123141240-45191667697-1-22370" \
		"42:chore/remove-stale-vulns-20261130150146-46445460720-1-26546" \
		"43:feature/unrelated" \
		"44:chore/remove-stale-vulns-20261201000000-1-1-1:fork"

	run_check_script
	assert_success
	assert_output --partial "Cleanup PR created on branch chore/vuln-suppression-cleanup"
	assert_output --partial "Closed cleanup PR #40"
	assert_output --partial "Closed cleanup PR #42"

	run grep -F "pr close 40 --repo test-org/test-repo --comment Closed by the vulnerability suppression check: its cleanup PRs now live on one fixed branch per suppression file and are updated in place (lgtm-hq/lgtm-ci#1940). The current cleanup PR for .osv-scanner.toml is https://github.com/test-org/test-repo/pull/50." "$MOCK_GH_LOG"
	assert_success
	run grep -F "pr close 42 " "$MOCK_GH_LOG"
	assert_success
	grep -qxF "refs/heads/chore/remove-stale-vulns-20261123141240-45191667697-1-22370" "$MOCK_DELETED_REFS"
	# Two branches deleted, the repository's node ID looked up once.
	run grep -c -- "--jq .node_id" "$MOCK_GH_LOG"
	assert_output "1"
	# Neither an unrelated PR nor one from a fork is touched.
	run grep -E "^pr close (43|44) " "$MOCK_GH_LOG"
	assert_failure
}

@test "vuln-suppressions: legacy PRs for another file, base or more files stay open (#1971)" {
	setup_suppression_repo
	write_stale_only_toml

	mock_osv_probe '{"results":[]}'
	mock_gh_for_cleanup_pr "https://github.com/test-org/test-repo/pull/50"
	mock_open_prs \
		"40:chore/remove-stale-vulns-20261123141240-1-1-1" \
		"41:chore/remove-stale-vulns-20261123141240-2-1-1" \
		"42:chore/remove-stale-vulns-20261123141240-3-1-1::release" \
		"45:chore/remove-stale-vulns-20261123141240-4-1-1" \
		"46:chore/remove-stale-vulns-20261123141240-5-1-1"
	export MOCK_PR_FILES_41='[{"filename":"services/api/.osv-scanner.toml"}]'
	export MOCK_PR_FILES_45='[{"filename":".osv-scanner.toml"},{"filename":"README.md"}]'
	export MOCK_PR_FILES_46=fail

	run_check_script
	assert_success
	assert_output --partial "Closed cleanup PR #40"
	assert_output --partial "Left cleanup PR #41 (chore/remove-stale-vulns-20261123141240-2-1-1) open: it does not change only .osv-scanner.toml"
	assert_output --partial "Left cleanup PR #42 (chore/remove-stale-vulns-20261123141240-3-1-1) open: it does not target the default branch"
	run grep -E "^pr close (41|42|45|46) " "$MOCK_GH_LOG"
	assert_failure
	run grep -E -- "name=refs/heads/chore/remove-stale-vulns-20261123141240-[2-5]-" "$MOCK_GH_LOG"
	assert_failure
}

@test "vuln-suppressions: a legacy branch another open PR uses is not deleted (#1971)" {
	setup_suppression_repo
	write_stale_only_toml

	mock_osv_probe '{"results":[]}'
	mock_gh_for_cleanup_pr "https://github.com/test-org/test-repo/pull/50"
	mock_open_prs \
		"40:chore/remove-stale-vulns-20261123141240-1-1-1" \
		"41:chore/remove-stale-vulns-20261123141240-1-1-1::release/1.x"

	run_check_script
	assert_success
	assert_output --partial "Closed cleanup PR #40"
	assert_output --partial "Kept branch chore/remove-stale-vulns-20261123141240-1-1-1 of the closed PR #40"
	run grep -F "pulls?state=open&per_page=100&head=test-org:chore/remove-stale-vulns-20261123141240-1-1-1" "$MOCK_GH_LOG"
	assert_success
	run grep -E "^pr close 41 " "$MOCK_GH_LOG"
	assert_failure
	run grep -F -- "name=refs/heads/chore/remove-stale-vulns-" "$MOCK_GH_LOG"
	assert_failure
}

@test "vuln-suppressions: a legacy branch is kept when its open PRs cannot be listed (#1971)" {
	setup_suppression_repo
	write_stale_only_toml

	mock_osv_probe '{"results":[]}'
	mock_gh_for_cleanup_pr "https://github.com/test-org/test-repo/pull/50"
	mock_open_prs "40:chore/remove-stale-vulns-20261123141240-1-1-1"
	export MOCK_LEGACY_HEAD_LIST_FAIL=true

	run_check_script
	assert_success
	assert_output --partial "Closed cleanup PR #40"
	assert_output --partial "Kept branch chore/remove-stale-vulns-20261123141240-1-1-1 of the closed PR #40"
	run grep -F -- "name=refs/heads/chore/remove-stale-vulns-" "$MOCK_GH_LOG"
	assert_failure
}

@test "vuln-suppressions: a second file's run never closes the default file's legacy PR (#1971)" {
	setup_suppression_repo
	write_stale_only_toml
	mkdir -p "$MOCK_GIT_REPO/services/api"
	git -C "$MOCK_GIT_REPO" mv .osv-scanner.toml services/api/.osv-scanner.toml
	git -C "$MOCK_GIT_REPO" commit -q --amend --no-edit

	mock_osv_probe '{"results":[]}'
	mock_gh_for_cleanup_pr "https://github.com/test-org/test-repo/pull/50"
	mock_open_prs \
		"40:chore/remove-stale-vulns-20261123141240-1-1-1" \
		"41:chore/remove-stale-vulns-20261123141240-2-1-1"
	export MOCK_PR_FILES_41='[{"filename":"services/api/.osv-scanner.toml"}]'
	export CONFIG_PATH="services/api/.osv-scanner.toml"

	run_check_script
	assert_success
	assert_output --partial "Closed cleanup PR #41"
	run grep -E "^pr close 40 " "$MOCK_GH_LOG"
	assert_failure
}

@test "vuln-suppressions: a failed close only warns (#1940)" {
	setup_suppression_repo
	write_stale_only_toml

	mock_osv_probe '{"results":[]}'
	mock_gh_for_cleanup_pr "https://github.com/test-org/test-repo/pull/50"
	mock_open_prs "40:chore/remove-stale-vulns-20261123141240-1-1-1"
	export MOCK_CLOSE_FAIL=true

	run_check_script
	assert_success
	assert_output --partial "::warning::Could not close the earlier cleanup PR #40"
	run grep -F -- "name=refs/heads/chore/remove-stale-vulns-" "$MOCK_GH_LOG"
	assert_failure
}

@test "vuln-suppressions: removals already on the base open no PR and close the bot PRs proposing them (#1940)" {
	setup_suppression_repo
	# The stale entry was removed by hand on the default branch; only an
	# active one is left.
	cat >"$MOCK_GIT_REPO/.osv-scanner.toml" <<'EOF'
[[IgnoredVulns]]
id = "GHSA-active-1111"
ignoreUntil = 2099-12-31
reason = "still present"
EOF
	git -C "$MOCK_GIT_REPO" add .osv-scanner.toml
	git -C "$MOCK_GIT_REPO" commit -q --amend --no-edit

	mock_osv_probe "$(probe_json GHSA-active-1111)"
	mock_gh_for_cleanup_pr
	mock_open_prs \
		"1105:chore/remove-stale-vulns-20261102120750-41442110378-1-22365" \
		"7:chore/vuln-suppression-cleanup"

	run_check_script
	assert_success
	assert_output --partial "Closed cleanup PR #1105"
	assert_output --partial "Closed cleanup PR #7"
	run grep -F "pr close 1105 --repo test-org/test-repo --comment Closed: nothing in this PR is still stale on the default branch." "$MOCK_GH_LOG"
	assert_success
	[ ! -e "$MOCK_GH_GRAPHQL_PAYLOAD" ]
	run grep -E "^pr create " "$MOCK_GH_LOG"
	assert_failure
}

# The last suppression removed by hand, file and all, on the default branch.
# The contents lookup of the default branch then answers HTTP 404.
delete_suppression_file() {
	git -C "$MOCK_GIT_REPO" rm -q .osv-scanner.toml
	git -C "$MOCK_GIT_REPO" commit -q -m "chore: drop the last suppression"
}

@test "vuln-suppressions: a suppression file deleted on the base closes the bot PRs (#1940)" {
	setup_suppression_repo
	delete_suppression_file

	mock_gh_for_cleanup_pr
	mock_open_prs \
		"1105:chore/remove-stale-vulns-20261102120750-41442110378-1-22365" \
		"7:chore/vuln-suppression-cleanup"
	export MOCK_CLEANUP_BRANCH_HEAD="1111111111111111111111111111111111111111"

	run_check_script
	assert_success
	assert_output --partial "Nothing to check"
	grep -qF "compare/main...${MOCK_CLEANUP_BRANCH_HEAD}" "$MOCK_GH_LOG"
	assert_output --partial "Closed cleanup PR #1105"
	assert_output --partial "Closed cleanup PR #7"
	run grep -F "pr close 7 --repo test-org/test-repo --comment Closed: .osv-scanner.toml no longer exists on the default branch" "$MOCK_GH_LOG"
	assert_success
	grep -qxF "refs/heads/chore/vuln-suppression-cleanup" "$MOCK_DELETED_REFS"
	[ ! -e "$MOCK_GH_GRAPHQL_PAYLOAD" ]
	run grep -E "^pr create " "$MOCK_GH_LOG"
	assert_failure
}

# One cleanup PR on the fixed branch, closed because its file is gone.
setup_closable_cleanup_pr() {
	setup_suppression_repo
	delete_suppression_file
	mock_gh_for_cleanup_pr
	mock_open_prs "7:chore/vuln-suppression-cleanup"
	export MOCK_CLEANUP_BRANCH_HEAD="1111111111111111111111111111111111111111"
}

@test "vuln-suppressions: a closed PR's branch still at the checked head is deleted (#2044)" {
	setup_closable_cleanup_pr

	run_check_script
	assert_success
	assert_output --partial "Closed cleanup PR #7"
	grep -qF -- "-f name=refs/heads/chore/vuln-suppression-cleanup -f before=${MOCK_CLEANUP_BRANCH_HEAD} -f after=0000000000000000000000000000000000000000" "$MOCK_GH_LOG"
	grep -qxF "refs/heads/chore/vuln-suppression-cleanup" "$MOCK_DELETED_REFS"
	refute_output --partial "it was kept"
	refute_output --partial "Could not delete branch"
}

@test "vuln-suppressions: a branch pushed to between the check and the delete is kept (#2044)" {
	setup_closable_cleanup_pr
	export MOCK_PUSH_ON_CLOSE="3333333333333333333333333333333333333333"

	run_check_script
	assert_success
	assert_output --partial "Closed cleanup PR #7"
	assert_output --partial "::warning::Branch chore/vuln-suppression-cleanup of the closed PR #7 moved after it was checked, so it was kept"
	# The delete was asked for against the head that was checked, and refused.
	grep -qF -- "-f before=${MOCK_CLEANUP_BRANCH_HEAD} " "$MOCK_GH_LOG"
	[ ! -s "$MOCK_DELETED_REFS" ]
	run grep -F -- "-X DELETE" "$MOCK_GH_LOG"
	assert_failure
}

@test "vuln-suppressions: a refused delete of an unmoved branch only warns (#2044)" {
	setup_closable_cleanup_pr
	export MOCK_DELETE_FAIL=true

	run_check_script
	assert_success
	assert_output --partial "[WARN] Could not delete branch chore/vuln-suppression-cleanup of the closed PR #7"
	refute_output --partial "it was kept"
}

@test "vuln-suppressions: a branch that did not exist when checked is not deleted (#2044)" {
	setup_closable_cleanup_pr
	unset MOCK_CLEANUP_BRANCH_HEAD

	run_check_script
	assert_success
	assert_output --partial "Closed cleanup PR #7"
	refute_output --partial "Could not delete branch"
	run grep -E -- "updateRefs|--jq \.node_id|-X DELETE" "$MOCK_GH_LOG"
	assert_failure
}

@test "vuln-suppressions: a failed or null node ID lookup deletes nothing (#2044)" {
	setup_closable_cleanup_pr
	local node_id
	for node_id in fail null; do
		export MOCK_NODE_ID="$node_id"
		: >"$MOCK_GH_LOG"

		run_check_script
		assert_success
		assert_output --partial "[WARN] Could not delete branch chore/vuln-suppression-cleanup of the closed PR #7"
		grep -qF -- "--jq .node_id" "$MOCK_GH_LOG"
		run grep -E -- "updateRefs|-X DELETE" "$MOCK_GH_LOG"
		assert_failure
	done
}

write_active_only_toml() {
	commit_toml <<'EOF'
[[IgnoredVulns]]
id = "GHSA-active-1111"
ignoreUntil = 2099-12-31
reason = "still present"
EOF
	mock_osv_probe "$(probe_json GHSA-active-1111)"
}

@test "vuln-suppressions: a maintenance-branch PR on the cleanup branch is left untouched (#2050)" {
	setup_closable_cleanup_pr
	mock_open_prs "8:chore/vuln-suppression-cleanup::release/1.x"

	# First with the suppression file gone from the default branch, then with
	# the file back and nothing in it stale.
	local state
	for state in deleted active; do
		[[ "$state" == deleted ]] || write_active_only_toml
		: >"$MOCK_GH_LOG"

		run_check_script
		assert_success
		assert_output --partial "Left cleanup PR #8 (chore/vuln-suppression-cleanup) open: it does not target the default branch"
		run grep -E -- "^pr (close|edit) |updateRefs|-X (DELETE|PATCH) " "$MOCK_GH_LOG"
		assert_failure
		[ ! -s "$MOCK_DELETED_REFS" ]
	done
}

@test "vuln-suppressions: the cleanup branch is kept while a maintenance-branch PR uses it (#2050)" {
	setup_closable_cleanup_pr
	mock_open_prs \
		"8:chore/vuln-suppression-cleanup::release/1.x" \
		"7:chore/vuln-suppression-cleanup"

	run_check_script
	assert_success
	assert_output --partial "Closed cleanup PR #7"
	assert_output --partial "Kept branch chore/vuln-suppression-cleanup of the closed PR #7"
	run grep -E -- "^pr close 8 |updateRefs|-X DELETE " "$MOCK_GH_LOG"
	assert_failure
	[ ! -s "$MOCK_DELETED_REFS" ]
}

@test "vuln-suppressions: the cleanup branch is kept when its open PRs cannot be listed (#2050)" {
	setup_closable_cleanup_pr
	export MOCK_HEAD_LIST_FAIL_AFTER_CLOSE=true

	run_check_script
	assert_success
	assert_output --partial "Closed cleanup PR #7"
	assert_output --partial "Kept branch chore/vuln-suppression-cleanup of the closed PR #7"
	run grep -E -- "updateRefs|-X DELETE " "$MOCK_GH_LOG"
	assert_failure
	[ ! -s "$MOCK_DELETED_REFS" ]
}

@test "vuln-suppressions: an unknown default branch closes and deletes nothing (#2050)" {
	setup_closable_cleanup_pr
	write_active_only_toml

	# A failed call with an error body on stdout, then a "null" answer.
	local answer
	for answer in fail null; do
		export MOCK_DEFAULT_BRANCH_FAIL=false MOCK_DEFAULT_BRANCH=null
		[[ "$answer" == null ]] || export MOCK_DEFAULT_BRANCH_FAIL=true
		: >"$MOCK_GH_LOG"

		run_check_script
		assert_success
		assert_output --partial "::warning::Could not read the default branch; open cleanup PRs are not closed"
		grep -qF -- "--jq .default_branch" "$MOCK_GH_LOG"
		run grep -E -- "/pulls\?|^pr close |updateRefs|-X DELETE " "$MOCK_GH_LOG"
		assert_failure
		[ ! -s "$MOCK_DELETED_REFS" ]
	done
}

@test "vuln-suppressions: an unknown default branch or head stops a cleanup before any write (#2050)" {
	setup_suppression_repo
	write_stale_and_active_toml
	mock_osv_probe "$(probe_json GHSA-active-1111)"
	mock_gh_for_cleanup_pr

	local answer
	for answer in fail null head; do
		export MOCK_DEFAULT_BRANCH_FAIL=false MOCK_DEFAULT_BRANCH=main MOCK_BASE_HEAD_FAIL=false
		case "$answer" in
		fail) export MOCK_DEFAULT_BRANCH_FAIL=true ;;
		null) export MOCK_DEFAULT_BRANCH=null ;;
		head) export MOCK_BASE_HEAD_FAIL=true ;;
		esac
		: >"$MOCK_GH_LOG"

		run_check_script
		assert_failure
		assert_output --partial "[ERROR] Could not resolve the default branch head of test-org/test-repo"
		# The error body or "null" is never used as a branch name or a commit.
		run grep -E -- "/branches/(\{|null)|/contents/| graphql |^pr (create|edit|close) |-X " "$MOCK_GH_LOG"
		assert_failure
		# The lookup comes first, so the checkout's file was not edited.
		git -C "$MOCK_GIT_REPO" diff --quiet
	done
}

@test "vuln-suppressions: the current PR is the one into the default branch (#2050)" {
	setup_suppression_repo
	write_stale_and_active_toml

	mock_osv_probe "$(probe_json GHSA-active-1111)"
	mock_gh_for_cleanup_pr
	# The maintenance-branch PR is listed first. The branch already has the
	# edit, so no reset is needed and the PR text is still kept up to date.
	mock_open_prs \
		"8:chore/vuln-suppression-cleanup::release/1.x" \
		"7:chore/vuln-suppression-cleanup"
	export MOCK_CLEANUP_BRANCH_HEAD="1111111111111111111111111111111111111111"
	export MOCK_BRANCH_BLOB
	MOCK_BRANCH_BLOB=$(printf '%s\n' '[[IgnoredVulns]]' 'id = "GHSA-active-1111"' 'ignoreUntil = 2099-12-31' 'reason = "still present"' | git hash-object --stdin)

	run_check_script
	assert_success
	assert_output --partial "Cleanup PR updated in place on branch chore/vuln-suppression-cleanup: https://github.com/test-org/test-repo/pull/7"
	run grep -E -- "^pr close |^pr edit [^ ]*/pull/8 |updateRefs|-X PATCH | graphql " "$MOCK_GH_LOG"
	assert_failure
}

# The cleanup branch exists, holds only the check's own commit and needs a new
# edit, but the PRs given (see mock_open_prs) are open.
setup_reset_with_open_prs() {
	setup_suppression_repo
	write_stale_and_active_toml
	mock_osv_probe "$(probe_json GHSA-active-1111)"
	mock_gh_for_cleanup_pr "https://github.com/test-org/test-repo/pull/50"
	mock_open_prs "$@"
	export MOCK_CLEANUP_BRANCH_HEAD="1111111111111111111111111111111111111111"
}

assert_reset_refused_for_pr_8() {
	assert_output --partial "::warning::The cleanup branch chore/vuln-suppression-cleanup is used by an open PR into another base than the default branch (#8), so it was left unchanged."
	run grep -E -- "^pr (create|edit|close) |updateRefs| graphql |-X (PATCH|DELETE) |/git/refs " "$MOCK_GH_LOG"
	assert_failure
}

@test "vuln-suppressions: a maintenance-branch PR stops the reset of the cleanup branch (#2050)" {
	setup_reset_with_open_prs "8:chore/vuln-suppression-cleanup::release/1.x"

	run_check_script
	assert_success
	assert_reset_refused_for_pr_8
}

@test "vuln-suppressions: a maintenance-branch PR next to the cleanup PR stops the reset (#2050)" {
	setup_reset_with_open_prs \
		"7:chore/vuln-suppression-cleanup" \
		"8:chore/vuln-suppression-cleanup::release/1.x"

	run_check_script
	assert_success
	assert_reset_refused_for_pr_8
}

@test "vuln-suppressions: a PR retargeted after the first list still stops the reset (#2050)" {
	setup_reset_with_open_prs "8:chore/vuln-suppression-cleanup::release/1.x"
	export MOCK_OPEN_PRS_JSON_LATER="$MOCK_OPEN_PRS_JSON"
	mock_open_prs "8:chore/vuln-suppression-cleanup"

	run_check_script
	assert_success
	assert_reset_refused_for_pr_8
}

@test "vuln-suppressions: the reset stops when the open PRs cannot be listed again (#2050)" {
	setup_reset_with_open_prs "7:chore/vuln-suppression-cleanup"
	export MOCK_OPEN_PRS_JSON_LATER='not json'

	run_check_script
	assert_failure
	assert_output --partial "[ERROR] Could not list the open PRs on chore/vuln-suppression-cleanup; it was not changed"
	run grep -E -- "^pr (create|edit|close) | graphql |-X (PATCH|DELETE) |/git/refs " "$MOCK_GH_LOG"
	assert_failure
}

@test "vuln-suppressions: a refused reset still fails the job for expired entries (#2050)" {
	setup_reset_with_open_prs "8:chore/vuln-suppression-cleanup::release/1.x"
	printf '\n[[IgnoredVulns]]\nid = "GHSA-expired-3333"\nignoreUntil = 2020-01-01\n' >>"$MOCK_GIT_REPO/.osv-scanner.toml"
	git -C "$MOCK_GIT_REPO" commit -q --amend --no-edit -a

	run_check_script
	assert_failure 1
	assert_reset_refused_for_pr_8
}

@test "vuln-suppressions: a PR retargeted while the commit is made stops the forced update (#2050)" {
	setup_reset_with_open_prs "7:chore/vuln-suppression-cleanup"
	local listed="$MOCK_OPEN_PRS_JSON"
	mock_open_prs "7:chore/vuln-suppression-cleanup::release/1.x"
	export MOCK_OPEN_PRS_ON_COMMIT="$MOCK_OPEN_PRS_JSON"
	export MOCK_OPEN_PRS_JSON="$listed"

	run_check_script
	assert_failure 1
	assert_output --partial "chore/vuln-suppression-cleanup is used by an open pull request into another base than main (#7); it was not moved"
	assert_output --partial "Failed to create the signed cleanup commit; chore/vuln-suppression-cleanup was not changed"
	# The commit was made, on the temporary branch only, which is removed.
	[ -s "$MOCK_GH_GRAPHQL_PAYLOAD" ]
	grep -qF -- "api -X DELETE repos/test-org/test-repo/git/refs/heads/signed-commit-tmp/" "$MOCK_GH_LOG"
	run grep -E -- "-X PATCH |^pr (create|edit|close) |updateRefs" "$MOCK_GH_LOG"
	assert_failure
}

@test "vuln-suppressions: a PR retargeted after its title edit gets no labels (#2050)" {
	setup_reset_with_open_prs \
		"7:chore/vuln-suppression-cleanup" \
		"40:chore/remove-stale-vulns-20261123141240-1-1-1"
	local listed="$MOCK_OPEN_PRS_JSON"
	mock_open_prs \
		"7:chore/vuln-suppression-cleanup::release/1.x" \
		"40:chore/remove-stale-vulns-20261123141240-1-1-1"
	export MOCK_OPEN_PRS_ON_EDIT="$MOCK_OPEN_PRS_JSON"
	export MOCK_OPEN_PRS_JSON="$listed"

	run_check_script
	assert_success
	grep -qE -- "^pr edit [^ ]*/pull/7 .*--title " "$MOCK_GH_LOG"
	assert_output --partial "::warning::Cleanup PR https://github.com/test-org/test-repo/pull/7 was closed or retargeted during this run, or could not be read again, so no more labels were added and no other PR was closed"
	run grep -E -- "--add-label|^pr close |updateRefs" "$MOCK_GH_LOG"
	assert_failure
}

@test "vuln-suppressions: a PR retargeted after its title edit closes no other PR without labels (#2050)" {
	export CLEANUP_PR_LABELS=""
	setup_reset_with_open_prs \
		"7:chore/vuln-suppression-cleanup" \
		"40:chore/remove-stale-vulns-20261123141240-1-1-1"
	local listed="$MOCK_OPEN_PRS_JSON"
	mock_open_prs \
		"7:chore/vuln-suppression-cleanup::release/1.x" \
		"40:chore/remove-stale-vulns-20261123141240-1-1-1"
	export MOCK_OPEN_PRS_ON_EDIT="$MOCK_OPEN_PRS_JSON"
	export MOCK_OPEN_PRS_JSON="$listed"

	run_check_script
	assert_success
	assert_output --partial "so no other PR was closed in its favour"
	run grep -E -- "^pr close |updateRefs" "$MOCK_GH_LOG"
	assert_failure
}

@test "vuln-suppressions: a PR found after a create error is read again before its labels (#2050)" {
	setup_suppression_repo
	write_stale_and_active_toml

	mock_osv_probe "$(probe_json GHSA-active-1111)"
	mock_gh_for_cleanup_pr
	export MOCK_PR_CREATE_FAIL=true
	export MOCK_PR_AFTER_FAIL="https://github.com/test-org/test-repo/pull/99"
	export MOCK_PR_NOW_99='{"base":{"ref":"release/1.x"}}'

	run_check_script
	assert_success
	assert_output --partial "PR creation reported an error, but https://github.com/test-org/test-repo/pull/99 exists"
	assert_output --partial "so no more labels were added"
	run grep -E -- "--add-label|^pr close " "$MOCK_GH_LOG"
	assert_failure
}

@test "vuln-suppressions: a closed PR's branch is kept when it is reopened during the node ID lookup (#2050)" {
	setup_closable_cleanup_pr
	export MOCK_OPEN_PRS_ON_NODE_ID="$MOCK_OPEN_PRS_JSON"

	run_check_script
	assert_success
	assert_output --partial "Closed cleanup PR #7"
	assert_output --partial "Kept branch chore/vuln-suppression-cleanup of the closed PR #7: an open PR uses it"
	# The node ID was asked for before the last list of the branch's PRs.
	local id_line list_line
	id_line=$(grep -n -- "--jq .node_id" "$MOCK_GH_LOG" | cut -d: -f1)
	list_line=$(grep -n -- "pulls?.*head=" "$MOCK_GH_LOG" | tail -n 1 | cut -d: -f1)
	[ "$id_line" -lt "$list_line" ]
	assert_no_branch_delete
}

@test "vuln-suppressions: PR creation failure keeps a branch a PR takes during the node ID lookup (#2050)" {
	setup_suppression_repo
	write_stale_and_active_toml

	mock_osv_probe "$(probe_json GHSA-active-1111)"
	mock_gh_for_cleanup_pr
	export MOCK_PR_CREATE_FAIL=true
	mock_open_prs "8:chore/vuln-suppression-cleanup::release/1.x"
	export MOCK_OPEN_PRS_ON_NODE_ID="$MOCK_OPEN_PRS_JSON"
	unset MOCK_OPEN_PRS_JSON

	run_check_script
	assert_failure
	assert_output --partial "another open PR uses branch chore/vuln-suppression-cleanup, so it was left in place"
	run grep -F -- "updateRefs" "$MOCK_GH_LOG"
	assert_failure
}

# A PR can be closed or retargeted between the list and the edit or close.
@test "vuln-suppressions: a cleanup PR retargeted or closed during the run is not edited (#2050)" {
	setup_reset_with_open_prs \
		"7:chore/vuln-suppression-cleanup" \
		"40:chore/remove-stale-vulns-20261123141240-1-1-1"

	local now
	for now in '{"base":{"ref":"release/1.x"}}' '{"state":"closed"}' '{"head":{"ref":"other"}}' fail; do
		export MOCK_PR_NOW_7="$now"
		git -C "$MOCK_GIT_REPO" checkout -q -- .osv-scanner.toml
		: >"$MOCK_GH_LOG"

		run_check_script
		assert_success
		assert_output --partial "::warning::Cleanup PR https://github.com/test-org/test-repo/pull/7 was closed or retargeted during this run, or could not be read again, so it was not edited"
		grep -qF "api repos/test-org/test-repo/pulls/7 " "$MOCK_GH_LOG"
		# Nor is another PR closed in favour of it.
		run grep -E -- "^pr (create|edit|close) |updateRefs" "$MOCK_GH_LOG"
		assert_failure
	done
}

@test "vuln-suppressions: a cleanup PR retargeted or closed during the run is not closed (#2050)" {
	setup_closable_cleanup_pr

	local now
	for now in '{"base":{"ref":"release/1.x"}}' '{"state":"closed"}' '{"head":{"ref":"other"}}' fail; do
		export MOCK_PR_NOW_7="$now"
		: >"$MOCK_GH_LOG"

		run_check_script
		assert_success
		assert_output --partial "Left cleanup PR #7 (chore/vuln-suppression-cleanup) alone: it was closed or retargeted during this run"
		run grep -E -- "^pr close |updateRefs|-X DELETE " "$MOCK_GH_LOG"
		assert_failure
	done
}

@test "vuln-suppressions: the branch of a PR reopened right after its close is kept (#2050)" {
	setup_closable_cleanup_pr
	export MOCK_REOPEN_ON_CLOSE=true

	run_check_script
	assert_success
	assert_output --partial "Closed cleanup PR #7"
	assert_output --partial "Kept branch chore/vuln-suppression-cleanup of the closed PR #7: an open PR uses it"
	assert_no_branch_delete
}

@test "vuln-suppressions: PR creation failure keeps a branch pushed to after the commit (#2050)" {
	setup_suppression_repo
	write_stale_only_toml

	mock_osv_probe '{"results":[]}'
	mock_gh_for_cleanup_pr
	export MOCK_PR_CREATE_FAIL=true
	export MOCK_PUSH_ON_CREATE="3333333333333333333333333333333333333333"

	run_check_script
	assert_failure
	assert_output --partial "Branch chore/vuln-suppression-cleanup moved after the cleanup commit, so it was left in place"
	# The delete was asked for against this run's own commit, and refused.
	grep -qF -- "-f before=abc123abc123abc123abc123abc123abc123abc1 " "$MOCK_GH_LOG"
	[ ! -s "$MOCK_DELETED_REFS" ]
	run grep -F -- "-X DELETE repos/test-org/test-repo/git/refs/heads/chore/" "$MOCK_GH_LOG"
	assert_failure
	grep -qF "The branch moved after the cleanup commit, so it was left in place." "$GITHUB_STEP_SUMMARY"
	grep -qE 'chore/vuln-suppression-cleanup` \(left in place\)' "$GITHUB_STEP_SUMMARY"
}

@test "vuln-suppressions: PR creation failure keeps a branch a maintenance-branch PR uses (#2050)" {
	setup_suppression_repo
	write_stale_and_active_toml

	mock_osv_probe "$(probe_json GHSA-active-1111)"
	mock_gh_for_cleanup_pr
	# Opened from the branch after the reset.
	export MOCK_PR_AFTER_FAIL="https://github.com/test-org/test-repo/pull/99"
	export MOCK_PR_AFTER_FAIL_BASE="release/1.x"
	export MOCK_PR_CREATE_FAIL=true

	run_check_script
	assert_failure
	assert_output --partial "another open PR uses branch chore/vuln-suppression-cleanup, so it was left in place"
	run grep -E -- "^pr (close|edit) |updateRefs|-X DELETE repos/test-org/test-repo/git/refs/heads/chore/vuln-suppression-cleanup" "$MOCK_GH_LOG"
	assert_failure
	grep -qF "Another open PR uses the branch, so it was left in place." "$GITHUB_STEP_SUMMARY"
}

@test "vuln-suppressions: a legacy branch pushed to before the delete is kept (#2044)" {
	setup_suppression_repo
	delete_suppression_file
	mock_gh_for_cleanup_pr
	mock_open_prs "40:chore/remove-stale-vulns-20261123141240-1-1-1"
	export MOCK_PUSH_ON_CLOSE="3333333333333333333333333333333333333333"

	run_check_script
	assert_success
	assert_output --partial "Closed cleanup PR #40"
	assert_output --partial "::warning::Branch chore/remove-stale-vulns-20261123141240-1-1-1 of the closed PR #40 moved after it was checked, so it was kept"
	grep -qF -- "-f before=${MOCK_LEGACY_BRANCH_HEAD} " "$MOCK_GH_LOG"
	[ ! -s "$MOCK_DELETED_REFS" ]
}

@test "vuln-suppressions: a deleted file leaves a PR with a person's commits open (#1940)" {
	setup_suppression_repo
	delete_suppression_file

	mock_gh_for_cleanup_pr
	mock_open_prs "7:chore/vuln-suppression-cleanup"
	export MOCK_CLEANUP_BRANCH_HEAD="1111111111111111111111111111111111111111"
	mock_compare_commits "1111111111111111111111111111111111111111:b1:keep this"

	run_check_script
	assert_success
	assert_output --partial "::warning::Cleanup PR #7 has commits besides the check's own, so it was left open"
	run grep -E "^pr close |-X DELETE | name=refs/" "$MOCK_GH_LOG"
	assert_failure
}

@test "vuln-suppressions: a file missing from the checkout but on the base closes nothing (#1940)" {
	setup_suppression_repo
	delete_suppression_file

	mock_gh_for_cleanup_pr
	mock_open_prs "7:chore/vuln-suppression-cleanup"
	export MOCK_CONTENTS_SHA="cafecafecafecafecafecafecafecafecafecafe"

	run_check_script
	assert_success
	run grep -F "pr close" "$MOCK_GH_LOG"
	assert_failure
}

@test "vuln-suppressions: a missing file with an unreadable base only warns (#1940)" {
	setup_suppression_repo
	delete_suppression_file

	mock_gh_for_cleanup_pr
	mock_open_prs "7:chore/vuln-suppression-cleanup"
	export MOCK_CONTENTS_ERROR="gh: Server Error (HTTP 502)"

	run_check_script
	assert_success
	assert_output --partial "gh: Server Error (HTTP 502)"
	assert_output --partial "::warning::Could not check .osv-scanner.toml on the default branch"
	run grep -F "pr close" "$MOCK_GH_LOG"
	assert_failure
}

@test "vuln-suppressions: a missing file with an unknown default branch looks nothing up (#1940)" {
	setup_suppression_repo
	delete_suppression_file

	mock_gh_for_cleanup_pr
	mock_open_prs "7:chore/vuln-suppression-cleanup"
	export MOCK_DEFAULT_BRANCH_FAIL=true

	run_check_script
	assert_success
	assert_output --partial "::warning::Could not check .osv-scanner.toml on the default branch"
	run grep -E "/contents/|^pr close " "$MOCK_GH_LOG"
	assert_failure
}

@test "vuln-suppressions: a missing file with an unreadable PR list only warns (#1940)" {
	setup_suppression_repo
	delete_suppression_file

	mock_gh_for_cleanup_pr
	export MOCK_OPEN_PRS_JSON='not json'

	run_check_script
	assert_success
	assert_output --partial "::warning::Could not list the open cleanup PRs"
}

@test "vuln-suppressions: report mode with a missing file makes no GitHub call (#1940)" {
	setup_suppression_repo
	delete_suppression_file

	mock_gh_for_cleanup_pr
	mock_open_prs "7:chore/vuln-suppression-cleanup"
	export CLEANUP_MODE=report

	run_check_script
	assert_success
	[ ! -s "$MOCK_GH_LOG" ]
}

@test "vuln-suppressions: report mode never lists or closes PRs (#1940)" {
	setup_suppression_repo
	write_stale_only_toml

	mock_osv_probe '{"results":[]}'
	mock_gh_for_cleanup_pr
	mock_open_prs "40:chore/remove-stale-vulns-20261123141240-1-1-1"
	export CLEANUP_MODE=report

	run_check_script
	assert_success
	[ ! -s "$MOCK_GH_LOG" ]
	grep -qF "### Removed suppressions" "$GITHUB_STEP_SUMMARY"
}

@test "vuln-suppressions: a failed PR list stops before any write (#1940)" {
	setup_suppression_repo
	write_stale_only_toml

	mock_osv_probe '{"results":[]}'
	mock_gh_for_cleanup_pr
	export MOCK_OPEN_PRS_JSON='not json'

	run_check_script
	assert_failure
	assert_output --partial "Could not list the open cleanup PRs of test-org/test-repo; nothing was changed"
	[ ! -e "$MOCK_GH_GRAPHQL_PAYLOAD" ]
	run grep -E "^pr create " "$MOCK_GH_LOG"
	assert_failure
	grep -q 'GHSA-stale-2222' "$MOCK_GIT_REPO/.osv-scanner.toml"
}

@test "vuln-suppressions: the PR body has one row per advisory with package, locked version, category and reason (#1940)" {
	setup_suppression_repo
	cat >"$MOCK_GIT_REPO/.osv-scanner.toml" <<'EOF'
[[IgnoredVulns]]
id = "GHSA-gcqx-w48m-w2h4"
ignoreUntil = 2027-01-27
reason = "deepmerge@4.3.1 via workbox-build; no patched release"

[[IgnoredVulns]]
id = "GHSA-qwgh-2vcv-g2f7"
ignoreUntil = 2027-01-27
reason = "block-buffer pinned by sha2"

[[IgnoredVulns]]
id = "GHSA-gone-0000-0000"
ignoreUntil = 2027-01-27
reason = "left-pad | <b>dev</b> only"

[[IgnoredVulns]]
id = "GHSA-expired-4444"
ignoreUntil = 2020-01-01
reason = "past due"
EOF
	git -C "$MOCK_GIT_REPO" add .osv-scanner.toml
	git -C "$MOCK_GIT_REPO" commit -q --amend --no-edit

	mock_osv_probe "$(probe_json GHSA-expired-4444)"
	mock_gh_for_cleanup_pr
	write_inventory "npm:deepmerge:4.3.1" "crates.io:block-buffer:0.12.1" "npm:other:1.0.0"
	write_osv_records <<'EOF'
{
  "GHSA-gcqx-w48m-w2h4": {"id": "GHSA-gcqx-w48m-w2h4", "withdrawn": "2026-11-16T18:55:38Z",
    "affected": [{"package": {"ecosystem": "npm", "name": "deepmerge"},
      "ranges": [{"type": "SEMVER", "events": [{"introduced": "4.2.0"}, {"last_affected": "4.3.1"}]}]}]},
  "GHSA-qwgh-2vcv-g2f7": {"id": "GHSA-qwgh-2vcv-g2f7",
    "affected": [{"package": {"ecosystem": "crates.io", "name": "block_buffer"},
      "ranges": [{"type": "SEMVER", "events": [{"introduced": "0.11.0"}, {"fixed": "0.12.1"}]}]}]},
  "GHSA-gone-0000-0000": {"id": "GHSA-gone-0000-0000",
    "affected": [{"package": {"ecosystem": "npm", "name": "left-pad"}}]}
}
EOF

	run_check_script
	assert_failure # the expired entry still fails the check
	assert_output --partial "Cleanup PR created"

	local title body
	title=$(cat "$MOCK_PR_CREATE_TITLE")
	body=$(cat "$MOCK_PR_CREATE_BODY")
	[ "$title" = "chore(security): remove 3 stale suppressions (GHSA-gcqx-w48m-w2h4, +2 more)" ]
	[ "$(_commit_input | jq -r '.message.headline')" = "$title" ]

	assert_equal "$(grep -c '^| \[`GHSA-' <<<"$body")" "4"
	grep -qF "| [\`GHSA-gcqx-w48m-w2h4\`](https://github.com/advisories/GHSA-gcqx-w48m-w2h4) | deepmerge (npm) | deepmerge 4.3.1 | withdrawn | OSV marks it withdrawn on 2026-11-16 | deepmerge@$(printf '\xe2\x80\x8b')4.3.1 via workbox-build; no patched release |" <<<"$body"
	grep -qF '| fixed | block&#95;buffer 0.12.1 is at or above the fix 0.12.1 | block-buffer pinned by sha2 |' <<<"$body"
	grep -qF '| left-pad (npm) | not locked | not-returned | left-pad is in no scanned lockfile | left-pad &#124; &#60;b&#62;dev&#60;/b&#62; only |' <<<"$body"
	grep -qF '### Expired suppressions left in place' <<<"$body"
	grep -qF '| expired | timebox ended 2020-01-01; left in place, renew or remediate | past due |' <<<"$body"
	run grep -F '<b>' <<<"$body"
	assert_failure
}

@test "vuln-suppressions: the cleanup edit keeps comments on both sides of the removed table (#1940)" {
	setup_suppression_repo
	commit_toml <<'EOF'
# Suppressions for this repository.

[[IgnoredVulns]]
id = "GHSA-active-1111"
ignoreUntil = 2099-12-31
reason = "still present"

# --- Blocked transitive dependencies (re-checked 2026-10-29) ---

[[IgnoredVulns]]
id = "GHSA-stale-2222"
# inside the table
ignoreUntil = 2099-12-31
reason = """resolved upstream"""

# Removed stale GHSA-ch52-4w7c-c8xp: no longer returned by OSV.
# Removed GHSA-qwgh-2vcv-g2f7 (2026-11-06, #1113): range revised.

# --- npm: license metadata missing from bun.lock ---
# Re-verified 2026-07-25.
[[PackageOverrides]]
name = "astro"
ecosystem = "npm"
EOF

	mock_osv_probe "$(probe_json GHSA-active-1111)"
	mock_gh_for_cleanup_pr

	run_check_script
	assert_success

	run _committed_toml
	assert_output "# Suppressions for this repository.

[[IgnoredVulns]]
id = \"GHSA-active-1111\"
ignoreUntil = 2099-12-31
reason = \"still present\"

# --- Blocked transitive dependencies (re-checked 2026-10-29) ---

# Removed stale GHSA-ch52-4w7c-c8xp: no longer returned by OSV.
# Removed GHSA-qwgh-2vcv-g2f7 (2026-11-06, #1113): range revised.

# --- npm: license metadata missing from bun.lock ---
# Re-verified 2026-07-25.
[[PackageOverrides]]
name = \"astro\"
ecosystem = \"npm\""
	grep -qF 'line 12: "# inside the table"' "$MOCK_PR_CREATE_BODY"
	grep -qF '### Comment lines removed with these entries' "$MOCK_PR_CREATE_BODY"
}

@test "vuln-suppressions: a second suppression file gets its own cleanup branch (#1940)" {
	setup_suppression_repo
	write_stale_only_toml
	mkdir -p "$MOCK_GIT_REPO/sub dir"
	git -C "$MOCK_GIT_REPO" mv .osv-scanner.toml "sub dir/osv.toml"
	git -C "$MOCK_GIT_REPO" commit -q --amend --no-edit

	mock_osv_probe '{"results":[]}'
	mock_gh_for_cleanup_pr
	export CONFIG_PATH="sub dir/osv.toml"

	run_check_script
	assert_success
	local hash
	hash=$(printf '%s' "sub dir/osv.toml" | git hash-object --stdin)
	assert_output --partial "Cleanup PR created on branch chore/vuln-suppression-cleanup-sub-dir-osv-toml-${hash:0:8}"
}

@test "vuln-suppressions: the cleanup PR is found by its head however many PRs are open (#1940)" {
	setup_suppression_repo
	write_stale_only_toml

	mock_osv_probe '{"results":[]}'
	mock_gh_for_cleanup_pr
	mock_open_prs "7:chore/vuln-suppression-cleanup"

	run_check_script
	assert_success
	assert_output --partial "Cleanup PR updated in place"
	grep -qF -- "api --paginate repos/test-org/test-repo/pulls?state=open&per_page=100&head=test-org:chore/vuln-suppression-cleanup " "$MOCK_GH_LOG"
}

# Fake python3 at the front of PATH, answering the version probe with
# <version>; any other call logs to python-calls.
# Usage: put_fake_python3 <version>
put_fake_python3() {
	local py_bin="${BATS_TEST_TMPDIR}/py-bin"
	mkdir -p "$py_bin"
	write_fake_python "${py_bin}/python3" \
		"echo \"python3 \$*\" >>'${BATS_TEST_TMPDIR}/python-calls'; exit 1" "$1"
	export PATH="${py_bin}:$PATH"
}

@test "vuln-suppressions: Python older than 3.11 stops before the scan with exit 69 (#1591)" {
	setup_suppression_repo
	mock_command_multi "osv-scanner" "
		*) echo scanned >>'${BATS_TEST_TMPDIR}/osv-calls'; printf '%s' '{\"results\":[]}';;
	"
	put_fake_python3 3.10.12

	run_check_script -69
	assert_output --partial "::error::Python 3.10.12 at ${BATS_TEST_TMPDIR}/py-bin/python3 is too old"
	assert_output --partial "need Python 3.11 or newer"
	[[ ! -e "${BATS_TEST_TMPDIR}/osv-calls" ]]
	[[ ! -e "${BATS_TEST_TMPDIR}/python-calls" ]]
}

@test "vuln-suppressions: without a suppression file no Python is needed (#1591)" {
	setup_mock_git_repo
	mock_gh_for_cleanup_pr
	put_fake_python3 3.10.12

	run_check_script
	assert_success
	assert_output --partial "Nothing to check"
}

@test "vuln-suppressions: PYTHON from the environment is ignored (#1591)" {
	setup_suppression_repo
	cat >"$MOCK_GIT_REPO/.osv-scanner.toml" <<'TOML'
[[IgnoredVulns]]
id = "GHSA-active-1111"
ignoreUntil = 2099-12-31
reason = "still present"
TOML
	(
		cd "$MOCK_GIT_REPO" || exit 1
		git add .osv-scanner.toml
		git commit -q --amend --no-edit
	)
	mock_osv_probe "$(probe_json GHSA-active-1111)"
	write_fake_python "${BATS_TEST_TMPDIR}/old-python" 'echo "PYTHON ran"; exit 1' 3.10.12

	PYTHON="${BATS_TEST_TMPDIR}/old-python" run_check_script
	assert_success
	refute_output --partial "PYTHON ran"
	assert_output --partial "All suppressions are active"
}

# One active suppression, committed, with a probe that still reports it.
setup_one_active_suppression() {
	setup_suppression_repo
	cat >"$MOCK_GIT_REPO/.osv-scanner.toml" <<'TOML'
[[IgnoredVulns]]
id = "GHSA-active-1111"
ignoreUntil = 2099-12-31
reason = "still present"
TOML
	(
		cd "$MOCK_GIT_REPO" || exit 1
		git add .osv-scanner.toml
		git commit -q --amend --no-edit
	)
	mock_osv_probe "$(probe_json GHSA-active-1111)"
}

@test "vuln-suppressions: a failed conversion stops the check instead of reporting all active (#1591)" {
	setup_one_active_suppression
	local py_bin="${BATS_TEST_TMPDIR}/py-bin"
	mkdir -p "$py_bin"
	# The file-only steps and the classification (the script path last)
	# answer; the conversion of the classification (--stale-json) dies.
	# shellcheck disable=SC2016 # code for the fake, expanded there
	write_fake_python "${py_bin}/python3" 'case "$*" in
*classify-suppressions.py\ --check-paths\ .)
	exit 0
	;;
*classify-suppressions.py\ --expired)
	echo "{\"stale\":[],\"active\":[],\"expired\":[],\"expired_until\":{},\"not_understood\":[],\"scan_checked\":false,\"held_back\":[]}"
	;;
*classify-suppressions.py\ --rows)
	cat >/dev/null
	;;
*classify-suppressions.py)
	cat >/dev/null
	echo "{\"stale\":[],\"active\":[],\"expired\":[\"GHSA-active-1111\"],\"expired_until\":{}}"
	;;
*)
	echo "conversion died" >&2
	exit 3
	;;
esac'
	export PATH="${py_bin}:$PATH"

	run_check_script
	assert_failure 3
	assert_output --partial "conversion died"
	refute_output --partial "All suppressions are active"
}

@test "vuln-suppressions: a module on PYTHONPATH is never loaded (#1591)" {
	setup_one_active_suppression
	local evil="${BATS_TEST_TMPDIR}/evil"
	mkdir -p "$evil"
	echo "open('${BATS_TEST_TMPDIR}/marker', 'a').write('loaded')" >"${evil}/sitecustomize.py"
	printf 'raise SystemExit("shadow tomllib loaded")\n' >"${evil}/tomllib.py"

	PYTHONPATH="$evil" run_check_script
	assert_success
	assert_output --partial "All suppressions are active"
	[[ ! -e "${BATS_TEST_TMPDIR}/marker" ]]
}

@test "vuln-suppressions: a whitespace twin of an active id removes nothing (#1613)" {
	setup_suppression_repo
	commit_toml <<'EOF'
[[IgnoredVulns]]
id = "GHSA-live"
reason = "active"

[[IgnoredVulns]]
id = " GHSA-live"
reason = "typo copy"
EOF
	local before
	before=$(cat "$MOCK_GIT_REPO/.osv-scanner.toml")
	mock_osv_probe "$(probe_json GHSA-live)"
	mock_gh_for_cleanup_pr

	run_check_script
	assert_success
	assert_output --partial "WARNING: left alone, not understood: entry 2, id '\" GHSA-live\"'"
	assert_output --partial "Active: GHSA-live"
	refute_output --partial "Stale:"
	[ "$(cat "$MOCK_GIT_REPO/.osv-scanner.toml")" = "$before" ]
	run grep -E "graphql|pr create" "$MOCK_GH_LOG"
	assert_failure
}

@test "vuln-suppressions: a whitespace twin of an expired id removes nothing (#1613)" {
	setup_suppression_repo
	commit_toml <<'EOF'
[[IgnoredVulns]]
id = "GHSA-old"
ignoreUntil = 2020-01-01

[[IgnoredVulns]]
id = " GHSA-old "
EOF
	local before
	before=$(cat "$MOCK_GIT_REPO/.osv-scanner.toml")
	mock_osv_probe '{"results":[]}'
	mock_gh_for_cleanup_pr

	run_check_script
	assert_failure 1
	assert_output --partial "GHSA-old (until 2020-01-01)"
	refute_output --partial "Stale:"
	[ "$(cat "$MOCK_GIT_REPO/.osv-scanner.toml")" = "$before" ]
	run grep -E "graphql|pr create" "$MOCK_GH_LOG"
	assert_failure
}

@test "vuln-suppressions: an id with a newline and a tab cannot add a row (#1613)" {
	setup_suppression_repo
	# The second id holds a real newline and tab: as a text row it would read
	# as a second STALE row for the active GHSA-keep.
	commit_toml <<'EOF'
[[IgnoredVulns]]
id = "GHSA-keep"

[[IgnoredVulns]]
id = "GHSA-gone\nSTALE\tGHSA-keep"

# Why GHSA-stale-2222 was ignored
[[IgnoredVulns]]
id = "GHSA-stale-2222"
EOF
	mock_osv_probe "$(probe_json GHSA-keep)"
	mock_gh_for_cleanup_pr "https://github.com/test-org/test-repo/pull/70"

	run_check_script
	assert_success
	assert_output --partial "WARNING: left alone, not understood: entry 2, id '\"GHSA-gone\\nSTALE\\tGHSA-keep\"'"
	assert_output --partial "Removed: GHSA-stale-2222"
	assert_output --partial 'Kept comment line 7: "# Why GHSA-stale-2222 was ignored"'

	_committed_toml | grep -qx 'id = "GHSA-keep"'
	_committed_toml | grep -qxF 'id = "GHSA-gone\nSTALE\tGHSA-keep"'
	run bash -c "jq -r '.variables.input.fileChanges.additions[0].contents' '$MOCK_GH_GRAPHQL_PAYLOAD' | base64 -d | grep -qF 'id = \"GHSA-stale-2222\"'"
	assert_failure

	# The PR body has one row for the removed id, and lists the kept comment
	# that touches its table (#1940), escaped.
	assert_equal "$(grep -c '^| \[`GHSA-' "$MOCK_PR_CREATE_BODY")" "1"
	grep -qF '| [`GHSA-stale-2222`](https://github.com/advisories/GHSA-stale-2222) |' "$MOCK_PR_CREATE_BODY"
	grep -qF '### Comment lines next to removed entries (left in place)' "$MOCK_PR_CREATE_BODY"
	grep -qxF 'line 7: "# Why GHSA-stale-2222 was ignored"' "$MOCK_PR_CREATE_BODY"
}

@test "vuln-suppressions: a refused removal still flags expired entries and fails (#1613)" {
	setup_suppression_repo
	# An inline array has no [[IgnoredVulns]] header lines, so the remover
	# refuses to edit it by line; the classifier reads it fine.
	commit_toml <<'EOF'
IgnoredVulns = [
  { id = "GHSA-old", ignoreUntil = 2020-01-01 },
  { id = "GHSA-stale-2222" },
]
EOF
	local before
	before=$(cat "$MOCK_GIT_REPO/.osv-scanner.toml")
	mock_osv_probe '{"results":[]}'
	mock_gh_for_cleanup_pr

	run_check_script
	assert_failure 1
	assert_output --partial "refusing to edit the file by line"
	assert_output --partial "Stale suppressions were not removed"
	grep -qF "Expired vulnerability suppressions require manual review" "$GITHUB_STEP_SUMMARY"
	grep -qF '| `GHSA-old` | 2020-01-01 |' "$GITHUB_STEP_SUMMARY"
	[ "$(cat "$MOCK_GIT_REPO/.osv-scanner.toml")" = "$before" ]
	run grep -E "graphql|pr create" "$MOCK_GH_LOG"
	assert_failure
}

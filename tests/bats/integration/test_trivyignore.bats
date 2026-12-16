#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Exercise trivyignore.py and open-trivyignore-pr.sh against Git and recorded tool calls.

load "../../helpers/common"
load "../../helpers/mocks"
load "../../helpers/github_env"
load "../../helpers/vuln_suppressions"

setup() {
	setup_temp_dir
	save_path
	setup_github_env
	setup_mock_git_repo
	mock_gh_for_cleanup_pr
	cd "$MOCK_GIT_REPO"
	export CONFIG_PATH=.trivyignore
	export GITHUB_REPOSITORY=test-org/test-repo GITHUB_REF=refs/heads/main GITHUB_EVENT_NAME=schedule
	export GITHUB_SERVER_URL=https://github.com GITHUB_RUN_ID=123 GITHUB_RUN_ATTEMPT=1
	export GITHUB_STEP_SUMMARY="$BATS_TEST_TMPDIR/summary" GH_TOKEN=unused
	export CALLS="$BATS_TEST_TMPDIR/calls" IMAGES="one two"
	export STALE_IDS=CVE-2025-0003
	export GITHUB_SHA
	GITHUB_SHA=$(git rev-parse HEAD)
	AUDIT="$PROJECT_ROOT/scripts/ci/security/trivyignore.py"
	CLEANUP="$PROJECT_ROOT/scripts/ci/security/open-trivyignore-pr.sh"
	cat >"$BATS_TEST_TMPDIR/bin/trivy" <<'MOCK'
#!/usr/bin/env python3
import os, sys

with open(os.environ["CALLS"], "a", encoding="utf-8") as fh:
    fh.write(" ".join(sys.argv[1:]) + "\n")
if os.environ.get("TRIVY_IGNORE_UNFIXED"):
    sys.exit(8)
image = sys.argv[-1]
if image == "fail":
    sys.stderr.write("::warning::untrusted\n")
    sys.exit(1)
if image == "partial":
    sys.stderr.write("missing package metadata\n")
elif image == "malformed":
    sys.stdout.write('{"Results":[]}\n')
    sys.exit(0)
fixed = "1.2" if image == "two" else ""
sys.stdout.write(
    '{"SchemaVersion":2,"ArtifactType":"container_image","ArtifactName":"'
    + image
    + '","Results":[{"Class":"os-pkgs","Type":"debian","Target":"os",'
    '"Packages":[{"Name":"lib"}],"Vulnerabilities":['
    '{"VulnerabilityID":"CVE-2025-0001","PkgName":"lib","FixedVersion":"'
    + fixed
    + '"},{"VulnerabilityID":"CVE-2025-0002","PkgName":"lib"}]}]}\n'
)
MOCK
	chmod +x "$BATS_TEST_TMPDIR/bin/trivy"
}

teardown() {
	restore_path
	teardown_github_env
	teardown_temp_dir
}

commit_policy() {
	cat >"$CONFIG_PATH" <<'EOF'
# heading

CVE-2025-0001
CVE-2025-0002 # still needed
# reason
CVE-2025-0003 exp:2027-01-01 # note
CVE-2025-0003
# footer
EOF
	git add "$CONFIG_PATH"
	git commit -qm "test: add policy"
	GITHUB_SHA=$(git rev-parse HEAD)
	export MOCK_BASE_SHA="$GITHUB_SHA"
}

@test "trivyignore: missing policy succeeds without images or Trivy" {
	unset IMAGES
	run python3 -I "$AUDIT" prepare
	assert_success
	assert_output --partial "No Trivy CVE"
	[[ ! -e "$CALLS" && ! -s "$GITHUB_OUTPUT" ]]
}

@test "trivyignore: the workflow pin is mandatory even when a caller requests a version" {
	commit_policy
	run python3 -I "$AUDIT" prepare
	assert_success
	grep -Fxq 'needed=true' "$GITHUB_OUTPUT"
	EXPECTED_VERSION=unverified run python3 -I "$AUDIT" prepare
	assert_failure
}

@test "trivyignore: both unsuppressed images contribute to all three buckets" {
	commit_policy
	TRIVY_IGNORE_UNFIXED=true run python3 -I "$AUDIT" scan
	assert_success
	grep -Fq -- '--config= --ignorefile= --ignore-unfixed=false --scanners vuln --list-all-pkgs --format json' "$CALLS"
	grep -q ' one$' "$CALLS"
	grep -q ' two$' "$CALLS"
	grep -Fq 'CVE-2025-0001 | invalid' "$GITHUB_STEP_SUMMARY"
	grep -Fq 'CVE-2025-0002 | valid' "$GITHUB_STEP_SUMMARY"
	grep -Fq 'CVE-2025-0003 | stale' "$GITHUB_STEP_SUMMARY"
	grep -Fxq 'invalid=true' "$GITHUB_OUTPUT"
	grep -Fxq 'stale=CVE-2025-0003' "$GITHUB_OUTPUT"
	git diff --exit-code
}

@test "trivyignore: missing, unsafe, failed or partial image evidence never authorizes pruning" {
	commit_policy
	for images in '' '--help' 'one fail' 'one partial' 'one malformed'; do
		IMAGES="$images" run python3 -I "$AUDIT" scan
		assert_failure
		refute_output --partial "::warning::"
		[[ ! -s "$GITHUB_OUTPUT" && ! -s "$GITHUB_STEP_SUMMARY" ]]
	done
}

@test "trivyignore: build a unique local tag and discard it after scanning" {
	commit_policy
	mkdir service
	touch service/Dockerfile
	cat >"$BATS_TEST_TMPDIR/bin/docker" <<'MOCK'
#!/usr/bin/env python3
import os, sys

with open(os.environ["CALLS"], "a", encoding="utf-8") as fh:
    fh.write(" ".join(sys.argv[1:]) + "\n")
MOCK
	chmod +x "$BATS_TEST_TMPDIR/bin/docker"
	IMAGES="" BUILD_CONTEXT=service run python3 -I "$AUDIT" scan
	assert_success
	grep -q '^build --pull --tag trivyignore-check:' "$CALLS"
	grep -q '^image --image-src docker ' "$CALLS"
	grep -q '^image rm trivyignore-check:' "$CALLS"
	grep -Fxq 'invalid=false' "$GITHUB_OUTPUT"
}

@test "trivyignore: unsafe paths, symlinks and untracked policy changes fail closed" {
	commit_policy
	ln -s . alias
	ln -s missing dangling
	mkdir directory
	for path in ../policy /tmp/policy alias/.trivyignore dangling directory; do
		CONFIG_PATH="$path" run python3 -I "$AUDIT" prepare
		assert_failure
	done
	echo '# change' >>"$CONFIG_PATH"
	run python3 -I "$AUDIT" prepare
	assert_failure
	mv "$CONFIG_PATH" target
	ln -s target "$CONFIG_PATH"
	git add "$CONFIG_PATH"
	git commit -qm "test: symbolic link"
	GITHUB_SHA=$(git rev-parse HEAD)
	run python3 -I "$AUDIT" prepare
	assert_failure
}

@test "trivyignore: workflow commands in tracked comments are rejected without replay" {
	for marker in '::error::unsafe' '##[warning]unsafe'; do
		echo "# $marker" >"$CONFIG_PATH"
		git add "$CONFIG_PATH"
		git commit -qm "test: command marker"
		GITHUB_SHA=$(git rev-parse HEAD)
		run python3 -I "$AUDIT" prepare
		assert_failure
		refute_output --partial unsafe
	done
}

@test "trivyignore: cleanup signs only the nested policy and retains all comments" {
	mkdir security
	CONFIG_PATH=security/.trivyignore
	commit_policy
	run bash "$CLEANUP"
	assert_success
	assert_output --partial "$MOCK_PR_URL"
	grep -Fq 'pr create --repo test-org/test-repo --base main --head chore/remove-stale-trivy-' "$MOCK_GH_LOG"
	[[ "$(_commit_input | jq -r '.fileChanges.additions | length')" == 1 ]]
	[[ "$(_commit_input | jq -r '.fileChanges.additions[0].path')" == "$CONFIG_PATH" ]]
	[[ "$(_commit_input | jq -r '.expectedHeadOid')" == "$GITHUB_SHA" ]]
	_commit_input | jq -r '.fileChanges.additions[0].contents' | base64 -d >actual
	diff -u - actual <<'EOF'
# heading

CVE-2025-0001
CVE-2025-0002 # still needed
# reason
# note
# footer
EOF
}

@test "trivyignore: untrusted event, changed default head and unknown stale ID prevent writes" {
	commit_policy
	GITHUB_EVENT_NAME=pull_request run bash "$CLEANUP"
	assert_failure
	GITHUB_REF=refs/heads/Main run bash "$CLEANUP"
	assert_failure
	MOCK_BASE_SHA=changed run bash "$CLEANUP"
	assert_failure
	STALE_IDS=CVE-2025-9999 run bash "$CLEANUP"
	assert_failure
	[[ ! -e "$MOCK_GH_GRAPHQL_PAYLOAD" ]]
	git diff --exit-code
}

@test "trivyignore: a lost PR response fails without deleting the review branch" {
	commit_policy
	MOCK_PR_CREATE_FAIL=true run bash "$CLEANUP"
	assert_failure
	assert_output --partial 'Check the cleanup branch'
	! grep -q 'DELETE .*refs/heads/chore/remove-stale-trivy-' "$MOCK_GH_LOG"
}

@test "trivyignore: unsafe or failing build does not publish evidence from a successful first image" {
	commit_policy
	mkdir service
	ln -s ../README.md service/Dockerfile
	BUILD_CONTEXT=service run python3 -I "$AUDIT" scan
	assert_failure
	[[ ! -s "$GITHUB_OUTPUT" ]]
	rm service/Dockerfile
	touch service/Dockerfile
	printf '%s\n' '#!/usr/bin/env bash' 'echo "##[error]untrusted" >&2' 'exit 1' >"$BATS_TEST_TMPDIR/bin/docker"
	chmod +x "$BATS_TEST_TMPDIR/bin/docker"
	BUILD_CONTEXT=service run python3 -I "$AUDIT" scan
	assert_failure
	refute_output --partial untrusted
	[[ ! -s "$GITHUB_OUTPUT" ]]
}

@test "trivyignore: a missing App token cannot fall back to another credential" {
	commit_policy
	GH_TOKEN="" run bash "$CLEANUP"
	assert_failure
	[[ ! -s "$MOCK_GH_LOG" ]]
}

@test "trivyignore: hostile PR diagnostics stay inside the command guard" {
	commit_policy
	export MOCK_PR_CREATE_STDERR_FILE="$BATS_TEST_TMPDIR/diagnostic"
	echo "::warning::untrusted" >"$MOCK_PR_CREATE_STDERR_FILE"
	MOCK_PR_CREATE_FAIL=true run bash "$CLEANUP"
	assert_failure
	[[ "$output" == *"::stop-commands::trivyignore-"*"::warning::untrusted"*"::trivyignore-"* ]]
}

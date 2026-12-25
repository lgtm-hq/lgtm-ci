#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: End-to-end fail-closed cases for check-vuln-suppressions.sh (#1613):
# the real script with osv-scanner and gh stubs. Nothing the scanner keeps in
# effect, nothing the check does not fully read, and nothing from an
# incomplete scan may be removed; nothing from the suppression file may reach
# the log as a runner command.

load "../../helpers/common"
load "../../helpers/mocks"
load "../../helpers/github_env"
load "../../helpers/fake_python"
load "../../helpers/vuln_suppressions"

bats_require_minimum_version 1.5.0

SCRIPT="${PROJECT_ROOT}/scripts/ci/security/check-vuln-suppressions.sh"
UNRECOGNISED="osv-scanner printed a line that a complete scan does not print, so the scan may be incomplete and nothing is classified or removed"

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

# Commit stdin as the suppression file and remember it for unchanged_toml.
commit_and_keep() {
	setup_suppression_repo
	commit_toml
	cp "$MOCK_GIT_REPO/.osv-scanner.toml" "${BATS_TEST_TMPDIR}/toml.before"
}

unchanged_toml() {
	cmp -s "$MOCK_GIT_REPO/.osv-scanner.toml" "${BATS_TEST_TMPDIR}/toml.before"
}

no_cleanup_commit() {
	! grep -qE "graphql|pr create" "$MOCK_GH_LOG"
}

# Fail when a line outside a ::stop-commands:: block could act as a runner
# command: "##[" anywhere, or "::" at the start.
commands_contained() {
	local line trimmed token=""
	while IFS= read -r line; do
		trimmed="${line#"${line%%[![:space:]]*}"}"
		if [[ -n "$token" ]]; then
			[[ "$line" != "::${token}::" ]] || token=""
		elif [[ "$line" == ::stop-commands::* ]]; then
			token="${line#::stop-commands::}"
		elif [[ "$line" == *"##["* || "$trimmed" == ::* ]]; then
			printf 'outside a stop-commands block: %s\n' "$line" >&2
			return 1
		fi
	done <<<"$output"
	[[ -z "$token" ]]
}

@test "fail-closed: a block with id and ID keeps both, and is listed (#1613)" {
	commit_and_keep <<'EOF'
[[IgnoredVulns]]
id = "STALE"
ID = "CVE-2018-18074"
reason = "osv-scanner reads ID as id"
EOF
	mock_osv_probe "$(probe_json CVE-2018-18074)"
	mock_gh_for_cleanup_pr

	run_check_script
	assert_success
	assert_output --partial "Left alone, not understood: entry 1, id 'STALE': key 'ID' differs from 'id' only by case"
	refute_output --partial "Stale:"
	unchanged_toml
	no_cleanup_commit
	grep -qF "## Vulnerability suppressions left alone (not understood)" "$GITHUB_STEP_SUMMARY"
	grep -qF -- "- \`entry 1, id 'STALE': key 'ID' differs from 'id' only by case\`" "$GITHUB_STEP_SUMMARY"
}

@test "fail-closed: a lapsed effectiveUntil is expired, not removed (#1613)" {
	commit_and_keep <<'EOF'
[[IgnoredVulns]]
id = "GHSA-x"
effectiveUntil = 2020-01-01
EOF
	mock_osv_probe '{"results":[]}'
	mock_gh_for_cleanup_pr

	run_check_script
	assert_failure 1
	assert_output --partial "GHSA-x (until 2020-01-01)"
	refute_output --partial "Stale:"
	unchanged_toml
	no_cleanup_commit
	grep -qF '| `GHSA-x` | 2020-01-01 |' "$GITHUB_STEP_SUMMARY"
}

@test "fail-closed: an extraction error with exit 1 removes nothing (#1613)" {
	commit_and_keep <<'EOF'
[[IgnoredVulns]]
id = "GHSA-other"

[[IgnoredVulns]]
id = "GHSA-in-unread-file"
EOF
	mock_osv_probe "$(probe_json GHSA-other)" 1 \
		"Scanned /repo/package-lock.json file and found 3 packages
Error during extraction: (extracting as php/composerlock) /repo/composer.lock: could not extract: invalid character ',' looking for beginning of object key string"
	mock_gh_for_cleanup_pr

	run_check_script
	assert_failure 1
	assert_output --partial "osv-scanner printed a line that a complete scan does not print"
	assert_output --partial "Suppressions were not classified; nothing was removed"
	unchanged_toml
	no_cleanup_commit
}

@test "fail-closed: a failed resolution with exit 1 removes nothing (#1613)" {
	commit_and_keep <<'EOF'
[[IgnoredVulns]]
id = "GHSA-other"

[[IgnoredVulns]]
id = "GHSA-transitive"
EOF
	mock_osv_probe "$(probe_json GHSA-other)" 1 \
		"failed resolution for /repo/requirements.txt: dial tcp: lookup pypi.org: no such host"
	mock_gh_for_cleanup_pr

	run_check_script
	assert_failure 1
	assert_output --partial "osv-scanner printed a line that a complete scan does not print"
	unchanged_toml
	no_cleanup_commit
}

@test "fail-closed: exit 1 with a clean scan removes nothing (#1613)" {
	commit_and_keep <<'EOF'
[[IgnoredVulns]]
id = "GHSA-stale-2222"
EOF
	mock_osv_probe '{"results":[]}' 1
	mock_gh_for_cleanup_pr

	run_check_script
	assert_failure 1
	assert_output --partial "osv-scanner exited 1 but its output implies 0; the scan is inconsistent"
	unchanged_toml
	no_cleanup_commit
}

@test "fail-closed: exit 0 with a finding removes nothing (#1613)" {
	commit_and_keep <<'EOF'
[[IgnoredVulns]]
id = "GHSA-stale-2222"
EOF
	mock_osv_probe "$(probe_json GHSA-other)" 0
	mock_gh_for_cleanup_pr

	run_check_script
	assert_failure 1
	assert_output --partial "osv-scanner exited 0 but its output implies 1; the scan is inconsistent"
	unchanged_toml
	no_cleanup_commit
}

@test "fail-closed: a file left with only comments is kept, not deleted (#1613)" {
	commit_and_keep <<'EOF'
# Suppressions for this repository

[[IgnoredVulns]]
id = "GHSA-stale-2222"
EOF
	mock_osv_probe '{"results":[]}'
	mock_gh_for_cleanup_pr "https://github.com/test-org/test-repo/pull/80"

	run_check_script
	assert_success
	refute_output --partial "removing file"
	[ "$(_commit_input | jq -r '.fileChanges | has("deletions")')" = "false" ]
	[ "$(_committed_toml)" = "# Suppressions for this repository" ]
}

@test "fail-closed: an inline comment on a removed line is reported (#1613)" {
	commit_and_keep <<'EOF'
[[IgnoredVulns]]
id = "GHSA-keep"

[[IgnoredVulns]]
id = "GHSA-stale-2222"
reason = "gone" # KEEP must be reviewed manually
EOF
	mock_osv_probe "$(probe_json GHSA-keep)"
	mock_gh_for_cleanup_pr "https://github.com/test-org/test-repo/pull/81"

	run_check_script
	assert_success
	assert_output --partial 'Removed comment line 6: "# KEEP must be reviewed manually"'
	grep -qxF 'line 6: "# KEEP must be reviewed manually"' "$MOCK_GH_LOG"
}

@test "fail-closed: ##[ in an id or a comment never reaches the log (#1613)" {
	commit_and_keep <<'EOF'
[[IgnoredVulns]]
id = "GHSA-keep"

# ##[error]forged
[[IgnoredVulns]]
id = "X##[error]forged-id"
EOF
	mock_osv_probe "$(probe_json GHSA-keep)"
	mock_gh_for_cleanup_pr "https://github.com/test-org/test-repo/pull/82"

	run_check_script
	assert_success
	assert_output --partial 'Removed: "X#\u0023[error]forged-id"'
	assert_output --partial 'Kept comment line 4: "# #\u0023[error]forged"'
	refute_output --partial "##["
	! grep -qF "##[" "$MOCK_GH_LOG"
	! grep -qF "##[" "$GITHUB_STEP_SUMMARY"
}

@test "fail-closed: the PR body lists at most 50 stale ids (#1613)" {
	local id toml="${BATS_TEST_TMPDIR}/many.toml"
	{
		for id in $(seq -f 'GHSA-stale-%03g' 1 60); do
			printf '[[IgnoredVulns]]\nid = "%s"\n\n' "$id"
		done
		printf '[[IgnoredVulns]]\nid = "GHSA-keep"\n'
	} >"$toml"
	commit_and_keep <"$toml"
	mock_osv_probe "$(probe_json GHSA-keep)"
	mock_gh_for_cleanup_pr "https://github.com/test-org/test-repo/pull/83"

	run_check_script
	assert_success
	grep -qF -- '| [`GHSA-stale-050`](' "$MOCK_PR_CREATE_BODY"
	! grep -qF -- '`GHSA-stale-051`' "$MOCK_PR_CREATE_BODY"
	grep -qF -- "... and 10 more; the job log lists every one" "$MOCK_PR_CREATE_BODY"
	assert_output --partial "Stale: GHSA-stale-060"
	_committed_toml | grep -qx 'id = "GHSA-keep"'
	run bash -c "jq -r '.variables.input.fileChanges.additions[0].contents' '$MOCK_GH_GRAPHQL_PAYLOAD' | base64 -d | grep -c 'GHSA-stale'"
	assert_output "0"
}

@test "fail-closed: a dropped included file (token too long) removes nothing (#1613)" {
	# requirements.txt includes dependencies.lock with django; the scanner
	# cannot read that file and says so in a line no failure word matches,
	# while requests' finding keeps the exit status at 1.
	commit_and_keep <<'EOF'
[[IgnoredVulns]]
id = "CVE-2021-33203"
reason = "django is pinned in dependencies.lock"

[[IgnoredVulns]]
id = "GHSA-x84v-xcm2-53pg"
EOF
	mock_osv_probe "$(probe_json GHSA-x84v-xcm2-53pg)" 1 \
		'Scanning dir .
Starting filesystem walk for root: /repo
Scanned /repo/requirements.txt file and found 1 package
openAndExtractFromFile("/repo/dependencies.lock"): bufio.Scanner: token too long
End status: 3 dirs visited, 5 inodes visited, 2 Extract calls, 2.1ms elapsed, 2.1ms wall time'
	mock_gh_for_cleanup_pr

	run_check_script
	assert_failure 1
	assert_output --partial "${UNRECOGNISED}"
	assert_output --partial 'openAndExtractFromFile("/repo/dependencies.lock"): bufio.Scanner: token too long'
	assert_output --partial "report it so the list of known osv-scanner messages can be extended"
	unchanged_toml
	no_cleanup_commit
}

@test "fail-closed: every known healthy line is accepted (#1613)" {
	commit_and_keep <<'EOF'
[[IgnoredVulns]]
id = "GHSA-keep"

[[IgnoredVulns]]
id = "GHSA-stale-2222"
EOF
	mock_osv_probe "$(probe_json GHSA-keep)" 1 \
		'Scanning dir .
Starting filesystem walk for root: /home/runner/work/repo/repo
Status: new inodes: 1200, 950.3 inodes/s, new extract calls: 3, path: "pkg"

Scanned /repo/go.mod file and found 12 packages
Scanned /repo/sub/package-lock.json file and found 1 package
End status: 12 dirs visited, 340 inodes visited, 4 Extract calls, 1.2345ms elapsed, 1m2.5s wall time
Warning: enricher transitivedependency/pomxml may be risky when run on untrusted artifacts. Please ensure you trust the source code and artifacts.
The default Maven registry is being overwritten from https://repo.maven.apache.org/maven2 to https://maven.example.org/repo'
	mock_gh_for_cleanup_pr "https://github.com/test-org/test-repo/pull/84"

	run_check_script
	assert_success
	assert_output --partial "Removed: GHSA-stale-2222"
	_committed_toml | grep -qx 'id = "GHSA-keep"'
}

@test "fail-closed: an unknown stderr line removes nothing (#1613)" {
	commit_and_keep <<'EOF'
[[IgnoredVulns]]
id = "GHSA-stale-2222"
EOF
	mock_osv_probe '{"results":[]}' 0 'Scanning dir .
something nobody has seen before'
	mock_gh_for_cleanup_pr

	run_check_script
	assert_failure 1
	assert_output --partial "${UNRECOGNISED}: something nobody has seen before."
	unchanged_toml
	no_cleanup_commit
}

@test "fail-closed: a CONFIG_PATH with a command never reaches the log as one (#1613)" {
	setup_suppression_repo
	mock_gh_for_cleanup_pr
	export CONFIG_PATH=$'missing\n##[error]FORGED ::error::x'
	run_check_script
	assert_success
	assert_output --partial "No missing?#?[error]FORGED :?error:?x found. Nothing to check."
	refute_output --partial "##["
	refute_output --regexp '(^|'$'\n'')::'

	export CONFIG_PATH='missing\n##[error]FORGED'
	run_check_script
	assert_success
	assert_output --partial 'No missing\n#?[error]FORGED found.'
	refute_output --partial "##["
}

@test "fail-closed: replayed tool output sits between unpredictable stop-commands markers (#1613)" {
	commit_and_keep <<'EOF'
[[IgnoredVulns]]
id = "GHSA-stale-2222"
EOF
	# A resume line the scanner cannot know: the run must use its own token.
	mock_osv_probe '{"results":[]}' 0 'Scanning dir .
::vuln-suppressions-00000000000000000000000000000000::'
	mock_gh_for_cleanup_pr

	run_check_script
	assert_failure 1
	local -a lines=()
	local line
	while IFS= read -r line; do
		lines+=("$line")
	done <<<"$output"
	local index stop=-1 start_token="" probe_line=-1 forged=-1 resume=-1
	for index in "${!lines[@]}"; do
		case "${lines[$index]}" in
		::stop-commands::*)
			if [[ "$stop" -lt 0 ]]; then
				stop=$index
				start_token="${lines[$index]#::stop-commands::}"
			fi
			;;
		"Scanning dir .") [[ "$probe_line" -ge 0 ]] || probe_line=$index ;;
		"::vuln-suppressions-00000000000000000000000000000000::") forged=$index ;;
		esac
	done
	[[ "$start_token" =~ ^vuln-suppressions-[0-9a-f]{32}$ ]]
	[[ "$start_token" != "vuln-suppressions-00000000000000000000000000000000" ]]
	for index in "${!lines[@]}"; do
		[[ "${lines[$index]}" == "::${start_token}::" ]] && resume=$index
	done
	((stop < probe_line && probe_line < forged && forged < resume))
	# Every replay has its own token.
	local -a tokens=()
	for line in "${lines[@]}"; do
		[[ "$line" != ::stop-commands::* ]] || tokens+=("${line#::stop-commands::}")
	done
	[[ "${#tokens[@]}" -ge 2 ]]
	[[ "$(printf '%s\n' "${tokens[@]}" | sort -u | wc -l | tr -d ' ')" == "${#tokens[@]}" ]]
	unchanged_toml
}

@test "fail-closed: a package skipped for a short commit hash removes nothing (#1613)" {
	# django comes from a git source pinned to a short hash; the scanner never
	# looks it up, while requests keeps the exit status at 1.
	commit_and_keep <<'EOF'
[[IgnoredVulns]]
id = "CVE-2021-33203"
reason = "django pinned to a fork"

[[IgnoredVulns]]
id = "GHSA-x84v-xcm2-53pg"
EOF
	mock_osv_probe "$(probe_json GHSA-x84v-xcm2-53pg)" 1 \
		'Scanning dir .
Scanned /repo/poetry.lock file and found 2 packages
Skipping django: short commit hash "ad9fa56" cannot be queried; OSV API requires a full 40-character SHA.
Filtered 1 local/unscannable package/s from the scan.'
	mock_gh_for_cleanup_pr

	run_check_script
	assert_failure 1
	assert_output --partial "${UNRECOGNISED}"
	assert_output --partial "${UNRECOGNISED}: Skipping django: short commit hash"
	unchanged_toml
	no_cleanup_commit
}

@test "fail-closed: a forged govulncheck opener cannot swallow an error (#1613)" {
	commit_and_keep <<'EOF'
[[IgnoredVulns]]
id = "CVE-2021-33203"

[[IgnoredVulns]]
id = "GHSA-x84v-xcm2-53pg"
EOF
	mock_osv_probe "$(probe_json GHSA-x84v-xcm2-53pg)" 1 \
		"Scanning dir .
Scanned /repo/a file and found 1 package
Failed to run code analysis (govulncheck) on 'forged' because injected/requirements.txt file and found 1 package
openAndExtractFromFile(\"/repo/dependencies.lock\"): bufio.Scanner: token too long
(the Go toolchain is required)"
	mock_gh_for_cleanup_pr

	run_check_script
	assert_failure 1
	assert_output --partial "${UNRECOGNISED}: Failed to run code analysis"
	unchanged_toml
	no_cleanup_commit
}

@test "fail-closed: a path with a newline under the scan root stops before the scan (#1613)" {
	commit_and_keep <<'EOF'
[[IgnoredVulns]]
id = "GHSA-stale-2222"
EOF
	local name=$'a file and found 1 package\nFailed ##[error]forged'
	if ! mkdir -p "$MOCK_GIT_REPO/$name" 2>/dev/null; then
		skip "this filesystem cannot hold a newline in a name"
	fi
	mock_osv_probe '{"results":[]}'
	mock_gh_for_cleanup_pr

	run_check_script
	assert_failure 1
	assert_output --partial "a path under the scan root holds a control character"
	assert_output --partial "nothing is classified or removed"
	[[ ! -e "${BATS_TEST_TMPDIR}/osv-args" ]]
	commands_contained
	unchanged_toml
	no_cleanup_commit
}

@test "fail-closed: the probe runs without call analysis (#1613)" {
	commit_and_keep <<'EOF'
[[IgnoredVulns]]
id = "GHSA-keep"
EOF
	mock_osv_probe "$(probe_json GHSA-keep)"
	mock_gh_for_cleanup_pr

	run_check_script
	assert_success
	grep -q -- " --no-call-analysis=all " "${BATS_TEST_TMPDIR}/osv-args"
}

@test "fail-closed: gh output with a label name stays inside a stop-commands block (#1613)" {
	commit_and_keep <<'EOF'
[[IgnoredVulns]]
id = "GHSA-keep"

[[IgnoredVulns]]
id = "GHSA-stale-2222"
EOF
	mock_osv_probe "$(probe_json GHSA-keep)"
	mock_gh_for_cleanup_pr "https://github.com/test-org/test-repo/pull/85"
	export CLEANUP_PR_LABELS='##[error]FORGED'
	export MOCK_MISSING_LABELS='##[error]FORGED'

	run_check_script
	assert_success
	assert_output --partial "could not add label: '##[error]FORGED' not found"
	assert_output --partial "Could not add label '#?[error]FORGED'"
	commands_contained
}

@test "fail-closed: the filtered line alone does not stop the cleanup (#1613)" {
	commit_and_keep <<'EOF'
[[IgnoredVulns]]
id = "GHSA-keep"

[[IgnoredVulns]]
id = "GHSA-stale-2222"
EOF
	mock_osv_probe "$(probe_json GHSA-keep)" 1 'Scanning dir .
Scanned /repo/requirements.txt file and found 3 packages
Filtered 2 local/unscannable package/s from the scan.'
	mock_gh_for_cleanup_pr "https://github.com/test-org/test-repo/pull/86"

	run_check_script
	assert_success
	assert_output --partial "Removed: GHSA-stale-2222"
}

@test "fail-closed: a refused scan still flags expired and not-understood entries (#1613)" {
	commit_and_keep <<'EOF'
[[IgnoredVulns]]
id = "GHSA-old"
effectiveUntil = 2020-01-01

[[IgnoredVulns]]
id = "GHSA-stale-2222"

[[IgnoredVulns]]
id = "GHSA-odd"
note = "a key osv-scanner does not know"
EOF
	mock_osv_probe '{"results":[]}' 0 'Scanning dir .
failed resolution for /repo/requirements.txt: private package not found'
	mock_gh_for_cleanup_pr

	run_check_script
	assert_failure 1
	assert_output --partial "GHSA-old (until 2020-01-01)"
	assert_output --partial "Left alone, not understood: entry 3, id 'GHSA-odd'"
	assert_output --partial "${UNRECOGNISED}"
	grep -qF '| `GHSA-old` | 2020-01-01 |' "$GITHUB_STEP_SUMMARY"
	grep -qF "## Vulnerability suppressions left alone (not understood)" "$GITHUB_STEP_SUMMARY"
	unchanged_toml
	no_cleanup_commit
}

@test "fail-closed: the cleanup PR asks the reviewer to check what the scan cannot see (#1613)" {
	commit_and_keep <<'EOF'
[[IgnoredVulns]]
id = "GHSA-keep"

[[IgnoredVulns]]
id = "GHSA-stale-2222"
EOF
	mock_osv_probe "$(probe_json GHSA-keep)"
	mock_gh_for_cleanup_pr "https://github.com/test-org/test-repo/pull/87"

	run_check_script
	assert_success
	grep -qxF "## Before merging" "$MOCK_GH_LOG"
	grep -qF "osv-scanner does not see every way a dependency can be" "$MOCK_GH_LOG"
	grep -qF "check that the package behind each removed entry is really" "$MOCK_GH_LOG"
	grep -qF "reusable-workflows.md#vulnerability-suppression-check-osv-scanner" "$MOCK_GH_LOG"
}

@test "fail-closed: a git diff error stops the script instead of meaning changed (#1613)" {
	commit_and_keep <<'EOF'
[[IgnoredVulns]]
id = "GHSA-keep"

[[IgnoredVulns]]
id = "GHSA-stale-2222"
EOF
	mock_osv_probe "$(probe_json GHSA-keep)"
	mock_gh_for_cleanup_pr
	local real_git
	real_git=$(command -v git)
	cat >"${BATS_TEST_TMPDIR}/bin/git" <<EOF
#!/usr/bin/env bash
if [[ "\$1" == "diff" ]]; then
	echo "fatal: unable to read index" >&2
	exit 128
fi
exec '${real_git}' "\$@"
EOF
	chmod +x "${BATS_TEST_TMPDIR}/bin/git"

	run_check_script
	assert_failure 128
	assert_output --partial "git diff failed with exit code 128"
	no_cleanup_commit
}

# Give the --expired pass and the probe-reading pass different clocks, as if
# the clock moved between them: python3 on PATH sets CHECK_NOW per pass and
# runs the real interpreter.
two_clocks() {
	local first="$1" second="$2" real_python py_bin="${BATS_TEST_TMPDIR}/py-bin"
	real_python=$(command -v python3)
	mkdir -p "$py_bin"
	write_fake_python "${py_bin}/python3" "case \"\$*\" in
*classify-suppressions.py\\ --expired) export CHECK_NOW='${first}' ;;
*classify-suppressions.py) export CHECK_NOW='${second}' ;;
esac
exec '${real_python}' \"\$@\""
	export PATH="${py_bin}:$PATH"
}

@test "fail-closed: an entry that expires between the passes is reported (#1613)" {
	commit_and_keep <<'EOF'
[[IgnoredVulns]]
id = "GHSA-keep"

[[IgnoredVulns]]
id = "GHSA-x"
effectiveUntil = 2099-01-01
EOF
	export TZ=UTC
	mock_osv_probe "$(probe_json GHSA-keep)"
	mock_gh_for_cleanup_pr
	two_clocks 2098-12-31T23:59:59Z 2099-01-01T00:00:01Z

	run_check_script
	assert_failure 1
	assert_output --partial "GHSA-x (until 2099-01-01)"
	refute_output --partial "All suppressions are active"
	grep -qF '| `GHSA-x` | 2099-01-01 |' "$GITHUB_STEP_SUMMARY"
	unchanged_toml
	no_cleanup_commit
}

@test "fail-closed: an entry expired before a fall-back is not removed after it (#1613)" {
	commit_and_keep <<'EOF'
[[IgnoredVulns]]
id = "GHSA-keep"

[[IgnoredVulns]]
id = "GHSA-dst"
effectiveUntil = 2099-11-01T01:30:00
EOF
	export TZ=America/New_York
	mock_osv_probe "$(probe_json GHSA-keep)"
	mock_gh_for_cleanup_pr
	# 01:45 EDT, then 01:15 EST: the clock moved back an hour between passes.
	two_clocks 2099-11-01T05:45:00Z 2099-11-01T06:15:00Z

	run_check_script
	assert_failure 1
	assert_output --partial "GHSA-dst (until 2099-11-01T01:30:00)"
	refute_output --partial "Removed: GHSA-dst"
	unchanged_toml
	no_cleanup_commit
}

# A failed gh command alone would look like the expected expired verdict.
run_report() {
	export CLEANUP_MODE=report
	mock_command_record gh "unexpected gh call" 99
	mock_osv_probe "$(probe_json)"
	run_check_script
	[ ! -s "$BATS_TEST_TMPDIR/mock_calls_gh" ]
	unchanged_toml
}

@test "vuln-suppressions: report warns on stale without GH_TOKEN or writes" {
	commit_and_keep <<'EOF'
[[IgnoredVulns]]
id = "GHSA-stale-2222"
EOF
	export GH_TOKEN=""
	run_report
	assert_success
	assert_output --partial "::warning::"
	assert_output --partial "[WARN] Stale: GHSA-stale-2222"
	grep -qF '`GHSA-stale-2222`' "$GITHUB_STEP_SUMMARY"
}

@test "vuln-suppressions: report fails expired without GH_TOKEN or writes" {
	commit_and_keep <<'EOF'
[[IgnoredVulns]]
id = "GHSA-expired-3333"
ignoreUntil = 2020-01-01
EOF
	export GH_TOKEN=""
	run_report
	assert_failure 1
	assert_output --partial "Expired suppression(s) require manual review"
	refute_output --partial "::warning::"
	grep -qF '`GHSA-expired-3333`' "$GITHUB_STEP_SUMMARY"
}

@test "vuln-suppressions: mixed report fails and shows both lists even with a token" {
	commit_and_keep <<'EOF'
[[IgnoredVulns]]
id = "GHSA-expired-3333"
ignoreUntil = 2020-01-01

[[IgnoredVulns]]
id = "GHSA-stale-2222"
EOF
	run_report
	assert_failure 1
	assert_output --partial "::warning::"
	grep -qF '`GHSA-expired-3333`' "$GITHUB_STEP_SUMMARY"
	grep -qF '`GHSA-stale-2222`' "$GITHUB_STEP_SUMMARY"
}

@test "vuln-suppressions: report bounds and escapes the stale list" {
	{
		printf '[[IgnoredVulns]]\nid = "A`|##[error]::warning::%%0A"\n'
		printf '[[IgnoredVulns]]\nid = "B%0800d"\n' 0
		for i in {1..50}; do
			printf '[[IgnoredVulns]]\nid = "C-%02d"\n' "$i"
		done
	} >"$BATS_TEST_TMPDIR/many.toml"
	commit_and_keep <"$BATS_TEST_TMPDIR/many.toml"
	run_report
	assert_success
	assert_output --partial "[WARN] Stale: C-50"
	run cat "$GITHUB_STEP_SUMMARY"
	assert_output --partial '\u0060'
	assert_output --partial 'more characters'
	assert_output --partial 'and 2 more'
	refute_output --partial '##['
	refute_output --partial '::'
	refute_output --partial '%0A'
	refute_output --partial 'C-50'
}

@test "vuln-suppressions: unknown and empty CLEANUP_MODE fail before scanning" {
	commit_and_keep <<'EOF'
[[IgnoredVulns]]
id = "GHSA-stale-2222"
EOF
	mock_command_record gh "unexpected gh call" 99
	mock_osv_probe "$(probe_json)"
	for mode in "" invalid; do
		export CLEANUP_MODE="$mode"
		run_check_script
		assert_failure 1
		assert_output --partial "CLEANUP_MODE"
		[ ! -s "$BATS_TEST_TMPDIR/osv-args" ]
		[ ! -s "$BATS_TEST_TMPDIR/mock_calls_gh" ]
		unchanged_toml
	done
}

@test "vuln-suppressions: unset and explicit pull-request mode still require GH_TOKEN" {
	commit_and_keep <<'EOF'
[[IgnoredVulns]]
id = "GHSA-stale-2222"
EOF
	export GH_TOKEN=""
	unset CLEANUP_MODE
	run_check_script
	assert_failure 1
	assert_output --partial "GH_TOKEN is required"
	export CLEANUP_MODE=pull-request
	run_check_script
	assert_failure 1
	assert_output --partial "GH_TOKEN is required"
}

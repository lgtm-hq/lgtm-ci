#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Tests for scripts/ci/security/run-lintro-audit.sh and fail-audit.sh

load "../../../helpers/common"
load "../../../helpers/fake_python"

setup() {
	setup_temp_dir
	export GITHUB_OUTPUT="${BATS_TEST_TMPDIR}/github-output"
	touch "$GITHUB_OUTPUT"
}

teardown() {
	teardown_temp_dir
}

@test "fail-audit: exits with error annotation" {
	run bash "${PROJECT_ROOT}/scripts/ci/security/fail-audit.sh"
	assert_failure
	assert_output --partial "::error::Security audit found vulnerabilities or failed"
}

@test "run-lintro-audit: requires LINTRO_IMAGE" {
	run bash "${PROJECT_ROOT}/scripts/ci/security/run-lintro-audit.sh"
	assert_failure
	assert_output --partial "LINTRO_IMAGE is required"
}

@test "run-lintro-audit: writes comment file when scan results exist" {
	local workspace="${BATS_TEST_TMPDIR}/workspace"
	local mock_bin="${BATS_TEST_TMPDIR}/bin"
	mkdir -p "$workspace" "$mock_bin"

	cat >"${mock_bin}/docker" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
if [[ "${1:-}" == "pull" ]]; then
	printf 'mock pull %s\n' "${2:-}"
	exit 0
fi
if [[ "${1:-}" == "image" ]]; then
	echo "1.2.3"
	exit 0
fi
if [[ "${1:-}" == "run" ]]; then
	grep -Fxq "Lintro 1.2.3 · workflow default · $LINTRO_IMAGE" "$GITHUB_STEP_SUMMARY" || exit 1
	workspace=""
	for ((i = 1; i <= $#; i++)); do
		if [[ "${!i}" == "-v" ]] && [[ $((i + 1)) -le $# ]]; then
			next=$((i + 1))
			mount="${!next}"
			workspace="${mount%%:/code}"
		fi
	done
	if [[ -z "$workspace" ]]; then
		echo "mock docker: missing workspace mount" >&2
		exit 1
	fi
	cat >"${workspace}/osv-results.json" <<'JSON'
{
  "results": [
    {
      "tool": "osv_scanner",
      "issues_count": 0,
      "success": true
    }
  ]
}
JSON
	printf 'mock scan\n' >"${workspace}/osv-output.txt"
	exit 0
fi
echo "unexpected docker invocation: $*" >&2
exit 1
EOF
	chmod +x "${mock_bin}/docker"

	export GITHUB_STEP_SUMMARY="$BATS_TEST_TMPDIR/summary"
	export LINTRO_IMAGE="ghcr.io/lgtm-hq/py-lintro@sha256:$(printf '%064d' 1)"
	run env \
		PATH="${mock_bin}:${PATH}" \
		LINTRO_DEFAULT_IMAGE="$LINTRO_IMAGE" \
		GITHUB_OUTPUT="$GITHUB_OUTPUT" \
		WORKSPACE="$workspace" \
		COMMENT_FILE="security-audit-comment.txt" \
		OSV_RESULTS="osv-results.json" \
		OSV_OUTPUT="osv-output.txt" \
		MAP_HOST_USER=false \
		bash "${PROJECT_ROOT}/scripts/ci/security/run-lintro-audit.sh"

	assert_success
	assert_file_exists "${workspace}/security-audit-comment.txt"
	assert_file_contains "${workspace}/security-audit-comment.txt" "Security Audit Report"
	assert_equal "$(cat "$GITHUB_STEP_SUMMARY")" "Lintro 1.2.3 · workflow default · $LINTRO_IMAGE"
	assert_file_contains_literal "$GITHUB_OUTPUT" "lintro-version=1.2.3"
	assert_file_contains_literal "$GITHUB_OUTPUT" "lintro-source=workflow default"
	run cat "${workspace}/security-audit-comment.txt"
	refute_output --partial "workflow default"
	refute_output --partial "$LINTRO_IMAGE"
	assert_file_contains "$GITHUB_OUTPUT" "status=passed"
	assert_file_contains "$GITHUB_OUTPUT" "has-vulns=0"
}

# Install a docker mock whose `run` writes the given lintro JSON into the
# mounted workspace and exits with the given scan status.
# Usage: install_docker_mock <mock-bin-dir> <json-fixture> <scan-exit-code>
install_docker_mock() {
	local mock_bin="$1"
	local fixture="$2"
	local scan_exit="$3"
	mkdir -p "$mock_bin"
	cat >"${mock_bin}/docker" <<EOF
#!/usr/bin/env bash
set -euo pipefail
if [[ "\${1:-}" == "pull" ]]; then
	exit 0
fi
workspace=""
for ((i = 1; i <= \$#; i++)); do
	if [[ "\${!i}" == "-v" ]]; then
		next=\$((i + 1))
		mount="\${!next}"
		workspace="\${mount%%:/code}"
	fi
done
cp "${fixture}" "\${workspace}/osv-results.json"
printf 'mock scan\n' >"\${workspace}/osv-output.txt"
exit ${scan_exit}
EOF
	chmod +x "${mock_bin}/docker"
}

@test "run-lintro-audit: FORMAT FAILED when probe metadata is missing but TOML has dated entries" {
	local workspace="${BATS_TEST_TMPDIR}/workspace"
	local mock_bin="${BATS_TEST_TMPDIR}/bin"
	mkdir -p "$workspace"
	install_fixture "security/osv-scanner-active-stale-expired.toml" "${workspace}/.osv-scanner.toml"
	install_docker_mock "$mock_bin" "${FIXTURES_DIR}/security/osv-results-no-suppressions-meta.json" 0

	# cwd is the audited directory, as the reusable's working-directory sets it.
	run bash -c "cd '${workspace}' && PATH='${mock_bin}:${PATH}' \
		LINTRO_IMAGE='ghcr.io/lgtm-hq/py-lintro@sha256:deadbeef' \
		GITHUB_OUTPUT='${GITHUB_OUTPUT}' WORKSPACE='${workspace}' MAP_HOST_USER=false \
		bash '${PROJECT_ROOT}/scripts/ci/security/run-lintro-audit.sh'"

	assert_failure
	assert_output --partial "Suppression status unavailable"
	assert_file_contains "${workspace}/security-audit-comment.txt" "FORMAT FAILED"
	assert_file_contains "$GITHUB_OUTPUT" "format-failed=1"
	assert_file_contains "$GITHUB_OUTPUT" "status=failed"
}

@test "run-lintro-audit: scanner error keeps its diagnostic when TOML has dated entries" {
	local workspace="${BATS_TEST_TMPDIR}/workspace"
	local mock_bin="${BATS_TEST_TMPDIR}/bin"
	mkdir -p "$workspace"
	install_fixture "security/osv-scanner-active-stale-expired.toml" "${workspace}/.osv-scanner.toml"
	cat >"${BATS_TEST_TMPDIR}/scan-error.json" <<'JSON'
{
  "results": [
    {
      "tool": "osv_scanner",
      "issues_count": 0,
      "success": false,
      "output": "OSV-Scanner timed out after 300s"
    }
  ]
}
JSON
	install_docker_mock "$mock_bin" "${BATS_TEST_TMPDIR}/scan-error.json" 1

	run bash -c "cd '${workspace}' && PATH='${mock_bin}:${PATH}' \
		LINTRO_IMAGE='ghcr.io/lgtm-hq/py-lintro@sha256:deadbeef' \
		GITHUB_OUTPUT='${GITHUB_OUTPUT}' WORKSPACE='${workspace}' MAP_HOST_USER=false \
		bash '${PROJECT_ROOT}/scripts/ci/security/run-lintro-audit.sh'"

	assert_failure
	assert_file_contains "${workspace}/security-audit-comment.txt" "AUDIT FAILED"
	assert_file_contains "${workspace}/security-audit-comment.txt" "OSV-Scanner timed out after 300s"
	assert_file_contains "${workspace}/security-audit-comment.txt" "the scan failed"
	assert_file_contains "$GITHUB_OUTPUT" "format-failed=0"
}

@test "run-lintro-audit: writes github outputs when docker pull fails" {
	local mock_bin="${BATS_TEST_TMPDIR}/bin"
	mkdir -p "$mock_bin"

	cat >"${mock_bin}/docker" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
if [[ "${1:-}" == "pull" ]]; then
	echo "mock pull failed" >&2
	exit 1
fi
echo "unexpected docker invocation: $*" >&2
exit 1
EOF
	printf '#!/bin/sh\nexit 0\n' >"${mock_bin}/sleep"
	chmod +x "${mock_bin}/docker" "${mock_bin}/sleep"

	run env \
		PATH="${mock_bin}:${PATH}" \
		LINTRO_IMAGE="ghcr.io/lgtm-hq/py-lintro@sha256:deadbeef" \
		GITHUB_OUTPUT="$GITHUB_OUTPUT" \
		WORKSPACE="${BATS_TEST_TMPDIR}/workspace" \
		MAP_HOST_USER=false \
		bash "${PROJECT_ROOT}/scripts/ci/security/run-lintro-audit.sh"

	assert_failure
	assert_file_contains "$GITHUB_OUTPUT" "audit-failed=1"
	assert_file_contains "$GITHUB_OUTPUT" "exit-code=1"
	assert_file_contains "$GITHUB_OUTPUT" "status=failed"
	assert_file_contains "$GITHUB_OUTPUT" "has-vulns=0"
}

@test "run-lintro-audit: Python older than 3.11 stops before the pull with exit 69 (#1591)" {
	local workspace="${BATS_TEST_TMPDIR}/workspace"
	local mock_bin="${BATS_TEST_TMPDIR}/bin"
	mkdir -p "$workspace" "$mock_bin"
	cat >"${mock_bin}/docker" <<EOF
#!/usr/bin/env bash
echo "docker \$*" >>'${BATS_TEST_TMPDIR}/docker-calls'
exit 1
EOF
	chmod +x "${mock_bin}/docker"
	write_fake_python "${mock_bin}/python3" 'echo "python ran"' 3.10.12

	run env \
		PATH="${mock_bin}:${PATH}" \
		LINTRO_IMAGE="ghcr.io/lgtm-hq/py-lintro@sha256:deadbeef" \
		GITHUB_OUTPUT="$GITHUB_OUTPUT" \
		WORKSPACE="$workspace" \
		MAP_HOST_USER=false \
		bash "${PROJECT_ROOT}/scripts/ci/security/run-lintro-audit.sh"

	assert_failure 69
	assert_output --partial "::error::Python 3.10.12 at ${mock_bin}/python3 is too old"
	refute_output --partial "python ran"
	[[ ! -e "${BATS_TEST_TMPDIR}/docker-calls" ]]
	assert_file_contains "$GITHUB_OUTPUT" "audit-failed=1"
	assert_file_contains "$GITHUB_OUTPUT" "exit-code=69"
	assert_file_contains "$GITHUB_OUTPUT" "status=failed"
}

@test "run-lintro-audit: PYTHON from the environment is ignored; python3 on PATH runs (#1591)" {
	local workspace="${BATS_TEST_TMPDIR}/workspace"
	local mock_bin="${BATS_TEST_TMPDIR}/bin"
	mkdir -p "$workspace"
	printf '%s\n' '{"results": [{"tool": "osv_scanner", "issues_count": 0, "success": true}]}' \
		>"${BATS_TEST_TMPDIR}/clean.json"
	install_docker_mock "$mock_bin" "${BATS_TEST_TMPDIR}/clean.json" 0
	write_fake_python "${BATS_TEST_TMPDIR}/old-python" 'echo "PYTHON ran"' 3.10.12

	run env \
		PATH="${mock_bin}:${PATH}" \
		PYTHON="${BATS_TEST_TMPDIR}/old-python" \
		LINTRO_IMAGE="ghcr.io/lgtm-hq/py-lintro@sha256:deadbeef" \
		GITHUB_OUTPUT="$GITHUB_OUTPUT" \
		WORKSPACE="$workspace" \
		MAP_HOST_USER=false \
		bash "${PROJECT_ROOT}/scripts/ci/security/run-lintro-audit.sh"

	assert_success
	refute_output --partial "PYTHON ran"
	assert_file_contains "${workspace}/security-audit-comment.txt" "PASSED"
	assert_file_contains "$GITHUB_OUTPUT" "status=passed"
}

@test "run-lintro-audit: a failure before the normal end still writes failed step outputs (#1591)" {
	local workspace="${BATS_TEST_TMPDIR}/workspace"
	local mock_bin="${BATS_TEST_TMPDIR}/bin"
	mkdir -p "$workspace"
	printf '%s\n' '{"results": [{"tool": "osv_scanner", "issues_count": 0, "success": true}]}' \
		>"${BATS_TEST_TMPDIR}/clean.json"
	install_docker_mock "$mock_bin" "${BATS_TEST_TMPDIR}/clean.json" 0

	# The comment file's directory does not exist, so writing it fails.
	run env \
		PATH="${mock_bin}:${PATH}" \
		LINTRO_IMAGE="ghcr.io/lgtm-hq/py-lintro@sha256:deadbeef" \
		GITHUB_OUTPUT="$GITHUB_OUTPUT" \
		WORKSPACE="$workspace" \
		COMMENT_FILE="missing/comment.txt" \
		MAP_HOST_USER=false \
		bash "${PROJECT_ROOT}/scripts/ci/security/run-lintro-audit.sh"
	assert_failure
	assert_file_contains "$GITHUB_OUTPUT" "audit-failed=1"
	assert_file_contains "$GITHUB_OUTPUT" "status=failed"

	# A missing required setting does too.
	: >"$GITHUB_OUTPUT"
	run env -u LINTRO_IMAGE \
		PATH="${mock_bin}:${PATH}" \
		GITHUB_OUTPUT="$GITHUB_OUTPUT" \
		WORKSPACE="$workspace" \
		bash "${PROJECT_ROOT}/scripts/ci/security/run-lintro-audit.sh"
	assert_failure
	assert_output --partial "LINTRO_IMAGE is required"
	assert_file_contains "$GITHUB_OUTPUT" "audit-failed=1"
	assert_file_contains "$GITHUB_OUTPUT" "status=failed"
}

@test "run-lintro-audit: an unreadable issues_count is never PASSED (#1676)" {
	local workspace="${BATS_TEST_TMPDIR}/workspace"
	local mock_bin="${BATS_TEST_TMPDIR}/bin"
	mkdir -p "$workspace"
	printf '%s\n' '{"results": [{"tool": "osv_scanner", "issues_count": -2, "success": true}]}' \
		>"${BATS_TEST_TMPDIR}/unreadable.json"
	install_docker_mock "$mock_bin" "${BATS_TEST_TMPDIR}/unreadable.json" 0

	run bash -c "cd '${workspace}' && PATH='${mock_bin}:${PATH}' \
		LINTRO_IMAGE='ghcr.io/lgtm-hq/py-lintro@sha256:deadbeef' \
		GITHUB_OUTPUT='${GITHUB_OUTPUT}' WORKSPACE='${workspace}' MAP_HOST_USER=false \
		bash '${PROJECT_ROOT}/scripts/ci/security/run-lintro-audit.sh'"

	assert_failure
	assert_file_contains "${workspace}/security-audit-comment.txt" "AUDIT FAILED"
	assert_file_contains "${workspace}/security-audit-comment.txt" "value is not a number"
	run grep -c -e "PASSED" -e "No security vulnerabilities found" "${workspace}/security-audit-comment.txt"
	assert_output "0"
}

@test "run-lintro-audit: an unreadable issues_count with issues reports vulnerabilities (#1676)" {
	local workspace="${BATS_TEST_TMPDIR}/workspace"
	local mock_bin="${BATS_TEST_TMPDIR}/bin"
	mkdir -p "$workspace"
	printf '%s\n' '{"results": [{"tool": "osv_scanner", "issues_count": "x", "success": true,
		"issues": [{"message": "GHSA-a in y", "file": "Cargo.lock"}]}]}' \
		>"${BATS_TEST_TMPDIR}/unreadable.json"
	install_docker_mock "$mock_bin" "${BATS_TEST_TMPDIR}/unreadable.json" 1

	run bash -c "cd '${workspace}' && PATH='${mock_bin}:${PATH}' \
		LINTRO_IMAGE='ghcr.io/lgtm-hq/py-lintro@sha256:deadbeef' \
		GITHUB_OUTPUT='${GITHUB_OUTPUT}' WORKSPACE='${workspace}' MAP_HOST_USER=false \
		bash '${PROJECT_ROOT}/scripts/ci/security/run-lintro-audit.sh'"

	assert_failure
	assert_file_contains "${workspace}/security-audit-comment.txt" "VULNERABILITIES FOUND"
	assert_file_contains "${workspace}/security-audit-comment.txt" "GHSA-a in y"
}

@test "run-lintro-audit: a zero or missing issues_count beside listed issues is never PASSED (#1676)" {
	local workspace="${BATS_TEST_TMPDIR}/workspace" mock_bin="${BATS_TEST_TMPDIR}/bin" count
	mkdir -p "$workspace"
	for count in '"issues_count": 0,' ''; do
		printf '{"results": [{"tool": "osv_scanner", %s "success": true, "issues": [{"message": "GHSA-a in y", "file": "uv.lock"}]}]}\n' \
			"$count" >"${BATS_TEST_TMPDIR}/listed.json"
		install_docker_mock "$mock_bin" "${BATS_TEST_TMPDIR}/listed.json" 0
		run bash -c "cd '${workspace}' && PATH='${mock_bin}:${PATH}' \
			LINTRO_IMAGE='ghcr.io/lgtm-hq/py-lintro@sha256:deadbeef' \
			GITHUB_OUTPUT='${GITHUB_OUTPUT}' WORKSPACE='${workspace}' MAP_HOST_USER=false \
			bash '${PROJECT_ROOT}/scripts/ci/security/run-lintro-audit.sh'"
		assert_failure
		assert_file_contains "${workspace}/security-audit-comment.txt" "VULNERABILITIES FOUND"
		assert_file_contains "${workspace}/security-audit-comment.txt" "GHSA-a in y"
		run grep -c -e "PASSED" -e "No security vulnerabilities found" "${workspace}/security-audit-comment.txt"
		assert_output "0"
		# The saved results.v1 document carries the same verdict and count.
		local doc
		doc="$(find "$workspace" -name results.json -print -quit)"
		[[ -n "$doc" ]]
		run jq -r '"\(.status) \(.counts.failed) \(.counts.total)"' "$doc"
		assert_output "failed 1 1"
	done
}

@test "run-lintro-audit: an issues value that is not a list is never PASSED (#1692)" {
	local workspace="${BATS_TEST_TMPDIR}/workspace" mock_bin="${BATS_TEST_TMPDIR}/bin" issues
	mkdir -p "$workspace"
	for issues in '"oops"' '{}' 'null' '3'; do
		printf '{"results": [{"tool": "osv_scanner", "issues_count": 0, "success": true, "issues": %s}]}\n' \
			"$issues" >"${BATS_TEST_TMPDIR}/unlisted.json"
		install_docker_mock "$mock_bin" "${BATS_TEST_TMPDIR}/unlisted.json" 0
		run bash -c "cd '${workspace}' && PATH='${mock_bin}:${PATH}' \
			LINTRO_IMAGE='ghcr.io/lgtm-hq/py-lintro@sha256:deadbeef' \
			GITHUB_OUTPUT='${GITHUB_OUTPUT}' WORKSPACE='${workspace}' MAP_HOST_USER=false \
			bash '${PROJECT_ROOT}/scripts/ci/security/run-lintro-audit.sh'"
		assert_failure
		assert_output --partial "is not a list"
		assert_file_contains "${workspace}/security-audit-comment.txt" "AUDIT FAILED"
		assert_file_contains_literal "${workspace}/security-audit-comment.txt" \
			"⚠️ The report's \`issues\` value is not a list; see the job log."
		run grep -c -e "PASSED" -e "No security vulnerabilities found" "${workspace}/security-audit-comment.txt"
		assert_output "0"
		local doc
		doc="$(find "$workspace" -name results.json -print -quit)"
		run jq -r .status "$doc"
		assert_output "error"
	done
}

# Run the audit on a clean scan with FORMAT_SCRIPT replaced by a Python script
# that copies formatter.stderr to stderr byte for byte (so a missing final
# line feed stays missing), prints a comment body and exits $1.
# Usage: run_with_formatter_stderr <exit-status>  (formatter.stderr written first)
run_with_formatter_stderr() {
	local workspace="${BATS_TEST_TMPDIR}/workspace" mock_bin="${BATS_TEST_TMPDIR}/bin"
	mkdir -p "$workspace"
	printf '%s\n' '{"results": [{"tool": "osv_scanner", "issues_count": 0, "success": true}]}' \
		>"${BATS_TEST_TMPDIR}/clean.json"
	install_docker_mock "$mock_bin" "${BATS_TEST_TMPDIR}/clean.json" 0
	printf '%s\n' \
		'import sys' \
		"with open('${BATS_TEST_TMPDIR}/formatter.stderr', 'rb') as f:" \
		'    sys.stderr.buffer.write(f.read())' \
		'sys.stderr.flush()' \
		"print('FORMATTED BODY')" \
		"sys.exit($1)" >"${BATS_TEST_TMPDIR}/formatter.py"
	run env \
		PATH="${mock_bin}:${PATH}" \
		LINTRO_IMAGE="ghcr.io/lgtm-hq/py-lintro@sha256:deadbeef" \
		GITHUB_OUTPUT="$GITHUB_OUTPUT" \
		WORKSPACE="$workspace" \
		FORMAT_SCRIPT="${BATS_TEST_TMPDIR}/formatter.py" \
		MAP_HOST_USER=false \
		bash "${PROJECT_ROOT}/scripts/ci/security/run-lintro-audit.sh"
}

# Write hostile formatter stderr: workflow commands, a forged resume line and
# a last line with no final line feed. $1, when given, is a first line.
write_hostile_formatter_stderr() {
	{
		[[ -z "${1:-}" ]] || printf '%s\n' "$1"
		printf '%s\n' \
			'::error::INJECTED from .osv-scanner.toml' \
			'::add-mask::INJECTED' \
			'::set-output name=INJECTED::x' \
			'::security-audit-format-00000000000000000000000000000000::'
		printf '%s' '::warning::INJECTED without a final line feed'
	} >"${BATS_TEST_TMPDIR}/formatter.stderr"
}

# Fail unless every line holding INJECTED sits between
# ::stop-commands::<token> and ::<token>::, each token is random and every
# block is closed on a line of its own.
assert_injected_lines_guarded() {
	printf '%s\n' "$output" >"${BATS_TEST_TMPDIR}/out.log"
	grep -qF "INJECTED" "${BATS_TEST_TMPDIR}/out.log"
	run awk '
		/^::stop-commands::/ {
			token = substr($0, 18); inside = 1
			if (token !~ /^security-audit-format-[0-9a-f]+$/ || length(token) != 54 ||
				token ~ /-0+$/) { print "token: " token; bad = 1 }
			next
		}
		inside && $0 == "::" token "::" { inside = 0; next }
		/INJECTED/ && !inside { print "outside: " $0; bad = 1 }
		END { if (inside) { print "unclosed"; bad = 1 }; exit bad }
	' "${BATS_TEST_TMPDIR}/out.log"
	assert_success
}

@test "run-lintro-audit: a failing formatter's stderr stays inside a stop-commands block (#1820)" {
	write_hostile_formatter_stderr
	run_with_formatter_stderr 1

	assert_failure 1
	assert_injected_lines_guarded
	assert_file_contains "${BATS_TEST_TMPDIR}/workspace/security-audit-comment.txt" "FORMAT FAILED"
	assert_file_contains "$GITHUB_OUTPUT" "format-failed=1"
	assert_file_contains "$GITHUB_OUTPUT" "exit-code=1"
}

@test "run-lintro-audit: a succeeding formatter's warnings reach the log, guarded (#1820)" {
	write_hostile_formatter_stderr "Warning: cannot decide expiry INJECTED"
	run_with_formatter_stderr 0

	assert_success
	assert_line "Warning: cannot decide expiry INJECTED"
	assert_injected_lines_guarded
	assert_file_contains "${BATS_TEST_TMPDIR}/workspace/security-audit-comment.txt" "FORMATTED BODY"
	assert_file_contains "$GITHUB_OUTPUT" "format-failed=0"
	assert_file_contains "$GITHUB_OUTPUT" "status=passed"
}

@test "run-lintro-audit: a formatter with no stderr adds no stop-commands block (#1820)" {
	: >"${BATS_TEST_TMPDIR}/formatter.stderr"
	run_with_formatter_stderr 0

	assert_success
	refute_output --partial "::stop-commands::"
	assert_file_contains "${BATS_TEST_TMPDIR}/workspace/security-audit-comment.txt" "FORMATTED BODY"
}

#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Tests for scripts/ci/site/build-docs-site.sh: the frozen install,
#          build and agent-artifact verification of apps/site run in order,
#          in the site directory, and stop at the first failure.

load "../../../helpers/common"
load "../../../helpers/mocks"

SCRIPT="${PROJECT_ROOT}/scripts/ci/site/build-docs-site.sh"

setup() {
	setup_temp_dir
	save_path
	export WORK_DIR="${BATS_TEST_TMPDIR}/work"
	mkdir -p "$WORK_DIR/apps/site"
	printf '{}\n' >"$WORK_DIR/apps/site/package.json"
	cd "$WORK_DIR"
	unset SITE_DIR
	export CALLS="${BATS_TEST_TMPDIR}/bun_calls"
	: >"$CALLS"
	mkdir -p "${BATS_TEST_TMPDIR}/bin"
	export PATH="${BATS_TEST_TMPDIR}/bin:$PATH"
}

teardown() {
	restore_path
	teardown_temp_dir
}

# bun mock: records "<cwd>|<args>" and fails when its args match FAIL_ON.
_mock_bun() {
	cat >"${BATS_TEST_TMPDIR}/bin/bun" <<'EOF'
#!/usr/bin/env bash
printf '%s|%s\n' "$(basename "$PWD")" "$*" >>"$CALLS"
if [[ -n "${FAIL_ON:-}" && "$*" == "$FAIL_ON" ]]; then
	exit 3
fi
EOF
	chmod +x "${BATS_TEST_TMPDIR}/bin/bun"
}

@test "build-docs-site: installs frozen, builds and verifies in apps/site" {
	_mock_bun
	run bash "$SCRIPT"
	assert_success
	assert_equal "$(cat "$CALLS")" "site|install --frozen-lockfile
site|run build
site|run verify"
	assert_output --partial "Site built in apps/site/dist"
}

@test "build-docs-site: SITE_DIR selects another site directory" {
	_mock_bun
	mkdir -p other/docs-site
	printf '{}\n' >other/docs-site/package.json
	run env SITE_DIR=other/docs-site bash "$SCRIPT"
	assert_success
	assert_equal "$(head -n 1 "$CALLS")" "docs-site|install --frozen-lockfile"
}

@test "build-docs-site: a failed build stops before verification" {
	_mock_bun
	run env FAIL_ON="run build" bash "$SCRIPT"
	assert_failure 3
	assert_equal "$(cat "$CALLS")" "site|install --frozen-lockfile
site|run build"
}

@test "build-docs-site: a missing package.json fails without running bun" {
	_mock_bun
	run env SITE_DIR=nowhere bash "$SCRIPT"
	assert_failure 1
	assert_output --partial "No site at nowhere: package.json is missing"
	assert_equal "$(cat "$CALLS")" ""
}

@test "build-docs-site: missing bun fails with a setup hint" {
	run env PATH="/usr/bin:/bin" bash "$SCRIPT"
	assert_failure 1
	assert_output --partial "bun is not on PATH"
}

#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Tests for scripts/ci/actions/setup-python.sh STEP=deps (#1021):
#          every install goes through `uv sync --frozen` so a cold cache never
#          re-resolves the lockfile and fetches git sources of groups the job
#          does not install.

load "../../../helpers/common"
load "../../../helpers/mocks"

SCRIPT="${PROJECT_ROOT}/scripts/ci/actions/setup-python.sh"

setup() {
	setup_temp_dir
	save_path
	export WORK_DIR="${BATS_TEST_TMPDIR}/work"
	mkdir -p "$WORK_DIR"
	unset EXTRAS UV_LINK_MODE
	mock_command_record uv
}

teardown() {
	restore_path
	teardown_temp_dir
}

_uv_calls() {
	cat "${BATS_TEST_TMPDIR}/mock_calls_uv"
}

_run_deps() {
	run bash -c "cd '$WORK_DIR' && STEP=deps bash '$SCRIPT'"
}

@test "setup-python deps: lockfile present installs with uv sync --frozen" {
	touch "$WORK_DIR/pyproject.toml" "$WORK_DIR/uv.lock"

	_run_deps
	assert_success
	assert_output --partial "uv sync --frozen"
	run _uv_calls
	assert_line --index 0 "sync --frozen"
	refute_line "lock"
}

@test "setup-python deps: extras compose as --frozen --extra <name> per extra" {
	touch "$WORK_DIR/pyproject.toml" "$WORK_DIR/uv.lock"
	export EXTRAS="dev, full,,"

	_run_deps
	assert_success
	run _uv_calls
	assert_line --index 0 "sync --frozen --extra dev --extra full"
}

@test "setup-python deps: workspace member finds the root uv.lock and stays frozen" {
	# uv workspaces keep one uv.lock at the root; working-directory may be
	# a member package below it. No `uv lock`, no false warning.
	mkdir -p "$WORK_DIR/packages/member"
	touch "$WORK_DIR/uv.lock" "$WORK_DIR/pyproject.toml" "$WORK_DIR/packages/member/pyproject.toml"

	run bash -c "cd '$WORK_DIR/packages/member' && STEP=deps bash '$SCRIPT'"
	assert_success
	refute_output --partial "::warning title=uv.lock missing::"
	run _uv_calls
	assert_output "sync --frozen"
}

@test "setup-python deps: missing uv.lock resolves once then installs frozen" {
	touch "$WORK_DIR/pyproject.toml"

	_run_deps
	assert_success
	assert_output --partial "::warning title=uv.lock missing::"
	run _uv_calls
	assert_line --index 0 "lock"
	assert_line --index 1 "sync --frozen"
}

@test "setup-python deps: requirements.txt path uses uv pip install" {
	touch "$WORK_DIR/requirements.txt"

	_run_deps
	assert_success
	assert_output --partial "Installing from requirements.txt"
	run _uv_calls
	assert_line --index 0 "pip install -r requirements.txt"
	refute_line --partial "sync"
}

@test "setup-python python-version: queries the interpreter without uv run" {
	# `uv python find` prints a path; the script runs that path with
	# --version. Point it at a tiny fake interpreter.
	local fake="${BATS_TEST_TMPDIR}/fakepython"
	printf '#!/usr/bin/env bash\necho "Python 3.12.9"\n' >"$fake"
	chmod +x "$fake"
	mock_command_record uv "$fake"
	export GITHUB_OUTPUT="${BATS_TEST_TMPDIR}/github_output"
	: >"$GITHUB_OUTPUT"

	run bash -c "cd '$WORK_DIR' && STEP=python-version GITHUB_OUTPUT='$GITHUB_OUTPUT' bash '$SCRIPT'"
	assert_success
	assert_output --partial "Python version: 3.12.9"
	run cat "$GITHUB_OUTPUT"
	assert_output "version=3.12.9"
	run _uv_calls
	assert_output "python find"
}

@test "setup-python deps: no dependency file skips install" {
	_run_deps
	assert_success
	assert_output --partial "No dependency file found"
	run _uv_calls
	assert_output ""
}

@test "setup-python prune: prune the uv cache for CI on a miss or fallback restore" {
	for hit in '' false; do
		mock_command_record uv
		run env STEP=prune CACHE_HIT="$hit" bash "$SCRIPT"
		assert_success
		run _uv_calls
		assert_output "cache prune --ci"
	done
}

@test "setup-python prune: an exact hit has no post-job save" {
	run env STEP=prune CACHE_HIT=true bash "$SCRIPT"
	assert_success
	run _uv_calls
	assert_output ""
}

@test "setup-python prune: warn if cache maintenance fails" {
	mock_command_record uv "" 1
	run env STEP=prune CACHE_HIT=false bash "$SCRIPT"
	assert_success
	assert_output --partial "::warning::uv cache prune --ci failed"
}

@test "setup-python prune: symlink installs need the cache for imports" {
	run env STEP=prune CACHE_HIT=false UV_LINK_MODE=symlink bash "$SCRIPT"
	assert_success
	assert_output --partial "environment links into the uv cache"
	run _uv_calls
	assert_output ""
}

@test "setup-python: cache platform separates architecture, image and OS release" {
	export OS_RELEASE_FILE="$WORK_DIR/os-release" GITHUB_OUTPUT="$WORK_DIR/output"
	export STEP=python-install PYTHON_VERSION=3.12 CACHE_OS=Linux CACHE_ARCH=ARM64 ImageOS=ubuntu24
	printf 'ID=ubuntu\nVERSION_ID="24.04"\n' >"$OS_RELEASE_FILE"
	run bash "$SCRIPT"
	assert_success
	run cat "$GITHUB_OUTPUT"
	assert_output 'platform=Linux-ARM64-ubuntu24-ubuntu24.04'
}

@test "setup-python: a runner without os-release can use ImageOS alone" {
	export OS_RELEASE_FILE="$WORK_DIR/missing" GITHUB_OUTPUT="$WORK_DIR/output"
	run env STEP=python-install PYTHON_VERSION=3.12 CACHE_OS=macOS CACHE_ARCH=X64 ImageOS=macos15 bash "$SCRIPT"
	assert_success
	run cat "$GITHUB_OUTPUT"
	assert_output 'platform=macOS-X64-macos15'
}

@test "setup-python: without an image identity no shared cache key is emitted" {
	export OS_RELEASE_FILE="$WORK_DIR/missing" GITHUB_OUTPUT="$WORK_DIR/output"
	touch "$GITHUB_OUTPUT"
	run env STEP=python-install PYTHON_VERSION=3.12 CACHE_OS=Linux CACHE_ARCH=X64 ImageOS= bash "$SCRIPT"
	assert_success
	assert_output --partial 'Skipping uv cache'
	run cat "$GITHUB_OUTPUT"
	assert_output ""
}

@test "setup-python: outside Actions python-install needs no GITHUB_OUTPUT" {
	unset GITHUB_OUTPUT
	export OS_RELEASE_FILE="$WORK_DIR/missing"
	run env STEP=python-install PYTHON_VERSION=3.12 CACHE_OS=Linux CACHE_ARCH=X64 ImageOS=ubuntu24 bash "$SCRIPT"
	assert_success
	assert_output --partial "Python 3.12 installed"
	run _uv_calls
	assert_output "python install 3.12"
}

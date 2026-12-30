#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Tests for scripts/ci/quality/run-lintro-docker.sh

load "../../../helpers/common"
load "../../../helpers/mocks"

setup() {
	setup_temp_dir
	export SCRIPT="${PROJECT_ROOT}/scripts/ci/quality/run-lintro-docker.sh"
}

teardown() {
	teardown_temp_dir
}

@test "run-lintro-docker.sh --help exits zero" {
	run bash "$SCRIPT" --help
	assert_success
	assert_output --partial "py-lintro"
}

@test "run-lintro-docker.sh requires LINTRO_IMAGE" {
	run bash -c 'STEP=check "${SCRIPT:?}"'
	assert_failure
}

@test "run-lintro-docker.sh requires STEP" {
	run bash -c 'LINTRO_IMAGE=img:tag "${SCRIPT:?}"'
	assert_failure
}

@test "run-lintro-docker.sh reports docker pull failure" {
	local mock_bin="${BATS_TEST_TMPDIR}/bin"
	mkdir -p "${mock_bin}"
	cat >"${mock_bin}/docker" <<'EOF'
#!/usr/bin/env bash
if [[ "${1:-}" == pull ]]; then
	echo "pull denied" >&2
	exit 3
fi
exit 0
EOF
	printf '#!/bin/sh\nexit 0\n' >"${mock_bin}/sleep"
	chmod +x "${mock_bin}/docker" "${mock_bin}/sleep"
	export PATH="${mock_bin}:${PATH}"

	run env STEP=check LINTRO_IMAGE=img:tag bash "${SCRIPT}"

	assert_failure
	assert_equal "3" "$status"
	assert_output --partial "Failed to pull Lintro image (exit 3)"
	refute_output --partial "img:tag"
	refute_output --partial "pull denied"
}

@test "run-lintro-docker.sh check invokes docker pull and chk with grid" {
	mock_command_record docker ""
	mkdir -p "${BATS_TEST_TMPDIR}/ws"
	cd "${BATS_TEST_TMPDIR}/ws" || exit 1
	export GITHUB_OUTPUT="${BATS_TEST_TMPDIR}/gh_out"
	: >"${GITHUB_OUTPUT}"

	run env STEP=check LINTRO_IMAGE=ghcr.io/test/img:tag FAIL_ON_ERROR=true MAP_HOST_USER=false bash "${SCRIPT}"

	assert_success
	local calls="${BATS_TEST_TMPDIR}/mock_calls_docker"
	assert_file_contains "${calls}" "pull -- ghcr.io/test/img:tag"
	assert_file_contains "${calls}" "chk . --output-format grid"
	assert_file_contains "${GITHUB_OUTPUT}" "exit-code=0"
	assert_file_exists "${BATS_TEST_TMPDIR}/ws/chk-output.txt"
}

# lintro auto-emits .lintro/artifacts/{sarif,json}/ only when it sees
# GITHUB_ACTIONS=true. That belongs to the runner, not the container, so
# without this passthrough the JSON report the timeout classifier reads is
# never written and the verdict silently degrades to fail-closed (#746).
@test "run-lintro-docker.sh forwards GITHUB_ACTIONS into the container" {
	mock_command_record docker ""
	mkdir -p "${BATS_TEST_TMPDIR}/ws"
	cd "${BATS_TEST_TMPDIR}/ws" || exit 1

	run env STEP=check LINTRO_IMAGE=ghcr.io/test/img:tag MAP_HOST_USER=false \
		GITHUB_ACTIONS=true bash "${SCRIPT}"

	assert_success
	assert_file_contains "${BATS_TEST_TMPDIR}/mock_calls_docker" "-e GITHUB_ACTIONS=true"
}

@test "run-lintro-docker.sh omits GITHUB_ACTIONS outside Actions" {
	mock_command_record docker ""
	mkdir -p "${BATS_TEST_TMPDIR}/ws"
	cd "${BATS_TEST_TMPDIR}/ws" || exit 1

	run env STEP=check LINTRO_IMAGE=ghcr.io/test/img:tag MAP_HOST_USER=false \
		GITHUB_ACTIONS=false bash "${SCRIPT}"

	assert_success
	run grep -qF -- "-e GITHUB_ACTIONS=true" "${BATS_TEST_TMPDIR}/mock_calls_docker"
	assert_failure
}

# semgrep's update check turns `semgrep --version` into a network round trip
# that can hang past lintro's version-check timeout, so callers must be able to
# switch it off inside the container (lgtm-hq/py-lintro#2521).
@test "run-lintro-docker.sh forwards SEMGREP_ENABLE_VERSION_CHECK" {
	mock_command_record docker ""
	mkdir -p "${BATS_TEST_TMPDIR}/ws"
	cd "${BATS_TEST_TMPDIR}/ws" || exit 1

	run env STEP=check LINTRO_IMAGE=ghcr.io/test/img:tag MAP_HOST_USER=false \
		SEMGREP_ENABLE_VERSION_CHECK=0 bash "${SCRIPT}"

	assert_success
	assert_file_contains "${BATS_TEST_TMPDIR}/mock_calls_docker" "-e SEMGREP_ENABLE_VERSION_CHECK=0"
}

@test "run-lintro-docker.sh defaults SEMGREP_ENABLE_VERSION_CHECK to 1" {
	mock_command_record docker ""
	mkdir -p "${BATS_TEST_TMPDIR}/ws"
	cd "${BATS_TEST_TMPDIR}/ws" || exit 1

	run env -u SEMGREP_ENABLE_VERSION_CHECK STEP=check \
		LINTRO_IMAGE=ghcr.io/test/img:tag MAP_HOST_USER=false bash "${SCRIPT}"

	assert_success
	assert_file_contains "${BATS_TEST_TMPDIR}/mock_calls_docker" "-e SEMGREP_ENABLE_VERSION_CHECK=1"
}

@test "run-lintro-docker.sh treats an empty SEMGREP_ENABLE_VERSION_CHECK as 1" {
	mock_command_record docker ""
	mkdir -p "${BATS_TEST_TMPDIR}/ws"
	cd "${BATS_TEST_TMPDIR}/ws" || exit 1

	run env SEMGREP_ENABLE_VERSION_CHECK='' STEP=check \
		LINTRO_IMAGE=ghcr.io/test/img:tag MAP_HOST_USER=false bash "${SCRIPT}"

	assert_success
	assert_file_contains "${BATS_TEST_TMPDIR}/mock_calls_docker" "-e SEMGREP_ENABLE_VERSION_CHECK=1"
}

@test "run-lintro-docker.sh check passes --tool-options when TOOL_OPTIONS is set" {
	mock_command_record docker ""
	mkdir -p "${BATS_TEST_TMPDIR}/ws"
	cd "${BATS_TEST_TMPDIR}/ws" || exit 1
	export GITHUB_OUTPUT="${BATS_TEST_TMPDIR}/gh_out"
	: >"${GITHUB_OUTPUT}"

	run env STEP=check LINTRO_IMAGE=img:tag TOOL_OPTIONS="pydoclint:timeout=120" FAIL_ON_ERROR=true MAP_HOST_USER=false bash "${SCRIPT}"

	assert_success
	local calls="${BATS_TEST_TMPDIR}/mock_calls_docker"
	assert_file_contains_literal "${calls}" "--tool-options"
	assert_file_contains "${calls}" "pydoclint:timeout=120"
}

@test "run-lintro-docker.sh check maps host user when MAP_HOST_USER=true" {
	mock_command_record docker ""
	mkdir -p "${BATS_TEST_TMPDIR}/ws"
	cd "${BATS_TEST_TMPDIR}/ws" || exit 1
	export GITHUB_OUTPUT="${BATS_TEST_TMPDIR}/gh_out"
	: >"${GITHUB_OUTPUT}"

	run env STEP=check LINTRO_IMAGE=img:tag MAP_HOST_USER=true FAIL_ON_ERROR=true bash "${SCRIPT}"

	assert_success
	local calls="${BATS_TEST_TMPDIR}/mock_calls_docker"
	assert_file_contains "${calls}" "--user $(id -u):$(id -g)"
}

@test "run-lintro-docker.sh check maps host user by default on GitHub Actions" {
	mock_command_record docker ""
	mkdir -p "${BATS_TEST_TMPDIR}/ws"
	cd "${BATS_TEST_TMPDIR}/ws" || exit 1
	export GITHUB_OUTPUT="${BATS_TEST_TMPDIR}/gh_out"
	: >"${GITHUB_OUTPUT}"

	run env STEP=check LINTRO_IMAGE=img:tag GITHUB_ACTIONS=true FAIL_ON_ERROR=true bash "${SCRIPT}"

	assert_success
	local calls="${BATS_TEST_TMPDIR}/mock_calls_docker"
	assert_file_contains "${calls}" "--user $(id -u):$(id -g)"
}

@test "run-lintro-docker.sh check omits --user when MAP_HOST_USER is unset locally" {
	mock_command_record docker ""
	mkdir -p "${BATS_TEST_TMPDIR}/ws"
	cd "${BATS_TEST_TMPDIR}/ws" || exit 1
	export GITHUB_OUTPUT="${BATS_TEST_TMPDIR}/gh_out"
	: >"${GITHUB_OUTPUT}"

	run env -u GITHUB_ACTIONS STEP=check LINTRO_IMAGE=img:tag FAIL_ON_ERROR=true bash "${SCRIPT}"

	assert_success
	local calls="${BATS_TEST_TMPDIR}/mock_calls_docker"
	run grep -qF -- "--user" "$calls"
	assert_failure
}

@test "run-lintro-docker.sh check passes --tools when TOOLS is set" {
	mock_command_record docker ""
	mkdir -p "${BATS_TEST_TMPDIR}/ws"
	cd "${BATS_TEST_TMPDIR}/ws" || exit 1
	export GITHUB_OUTPUT="${BATS_TEST_TMPDIR}/gh_out"
	: >"${GITHUB_OUTPUT}"

	run env STEP=check LINTRO_IMAGE=img:tag TOOLS=ruff,yamllint FAIL_ON_ERROR=true MAP_HOST_USER=false bash "${SCRIPT}"

	assert_success
	local calls="${BATS_TEST_TMPDIR}/mock_calls_docker"
	assert_file_contains_literal "${calls}" "--tools"
	assert_file_contains "${calls}" "ruff,yamllint"
}

@test "run-lintro-docker.sh format invokes docker with fmt" {
	mock_command_record docker ""
	mkdir -p "${BATS_TEST_TMPDIR}/ws"
	cd "${BATS_TEST_TMPDIR}/ws" || exit 1
	export GITHUB_OUTPUT="${BATS_TEST_TMPDIR}/gh_out"
	: >"${GITHUB_OUTPUT}"

	run env STEP=format LINTRO_IMAGE=img:tag bash "${SCRIPT}"

	assert_success
	local calls="${BATS_TEST_TMPDIR}/mock_calls_docker"
	assert_file_contains "${calls}" "fmt ."
}

@test "run-lintro-docker.sh check fails when docker run exits non-zero and FAIL_ON_ERROR=true" {
	local mock_bin="${BATS_TEST_TMPDIR}/bin"
	mkdir -p "${mock_bin}"
	cat >"${mock_bin}/docker" <<'EOF'
#!/usr/bin/env bash
if [[ "${1:-}" == pull ]]; then exit 0; fi
if [[ "${1:-}" == run ]]; then exit 1; fi
exit 0
EOF
	chmod +x "${mock_bin}/docker"
	export PATH="${mock_bin}:${PATH}"

	mkdir -p "${BATS_TEST_TMPDIR}/ws"
	cd "${BATS_TEST_TMPDIR}/ws" || exit 1
	export GITHUB_OUTPUT="${BATS_TEST_TMPDIR}/gh_out"
	: >"${GITHUB_OUTPUT}"

	run env STEP=check LINTRO_IMAGE=img:tag FAIL_ON_ERROR=true bash "${SCRIPT}"

	assert_failure
	assert_file_contains "${GITHUB_OUTPUT}" "exit-code=1"
	assert_file_contains "${GITHUB_OUTPUT}" "status=failed"
}

@test "run-lintro-docker.sh check keeps docker exit code when tee also fails" {
	local mock_bin="${BATS_TEST_TMPDIR}/bin"
	mkdir -p "${mock_bin}"
	cat >"${mock_bin}/docker" <<'EOF'
#!/usr/bin/env bash
if [[ "${1:-}" == pull ]]; then exit 0; fi
if [[ "${1:-}" == run ]]; then exit 7; fi
exit 0
EOF
	chmod +x "${mock_bin}/docker"
	export PATH="${mock_bin}:${PATH}"

	mkdir -p "${BATS_TEST_TMPDIR}/ws"
	cd "${BATS_TEST_TMPDIR}/ws" || exit 1
	export GITHUB_OUTPUT="${BATS_TEST_TMPDIR}/gh_out"
	: >"${GITHUB_OUTPUT}"

	run env STEP=check LINTRO_IMAGE=img:tag FAIL_ON_ERROR=true OUTPUT_LOG=/ bash "${SCRIPT}"

	assert_failure
	assert_equal "7" "$status"
	assert_file_contains "${GITHUB_OUTPUT}" "exit-code=7"
	assert_file_contains "${GITHUB_OUTPUT}" "status=failed"
}

@test "run-lintro-docker.sh check exits zero when docker run fails but FAIL_ON_ERROR=false" {
	local mock_bin="${BATS_TEST_TMPDIR}/bin"
	mkdir -p "${mock_bin}"
	cat >"${mock_bin}/docker" <<'EOF'
#!/usr/bin/env bash
if [[ "${1:-}" == pull ]]; then exit 0; fi
if [[ "${1:-}" == run ]]; then exit 1; fi
exit 0
EOF
	chmod +x "${mock_bin}/docker"
	export PATH="${mock_bin}:${PATH}"

	mkdir -p "${BATS_TEST_TMPDIR}/ws"
	cd "${BATS_TEST_TMPDIR}/ws" || exit 1
	export GITHUB_OUTPUT="${BATS_TEST_TMPDIR}/gh_out"
	: >"${GITHUB_OUTPUT}"

	run env STEP=check LINTRO_IMAGE=img:tag FAIL_ON_ERROR=false bash "${SCRIPT}"

	assert_success
	assert_file_contains "${GITHUB_OUTPUT}" "exit-code=1"
	assert_file_contains "${GITHUB_OUTPUT}" "status=failed"
}

@test "run-lintro-docker.sh records the pulled version before a failing check" {
	export GITHUB_STEP_SUMMARY="$BATS_TEST_TMPDIR/summary"
	export GITHUB_OUTPUT="$BATS_TEST_TMPDIR/outputs"
	export LINTRO_IMAGE="ghcr.io/lgtm-hq/py-lintro@sha256:$(printf '%064d' 1)"
	mock_command_multi docker '
		"pull -- $LINTRO_IMAGE") exit 0 ;;
		"image inspect "*) exit 1 ;;
		*"lintro --version") echo "lintro, version 1.2.3" ;;
		*"chk . --output-format grid")
			grep -Fxq "Lintro 1.2.3 · caller override · $LINTRO_IMAGE" "$GITHUB_STEP_SUMMARY" || exit 9
			grep -Fxq "lintro-version=1.2.3" "$GITHUB_OUTPUT" || exit 9
			exit 124 ;;
		*) exit 9 ;;
	'
	STEP=check LINTRO_DEFAULT_IMAGE="${LINTRO_IMAGE%?}2" OUTPUT_LOG="$BATS_TEST_TMPDIR/log" run bash "$SCRIPT"
	assert_equal "$status" 124
	assert_equal "$(cat "$GITHUB_STEP_SUMMARY")" "Lintro 1.2.3 · caller override · $LINTRO_IMAGE"
	assert_file_contains_literal "$GITHUB_OUTPUT" "lintro-source=caller override"
	assert_file_contains_literal "$GITHUB_OUTPUT" "exit-code=124"
}

@test "run-lintro-docker.sh format still reports outputs when the summary is unwritable" {
	export GITHUB_OUTPUT="$BATS_TEST_TMPDIR/outputs"
	export LINTRO_IMAGE="ghcr.io/lgtm-hq/py-lintro@sha256:$(printf '%064d' 1)"
	mock_command_record docker 1.2.3
	STEP=format LINTRO_DEFAULT_IMAGE="$LINTRO_IMAGE" GITHUB_STEP_SUMMARY="$BATS_TEST_TMPDIR" run bash "$SCRIPT"
	assert_success
	assert_file_contains_literal "$GITHUB_OUTPUT" "lintro-source=workflow default"
	assert_file_contains_literal "$GITHUB_OUTPUT" "lintro-version=1.2.3"
	assert_file_contains_literal "$GITHUB_OUTPUT" "status=passed"
}

# A fresh container on a fresh checkout discards mypy's .mypy_cache, so every
# run type-checked the whole tree cold and timed out on slow runners (#1955).
# The caller persists a host directory; the script mounts it and points mypy
# at it through MYPY_CACHE_DIR, which overrides any configured cache_dir.
@test "run-lintro-docker.sh check mounts MYPY_CACHE_HOST_DIR and exports MYPY_CACHE_DIR" {
	mock_command_record docker ""
	mkdir -p "${BATS_TEST_TMPDIR}/ws"
	cd "${BATS_TEST_TMPDIR}/ws" || exit 1
	local cache_dir="${BATS_TEST_TMPDIR}/mypy-cache"

	run env STEP=check LINTRO_IMAGE=img:tag MAP_HOST_USER=false \
		MYPY_CACHE_HOST_DIR="${cache_dir}" bash "${SCRIPT}"

	assert_success
	local calls="${BATS_TEST_TMPDIR}/mock_calls_docker"
	assert_file_contains_literal "${calls}" "-v ${cache_dir}:/lintro-cache/mypy"
	assert_file_contains_literal "${calls}" "-e MYPY_CACHE_DIR=/lintro-cache/mypy"
}

# Created by the script (the runner user) before docker run: a directory that
# docker creates for a missing bind source is root-owned, and the --user-mapped
# container could not write the cache into it.
@test "run-lintro-docker.sh check creates a missing MYPY_CACHE_HOST_DIR" {
	mock_command_record docker ""
	mkdir -p "${BATS_TEST_TMPDIR}/ws"
	cd "${BATS_TEST_TMPDIR}/ws" || exit 1
	local cache_dir="${BATS_TEST_TMPDIR}/nested/mypy-cache"

	run env STEP=check LINTRO_IMAGE=img:tag MAP_HOST_USER=false \
		MYPY_CACHE_HOST_DIR="${cache_dir}" bash "${SCRIPT}"

	assert_success
	assert_dir_exists "${cache_dir}"
}

@test "run-lintro-docker.sh check omits the mypy cache when MYPY_CACHE_HOST_DIR is unset" {
	mock_command_record docker ""
	mkdir -p "${BATS_TEST_TMPDIR}/ws"
	cd "${BATS_TEST_TMPDIR}/ws" || exit 1

	run env -u MYPY_CACHE_HOST_DIR STEP=check LINTRO_IMAGE=img:tag MAP_HOST_USER=false \
		bash "${SCRIPT}"

	assert_success
	run grep -qF -- "MYPY_CACHE_DIR" "${BATS_TEST_TMPDIR}/mock_calls_docker"
	assert_failure
	run grep -qF -- "/lintro-cache/mypy" "${BATS_TEST_TMPDIR}/mock_calls_docker"
	assert_failure
}

@test "run-lintro-docker.sh check rejects a relative MYPY_CACHE_HOST_DIR" {
	mock_command_record docker ""
	mkdir -p "${BATS_TEST_TMPDIR}/ws"
	cd "${BATS_TEST_TMPDIR}/ws" || exit 1

	run env STEP=check LINTRO_IMAGE=img:tag MAP_HOST_USER=false \
		MYPY_CACHE_HOST_DIR=relative/cache bash "${SCRIPT}"

	assert_failure
	assert_equal "2" "$status"
	assert_output --partial "MYPY_CACHE_HOST_DIR must be an absolute path"
	[[ ! -e "${BATS_TEST_TMPDIR}/ws/relative/cache" ]]
}

@test "run-lintro-docker.sh format ignores MYPY_CACHE_HOST_DIR" {
	mock_command_record docker ""
	mkdir -p "${BATS_TEST_TMPDIR}/ws"
	cd "${BATS_TEST_TMPDIR}/ws" || exit 1

	run env STEP=format LINTRO_IMAGE=img:tag \
		MYPY_CACHE_HOST_DIR="${BATS_TEST_TMPDIR}/mypy-cache" bash "${SCRIPT}"

	assert_success
	run grep -qF -- "MYPY_CACHE_DIR" "${BATS_TEST_TMPDIR}/mock_calls_docker"
	assert_failure
}

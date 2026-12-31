#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Unit tests for scripts/ci/actions/prime-syft-tool-cache.sh (#697)

load "../../../helpers/common"
load "../../../helpers/mocks"
load "../../../helpers/github_env"

SCRIPT="${PROJECT_ROOT}/scripts/ci/actions/prime-syft-tool-cache.sh"

SYFT_TEST_VERSION="1.42.3"

setup() {
	setup_temp_dir
	save_path
	setup_github_env
	export LIB_DIR
	export PROJECT_ROOT
	export SCRIPT

	MOCK_BIN="${BATS_TEST_TMPDIR}/bin"
	SERVER_DIR="${BATS_TEST_TMPDIR}/server"
	CURL_CALLS="${BATS_TEST_TMPDIR}/curl_calls"
	CURL_FAILS="${BATS_TEST_TMPDIR}/curl_fails"
	mkdir -p "$MOCK_BIN" "$SERVER_DIR"
	: >"$CURL_CALLS"
	printf '0\n' >"$CURL_FAILS"

	export RUNNER_TOOL_CACHE="${BATS_TEST_TMPDIR}/tool-cache"
	mkdir -p "$RUNNER_TOOL_CACHE"

	# Match the os/arch the script derives from uname so the fixture asset
	# names line up with the URLs it builds.
	SYFT_OS="$(uname -s | tr '[:upper:]' '[:lower:]')"
	case "$(uname -m)" in
	x86_64 | amd64)
		SYFT_GOARCH="amd64"
		SYFT_NODE_ARCH="x64"
		;;
	aarch64 | arm64)
		SYFT_GOARCH="arm64"
		SYFT_NODE_ARCH="arm64"
		;;
	*)
		skip "unsupported test host architecture: $(uname -m)"
		;;
	esac
	ARCHIVE_NAME="syft_${SYFT_TEST_VERSION}_${SYFT_OS}_${SYFT_GOARCH}.tar.gz"
	TOOL_DIR="${RUNNER_TOOL_CACHE}/syft/${SYFT_TEST_VERSION}/${SYFT_NODE_ARCH}"

	_install_mocks
}

teardown() {
	restore_path
	teardown_github_env
	teardown_temp_dir
}

_sha256_of() {
	if command -v sha256sum >/dev/null 2>&1; then
		sha256sum "$1" | awk '{print $1}'
	else
		shasum -a 256 "$1" | awk '{print $1}'
	fi
}

# Build a syft release tarball in the fake release server directory and
# export its digest as SYFT_SHA256_<OS>_<ARCH>, the same env override a caller
# would use beside SYFT_VERSION (#1096). Pass "mismatch" to export a digest
# that does not describe the served archive (the tampered/corrupt case).
_publish_release() {
	local mode="${1:-valid}"
	local build="${BATS_TEST_TMPDIR}/build"

	rm -rf "$build"
	mkdir -p "$build"
	printf '#!/usr/bin/env bash\necho "syft %s"\n' "$SYFT_TEST_VERSION" >"${build}/syft"
	chmod +x "${build}/syft"
	tar -czf "${SERVER_DIR}/${ARCHIVE_NAME}" -C "$build" syft

	local sum
	if [[ "$mode" == "mismatch" ]]; then
		sum="0000000000000000000000000000000000000000000000000000000000000000"
	else
		sum="$(_sha256_of "${SERVER_DIR}/${ARCHIVE_NAME}")"
	fi
	export "SYFT_SHA256_$(echo "${SYFT_OS}_${SYFT_GOARCH}" | tr '[:lower:]' '[:upper:]')=${sum}"
}

# curl stub that serves files out of SERVER_DIR, records every requested URL,
# and can be told to fail the first N requests with curl's HTTP-error exit
# code (22) - what `curl -f` returns for a 504.
_install_mocks() {
	cat >"${MOCK_BIN}/curl" <<EOF
#!/usr/bin/env bash
url=""
out=""
while [[ \$# -gt 0 ]]; do
	case "\$1" in
	-o) out="\$2"; shift 2 ;;
	--output) out="\$2"; shift 2 ;;
	http*) url="\$1"; shift ;;
	*) shift ;;
	esac
done
echo "\$url" >>'${CURL_CALLS}'
remaining=\$(cat '${CURL_FAILS}')
if ((remaining > 0)); then
	printf '%s\n' "\$((remaining - 1))" >'${CURL_FAILS}'
	exit 22
fi
name="\${url##*/}"
if [[ -f '${SERVER_DIR}'/"\$name" ]]; then
	cp '${SERVER_DIR}'/"\$name" "\$out"
	exit 0
fi
exit 22
EOF
	chmod +x "${MOCK_BIN}/curl"

	# Keep the exponential backoff from actually sleeping.
	printf '#!/usr/bin/env bash\nexit 0\n' >"${MOCK_BIN}/sleep"
	chmod +x "${MOCK_BIN}/sleep"

	export PATH="${MOCK_BIN}:$PATH"
}

_curl_call_count() {
	grep -c . "$CURL_CALLS" || true
}

_run_script() {
	run env \
		PATH="$PATH" \
		RUNNER_TOOL_CACHE="$RUNNER_TOOL_CACHE" \
		GITHUB_OUTPUT="$GITHUB_OUTPUT" \
		SYFT_VERSION="$SYFT_TEST_VERSION" \
		SYFT_DOWNLOAD_BASE_URL="https://example.invalid/releases/download" \
		"$@" \
		bash "$SCRIPT"
}

# =============================================================================
# Happy path
# =============================================================================

@test "prime-syft-tool-cache: populates the tool cache and completion marker" {
	_publish_release valid

	_run_script
	assert_success
	[[ -x "${TOOL_DIR}/syft" ]]
	[[ -f "${TOOL_DIR}.complete" ]]
}

@test "prime-syft-tool-cache: emits the resolved syft-version output" {
	_publish_release valid

	_run_script
	assert_success
	assert_github_output "syft-version" "v${SYFT_TEST_VERSION}"
}

@test "prime-syft-tool-cache: skips the download when the cache is already primed" {
	_publish_release valid
	mkdir -p "$TOOL_DIR"
	printf 'cached\n' >"${TOOL_DIR}/syft"
	chmod +x "${TOOL_DIR}/syft"
	touch "${TOOL_DIR}.complete"

	_run_script
	assert_success
	assert_equal "$(_curl_call_count)" "0"
}

# The marker is written last precisely so an interrupted prime leaves an
# unusable entry. A binary without it must be re-downloaded, not trusted:
# @actions/tool-cache also ignores the entry, so trusting it would mean
# sbom-action downloading anyway with no retry.
@test "prime-syft-tool-cache: re-primes a tool dir with no completion marker" {
	_publish_release valid
	mkdir -p "$TOOL_DIR"
	printf 'half-written\n' >"${TOOL_DIR}/syft"
	chmod +x "${TOOL_DIR}/syft"

	_run_script
	assert_success
	[[ -f "${TOOL_DIR}.complete" ]]
	! grep -qF "half-written" "${TOOL_DIR}/syft"
	# one archive fetch: the stale entry was not reused.
	assert_equal "$(_curl_call_count)" "1"
}

# @actions/tool-cache keys on semver.clean(), which drops build metadata. The
# asset name keeps it, so the two must be derived separately or cache.find()
# looks in a directory we never wrote.
@test "prime-syft-tool-cache: strips build metadata from the cache path only" {
	local meta_version="${SYFT_TEST_VERSION}+ci.1"
	ARCHIVE_NAME="syft_${meta_version}_${SYFT_OS}_${SYFT_GOARCH}.tar.gz"
	_publish_release valid

	_run_script SYFT_VERSION="$meta_version"
	assert_success
	# Cache path: build metadata stripped.
	[[ -x "${RUNNER_TOOL_CACHE}/syft/${SYFT_TEST_VERSION}/${SYFT_NODE_ARCH}/syft" ]]
	[[ -f "${RUNNER_TOOL_CACHE}/syft/${SYFT_TEST_VERSION}/${SYFT_NODE_ARCH}.complete" ]]
	[[ ! -e "${RUNNER_TOOL_CACHE}/syft/${meta_version}" ]]
	# Asset URL and the version handed to sbom-action: metadata retained.
	assert_github_output "syft-version" "v${meta_version}"
	grep -qF "$ARCHIVE_NAME" "$CURL_CALLS"
}

# =============================================================================
# Transport-level failures: retried
# =============================================================================

@test "prime-syft-tool-cache: retries a transient 5xx and then succeeds" {
	_publish_release valid
	printf '2\n' >"$CURL_FAILS"

	_run_script
	assert_success
	[[ -x "${TOOL_DIR}/syft" ]]
	[[ -f "${TOOL_DIR}.complete" ]]
	# 2 failed archive attempts + 1 success (no checksums fetch, #1096)
	assert_equal "$(_curl_call_count)" "3"
}

@test "prime-syft-tool-cache: fails non-zero when the download never succeeds" {
	_publish_release valid
	printf '99\n' >"$CURL_FAILS"

	_run_script SYFT_DOWNLOAD_ATTEMPTS=3
	assert_failure
	assert_output --partial "Failed to download ${ARCHIVE_NAME} (see the download error above)"
	assert_output --partial "after 3 attempts"
	[[ ! -e "${TOOL_DIR}/syft" ]]
	[[ ! -e "${TOOL_DIR}.complete" ]]
	assert_equal "$(_curl_call_count)" "3"
}

# =============================================================================
# Integrity failures: fail closed, never retried
# =============================================================================

@test "prime-syft-tool-cache: checksum mismatch fails immediately with no retry" {
	_publish_release mismatch

	_run_script SYFT_DOWNLOAD_ATTEMPTS=3
	assert_failure
	assert_output --partial "::error title=digest mismatch::"
	# Exactly one archive fetch: no checksum manifest is fetched any more, and
	# a mismatch is a tamper signal, so it must not be re-attempted.
	assert_equal "$(_curl_call_count)" "1"
	[[ ! -e "${TOOL_DIR}/syft" ]]
	[[ ! -e "${TOOL_DIR}.complete" ]]
}

@test "prime-syft-tool-cache: never fetches the upstream checksums file" {
	_publish_release valid

	_run_script
	assert_success
	run cat "$CURL_CALLS"
	refute_output --partial "checksums.txt"
}

@test "prime-syft-tool-cache: version override without a digest is refused" {
	_publish_release valid
	local var
	var="SYFT_SHA256_$(echo "${SYFT_OS}_${SYFT_GOARCH}" | tr '[:lower:]' '[:upper:]')"
	unset "$var"

	_run_script
	assert_failure
	assert_output --partial "version overridden to ${SYFT_TEST_VERSION}"
	assert_output --partial "without a matching ${var}"
	[[ ! -e "${TOOL_DIR}.complete" ]]
}

# =============================================================================
# Input validation
# =============================================================================

@test "prime-syft-tool-cache: rejects a non-semver SYFT_VERSION" {
	SYFT_TEST_VERSION="not-a-version"
	_run_script
	assert_failure
	assert_output --partial "Invalid Syft version"
	assert_equal "$(_curl_call_count)" "0"
}

@test "prime-syft-tool-cache: accepts a v-prefixed SYFT_VERSION" {
	_publish_release valid
	SYFT_TEST_VERSION="v${SYFT_TEST_VERSION}"

	_run_script
	assert_success
	assert_github_output "syft-version" "$SYFT_TEST_VERSION"
	[[ -f "${TOOL_DIR}.complete" ]]
}

@test "prime-syft-tool-cache: requires RUNNER_TOOL_CACHE" {
	_publish_release valid

	run env -u RUNNER_TOOL_CACHE \
		PATH="$PATH" \
		GITHUB_OUTPUT="$GITHUB_OUTPUT" \
		SYFT_VERSION="$SYFT_TEST_VERSION" \
		bash "$SCRIPT"
	assert_failure
	assert_output --partial "RUNNER_TOOL_CACHE is required"
}

# =============================================================================
# Renovate pin contract
# =============================================================================

@test "prime-syft-tool-cache: pinned syft version lives in versions.env with a renovate annotation" {
	run grep -B1 '^DEFAULT_SYFT_VERSION=' "${PROJECT_ROOT}/scripts/ci/versions.env"
	assert_success
	assert_output --partial "# renovate: datasource=github-releases depName=anchore/syft"
	run grep -F 'SYFT_PINNED_VERSION' "$SCRIPT"
	assert_failure
}

# =============================================================================
# generate-sbom composite action wiring
# =============================================================================

@test "generate-sbom: primes the syft tool cache before invoking sbom-action" {
	run awk '
		/run: .*prime-syft-tool-cache\.sh/ && !prime { prime = NR }
		/uses: anchore\/sbom-action@/ && !sbom { sbom = NR }
		END { exit !(prime > 0 && sbom > 0 && prime < sbom) }
	' "${PROJECT_ROOT}/.github/actions/generate-sbom/action.yml"
	assert_success
}

@test "generate-sbom: pins sbom-action to the primed syft version" {
	run grep -F 'syft-version: ${{ steps.syft.outputs.syft-version }}' \
		"${PROJECT_ROOT}/.github/actions/generate-sbom/action.yml"
	assert_success
}

# Exercise the real install branches with the repository's version, replacing
# just the committed digest in a disposable tooling tree for the test tarball.
_direct_fixture() {
	local ci="${PROJECT_ROOT}/scripts/ci"
	local fixture="${BATS_TEST_TMPDIR}/ci"
	mkdir -p "$fixture/actions"
	ln -s "$ci/lib" "$fixture/lib"
	cp "$ci/actions/"{prime-syft-tool-cache,generate-sbom-release-assets,generate-sbom,move-sbom-tooling}.sh "$fixture/actions/"
	SYFT_TEST_VERSION="$(sed -n 's/^DEFAULT_SYFT_VERSION="\([^"]*\)".*/\1/p' "$ci/versions.env")"
	[[ -n "$SYFT_TEST_VERSION" ]]
	ARCHIVE_NAME="syft_${SYFT_TEST_VERSION}_${SYFT_OS}_${SYFT_GOARCH}.tar.gz"
	_publish_release
	local pin
	pin="DEFAULT_SYFT_SHA256_$(echo "${SYFT_OS}_${SYFT_GOARCH}" | tr '[:lower:]' '[:upper:]')"
	sed "s/^${pin}=\"[^\"]*\"/${pin}=\"$(_sha256_of "${SERVER_DIR}/${ARCHIVE_NAME}")\"/" \
		"$ci/versions.env" >"$fixture/versions.env"
	SCRIPT="$fixture/actions/generate-sbom-release-assets.sh"
}

@test "release-assets: installs the repository pin even with a stale PATH and tool cache" {
	_direct_fixture
	local cached="$RUNNER_TOOL_CACHE/syft/$SYFT_TEST_VERSION/$SYFT_NODE_ARCH"
	mkdir -p "$cached"
	printf '#!/usr/bin/env bash\nexit 99\n' >"$MOCK_BIN/syft"
	chmod +x "$MOCK_BIN/syft"
	cp "$MOCK_BIN/syft" "$cached/syft"
	touch "$cached.complete"

	run env STEP=install SYFT_VERSION=latest bash "$SCRIPT"
	assert_success
	assert_github_output "syft-version" "v$SYFT_TEST_VERSION"
	assert_equal "$(cat "$CURL_CALLS")" "https://github.com/anchore/syft/releases/download/v$SYFT_TEST_VERSION/$ARCHIVE_NAME"
	grep -F "Syft v$SYFT_TEST_VERSION" "$GITHUB_STEP_SUMMARY"
	run "$(get_github_output syft-path)" version
	assert_success
	assert_output "syft $SYFT_TEST_VERSION"
}

@test "report and release-assets: a single versions.env pin selects both generators" {
	_direct_fixture
	local report="$BATS_TEST_TMPDIR/ci/actions/prime-syft-tool-cache.sh"
	run env -u SYFT_VERSION bash "$report"
	assert_success
	assert_github_output "syft-version" "v$SYFT_TEST_VERSION"
	local report_version
	report_version="$(get_github_output syft-version)"
	: >"$GITHUB_OUTPUT"
	run env -u SYFT_VERSION STEP=install bash "$SCRIPT"
	assert_success
	assert_github_output "syft-version" "$report_version"
}

@test "release-assets: absent and floating repository pins fail before any download" {
	_direct_fixture
	local value
	for value in '' 'DEFAULT_SYFT_VERSION="latest"'; do
		printf '%s\n' "$value" >"$BATS_TEST_TMPDIR/ci/versions.env"
		run env STEP=install DEFAULT_SYFT_VERSION="$SYFT_TEST_VERSION" bash "$SCRIPT"
		assert_failure
		assert_output --partial "Syft"
		assert_equal "$(_curl_call_count)" "0"
	done
}

@test "release-assets: a missing committed digest fails even with the verification escape set" {
	_direct_fixture
	printf 'DEFAULT_SYFT_VERSION="%s"\n' "$SYFT_TEST_VERSION" >"$BATS_TEST_TMPDIR/ci/versions.env"
	run env STEP=install LGTM_CI_ALLOW_UNVERIFIED=1 bash "$SCRIPT"
	assert_failure
	assert_output --partial "no committed digest for SYFT_SHA256_"
	! grep -q '^syft-path=' "$GITHUB_OUTPUT"
}

@test "release-assets and Docker: a digest override cannot bless an archive the repository rejects" {
	_direct_fixture
	# _publish_release exported the archive's actual digest. Both entry points
	# must ignore it and enforce the committed one even with the escape set.
	cp "$PROJECT_ROOT/scripts/ci/versions.env" "$BATS_TEST_TMPDIR/ci/versions.env"
	local generator
	for generator in generate-sbom-release-assets.sh generate-sbom.sh; do
		run env STEP=install LGTM_CI_ALLOW_UNVERIFIED=1 bash "$BATS_TEST_TMPDIR/ci/actions/$generator"
		assert_failure
		assert_output --partial "::error title=digest mismatch::"
		! grep -q '^syft-path=' "$GITHUB_OUTPUT"
	done
}

@test "prime-syft-tool-cache: a base URL query stays out of logs" {
	_run_script SYFT_DOWNLOAD_BASE_URL="https://example.invalid/base?sig=hidden"
	assert_failure
	refute_output --partial "sig=hidden"
}

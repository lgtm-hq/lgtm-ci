#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Bats isolates each test environment, including exported variables.
# shellcheck disable=SC2030,SC2031
# Purpose: Unit tests for scripts/ci/actions/generate-sbom-release-assets.sh

load "../../../helpers/common"
load "../../../helpers/mocks"
load "../../../helpers/github_env"

SCRIPT="${PROJECT_ROOT}/scripts/ci/actions/generate-sbom-release-assets.sh"

setup() {
	setup_temp_dir
	save_path
	setup_github_env
	export LIB_DIR
	export PROJECT_ROOT
	export SCRIPT
}

teardown() {
	restore_path
	teardown_github_env
	teardown_temp_dir
}

@test "generate-sbom-release-assets: parse-formats defaults to spdx+cyclonedx json" {
	run env STEP=parse-formats bash "$SCRIPT"
	assert_success
	assert_output --partial "spdx-json"
	assert_output --partial "cyclonedx-json"
}

@test "generate-sbom-release-assets: parse-formats splits comma and space lists" {
	run env STEP=parse-formats FORMATS="spdx-json, cyclonedx-xml" bash "$SCRIPT"
	assert_success
	assert_equal "$(printf '%s\n' "$output" | wc -l | tr -d ' ')" "2"
	assert_output --partial "spdx-json"
	assert_output --partial "cyclonedx-xml"
}

@test "generate-sbom-release-assets: parse-formats rejects unknown format with ::error::" {
	run env STEP=parse-formats FORMATS="not-a-format" bash "$SCRIPT"
	assert_failure
	assert_output --partial "::error::Unsupported SBOM format: not-a-format"
}

@test "generate-sbom-release-assets: parse-formats rejects empty list with ::error::" {
	run env STEP=parse-formats FORMATS=" , " bash "$SCRIPT"
	assert_failure
	assert_output --partial "::error::formats must list at least one SBOM format"
}

@test "generate-sbom-release-assets: generate fails when FORMATS is invalid" {
	local target_dir="${BATS_TEST_TMPDIR}/src"
	mkdir -p "$target_dir"
	printf 'ok\n' >"${target_dir}/file.txt"

	run env \
		STEP=generate \
		TARGET="$target_dir" \
		TARGET_TYPE=dir \
		FORMATS="not-a-format" \
		OUTPUT_DIR="${BATS_TEST_TMPDIR}/sbom" \
		bash "$SCRIPT"
	assert_failure
	assert_output --partial "::error::Unsupported SBOM format: not-a-format"
}

@test "generate-sbom-release-assets: generate cannot fall back to PATH without the install output" {
	mock_command syft "unverified binary ran"
	run env STEP=generate SBOM_SYFT_BIN= TARGET="$BATS_TEST_TMPDIR" OUTPUT_DIR="$RUNNER_TEMP" bash "$SCRIPT"
	assert_failure
	assert_output --partial "Missing verified Syft path"
	refute_output --partial "unverified binary ran"
}

@test "generate-sbom-release-assets: generate writes files and assembles upload paths" {
	local target_dir="${BATS_TEST_TMPDIR}/src"
	mkdir -p "$target_dir"
	printf 'ok\n' >"${target_dir}/file.txt"

	local mock_bin="${BATS_TEST_TMPDIR}/bin"
	mkdir -p "$mock_bin"
	cat >"${mock_bin}/syft" <<'EOF'
#!/usr/bin/env bash
# syft <target> -o format=outfile
outfile=""
while [[ $# -gt 0 ]]; do
	case "$1" in
	-o)
		outfile="${2#*=}"
		shift 2
		;;
	*)
		shift
		;;
	esac
done
printf '{"bomFormat":"CycloneDX"}\n' >"$outfile"
EOF
	chmod +x "${mock_bin}/syft"
	export SBOM_SYFT_BIN="${mock_bin}/syft"

	run env \
		STEP=generate \
		TARGET="$target_dir" \
		TARGET_TYPE=dir \
		FORMATS="spdx-json,cyclonedx-json" \
		OUTPUT_DIR="${BATS_TEST_TMPDIR}/sbom" \
		bash "$SCRIPT"
	assert_success
	assert_output --partial "Generated 2 SBOM file(s)"

	[[ -f "${BATS_TEST_TMPDIR}/sbom/sbom.spdx.json" ]]
	[[ -f "${BATS_TEST_TMPDIR}/sbom/sbom.cyclonedx.json" ]]

	run grep -E 'sbom-files|sbom\.spdx\.json|sbom\.cyclonedx\.json' "${GITHUB_OUTPUT}"
	assert_success
	assert_output --partial "sbom.spdx.json"
	assert_output --partial "sbom.cyclonedx.json"
}

@test "generate-sbom-release-assets: OUTPUT_ROOT generates into a fresh directory, never the checkout's sbom/ (#1960)" {
	local target_dir="${BATS_TEST_TMPDIR}/src" root="${BATS_TEST_TMPDIR}/runner-temp"
	mkdir -p "$target_dir/sbom" "$root"
	# A tracked file outside the requested formats, as a checkout could hold.
	printf '{"planted":true}\n' >"${target_dir}/sbom/sbom.syft.json"
	local mock_bin="${BATS_TEST_TMPDIR}/bin"
	mkdir -p "$mock_bin"
	cat >"${mock_bin}/syft" <<'MOCK'
#!/usr/bin/env bash
outfile=""
while [[ $# -gt 0 ]]; do
	case "$1" in
	-o) outfile="${2#*=}"; shift 2 ;;
	*) shift ;;
	esac
done
printf '{}\n' >"$outfile"
MOCK
	chmod +x "${mock_bin}/syft"
	export SBOM_SYFT_BIN="${mock_bin}/syft"
	cd "$target_dir"
	run env STEP=generate TARGET=. TARGET_TYPE=dir FORMATS=spdx-json \
		OUTPUT_DIR=sbom OUTPUT_ROOT="$root" bash "$SCRIPT"
	assert_success
	local dir
	dir="$(sed -n 's/^sbom-dir=//p' "${GITHUB_OUTPUT}")"
	[[ "$dir" == "$root"/lgtm-ci-sbom.* ]]
	run ls -A "$dir"
	assert_output "sbom.spdx.json"
	# The checkout's sbom/ is untouched and not part of the listed set.
	[[ ! -e "${target_dir}/sbom/sbom.spdx.json" ]]
	run grep -c 'sbom.syft.json' "${GITHUB_OUTPUT}"
	assert_output "0"
}

@test "generate-sbom-release-assets: refuses to reuse an existing output file" {
	local target_dir="${BATS_TEST_TMPDIR}/src"
	mkdir -p "$target_dir" "${BATS_TEST_TMPDIR}/sbom"
	ln -s "${BATS_TEST_TMPDIR}/elsewhere" "${BATS_TEST_TMPDIR}/sbom/sbom.spdx.json"
	local mock_bin="${BATS_TEST_TMPDIR}/bin"
	mkdir -p "$mock_bin"
	printf '#!/usr/bin/env bash\nexit 0\n' >"${mock_bin}/syft"
	chmod +x "${mock_bin}/syft"
	export SBOM_SYFT_BIN="${mock_bin}/syft"
	run env STEP=generate TARGET="$target_dir" TARGET_TYPE=dir FORMATS=spdx-json \
		OUTPUT_DIR="${BATS_TEST_TMPDIR}/sbom" bash "$SCRIPT"
	assert_failure
	assert_output --partial "Refusing to reuse an existing file"
}

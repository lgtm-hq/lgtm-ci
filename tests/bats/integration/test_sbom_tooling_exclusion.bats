#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Bats isolates each test environment, including exported variables.
# shellcheck disable=SC2030,SC2031
# Purpose: The lgtm-ci tooling checkout never reaches a caller's SBOM (#1999),
#          and a caller's symbolic link cannot redirect the SBOM write (#2048).
#          The real-Syft cases skip when syft is not on PATH.

load "../../helpers/common"

RELEASE="${PROJECT_ROOT}/scripts/ci/actions/generate-sbom-release-assets.sh"
MOVE="${PROJECT_ROOT}/scripts/ci/actions/move-sbom-tooling.sh"
OUTPUT="${PROJECT_ROOT}/scripts/ci/actions/sbom_output.py"
ACTION="${PROJECT_ROOT}/.github/actions/generate-sbom/action.yml"

# A caller's workspace with the tooling checkout inside it, as in the workflow.
setup() {
	setup_temp_dir
	# Physical path: through macOS's /var link Syft walks far outside the fixture.
	local root
	root="$(cd "$BATS_TEST_TMPDIR" && pwd -P)"
	export GITHUB_WORKSPACE="${root}/workspace" RUNNER_TEMP="${root}/runner-temp"
	export GITHUB_OUTPUT="${BATS_TEST_TMPDIR}/output"
	export SYFT_CHECK_FOR_APP_UPDATE=false
	mkdir -p "$RUNNER_TEMP"
	: >"$GITHUB_OUTPUT"
	lockfile "$GITHUB_WORKSPACE" app
	lockfile "$GITHUB_WORKSPACE/sub" sub
	lockfile "$GITHUB_WORKSPACE/.lgtm-ci-tooling" tooling
	cd "$GITHUB_WORKSPACE" || return 1
}

teardown() {
	cd "$PROJECT_ROOT" || return 1
	teardown_temp_dir
}

step_output() {
	sed -n "s/^$1=//p" "$GITHUB_OUTPUT"
}

mode_of() {
	stat -c %a "$1" 2>/dev/null || stat -f %Lp "$1"
}

lockfile() {
	mkdir -p "$1"
	printf '{"name":"%s","lockfileVersion":3,"packages":{"":{"name":"%s"},"node_modules/%s-dep":{"version":"1.0.0"}}}\n' \
		"$2" "$2" "$2" >"$1/package-lock.json"
}

# Writes the target and whether the checkout was there while "scanning".
fake_syft() {
	export SBOM_SYFT_BIN="${BATS_TEST_TMPDIR}/syft" SEEN="${BATS_TEST_TMPDIR}/seen"
	cat >"$SBOM_SYFT_BIN" <<'EOF'
#!/usr/bin/env bash
state=absent
[[ -d "$GITHUB_WORKSPACE/.lgtm-ci-tooling" ]] && state=present
echo "$1 $state" >>"$SEEN"
[[ -z "${FAKE_SYFT_FAIL:-}" ]] || exit 1
echo '{}' >"${3#*=}"
EOF
	chmod +x "$SBOM_SYFT_BIN"
}

real_syft() {
	command -v syft >/dev/null || skip "syft is not installed"
	SBOM_SYFT_BIN="$(command -v syft)"
	export SBOM_SYFT_BIN
}

release() {
	run env STEP=generate TARGET="$1" TARGET_TYPE="$2" \
		OUTPUT_DIR="${BATS_TEST_TMPDIR}/sbom" bash "$RELEASE"
}

# The dependencies listed in an SPDX or CycloneDX file, on one line.
deps() {
	jq -r '(.packages // .components)[].name | select(endswith("-dep"))' "$1" |
		sort -u | xargs
}

assert_clean_sboms() {
	local file
	for file in "$@"; do
		assert_equal "$(deps "$file")" "$EXPECTED"
		run grep -c -e '\.lgtm-ci-tooling' -e 'tooling-dep' "$file"
		assert_output "0"
	done
}

# Nothing the scripts made is left in RUNNER_TEMP.
assert_no_private_dirs() {
	run find "$RUNNER_TEMP" -mindepth 1
	assert_output ""
}

@test "sbom tooling: moved aside for a directory holding it, then restored" {
	fake_syft
	local target
	for target in . ./ "$GITHUB_WORKSPACE" ..; do
		rm -rf "$SEEN" "${BATS_TEST_TMPDIR}/sbom"
		release "$target" dir
		assert_success
		run sort -u "$SEEN"
		assert_output "dir:${target} absent"
		assert_file_exists .lgtm-ci-tooling/package-lock.json
	done
}

@test "sbom tooling: sub-directory, file and image targets are left alone" {
	fake_syft
	local case target type scanned
	for case in "sub dir dir:sub" "package-lock.json file file:package-lock.json" \
		"alpine:3 image alpine:3"; do
		read -r target type scanned <<<"$case"
		rm -rf "$SEEN" "${BATS_TEST_TMPDIR}/sbom"
		release "$target" "$type"
		assert_success
		run sort -u "$SEEN"
		assert_output "${scanned} present"
	done
}

@test "sbom tooling: a target inside the checkout fails and nothing moves" {
	fake_syft
	local case
	# Links into the checkout: to a file, through a second link, to a directory.
	ln -s .lgtm-ci-tooling/package-lock.json file-link
	ln -s ../file-link sub/chained-link
	ln -s .lgtm-ci-tooling dir-link
	# cd reads this name as the previous directory.
	ln -s .lgtm-ci-tooling ./-
	for case in ".lgtm-ci-tooling dir" ".lgtm-ci-tooling/package-lock.json file" \
		"file-link file" "sub/chained-link file" "dir-link dir" \
		"dir-link/package-lock.json file" "- dir"; do
		# shellcheck disable=SC2086 # two words: target and type
		release $case
		assert_failure
		assert_output --partial "::error::The SBOM target is inside .lgtm-ci-tooling"
		assert_file_exists .lgtm-ci-tooling/package-lock.json
		assert_file_not_exists "$SEEN"
	done
}

@test "sbom tooling: a file link to the caller's own file is still scanned" {
	fake_syft
	ln -s sub/package-lock.json own-link
	release own-link file
	assert_success
	run sort -u "$SEEN"
	assert_output "file:own-link present"
}

@test "sbom tooling: restored when Syft fails" {
	fake_syft
	export FAKE_SYFT_FAIL=1
	release . dir
	assert_failure
	assert_file_exists .lgtm-ci-tooling/package-lock.json
}

@test "sbom tooling: a failed move stops before Syft runs" {
	fake_syft
	mkdir -p "${BATS_TEST_TMPDIR}/bin"
	printf '#!/bin/sh\nexit 1\n' >"${BATS_TEST_TMPDIR}/bin/mv"
	chmod +x "${BATS_TEST_TMPDIR}/bin/mv"
	PATH="${BATS_TEST_TMPDIR}/bin:${PATH}" release . dir
	assert_failure
	assert_file_not_exists "$SEEN"
	assert_no_private_dirs
}

@test "sbom tooling: a failed move is an error where set -e does not apply" {
	# shellcheck disable=SC2016 # expands in the inner shell
	run bash -c 'source "$1"; mv() { return 1; }; if sbom_tooling_hide . dir; then echo passed; fi' _ "$MOVE"
	refute_output --partial passed
	assert_file_exists .lgtm-ci-tooling/package-lock.json
}

@test "sbom tooling: a refused target leaves no staging directory" {
	local type
	# A link straight to the checkout, whichever type the caller gives it.
	ln -s .lgtm-ci-tooling checkout-link
	for type in dir file; do
		run env STEP=hide TARGET=checkout-link TARGET_TYPE="$type" bash "$MOVE"
		assert_failure
		assert_output --partial "::error::The SBOM target is inside .lgtm-ci-tooling"
		assert_no_private_dirs
		assert_equal "$(cat "$GITHUB_OUTPUT")" ""
	done
}

@test "sbom tooling: action steps hide from, then restore into, the workspace" {
	# The hide step runs from the checkout it moves, as in the workflow.
	mkdir -p .lgtm-ci-tooling/scripts
	cp "$MOVE" "$OUTPUT" .lgtm-ci-tooling/scripts/
	run env STEP=hide TARGET=. TARGET_TYPE=dir bash .lgtm-ci-tooling/scripts/move-sbom-tooling.sh
	assert_success
	[[ ! -e .lgtm-ci-tooling ]]
	run env STEP=restore TOOLING_ASIDE="$(step_output aside)" \
		bash "$(step_output stage)/move-sbom-tooling.sh"
	assert_success
	assert_file_exists .lgtm-ci-tooling/package-lock.json
	assert_file_exists .lgtm-ci-tooling/scripts/move-sbom-tooling.sh
	assert_no_private_dirs
}

@test "sbom tooling: restore cleans up when nothing was moved" {
	STEP=hide TARGET=alpine:3 TARGET_TYPE=image bash "$MOVE"
	assert_equal "$(step_output aside)" ""
	run env STEP=restore TOOLING_ASIDE="" bash "$(step_output stage)/move-sbom-tooling.sh"
	assert_success
	assert_no_private_dirs
}

@test "sbom tooling: restore run from the checkout does not delete the checkout" {
	mkdir scripts
	cp "$MOVE" scripts/
	run env STEP=restore TOOLING_ASIDE="" bash scripts/move-sbom-tooling.sh
	assert_success
	assert_file_exists scripts/move-sbom-tooling.sh
}

@test "sbom tooling: the restore script is staged in a new private directory" {
	local stage first=""
	# A link planted at the old fixed path is neither followed nor run.
	echo untouched >"${BATS_TEST_TMPDIR}/victim"
	ln -s "${BATS_TEST_TMPDIR}/victim" "${RUNNER_TEMP}/move-sbom-tooling.sh"
	for _ in 1 2; do
		: >"$GITHUB_OUTPUT"
		STEP=hide TARGET=. TARGET_TYPE=dir bash "$MOVE"
		stage="$(step_output stage)"
		[[ "$stage" == "$RUNNER_TEMP"/lgtm-ci-tooling.???????? ]]
		assert_equal "$(mode_of "$stage")" 700
		assert_equal "$(mode_of "$(dirname "$(step_output aside)")")" 700
		run cmp "$MOVE" "$stage/move-sbom-tooling.sh"
		assert_success
		run cmp "$OUTPUT" "$stage/sbom_output.py"
		assert_success
		[[ "$stage" != "$first" ]]
		first="$stage"
		STEP=restore TOOLING_ASIDE="$(step_output aside)" bash "$stage/move-sbom-tooling.sh"
	done
	assert_equal "$(cat "${BATS_TEST_TMPDIR}/victim")" untouched
}

# The action's steps in order; "$3" runs while sbom-action would scan.
report_mode() {
	local target output_file stage status=0
	: >"$GITHUB_OUTPUT"
	TARGET="$1" TARGET_TYPE=dir OUTPUT_FILE="$2" python3 -I "$OUTPUT" check || return 1
	target="$(step_output target)"
	output_file="$(step_output output-file)"
	STEP=hide TARGET="$target" TARGET_TYPE=dir bash "$MOVE" || return 1
	stage="$(step_output stage)"
	[[ -e .lgtm-ci-tooling ]] || echo "scanned without tooling"
	echo '{"sbom":true}' >"$stage/sbom.out"
	eval "${3:-}"
	SBOM_TOOLING_STAGE="$stage" OUTPUT_FILE="$output_file" \
		python3 -I "$stage/sbom_output.py" publish || status=1
	STEP=restore TOOLING_ASIDE="$(step_output aside)" bash "$stage/move-sbom-tooling.sh" || status=1
	return "$status"
}

@test "sbom output: published to the workspace, and nothing is left behind" {
	mkdir out
	echo 'a longer file from an earlier run' >out/sbom.json
	run report_mode . out/sbom.json
	assert_success
	assert_output "scanned without tooling"
	assert_equal "$(cat out/sbom.json)" '{"sbom":true}'
	assert_file_exists .lgtm-ci-tooling/package-lock.json
	assert_no_private_dirs
}

@test "sbom output: padded inputs behave as their trimmed values" {
	local pad
	# Space, tab and newline, then U+00A0, U+3000 and U+FEFF as UTF-8 bytes.
	for pad in ' ' $'\t\n' $'\xc2\xa0' $'\xe3\x80\x80' $'\xef\xbb\xbf'; do
		rm -f sbom.json
		run report_mode "${pad}.${pad}" "${pad}sbom.json${pad}"
		assert_success
		assert_output "scanned without tooling"
		assert_file_exists sbom.json
		run report_mode "${pad}.lgtm-ci-tooling${pad}" sbom.json
		assert_failure
		assert_output --partial "::error::The SBOM target is inside .lgtm-ci-tooling"
	done
}

@test "sbom output: a link in the path is refused before the scan" {
	mkdir elsewhere
	echo untouched >elsewhere/sbom.json
	ln -s elsewhere out
	ln -s elsewhere/sbom.json sbom.json
	local file
	for file in out/sbom.json sbom.json; do
		run report_mode . "$file"
		assert_failure
		assert_output --partial "goes through a symbolic link"
		refute_output --partial "scanned"
	done
	assert_equal "$(cat elsewhere/sbom.json)" untouched
	assert_no_private_dirs
}

@test "sbom output: a link made during the scan is refused and the tooling restored" {
	mkdir out elsewhere
	echo untouched >elsewhere/sbom.json
	run report_mode . out/sbom.json 'rmdir out; ln -s elsewhere out'
	assert_failure
	assert_output --partial "scanned without tooling"
	assert_output --partial "goes through a symbolic link"
	assert_equal "$(cat elsewhere/sbom.json)" untouched
	assert_file_exists .lgtm-ci-tooling/package-lock.json
	assert_no_private_dirs
}

@test "sbom tooling: generate-sbom checks, moves, scans, publishes, then always restores" {
	run grep -E -o 'id: (request|tooling|generate)$|name: (Publish SBOM|Restore lgtm-ci tooling|Generate summary)' "$ACTION"
	assert_output "$(printf '%s\n' 'id: request' 'id: tooling' 'id: generate' \
		'name: Publish SBOM' 'name: Restore lgtm-ci tooling' 'name: Generate summary')"
	run grep -F "if: always() && steps.tooling.outputs.stage != ''" "$ACTION"
	assert_success
	# shellcheck disable=SC2016 # a literal expression
	run grep -F 'output-file: ${{ steps.tooling.outputs.stage }}/sbom.out' "$ACTION"
	assert_success
	run grep -F 'RUNNER_TEMP' "$ACTION"
	assert_failure
	# Only the check step reads the raw values.
	run grep -c -E '\{ inputs\.(target|target-type|output-file) ' "$ACTION"
	assert_output 3
}

@test "sbom tooling (real syft): release-assets SBOMs hold only the caller's packages" {
	real_syft
	local case target type
	# The caller's own exclude list must keep working.
	lockfile vendored vendored
	printf 'exclude:\n  - "./vendored/**"\n' >.syft.yaml
	for case in ".|dir|app-dep sub-dep" "sub|dir|sub-dep" \
		"package-lock.json|file|app-dep"; do
		IFS='|' read -r target type EXPECTED <<<"$case"
		rm -rf "${BATS_TEST_TMPDIR}/sbom"
		release "$target" "$type"
		assert_success
		assert_clean_sboms "${BATS_TEST_TMPDIR}"/sbom/sbom.{spdx,cyclonedx}.json
	done
}

@test "sbom tooling (real syft): report-mode scan holds only the caller's packages" {
	real_syft
	local format
	EXPECTED="app-dep sub-dep"
	run env STEP=hide TARGET=. TARGET_TYPE=dir bash "$MOVE"
	assert_success
	# The call anchore/sbom-action makes for a "path" input.
	for format in spdx-json cyclonedx-json; do
		"$SBOM_SYFT_BIN" scan dir:. -o "$format" >"${BATS_TEST_TMPDIR}/${format}.json"
	done
	assert_clean_sboms "${BATS_TEST_TMPDIR}"/{spdx,cyclonedx}-json.json
}

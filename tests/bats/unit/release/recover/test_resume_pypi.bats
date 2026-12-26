#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: PyPI file resume: detection wiring, file selection, record (#1938)

load "../../../../helpers/common"
load "../../../../helpers/mocks"

DETECT="${PROJECT_ROOT}/scripts/ci/release/recover/detect-channels.sh"
RECORD="${PROJECT_ROOT}/scripts/ci/release/recover/record-recovery.sh"
DIST="${PROJECT_ROOT}/scripts/ci/actions/python-dist.sh"

setup() {
	setup_temp_dir
	save_path
	export PROJECT_ROOT
	export GITHUB_REPOSITORY=lgtm-hq/lgtm-ci
	export TAG=v1.2.3
	export CHANNELS='["pypi"]'
	export PYPI_PACKAGE=pkg
	export PYPI_MANIFEST="${BATS_TEST_TMPDIR}/SHA256SUMS"
	export MISSING_WHEEL='[{"filename": "pkg-1.2.3-py3-none-any.whl", "sha256": "'"$(printf 'b%.0s' {1..64})"'"}]'
	export GITHUB_OUTPUT="${BATS_TEST_TMPDIR}/out"
	export GITHUB_STEP_SUMMARY="${BATS_TEST_TMPDIR}/summary.md"
	: >"$GITHUB_OUTPUT"
}

teardown() {
	restore_path
	teardown_temp_dir
}

# The comparison itself is covered in test_release_recover_pypi_files.py; this
# mocks its three-line answer.
mock_verdict() {
	mock_command_multi "python3" "*pypi_files.py*) printf '%s\n' '$1' '$2' '$3';;"
}

@test "detect-channels: missing PyPI files are resumable and listed" {
	mock_verdict MISSING "resumable: 1/2 files published" "$MISSING_WHEEL"

	run bash "$DETECT"
	assert_success
	run grep -xF 'missing=["pypi"]' "$GITHUB_OUTPUT"
	assert_success
	run grep -xF 'unresumable=[]' "$GITHUB_OUTPUT"
	assert_success
	run grep -xF "pypi_missing_files=${MISSING_WHEEL}" "$GITHUB_OUTPUT"
	assert_success
}

@test "detect-channels: a missing verdict without usable files is not resumable" {
	local list
	for list in '[]' '' 'x' '{}' '[null]' '["pkg-1.2.3.tar.gz"]' \
		'[{"filename": "pkg-1.2.3.tar.gz"}]' "${MISSING_WHEEL} []"; do
		: >"$GITHUB_OUTPUT"
		mock_verdict MISSING "resumable: 1/2 files published" "$list"

		run bash "$DETECT"
		assert_success
		run cat "$GITHUB_OUTPUT"
		assert_line 'missing=[]'
		assert_line 'unresumable=["pypi"]'
		assert_line 'pypi_missing_files=[]'
	done
}

@test "detect-channels: a release manifest alone never starts the file comparison" {
	# A hybrid repository: its GitHub Release holds binaries, not wheels.
	export RELEASE_MANIFEST="$PYPI_MANIFEST"
	unset PYPI_MANIFEST
	mock_command_multi "python3" '*) echo "must not be called" >&2; exit 99;;'
	mock_command_multi "curl" '*pypi/pkg/1.2.3*) printf "200";;'

	run bash "$DETECT"
	assert_success
	assert_output --partial "| pypi | DONE | version visible on PyPI (files not compared) |"
}

@test "detect-channels: a PyPI digest mismatch refuses the run" {
	mock_verdict MISMATCH "published files differ. Tier three" '[]'

	run bash "$DETECT"
	assert_failure
	assert_output --partial "tier three"
	run grep -xF 'unresumable=["pypi"]' "$GITHUB_OUTPUT"
	assert_success
}

@test "detect-channels: a comparison that fails uploads nothing" {
	mock_command_multi "python3" '*) exit 1;;'

	run bash "$DETECT"
	assert_success
	assert_output --partial "the PyPI comparison failed"
	run grep -xF 'unresumable=["pypi"]' "$GITHUB_OUTPUT"
	assert_success
	run grep -xF 'pypi_missing_files=[]' "$GITHUB_OUTPUT"
	assert_success
}

@test "detect-channels: without a manifest an absent project is not resumable" {
	export PYPI_MANIFEST=""
	export PYPI_PACKAGE="pkg pkg-data"
	mock_command_multi "curl" '
		*pypi/pkg/1.2.3*) printf "200";;
		*pypi/pkg-data/1.2.3*) printf "404";;
	'

	run bash "$DETECT"
	assert_success
	assert_output --partial "ABSENT | pkg-data not visible on PyPI"
	run grep -xF 'unresumable=["pypi"]' "$GITHUB_OUTPUT"
	assert_success
}

@test "detect-channels: a package value that names no project is never complete" {
	export PYPI_MANIFEST=""
	mock_command_multi "curl" '*) printf "200";;'
	local value
	for value in '[]' '   ' ',' '[null]' '["pkg", ""]' '["pkg", 1]' '-' 'pkg pkg/..' '[pkg'; do
		: >"$GITHUB_OUTPUT"
		PYPI_PACKAGE="$value" run bash "$DETECT"
		assert_success
		assert_output --partial "| pypi | UNKNOWN |"
		run grep -xF 'unresumable=["pypi"]' "$GITHUB_OUTPUT"
		assert_success
	done
	for value in 'pkg' ' pkg, pkg-data ' '["pkg", "Pkg_Data"]'; do
		PYPI_PACKAGE="$value" run bash "$DETECT"
		assert_success
		assert_output --partial "| pypi | DONE |"
	done
}

@test "detect-channels: the presence probe stays on HTTPS and is bounded" {
	export PYPI_MANIFEST=""
	local calls="${BATS_TEST_TMPDIR}/calls"
	mock_command_multi "curl" "*) printf '%s\n' \"\$*\" >>'${calls}'; printf 200;;"

	run bash "$DETECT"
	assert_success
	run cat "$calls"
	assert_output --partial "--proto =https --proto-redir =https --connect-timeout 10 --max-time 30"
	refute_output --partial "http://"
}

@test "detect-channels: a probe that fails after its headers is unknown" {
	export PYPI_MANIFEST=""
	mock_command_multi "curl" '*) printf "200"; exit 28;;'

	run bash "$DETECT"
	assert_success
	assert_output --partial "| pypi | UNKNOWN | pkg not visible on PyPI (HTTP 000)"
}

@test "record-recovery: PyPI files still missing keep the issue open" {
	export WORKFLOW_KEY=release-publish RESOLVE_RESULT=success
	export MISSING_SET='["pypi"]'
	local body="${BATS_TEST_TMPDIR}/body"
	mock_command_multi "gh" "
		*issue*list*) echo 77;;
		*issue*comment*) cp \"\${!#}\" '$body';;
		*issue*close*) exit 99;;
	"

	run bash "$RECORD"
	assert_success
	run grep -F "pypi still missing (resume result: not uploaded by the caller's resume-pypi job)" "$body"
	assert_success
}

sha_of() {
	if command -v sha256sum >/dev/null 2>&1; then
		sha256sum "$1" | awk '{print $1}'
	else
		shasum -a 256 "$1" | awk '{print $1}'
	fi
}

# An artifact with a wheel, an sdist and a zip; entry NAME prints the planned
# {filename, sha256} object of a file, only_files NAME... the whole list.
select_env() {
	export STEP=select-dist
	export WORKING_DIRECTORY="${BATS_TEST_TMPDIR}/work"
	mkdir -p "$WORKING_DIRECTORY/dist/docs"
	cd "$WORKING_DIRECTORY"
	WHEEL=pkg-1.2.3-py3-none-any.whl
	local name
	for name in "$WHEEL" pkg-1.2.3.tar.gz pkg-1.2.3.zip docs/notes.txt; do
		echo "bytes of $name" >"dist/$name"
	done
}

entry() {
	jq -cn --arg f "$1" --arg s "${2:-$(sha_of "dist/$1")}" '{filename: $f, sha256: $s}'
}

only_files() {
	local name
	for name in "$@"; do entry "$name"; done | jq -cs .
}

staged_dir() {
	sed -n 's/^dist-dir=//p' "$GITHUB_OUTPUT"
}

# Every refusal exposes no directory and leaves dist/ as it was.
assert_nothing_selected() {
	assert_failure
	[[ -z "$(staged_dir)" ]]
	[[ "$(find dist | sort)" == "$1" ]]
}

@test "select-dist: stages only the listed files and leaves dist/ alone" {
	select_env
	local before
	before="$(find dist | sort)"
	ONLY_FILES="$(only_files "$WHEEL")" run bash "$DIST"
	assert_success
	run ls -A "$(staged_dir)"
	assert_output "$WHEEL"
	[[ "$(staged_dir)" != dist ]]
	[[ "$(find dist | sort)" == "$before" ]]
}

@test "select-dist: a second selection never shares a directory with the first" {
	select_env
	ONLY_FILES="$(only_files "$WHEEL")" run bash "$DIST"
	assert_success
	ONLY_FILES="$(only_files pkg-1.2.3.tar.gz)" run bash "$DIST"
	assert_success
	run ls -A "$(staged_dir | tail -n 1)"
	assert_output "pkg-1.2.3.tar.gz"
}

@test "select-dist: refuses other bytes under a planned filename" {
	select_env
	local list before
	list="$(only_files pkg-1.2.3.tar.gz "$WHEEL")"
	echo "other bytes" >"dist/$WHEEL"
	before="$(find dist | sort)"
	ONLY_FILES="$list" run bash "$DIST"
	assert_output --partial "sha256 mismatch for '${WHEEL}'"
	assert_nothing_selected "$before"
}

@test "select-dist: refuses a symbolic link, even to the planned bytes" {
	select_env
	local list before
	list="$(only_files pkg-1.2.3.tar.gz "$WHEEL")"
	mv "dist/$WHEEL" outside.whl
	ln -s ../outside.whl "dist/$WHEEL"
	before="$(find dist | sort)"
	ONLY_FILES="$list" run bash "$DIST"
	assert_output --partial "'${WHEEL}' is a symbolic link"
	assert_nothing_selected "$before"

	rm "dist/$WHEEL"
	mkdir "dist/$WHEEL"
	before="$(find dist | sort)"
	ONLY_FILES="$list" run bash "$DIST"
	assert_output --partial "no regular file '${WHEEL}'"
	assert_nothing_selected "$before"
}

@test "select-dist: an empty, unsafe, repeated or unknown list selects nothing" {
	select_env
	local list before sha
	before="$(find dist | sort)"
	sha="$(sha_of "dist/$WHEEL")"
	for list in '' '[]' 'x' '[null]' '{}' "[\"$WHEEL\"]" \
		"[$(entry "$WHEEL"), $(entry "$WHEEL")]" \
		"[$(entry "$WHEEL")] [$(entry "$WHEEL")]" \
		"[$(entry "../$WHEEL" "$sha")]" \
		"[$(entry other-1.2.3.tar.gz "$sha")]" \
		"[$(entry "$WHEEL"$'\n' "$sha")]" \
		"[$(entry "$WHEEL" "$sha"$'\n')]" \
		"[$(entry "$WHEEL" "${sha:1}")]" \
		"[{\"filename\": \"$WHEEL\"}]" \
		"[{\"filename\": \"$WHEEL\", \"sha256\": null}]"; do
		ONLY_FILES="$list" run bash "$DIST"
		assert_nothing_selected "$before"
	done
}

@test "select-dist: a suppressed plan output selects nothing, not all of dist/" {
	select_env
	local before fallback
	before="$(find dist | sort)"
	# What the example passes as only-files when the output arrives empty. The
	# action skips selection for "", so the value must be non-empty and refused.
	fallback="$(sed -n "s/^ *only-files: .*pypi-missing-files || '\(.*\)' }}\$/\1/p" \
		"${PROJECT_ROOT}/examples/release-recover.yml")"
	[[ -n "$fallback" ]]
	run grep -F "if: inputs.only-files != ''" \
		"${PROJECT_ROOT}/.github/actions/prepare-pypi-upload/action.yml"
	assert_success
	ONLY_FILES="$fallback" run bash "$DIST"
	assert_output --partial "ONLY_FILES must be a non-empty JSON array"
	assert_nothing_selected "$before"
}

@test "select-dist: stages the PEP 440 epoch files the planner lists" {
	select_env
	rm -r dist
	mkdir dist
	local name planned
	for name in 'pkg-1!2.3.4-py3-none-any.whl' 'pkg-1!2.3.4.tar.gz'; do
		echo "bytes of $name" >"dist/$name"
		echo "$(sha_of "dist/$name")  $name" >>SHA256SUMS
	done
	planned="$(python3 -c '
import json, sys
sys.path.insert(0, sys.argv[1])
import pypi_files

def absent(url, headers=None):
    raise pypi_files.NotFound(url)

verdict = pypi_files.compare(open("SHA256SUMS").read(), ["pkg"], "1!2.3.4", absent)
print(json.dumps(verdict.files))
' "${PROJECT_ROOT}/scripts/ci/release/recover")"
	[[ "$(jq length <<<"$planned")" -eq 2 ]]

	ONLY_FILES="$planned" run bash "$DIST"
	assert_success
	run ls -A "$(staged_dir)"
	assert_line 'pkg-1!2.3.4-py3-none-any.whl'
	assert_line 'pkg-1!2.3.4.tar.gz'
}

@test "select-dist: a zip-only selection validates, verifies and names the package" {
	select_env
	unset WORKING_DIRECTORY
	export GITHUB_REPOSITORY=example/pkg
	ONLY_FILES="$(only_files pkg-1.2.3.zip)" run bash "$DIST"
	assert_success
	local dir calls="${BATS_TEST_TMPDIR}/calls"
	dir="$(staged_dir)"
	mock_command_multi "twine" "*) echo \"twine \$*\" >>'${calls}';;"
	mock_command_multi "gh" "*) echo \"gh \$*\" >>'${calls}';;"
	local step
	for step in validate-dist verify-attestations extract-dist-metadata; do
		STEP="$step" SELECTED_DIST_DIR="$dir" run bash "$DIST"
		assert_success
	done
	# Only the staged file reached twine and gh, not the rest of dist/.
	run cat "$calls"
	assert_line "twine check ${dir}/pkg-1.2.3.zip"
	assert_line --partial "gh attestation verify ${dir}/pkg-1.2.3.zip "
	[[ "${#lines[@]}" -eq 2 ]]
	run cat "$GITHUB_OUTPUT"
	assert_line "attestations-verified=1"
	assert_line "name=pkg"
	assert_line "version=1.2.3"
}

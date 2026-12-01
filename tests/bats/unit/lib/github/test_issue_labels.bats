#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Unit tests for scripts/ci/lib/github/issue_labels.sh (#1763)
#
# report-release-failure.sh's label cases run in
# tests/bats/unit/release/test_report_release_failure.bats; these cover the
# library on its own.

load "../../../../helpers/common"
load "../../../../helpers/mocks"

setup() {
	setup_temp_dir
	save_path
	export LIB="${PROJECT_ROOT}/scripts/ci/lib/github/issue_labels.sh"
	export GITHUB_REPOSITORY=octo-org/octo-repo
	mkdir -p "${BATS_TEST_TMPDIR}/bin"
	cat >"${BATS_TEST_TMPDIR}/bin/gh" <<'STUB'
#!/usr/bin/env bash
echo "$*" >>"${BATS_TEST_TMPDIR}/gh_calls"
[[ -z "${FAIL_LABELS:-}" ]] || exit 1
printf 'Bug\nci\nrelease team\n'
STUB
	chmod +x "${BATS_TEST_TMPDIR}/bin/gh"
	export PATH="${BATS_TEST_TMPDIR}/bin:${PATH}"
}

teardown() {
	restore_path
	teardown_temp_dir
}

@test "issue_labels.sh: sets _LGTM_CI_GITHUB_ISSUE_LABELS_LOADED guard" {
	run bash -c 'source "$LIB" && source "$LIB" && echo "${_LGTM_CI_GITHUB_ISSUE_LABELS_LOADED}"'
	assert_success
	assert_output "1"
}

@test "issue_label_args: keeps existing labels in the repository's spelling, skips the rest" {
	run bash -c 'source "$LIB"; declare -a a; issue_label_args a " bug, missing ,RELEASE TEAM,,"; printf "<%s>" "${a[@]}"'
	assert_success
	assert_output --partial "Skipping missing issue label 'missing'"
	assert_output --partial "Applying issue labels: Bug, release team"
	assert_output --partial "<--label><Bug><--label><release team>"
	run grep -c "label list" "${BATS_TEST_TMPDIR}/gh_calls"
	assert_output "1"
}

@test "issue_label_args: a failed listing files without labels" {
	run env FAIL_LABELS=1 bash -c 'source "$LIB"; declare -a a=(stale); issue_label_args a "bug"; echo "count=${#a[@]}"'
	assert_success
	assert_output --partial "filing without labels"
	assert_output --partial "count=0"
}

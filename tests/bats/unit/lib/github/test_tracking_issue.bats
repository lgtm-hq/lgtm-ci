#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Unit tests for scripts/ci/lib/github/tracking_issue.sh (#1548)
#
# The open/update/close paths run end to end in
# tests/bats/integration/test_results_hosts_drift.bats and
# test_egress_dns_check.bats; these cover the guards.

load "../../../../helpers/common"
load "../../../../helpers/gh_issue_stub"

setup() {
	export LIB="${PROJECT_ROOT}/scripts/ci/lib/github/tracking_issue.sh"
	export GH_TOKEN=test-token
	export GITHUB_REPOSITORY=lgtm-hq/lgtm-ci
	install_gh_issue_stub
}

@test "tracking_issue.sh: sets _LGTM_CI_GITHUB_TRACKING_ISSUE_LOADED guard" {
	run bash -c 'source "$LIB" && source "$LIB" && echo "${_LGTM_CI_GITHUB_TRACKING_ISSUE_LOADED}"'
	assert_success
	assert_output "1"
}

@test "tracking_issue_find: refuses a missing or malformed marker before listing" {
	local marker
	for marker in "" 'no comment' '<!-- a" or "b -->' '<!-- x --> <!-- y -->'; do
		run env TRACKING_ISSUE_MARKER="$marker" bash -c 'source "$LIB" && tracking_issue_find'
		assert_failure 2
		assert_output --partial "TRACKING_ISSUE_MARKER is missing or malformed"
	done
	run grep -c . "$GH_CALLS"
	assert_output "0"
}

@test "tracking_issue_find: prints the lowest bot-opened match, nothing without one" {
	export TRACKING_ISSUE_MARKER="<!-- lgtm-ci:unit -->"
	run bash -c 'source "$LIB" && tracking_issue_find'
	assert_success
	assert_output ""
	add_issue 9 "github-actions[bot]" Bot "<!-- lgtm-ci:unit -->"
	add_issue 4 "github-actions[bot]" Bot "<!-- lgtm-ci:unit -->"
	add_issue 2 someone User "<!-- lgtm-ci:unit -->"
	run bash -c 'source "$LIB" && tracking_issue_find'
	assert_success
	assert_output "4"
}

@test "tracking_issue_run_url: links the run, or says local" {
	run bash -c 'source "$LIB" && GITHUB_RUN_ID=7 tracking_issue_run_url'
	assert_output "https://github.com/lgtm-hq/lgtm-ci/actions/runs/7"
	run bash -c 'unset GITHUB_RUN_ID; source "$LIB" && tracking_issue_run_url'
	assert_output "(local run)"
}

@test "tracking_issue_upsert: a missing title or name exits 2, never 1" {
	local body="${BATS_TEST_TMPDIR}/body.md"
	echo "body" >"$body"
	# A script file, not `bash -c`: under kcov a -c shell has no BASH_SOURCE.
	cat >"${BATS_TEST_TMPDIR}/upsert.sh" <<EOF
#!/usr/bin/env bash
set -euo pipefail
source "${PROJECT_ROOT}/scripts/ci/lib/github/tracking_issue.sh"
TRACKING_ISSUE_MARKER='<!-- lgtm-ci:test -->'
tracking_issue_upsert "$body" subject
EOF
	run bash "${BATS_TEST_TMPDIR}/upsert.sh"
	assert_failure 2
	assert_output --partial "TRACKING_ISSUE_TITLE and TRACKING_ISSUE_NAME are required"
}

@test "tracking_issue_markers: refuses a missing or malformed prefix before listing" {
	local prefix
	for prefix in "" "lgtm-ci:x" 'lgtm-ci:a.*:' 'Lgtm-ci:x:' '<!-- lgtm-ci:x:'; do
		run bash -c 'source "$LIB" && tracking_issue_markers "$1"' _ "$prefix"
		assert_failure 2
		assert_output --partial "marker prefix is missing or malformed"
	done
	run grep -c . "$GH_CALLS"
	assert_output "0"
}

@test "tracking_issue_markers: lists the first prefixed marker of each bot-opened issue on every page" {
	add_filler 150
	add_issue 7 "github-actions[bot]" Bot $'<!-- lgtm-ci:pa:k:1:1 -->\n<!-- lgtm-ci:pa:k:2:1 -->'
	add_issue 8 someone User "<!-- lgtm-ci:pa:k:3:1 -->"
	add_issue 9 "github-actions[bot]" Bot "<!-- lgtm-ci:pa-ended:k:4:1 -->"
	add_issue 10 "github-actions[bot]" Bot null
	add_issue 11 "github-actions[bot]" Bot "<!-- lgtm-ci:pa:k:5:1 -->"
	run bash -c 'source "$LIB" && tracking_issue_markers "lgtm-ci:pa:k:"'
	assert_success
	assert_output $'7 <!-- lgtm-ci:pa:k:1:1 -->\n11 <!-- lgtm-ci:pa:k:5:1 -->'
}

@test "tracking_issue_markers: a listing error exits 2" {
	export STUB_LIST_FAIL=1
	run bash -c 'source "$LIB" && tracking_issue_markers "lgtm-ci:pa:"'
	assert_failure 2
	assert_output --partial "Could not list every issue (state=open)"
	run bash -c 'source "$LIB" && tracking_issue_markers "lgtm-ci:pa:" 2026-01-02T03:04:05Z'
	assert_failure 2
	assert_output --partial "Could not list every issue (state=all&since=2026-01-02T03:04:05Z)"
}

@test "tracking_issue_markers: with a start, lists both states updated since it" {
	add_issue 7 "github-actions[bot]" Bot "<!-- lgtm-ci:pa:k:1:1 -->"
	jq '. + [
		{number: 8, state: "closed", updated_at: "2026-01-02T03:04:05Z",
			user: {login: "github-actions[bot]", type: "Bot"}, body: "<!-- lgtm-ci:pa:k:2:1 -->"},
		{number: 9, state: "closed", updated_at: "2026-01-02T03:04:04Z",
			user: {login: "github-actions[bot]", type: "Bot"}, body: "<!-- lgtm-ci:pa:k:3:1 -->"}]' \
		"$STUB_ISSUES" >"${STUB_ISSUES}.tmp"
	mv "${STUB_ISSUES}.tmp" "$STUB_ISSUES"
	run bash -c 'source "$LIB" && tracking_issue_markers "lgtm-ci:pa:k:" 2026-01-02T03:04:05Z'
	assert_success
	assert_output $'7 <!-- lgtm-ci:pa:k:1:1 -->\n8 <!-- lgtm-ci:pa:k:2:1 -->'
	run bash -c 'source "$LIB" && tracking_issue_markers "lgtm-ci:pa:k:"'
	assert_output "7 <!-- lgtm-ci:pa:k:1:1 -->"
}

@test "tracking_issue_markers: refuses a start that is not an API timestamp before listing" {
	local since
	for since in "" "2026-01-02" "2026-01-02T03:04:05+00:00" "x&state=open"; do
		run bash -c 'source "$LIB" && tracking_issue_markers "lgtm-ci:pa:" "$1"' _ "$since"
		assert_failure 2
		assert_output --partial "listing start is not an API timestamp"
	done
	run grep -c . "$GH_CALLS"
	assert_output "0"
}

@test "tracking_issue_create: passes extra arguments on and exits 2 on a failed create" {
	local body="${BATS_TEST_TMPDIR}/body.md"
	echo "body" >"$body"
	export TRACKING_ISSUE_TITLE="fix(ci): t" TRACKING_ISSUE_NAME=unit
	run bash -c 'source "$LIB" && tracking_issue_create "$1" --label ci' _ "$body"
	assert_success
	assert_output --partial "Opened the unit tracking issue"
	run grep '^issue create' "$GH_CALLS"
	assert_output --partial "--title fix(ci): t --body-file ${body} --label ci"
	export STUB_CREATE_FAIL=1
	run bash -c 'source "$LIB" && tracking_issue_create "$1"' _ "$body"
	assert_failure 2
	assert_output --partial "Could not open the unit tracking issue"
}

@test "tracking_issue listings: a malformed page exits 2, never reads as no issue" {
	export TRACKING_ISSUE_MARKER="<!-- lgtm-ci:pa:k:1:1 -->"
	local page
	for page in '{}' 'null' '[1]' \
		'[{"number": "7x", "user": {"login": "github-actions[bot]", "type": "Bot"}, "body": ""}]' \
		'[{"number": 0, "user": {"login": "github-actions[bot]", "type": "Bot"}, "body": ""}]' \
		'[{"number": 7, "user": null, "body": ""}]' \
		'[{"number": 7, "user": {"login": 1, "type": "Bot"}, "body": ""}]' \
		'[{"number": 7, "user": {"login": "github-actions[bot]"}, "body": ""}]' \
		'[{"number": 7, "user": {"login": "github-actions[bot]", "type": "Bot"}, "body": 7}]'; do
		printf '%s' "$page" >"${BATS_TEST_TMPDIR}/page.json"
		export STUB_PAGE="${BATS_TEST_TMPDIR}/page.json"
		run bash -c 'source "$LIB" && tracking_issue_markers "lgtm-ci:pa:k:"'
		assert_failure 2
		assert_output --partial "Could not list every issue (state=open)"
		run bash -c 'source "$LIB" && tracking_issue_find'
		assert_failure 2
		assert_output --partial "Could not list every open issue"
	done
	# An empty page is a readable empty listing.
	echo '[]' >"$STUB_PAGE"
	run bash -c 'source "$LIB" && tracking_issue_markers "lgtm-ci:pa:k:"'
	assert_success
	assert_output ""
}

@test "tracking_issue_read_current: succeeds with the body of an unchanged open bot issue" {
	add_issue 7 "github-actions[bot]" Bot $'<!-- lgtm-ci:pa:k:1:1 -->\nbody'
	run bash -c 'source "$LIB" && tracking_issue_read_current 7 "lgtm-ci:pa:k:" "<!-- lgtm-ci:pa:k:1:1 -->" && printf "%s" "$TRACKING_ISSUE_BODY"'
	assert_success
	assert_output $'<!-- lgtm-ci:pa:k:1:1 -->\nbody'
	run grep -c '^api repos/lgtm-hq/lgtm-ci/issues/7$' "$GH_CALLS"
	assert_output "1"
}

@test "tracking_issue_read_current: returns 1 when the issue changed since the listing" {
	local issue
	for issue in \
		'{"number": 7, "state": "closed", "user": {"login": "github-actions[bot]", "type": "Bot"}, "body": "<!-- lgtm-ci:pa:k:1:1 -->"}' \
		'{"number": 7, "state": "open", "user": {"login": "someone", "type": "User"}, "body": "<!-- lgtm-ci:pa:k:1:1 -->"}' \
		'{"number": 7, "state": "open", "user": {"login": "github-actions[bot]", "type": "User"}, "body": "<!-- lgtm-ci:pa:k:1:1 -->"}' \
		'{"number": 7, "state": "open", "user": {"login": "github-actions[bot]", "type": "Bot"}, "body": "<!-- lgtm-ci:pa:k:2:1 -->"}' \
		'{"number": 7, "state": "open", "user": {"login": "github-actions[bot]", "type": "Bot"}, "body": "<!-- lgtm-ci:pa:k:2:1 --> <!-- lgtm-ci:pa:k:1:1 -->"}' \
		'{"number": 7, "state": "open", "user": {"login": "github-actions[bot]", "type": "Bot"}, "body": "no marker"}' \
		'{"number": 7, "state": "open", "pull_request": {}, "user": {"login": "github-actions[bot]", "type": "Bot"}, "body": "<!-- lgtm-ci:pa:k:1:1 -->"}'; do
		printf '%s' "$issue" >"${BATS_TEST_TMPDIR}/issue.json"
		run env STUB_ISSUE_ANSWER="${BATS_TEST_TMPDIR}/issue.json" bash -c \
			'source "$LIB" && tracking_issue_read_current 7 "lgtm-ci:pa:k:" "<!-- lgtm-ci:pa:k:1:1 -->"'
		assert_failure 1
		assert_output --partial "Issue #7 changed since it was listed"
	done
}

@test "tracking_issue_read_current: a failed read or malformed answer exits 2" {
	local issue
	for issue in '' '[]' '{} {}' \
		'{"number": 8, "state": "open", "user": {"login": "github-actions[bot]", "type": "Bot"}, "body": ""}' \
		'{"number": 7, "state": "draft", "user": {"login": "github-actions[bot]", "type": "Bot"}, "body": ""}' \
		'{"number": 7, "state": "open", "user": {"type": "Bot"}, "body": ""}' \
		'{"number": 7, "state": "open", "user": {"login": "github-actions[bot]"}, "body": ""}' \
		'{"number": 7, "state": "open", "user": {"login": "github-actions[bot]", "type": "Bot"}, "body": null}'; do
		printf '%s' "$issue" >"${BATS_TEST_TMPDIR}/issue.json"
		run env STUB_ISSUE_ANSWER="${BATS_TEST_TMPDIR}/issue.json" bash -c \
			'source "$LIB" && tracking_issue_read_current 7 "lgtm-ci:pa:k:" "<!-- lgtm-ci:pa:k:1:1 -->"'
		assert_failure 2
		assert_output --partial "Issue #7 is malformed; nothing was written to it"
	done
	run bash -c 'source "$LIB" && tracking_issue_read_current 7 "lgtm-ci:pa:k:" "<!-- lgtm-ci:pa:k:1:1 -->"'
	assert_failure 2
	assert_output --partial "Could not read issue #7"
}

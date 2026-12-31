#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Unit tests for scripts/ci/release/report-release-failure.sh

load "../../../helpers/common"
load "../../../helpers/mocks"

SCRIPT="${PROJECT_ROOT}/scripts/ci/release/report-release-failure.sh"

setup() {
	setup_temp_dir
	save_path
	export PROJECT_ROOT
	export SCRIPT
	export GH_TOKEN=test-token
	export GITHUB_REPOSITORY=lgtm-hq/lgtm-ci
	export GITHUB_RUN_ID=12345
	export GITHUB_SHA=abc123def456
	export GITHUB_REF_NAME=main
	export GITHUB_EVENT_NAME=push
	# A branch push: a run the auto-rerun can re-run (#1706).
	export GITHUB_REF_TYPE=branch
	export GITHUB_WORKFLOW="Release Version PR"
	export GITHUB_ACTOR=test-actor
	export GITHUB_SERVER_URL=https://github.com
	export RELEASE_WORKFLOW_KEY=release-version-pr
	export RELEASE_TAG=v1.2.3
	# `issue list` answers: the open failure issue of each mode, as number $1.
	export BRANCH_TITLE="fix(release): release automation failed on main (release-version-pr)"
	export TAG_TITLE="fix(release): tag publish failed: v1.2.3 (publish-python-release)"
	export GITHUB_STEP_SUMMARY="${BATS_TEST_TMPDIR}/step-summary.md"
	: >"$GITHUB_STEP_SUMMARY"
	# The classifier's bounded log fetch retries empty fetches until
	# LOG_FETCH_DEADLINE; keep unit tests to a single attempt.
	export GH_CMD_TIMEOUT=5
	export LOG_FETCH_DEADLINE=1
	export LOG_FETCH_RETRY_DELAY=0
	# The attempt-jobs listing of a runner loss: no step concluded `failure`.
	export RUNNER_LOSS_JOB='{"id":1,"name":"npm","conclusion":"failure","steps":[]}'
}

# `gh issue list --json number,title,body` answer with one issue.
_listing() {
	jq -nc --argjson number "$1" --arg title "$2" --arg body "${3:-}" \
		'[{number: $number, title: $title, body: $body,
			author: {is_bot: true, login: "app/github-actions"}}]'
}

teardown() {
	restore_path
	teardown_temp_dir
}

@test "report-release-failure: passes bash syntax check" {
	run bash -n "$SCRIPT"
	assert_success
}

@test "report-release-failure: write_trigger_summary records push context" {
	run bash "$SCRIPT" write_trigger_summary
	assert_success
	[[ -f "$GITHUB_STEP_SUMMARY" ]]
	run grep -F "## Release Automation Context" "$GITHUB_STEP_SUMMARY"
	assert_success
	run grep -F "release-version-pr" "$GITHUB_STEP_SUMMARY"
	assert_success
	run grep -F "**Branch:** main" "$GITHUB_STEP_SUMMARY"
	assert_success
	run grep -F "abc123def456" "$GITHUB_STEP_SUMMARY"
	assert_success
}

@test "report-release-failure: write_trigger_summary records workflow_run upstream context" {
	export GITHUB_EVENT_NAME=workflow_run
	export UPSTREAM_WORKFLOW_NAME="CI"
	export UPSTREAM_RUN_ID=999
	export UPSTREAM_CONCLUSION=success
	export UPSTREAM_HEAD_BRANCH=main
	export UPSTREAM_HEAD_SHA=deadbeef

	run bash "$SCRIPT" write_trigger_summary
	assert_success
	run grep -F "### Upstream Workflow" "$GITHUB_STEP_SUMMARY"
	assert_success
	run grep -F "**Workflow:** CI" "$GITHUB_STEP_SUMMARY"
	assert_success
	run grep -F "**Run ID:** 999" "$GITHUB_STEP_SUMMARY"
	assert_success
}

@test "report-release-failure: write_trigger_summary uses failure heading when primary job failed" {
	export PRIMARY_JOB_FAILED=true

	run bash "$SCRIPT" write_trigger_summary
	assert_success
	run grep -F "## Release Automation Failure" "$GITHUB_STEP_SUMMARY"
	assert_success
}

@test "report-release-failure: notify_failure creates issue when none exists" {
	mkdir -p "${BATS_TEST_TMPDIR}/bin"
	cat >"${BATS_TEST_TMPDIR}/bin/gh" <<EOF
#!/usr/bin/env bash
echo "\$@" >> '${BATS_TEST_TMPDIR}/mock_calls_gh'
case "\$*" in
	*repo*view*)
		echo "main"
		;;
	*issue*list*)
		echo "[]"
		;;
	*label*list*)
		printf 'bug\\nci\\nrelease\\nautomation\\ninfrastructure\\n'
		;;
	*issue*create*)
		echo "https://github.com/lgtm-hq/lgtm-ci/issues/42"
		exit 0
		;;
	*run*view*)
		exit 0
		;;
	*)
		exit 1
		;;
esac
EOF
	chmod +x "${BATS_TEST_TMPDIR}/bin/gh"
	export PATH="${BATS_TEST_TMPDIR}/bin:${PATH}"

	run bash "$SCRIPT" notify_failure
	assert_success
	assert_output --partial "Created release failure issue: https://github.com/lgtm-hq/lgtm-ci/issues/42"
	run grep -F 'in:title' "${BATS_TEST_TMPDIR}/mock_calls_gh"
	assert_success
	run grep -F 'release-automation-failure:release-version-pr:main' "${BATS_TEST_TMPDIR}/mock_calls_gh"
	assert_success
}

@test "report-release-failure: notify_failure deduplicates by issue title" {
	LISTING="$(_listing 77 "$BRANCH_TITLE")"
	export LISTING
	mock_command_multi "gh" '
		*repo*view*) echo "main";;
		*in:title*) echo "$LISTING";;
		*issue*comment*) echo "commented";;
		*run*view*) exit 0;;
		*) exit 1;;
	'

	run bash "$SCRIPT" notify_failure
	assert_success
	assert_output --partial "Updated release failure issue #77"
}

@test "report-release-failure: notify_failure includes visible tracking key in issue body" {
	mkdir -p "${BATS_TEST_TMPDIR}/bin"
	cat >"${BATS_TEST_TMPDIR}/bin/gh" <<EOF
#!/usr/bin/env bash
case "\$*" in
	*repo*view*)
		echo "main"
		;;
	*issue*list*)
		echo "[]"
		;;
	*label*list*)
		printf 'bug\\nci\\nrelease\\nautomation\\ninfrastructure\\n'
		;;
	*issue*create*)
		while [[ \$# -gt 0 ]]; do
			if [[ "\$1" == "--body-file" && -n "\${2:-}" ]]; then
				cp "\$2" '${BATS_TEST_TMPDIR}/issue-body.md'
			fi
			shift
		done
		echo "https://github.com/lgtm-hq/lgtm-ci/issues/42"
		exit 0
		;;
	*run*view*)
		exit 0
		;;
	*)
		exit 1
		;;
esac
EOF
	chmod +x "${BATS_TEST_TMPDIR}/bin/gh"
	export PATH="${BATS_TEST_TMPDIR}/bin:${PATH}"

	run bash "$SCRIPT" notify_failure
	assert_success
	[[ -f "${BATS_TEST_TMPDIR}/issue-body.md" ]]
	run grep -F "**Tracking key:** \`release-automation-failure:release-version-pr:main\`" \
		"${BATS_TEST_TMPDIR}/issue-body.md"
	assert_success
}

@test "report-release-failure: notify_failure comments on existing issue" {
	LISTING="$(_listing 77 "$BRANCH_TITLE")"
	export LISTING
	mock_command_multi "gh" '
		*repo*view*) echo "main";;
		*issue*list*) echo "$LISTING";;
		*issue*comment*) echo "commented";;
		*run*view*) exit 0;;
		*) exit 1;;
	'

	run bash "$SCRIPT" notify_failure
	assert_success
	assert_output --partial "Updated release failure issue #77"
}

@test "report-release-failure: notify_failure ignores gh stderr warnings on issue search" {
	mkdir -p "${BATS_TEST_TMPDIR}/bin"
	cat >"${BATS_TEST_TMPDIR}/bin/gh" <<EOF
#!/usr/bin/env bash
case "\$*" in
	*repo*view*)
		echo "main"
		;;
	*issue*list*)
		echo "Warning: rate limit approaching" >&2
		echo '$(_listing 77 "$BRANCH_TITLE")'
		exit 0
		;;
	*issue*comment*)
		echo "commented"
		exit 0
		;;
	*run*view*)
		exit 0
		;;
	*)
		exit 1
		;;
esac
EOF
	chmod +x "${BATS_TEST_TMPDIR}/bin/gh"
	export PATH="${BATS_TEST_TMPDIR}/bin:${PATH}"

	run bash "$SCRIPT" notify_failure
	assert_success
	assert_output --partial "Updated release failure issue #77"
	refute_output --partial "Warning:"
}

@test "report-release-failure: notify_failure skips non-target branch" {
	export GITHUB_REF_NAME=feature/test
	export FAILURE_TARGET_BRANCH=main

	run bash "$SCRIPT" notify_failure
	assert_success
	assert_output --partial "Release failure notification skipped for branch 'feature/test'"
}

@test "report-release-failure: notify_failure respects FAILURE_TARGET_BRANCH override" {
	export FAILURE_TARGET_BRANCH=develop
	export GITHUB_REF_NAME=develop

	mock_command_multi "gh" '
		*issue*list*) echo "[]";;
		*label*list*) printf 'bug\\nci\\nrelease\\nautomation\\ninfrastructure\\n';;
		*issue*create*) echo "https://github.com/lgtm-hq/lgtm-ci/issues/55";;
		*run*view*) exit 0;;
		*) exit 1;;
	'

	run bash "$SCRIPT" notify_failure
	assert_success
	assert_output --partial "Created release failure issue: https://github.com/lgtm-hq/lgtm-ci/issues/55"
}

@test "report-release-failure: notify_failure skips missing labels" {
	mock_gh_journaled '
		*issue*list*) echo "[]";;
		*label*list*) printf "bug\n";;
		*issue*create*) echo "https://github.com/lgtm-hq/lgtm-ci/issues/88";;
		*run*view*) exit 0;;
		*) exit 1;;
	'

	run bash "$SCRIPT" notify_failure
	assert_success
	assert_output --partial "Skipping missing issue label 'ci'"
	assert_output --partial "Skipping missing issue label 'infrastructure'"
	assert_output --partial "Applying issue labels: bug"
	assert_output --partial "Created release failure issue: https://github.com/lgtm-hq/lgtm-ci/issues/88"
	# Only the existing label reaches gh issue create, and the list is read once.
	run grep -c -- "--label bug" "${BATS_TEST_TMPDIR}/mock_calls_gh"
	assert_output 1
	run grep -c -- "--label ci" "${BATS_TEST_TMPDIR}/mock_calls_gh"
	assert_output 0
	run grep -c "label list" "${BATS_TEST_TMPDIR}/mock_calls_gh"
	assert_output 1
}

# gh mock that journals every call to mock_calls_gh; $1 is the case body.
mock_gh_journaled() {
	mkdir -p "${BATS_TEST_TMPDIR}/bin"
	{
		printf '#!/usr/bin/env bash
'
		printf 'echo "$@" >> %q
' "${BATS_TEST_TMPDIR}/mock_calls_gh"
		printf 'case "$*" in
'
		printf '%s
' "$1"
		printf 'esac
'
	} >"${BATS_TEST_TMPDIR}/bin/gh"
	chmod +x "${BATS_TEST_TMPDIR}/bin/gh"
	if [[ ":$PATH:" != *":${BATS_TEST_TMPDIR}/bin:"* ]]; then
		export PATH="${BATS_TEST_TMPDIR}/bin:$PATH"
	fi
}

@test "report-release-failure: notify_failure passes every existing label as --label" {
	mock_gh_journaled '
		*issue*list*) echo "[]";;
		*label*list*) printf '"'"'bug\nci\nrelease\nautomation\ninfrastructure\n'"'"';;
		*issue*create*) echo "https://github.com/lgtm-hq/lgtm-ci/issues/89";;
		*run*view*) exit 0;;
		*) exit 1;;
	'

	run bash "$SCRIPT" notify_failure
	assert_success
	assert_output --partial "Applying issue labels: bug, ci, release, automation, infrastructure"
	refute_output --partial "Skipping missing issue label"
	run grep -c -- "issue create.*--label bug --label ci --label release --label automation --label infrastructure" "${BATS_TEST_TMPDIR}/mock_calls_gh"
	assert_output 1
}

@test "report-release-failure: notify_failure matches labels case-insensitively and uses the repository spelling" {
	export FAILURE_ISSUE_LABELS="Bug, CI ,release"
	mock_gh_journaled '
		*issue*list*) echo "[]";;
		*label*list*) printf '"'"'bug\nci\nRelease\n'"'"';;
		*issue*create*) echo "https://github.com/lgtm-hq/lgtm-ci/issues/90";;
		*run*view*) exit 0;;
		*) exit 1;;
	'

	run bash "$SCRIPT" notify_failure
	assert_success
	assert_output --partial "Applying issue labels: bug, ci, Release"
	refute_output --partial "Skipping missing issue label"
	run grep -c -- "--label bug --label ci --label Release" "${BATS_TEST_TMPDIR}/mock_calls_gh"
	assert_output 1
}

@test "report-release-failure: notify_failure files without labels when the label listing fails" {
	mock_gh_journaled '
		*issue*list*) echo "[]";;
		*label*list*) exit 1;;
		*issue*create*) echo "https://github.com/lgtm-hq/lgtm-ci/issues/91";;
		*run*view*) exit 0;;
		*) exit 1;;
	'

	run bash "$SCRIPT" notify_failure
	assert_success
	assert_output --partial "Could not list issue labels"
	assert_output --partial "Created release failure issue: https://github.com/lgtm-hq/lgtm-ci/issues/91"
	run grep -c -- "--label" "${BATS_TEST_TMPDIR}/mock_calls_gh"
	assert_output 0
}

@test "report-release-failure: notify_failure falls back when title search fails" {
	mkdir -p "${BATS_TEST_TMPDIR}/bin"
	cat >"${BATS_TEST_TMPDIR}/bin/gh" <<EOF
#!/usr/bin/env bash
case "\$*" in
	*repo*view*)
		echo "main"
		;;
	*in:title*)
		echo "title search rejected" >&2
		exit 1
		;;
	*issue*list*)
		echo '$(_listing 88 "$BRANCH_TITLE")'
		exit 0
		;;
	*issue*comment*)
		echo "commented"
		exit 0
		;;
	*run*view*)
		exit 0
		;;
	*)
		exit 1
		;;
esac
EOF
	chmod +x "${BATS_TEST_TMPDIR}/bin/gh"
	export PATH="${BATS_TEST_TMPDIR}/bin:${PATH}"

	run bash "$SCRIPT" notify_failure
	assert_success
	assert_output --partial "Title search unavailable; falling back to tracking key"
	assert_output --partial "Updated release failure issue #88"
}

@test "report-release-failure: notify_failure fails when issue search fails" {
	mock_command_multi "gh" '
		*issue*list*) echo "API rate limit exceeded" >&2; exit 1;;
		*run*view*) exit 0;;
		*) exit 1;;
	'

	run bash "$SCRIPT" notify_failure
	assert_failure
	assert_output --partial "Could not search for existing release failure issues"
}

@test "report-release-failure: notify_failure fails when GH_TOKEN is unset" {
	unset GH_TOKEN

	run bash "$SCRIPT" notify_failure
	assert_failure
	assert_output --partial "GH_TOKEN is required"
}

@test "report-release-failure: WORKFLOW_KEY takes precedence over RELEASE_WORKFLOW_KEY" {
	export WORKFLOW_KEY=docker-publish

	run bash "$SCRIPT" write_trigger_summary
	assert_success
	run grep -F "docker-publish" "$GITHUB_STEP_SUMMARY"
	assert_success
}

@test "report-release-failure: WORKFLOW_KEY alone satisfies the key requirement" {
	unset RELEASE_WORKFLOW_KEY
	export WORKFLOW_KEY=pages-deploy

	run bash "$SCRIPT" write_trigger_summary
	assert_success
	run grep -F "pages-deploy" "$GITHUB_STEP_SUMMARY"
	assert_success
}

@test "report-release-failure: fails without WORKFLOW_KEY or RELEASE_WORKFLOW_KEY" {
	unset RELEASE_WORKFLOW_KEY

	run bash "$SCRIPT" write_trigger_summary
	assert_failure
	assert_output --partial "WORKFLOW_KEY (or RELEASE_WORKFLOW_KEY) is required"
}

@test "report-release-failure: notify_failure fails without a workflow key" {
	unset RELEASE_WORKFLOW_KEY
	mock_command_multi "gh" '
		*) exit 1;;
	'

	run bash "$SCRIPT" notify_failure
	assert_failure
	assert_output --partial "WORKFLOW_KEY (or RELEASE_WORKFLOW_KEY) is required"
}

@test "report-release-failure: FAILURE_HEADING_LABEL customizes summary heading" {
	export FAILURE_HEADING_LABEL="Main Workflow"
	export PRIMARY_JOB_FAILED=true

	run bash "$SCRIPT" write_trigger_summary
	assert_success
	run grep -F "## Main Workflow Failure" "$GITHUB_STEP_SUMMARY"
	assert_success
}

@test "report-release-failure: custom marker and title prefixes namespace the issue" {
	mkdir -p "${BATS_TEST_TMPDIR}/bin"
	cat >"${BATS_TEST_TMPDIR}/bin/gh" <<EOF
#!/usr/bin/env bash
echo "\$@" >> '${BATS_TEST_TMPDIR}/mock_calls_gh'
case "\$*" in
	*repo*view*)
		echo "main"
		;;
	*issue*list*)
		echo "[]"
		;;
	*label*list*)
		printf 'bug\\nci\\nrelease\\nautomation\\ninfrastructure\\n'
		;;
	*issue*create*)
		echo "https://github.com/lgtm-hq/lgtm-ci/issues/43"
		exit 0
		;;
	*run*view*)
		exit 0
		;;
	*)
		exit 1
		;;
esac
EOF
	chmod +x "${BATS_TEST_TMPDIR}/bin/gh"
	export PATH="${BATS_TEST_TMPDIR}/bin:${PATH}"
	export WORKFLOW_KEY=docker-publish
	export FAILURE_MARKER_PREFIX=main-workflow-failure
	export FAILURE_TITLE_PREFIX="fix(ci): main workflow failed:"

	run bash "$SCRIPT" notify_failure
	assert_success
	run grep -F 'main-workflow-failure:docker-publish:main' \
		"${BATS_TEST_TMPDIR}/mock_calls_gh"
	assert_success
	run grep -F 'fix(ci): main workflow failed: main (docker-publish)' \
		"${BATS_TEST_TMPDIR}/mock_calls_gh"
	assert_success
}

@test "report-release-failure: FAILURE_SUMMARY_TEXT overrides the issue summary" {
	mkdir -p "${BATS_TEST_TMPDIR}/bin"
	cat >"${BATS_TEST_TMPDIR}/bin/gh" <<EOF
#!/usr/bin/env bash
case "\$*" in
	*repo*view*)
		echo "main"
		;;
	*issue*list*)
		echo "[]"
		;;
	*label*list*)
		printf 'bug\\nci\\nrelease\\nautomation\\ninfrastructure\\n'
		;;
	*issue*create*)
		while [[ \$# -gt 0 ]]; do
			if [[ "\$1" == "--body-file" && -n "\${2:-}" ]]; then
				cp "\$2" '${BATS_TEST_TMPDIR}/issue-body.md'
			fi
			shift
		done
		echo "https://github.com/lgtm-hq/lgtm-ci/issues/44"
		exit 0
		;;
	*run*view*)
		exit 0
		;;
	*)
		exit 1
		;;
esac
EOF
	chmod +x "${BATS_TEST_TMPDIR}/bin/gh"
	export PATH="${BATS_TEST_TMPDIR}/bin:${PATH}"
	export FAILURE_SUMMARY_TEXT="Custom failure summary sentence."

	run bash "$SCRIPT" notify_failure
	assert_success
	[[ -f "${BATS_TEST_TMPDIR}/issue-body.md" ]]
	run grep -F "Custom failure summary sentence." "${BATS_TEST_TMPDIR}/issue-body.md"
	assert_success
}

# =============================================================================
# Release mode (#964): tag publishes deduplicate by tag, bypass the branch
# gate, render the channel table, and pair file-on-failure with
# close-on-success under the same key.
# =============================================================================

@test "report-release-failure: notify_release_failure bypasses the branch gate and creates the tag issue" {
	export WORKFLOW_KEY=publish-python-release
	export RELEASE_TAG=v1.2.3
	# A tag ref: the branch gate of notify_failure would skip this run entirely.
	export GITHUB_REF_NAME=v1.2.3
	export GITHUB_RUN_ATTEMPT=2
	mkdir -p "${BATS_TEST_TMPDIR}/bin"
	cat >"${BATS_TEST_TMPDIR}/bin/gh" <<EOF
#!/usr/bin/env bash
echo "\$@" >> '${BATS_TEST_TMPDIR}/mock_calls_gh'
case "\$*" in
	*issue*list*)
		echo "[]"
		;;
	*label*list*)
		printf 'bug\\nci\\nrelease\\nautomation\\ninfrastructure\\n'
		;;
	*issue*create*)
		while [[ \$# -gt 0 ]]; do
			if [[ "\$1" == "--body-file" && -n "\${2:-}" ]]; then
				cp "\$2" '${BATS_TEST_TMPDIR}/issue-body.md'
			fi
			shift
		done
		echo "https://github.com/lgtm-hq/lgtm-ci/issues/64"
		exit 0
		;;
	*)
		exit 1
		;;
esac
EOF
	chmod +x "${BATS_TEST_TMPDIR}/bin/gh"
	export PATH="${BATS_TEST_TMPDIR}/bin:${PATH}"
	export CHANNELS_JSON='[{"name":"pypi","result":"success","probe":"published"},{"name":"npm","result":"failure","url":"https://github.com/lgtm-hq/lgtm-ci/actions/runs/9/job/8"}]'

	run bash "$SCRIPT" notify_release_failure
	assert_success
	assert_output --partial "Created release failure issue: https://github.com/lgtm-hq/lgtm-ci/issues/64"
	run grep -F 'release-failure:publish-python-release:v1.2.3' "${BATS_TEST_TMPDIR}/mock_calls_gh"
	assert_success
	run grep -F 'fix(release): tag publish failed: v1.2.3 (publish-python-release)' \
		"${BATS_TEST_TMPDIR}/mock_calls_gh"
	assert_success
	[[ -f "${BATS_TEST_TMPDIR}/issue-body.md" ]]
	run grep -F '**Tracking key:** `release-failure:publish-python-release:v1.2.3`' \
		"${BATS_TEST_TMPDIR}/issue-body.md"
	assert_success
	run grep -F '**Tag:** v1.2.3' "${BATS_TEST_TMPDIR}/issue-body.md"
	assert_success
	run grep -F '| pypi | success | [run](https://github.com/lgtm-hq/lgtm-ci/actions/runs/12345) | published |' "${BATS_TEST_TMPDIR}/issue-body.md"
	assert_success
	run grep -F '| npm | failure | [job](https://github.com/lgtm-hq/lgtm-ci/actions/runs/9/job/8) | — |' \
		"${BATS_TEST_TMPDIR}/issue-body.md"
	assert_success
}

@test "report-release-failure: notify_release_failure accepts toJson(needs) object shape" {
	export WORKFLOW_KEY=publish-python-release
	export RELEASE_TAG=v1.2.3
	export GITHUB_REF_NAME=v1.2.3
	mock_command_multi "gh" '
		*issue*list*) echo "[]";;
		*label*list*) printf 'bug\\nci\\nrelease\\nautomation\\ninfrastructure\\n';;
		*issue*create*)
			while [[ $# -gt 0 ]]; do
				if [[ "$1" == "--body-file" && -n "${2:-}" ]]; then
					cp "$2" "'"${BATS_TEST_TMPDIR}"'/issue-body.md"
				fi
				shift
			done
			echo "https://github.com/lgtm-hq/lgtm-ci/issues/65";;
		*) exit 1;;
	'
	export CHANNELS_JSON='{"pypi":{"result":"success"},"npm":{"result":"failure"}}'

	run bash "$SCRIPT" notify_release_failure
	assert_success
	run grep -F '| pypi | success | [run](https://github.com/lgtm-hq/lgtm-ci/actions/runs/12345) | — |' "${BATS_TEST_TMPDIR}/issue-body.md"
	assert_success
	run grep -F '| npm | failure | [run](https://github.com/lgtm-hq/lgtm-ci/actions/runs/12345) | — |' "${BATS_TEST_TMPDIR}/issue-body.md"
	assert_success
}

@test "report-release-failure: notify_release_failure comments on the existing tag issue" {
	export WORKFLOW_KEY=publish-python-release
	export RELEASE_TAG=v1.2.3
	export GITHUB_REF_NAME=v1.2.3
	LISTING="$(_listing 77 "$TAG_TITLE")"
	export LISTING
	mock_command_multi "gh" '
		*issue*list*) echo "$LISTING";;
		*issue*comment*) echo "commented";;
		*) exit 1;;
	'

	run bash "$SCRIPT" notify_release_failure
	assert_success
	assert_output --partial "Updated release failure issue #77"
}

# Files or comments a tag failure and keeps the text in issue-body.md.
# $1: `issue list` answer; $2: CHANNELS_JSON; $3: what the script must report.
_notify_tag_failure() {
	export WORKFLOW_KEY=publish-python-release
	export GITHUB_REF_NAME=v1.2.3
	export LISTING="$1"
	export CHANNELS_JSON="$2"
	mock_command_multi "gh" '
		*issue*list*) echo "$LISTING";;
		*label*list*) echo bug;;
		*issue*create* | *issue*comment*)
			while [[ $# -gt 0 ]]; do
				if [[ "$1" == "--body-file" && -n "${2:-}" ]]; then
					cp "$2" "'"${BATS_TEST_TMPDIR}"'/issue-body.md"
				fi
				shift
			done
			echo "https://github.com/lgtm-hq/lgtm-ci/issues/66";;
		*) exit 1;;
	'
	run bash "$SCRIPT" notify_release_failure
	assert_success
	assert_output --partial "$3"
	run cat "${BATS_TEST_TMPDIR}/issue-body.md"
	assert_success
}

# A PyPI version that lacks files can be finished (#2090).
_assert_recovery_advice() {
	assert_output --partial "upload only the missing files"
	assert_output --partial "in your own trusted-publishing job, and recovery checks PyPI again"
	assert_output --partial "the tag never moved"
	assert_output --partial "as a dry run first"
	assert_output --partial "when the tag moved, the files must change"
	assert_output --partial "A failed prerelease is never recovered"
	assert_output --partial "Never upload a filename that PyPI already has"
	assert_output --partial "a published file differs from the attested file or was never attested"
	assert_output --partial "a needed PyPI filename was uploaded and then deleted"
	assert_output --partial "the original files cannot be recovered or verified"
	assert_output --partial "docs/release-security-policy.md"
	refute_output --partial "can never be resumed"
	refute_output --partial "#966"
}

@test "report-release-failure: a failed PyPI channel is advised to upload the missing files (#2090)" {
	_notify_tag_failure "[]" '[{"name":"PyPI","result":"failure"}]' "Created release failure issue"
	assert_output --partial "| PyPI | failure |"
	_assert_recovery_advice
}

@test "report-release-failure: mixed channels get the same recovery advice (#2090)" {
	_notify_tag_failure "[]" \
		'[{"name":"PyPI","result":"failure"},{"name":"npm","result":"success"}]' \
		"Created release failure issue"
	assert_output --partial "| npm | success |"
	_assert_recovery_advice
}

@test "report-release-failure: a comment on an open issue carries the recovery advice (#2090)" {
	_notify_tag_failure "$(_listing 77 "$TAG_TITLE")" '[{"name":"PyPI","result":"failure"}]' \
		"Updated release failure issue #77"
	_assert_recovery_advice
}

@test "report-release-failure: each linked recovery heading exists (#2090)" {
	local anchor heading
	while IFS='|' read -r anchor heading; do
		run grep -F "docs/release-recovery.md#${anchor})" "$SCRIPT"
		assert_success
		run grep -Fx "## ${heading}" "${PROJECT_ROOT}/docs/release-recovery.md"
		assert_success
	done <<-'EOF'
		prerequisites|Prerequisites
		running-a-recovery|Running a recovery
		resuming-pypi|Resuming PyPI
	EOF
}

@test "report-release-failure: notify_release_failure requires RELEASE_TAG" {
	export WORKFLOW_KEY=publish-python-release
	unset RELEASE_TAG

	run bash "$SCRIPT" notify_release_failure
	assert_failure
	assert_output --partial "RELEASE_TAG is required"
}

@test "report-release-failure: close_release_failure comments and closes the tag issue" {
	export WORKFLOW_KEY=publish-python-release
	export RELEASE_TAG=v1.2.3
	export GITHUB_REF_NAME=v1.2.3
	LISTING="$(_listing 77 "$TAG_TITLE")"
	export LISTING
	mock_command_multi "gh" '
		*issue*list*) echo "$LISTING";;
		*issue*close*) echo "closed";;
		*) exit 1;;
	'

	run bash "$SCRIPT" close_release_failure
	assert_success
	assert_output --partial "Closed release failure issue #77"
}

# A gh stand-in with issue state in $ISSUES_DIR: `issue list` answers the open
# issue (any query), `issue create` opens #90 and keeps its title and body,
# `issue comment` and `issue close` act on it. Every call is logged.
_stateful_issue_gh() {
	export ISSUES_DIR="${BATS_TEST_TMPDIR}/issues"
	mkdir -p "$ISSUES_DIR" "${BATS_TEST_TMPDIR}/bin"
	cat >"${BATS_TEST_TMPDIR}/bin/gh" <<'EOF'
#!/usr/bin/env bash
echo "$*" >>"${ISSUES_DIR}/calls"
case "$*" in
*--log-failed*) printf 'npm\tUNKNOWN STEP\terror: lost communication with the server\n' ;;
*"/attempts/"*"/jobs"*) echo "$RUNNER_LOSS_JOB" ;;
*"issue list"*) [[ -f "${ISSUES_DIR}/open" ]] && cat "${ISSUES_DIR}/open" || echo "[]" ;;
*"label list"*) printf 'bug\nci\nrelease\nautomation\ninfrastructure\n' ;;
*"issue create"*)
	title=""
	while [[ $# -gt 0 ]]; do
		[[ "$1" != --title ]] || title="$2"
		[[ "$1" != --body-file ]] || cp "$2" "${ISSUES_DIR}/body.md"
		shift
	done
	jq -nc --arg title "$title" --rawfile body "${ISSUES_DIR}/body.md" \
		'[{number: 90, title: $title, body: $body,
			author: {is_bot: true, login: "app/github-actions"}}]' >"${ISSUES_DIR}/open"
	echo created >>"${ISSUES_DIR}/events"
	echo "https://github.com/lgtm-hq/lgtm-ci/issues/90"
	;;
*"issue comment 90"*) echo commented >>"${ISSUES_DIR}/events" ;;
*"issue close 90"*) rm -f "${ISSUES_DIR}/open"; echo closed >>"${ISSUES_DIR}/events" ;;
*) exit 1 ;;
esac
EOF
	chmod +x "${BATS_TEST_TMPDIR}/bin/gh"
	export PATH="${BATS_TEST_TMPDIR}/bin:${PATH}"
}

# Attempt $1 of the release run: classify, then the step the verdict selects
# (the workflow files on `failure` and closes on `success`).
_release_attempt() {
	export RUN_ATTEMPT="$1" GITHUB_RUN_ATTEMPT="$1"
	export GITHUB_OUTPUT="${BATS_TEST_TMPDIR}/output-$1"
	: >"$GITHUB_OUTPUT"
	bash "$SCRIPT" classify_release_failure >/dev/null 2>&1
	export FAILURE_REASON
	FAILURE_REASON="$(sed -n 's/^reason=//p' "$GITHUB_OUTPUT")"
	case "$(sed -n 's/^verdict=//p' "$GITHUB_OUTPUT")" in
	failure) bash "$SCRIPT" notify_release_failure ;;
	success) bash "$SCRIPT" close_release_failure ;;
	*) return 1 ;;
	esac
}

@test "report-release-failure: a transient failure files at once and a successful re-run closes it (#1710)" {
	export WORKFLOW_KEY=publish-python-release RELEASE_TAG=v1.2.3 GITHUB_REF_NAME=v1.2.3 MAX_RERUNS=3
	_stateful_issue_gh
	export CHANNELS_JSON='{"pypi":{"result":"success"},"npm":{"result":"failure"}}'
	run _release_attempt 1
	assert_success
	assert_equal "created" "$(cat "${ISSUES_DIR}/events")"
	assert_file_contains_literal "${ISSUES_DIR}/body.md" "so an automatic re-run may follow. This issue closes itself when a later attempt publishes every channel"
	# The key has no attempt in it, so attempt 2 finds the same issue.
	assert_file_contains_literal "${ISSUES_DIR}/body.md" '**Tracking key:** `release-failure:publish-python-release:v1.2.3`'
	export CHANNELS_JSON='{"pypi":{"result":"success"},"npm":{"result":"success"}}'
	run _release_attempt 2
	assert_success
	assert_output --partial "Closed release failure issue #90"
	assert_equal "$(printf 'created\nclosed')" "$(cat "${ISSUES_DIR}/events")"
}

@test "report-release-failure: a failed re-run updates the same issue (#1710)" {
	export WORKFLOW_KEY=publish-python-release RELEASE_TAG=v1.2.3 GITHUB_REF_NAME=v1.2.3 MAX_RERUNS=3
	_stateful_issue_gh
	export CHANNELS_JSON='{"npm":{"result":"failure"}}'
	run _release_attempt 1
	assert_success
	run _release_attempt 2
	assert_success
	assert_output --partial "Updated release failure issue #90"
	# One issue, updated; never a second one.
	assert_equal "$(printf 'created\ncommented')" "$(cat "${ISSUES_DIR}/events")"
	run grep -c "issue create" "${ISSUES_DIR}/calls"
	assert_output "1"
}

@test "report-release-failure: no failed attempt goes unreported (#1710)" {
	# Whatever the classification (a re-run may follow, budget spent, no
	# signature, an event the auto-rerun never re-runs), a failed channel files.
	export WORKFLOW_KEY=publish-python-release RELEASE_TAG=v1.2.3 GITHUB_REF_NAME=v1.2.3
	_stateful_issue_gh
	export CHANNELS_JSON='{"npm":{"result":"failure"}}'
	local case
	for case in push:3 push:0 release:3; do
		rm -f "${ISSUES_DIR}/open" "${ISSUES_DIR}/events"
		export GITHUB_EVENT_NAME="${case%%:*}" MAX_RERUNS="${case#*:}"
		run _release_attempt 1
		assert_success
		assert_equal "created" "$(cat "${ISSUES_DIR}/events")"
	done
}

@test "report-release-failure: close_release_failure is a no-op without an open issue" {
	export WORKFLOW_KEY=publish-python-release
	export RELEASE_TAG=v1.2.3
	export GITHUB_REF_NAME=v1.2.3
	mock_command_multi "gh" '
		*issue*list*) echo "[]";;
		*) exit 1;;
	'

	run bash "$SCRIPT" close_release_failure
	assert_success
	assert_output --partial "No open release-failure issue for tag 'v1.2.3'"
}

@test "report-release-failure: close_release_failure survives a search API failure" {
	export WORKFLOW_KEY=publish-python-release
	export RELEASE_TAG=v1.2.3
	export GITHUB_REF_NAME=v1.2.3
	mock_command_multi "gh" '
		*issue*list*) echo "API rate limit exceeded" >&2; exit 1;;
		*) exit 1;;
	'

	# The close job runs on a green publish run; a search hiccup must not redden it.
	run bash "$SCRIPT" close_release_failure
	assert_success
	assert_output --partial "leaving it open"
}

@test "report-release-failure: classify returns success when every channel succeeded" {
	export CHANNELS_JSON='[{"name":"pypi","result":"success"},{"name":"github-release","result":"success"}]'
	export RUN_ATTEMPT=1
	export MAX_RERUNS=1
	mock_command_multi "gh" '*) exit 1;;'

	run bash -c "bash \"$SCRIPT\" classify_release_failure 2>/dev/null"
	assert_success
	assert_output "success"
}

@test "report-release-failure: classify treats skipped channels as succeeded" {
	export CHANNELS_JSON='{"pypi":{"result":"success"},"sbom":{"result":"skipped"}}'
	export RUN_ATTEMPT=1
	export MAX_RERUNS=1
	mock_command_multi "gh" '*) exit 1;;'

	run bash -c "bash \"$SCRIPT\" classify_release_failure 2>/dev/null"
	assert_success
	assert_output "success"
}

@test "report-release-failure: classify never calls an empty channel list a success" {
	export CHANNELS_JSON='[]'
	export RUN_ATTEMPT=1
	export MAX_RERUNS=1
	mock_command_multi "gh" '*) exit 1;;'

	run bash -c "bash \"$SCRIPT\" classify_release_failure 2>/dev/null"
	assert_success
	assert_output "failure"
}

@test "report-release-failure: classify files when the channels payload is invalid JSON" {
	export CHANNELS_JSON='not-json-at-all'
	export RUN_ATTEMPT=1
	export MAX_RERUNS=1
	mock_command_multi "gh" '*) exit 1;;'

	run bash -c "bash \"$SCRIPT\" classify_release_failure 2>/dev/null"
	assert_success
	assert_output "failure"
}

@test "report-release-failure: classify files once the attempt exceeds max-reruns" {
	export CHANNELS_JSON='{"npm":{"result":"failure"}}'
	export RUN_ATTEMPT=2
	export MAX_RERUNS=1
	# Even with a matching signature the final attempt promises no re-run.
	mock_command_multi "gh" '
		*--log-failed*) echo "The runner has received a shutdown signal";;
		*) exit 1;;
	'

	run bash -c "bash \"$SCRIPT\" classify_release_failure 2>/dev/null"
	assert_success
	assert_output "failure"
}

@test "report-release-failure: classify files at once when an infra rerun may follow (#1710)" {
	export CHANNELS_JSON='{"npm":{"result":"failure"}}'
	export RUN_ATTEMPT=1
	export MAX_RERUNS=1
	mock_command_multi "gh" '
		*--log-failed*) printf "npm\tUNKNOWN STEP\t%s\n" "error: lost communication with the server";;
		*"/attempts/"*"/jobs"*) echo "$RUNNER_LOSS_JOB";;
		*) exit 1;;
	'

	run bash -c "bash \"$SCRIPT\" classify_release_failure 2>/dev/null"
	assert_success
	assert_output "failure"
	assert_file_contains_literal "$GITHUB_STEP_SUMMARY" "so an automatic re-run may follow. The issue is filed now and closes itself"
}

@test "report-release-failure: classify writes the verdict to GITHUB_OUTPUT" {
	export CHANNELS_JSON='{"npm":{"result":"failure"}}'
	export RUN_ATTEMPT=1
	export MAX_RERUNS=1
	local output_file="${BATS_TEST_TMPDIR}/github-output"
	export GITHUB_OUTPUT="$output_file"
	mock_command_multi "gh" '
		*--log-failed*) printf "npm\tUNKNOWN STEP\t%s\n" "error: lost communication with the server";;
		*"/attempts/"*"/jobs"*) echo "$RUNNER_LOSS_JOB";;
		*) exit 1;;
	'

	run bash -c "bash \"$SCRIPT\" classify_release_failure 2>/dev/null"
	assert_success
	run grep -F "verdict=failure" "$output_file"
	assert_success
	run grep -F "reason=rerun-may-follow" "$output_file"
	assert_success
}

@test "report-release-failure: classify files when the failure does not match an infra signature" {
	export CHANNELS_JSON='{"npm":{"result":"failure"}}'
	export RUN_ATTEMPT=1
	export MAX_RERUNS=1
	mock_command_multi "gh" '
		*--log-failed*) echo "403 Forbidden: npm publish rejected the token";;
		*) exit 1;;
	'

	run bash -c "bash \"$SCRIPT\" classify_release_failure 2>/dev/null"
	assert_success
	assert_output "failure"
}

@test "report-release-failure: classify files when the failed-job logs are unavailable" {
	# Inconclusive is not quiet: a visible duplicate costs less than silence.
	export CHANNELS_JSON='{"npm":{"result":"failure"}}'
	export RUN_ATTEMPT=1
	export MAX_RERUNS=1
	mock_command_multi "gh" '
		*--log-failed*) exit 1;;
		*) exit 1;;
	'

	run bash -c "bash \"$SCRIPT\" classify_release_failure 2>/dev/null"
	assert_success
	assert_output "failure"
}

@test "report-release-failure: classify honors INFRA_SIGNATURES extensions" {
	export CHANNELS_JSON='{"npm":{"result":"failure"}}'
	export RUN_ATTEMPT=1
	export MAX_RERUNS=1
	export INFRA_SIGNATURES=$'my-custom-registry-flake'
	local output_file="${BATS_TEST_TMPDIR}/github-output"
	export GITHUB_OUTPUT="$output_file"
	mock_command_multi "gh" '
		*--log-failed*) printf "npm\tUNKNOWN STEP\t%s\n" "upstream error: my-custom-registry-flake retry me";;
		*"/attempts/"*"/jobs"*) echo "$RUNNER_LOSS_JOB";;
		*) exit 1;;
	'

	run bash -c "bash \"$SCRIPT\" classify_release_failure 2>/dev/null"
	assert_success
	assert_output "failure"
	assert_file_contains_literal "$output_file" "reason=rerun-may-follow"
}

@test "report-release-failure: classify ignores a signature a failed step printed" {
	export CHANNELS_JSON='{"npm":{"result":"failure"}}'
	export RUN_ATTEMPT=1
	export MAX_RERUNS=1
	local output_file="${BATS_TEST_TMPDIR}/github-output"
	export GITHUB_OUTPUT="$output_file"
	export FAILED_STEP_JOB='{"id":1,"name":"npm","conclusion":"failure","steps":[{"number":1,"name":"Run tests","conclusion":"failure"}]}'
	mock_command_multi "gh" '
		*--log-failed*) printf "npm\tUNKNOWN STEP\t%s\n" "error: lost communication with the server";;
		*"/attempts/"*"/jobs"*) echo "$FAILED_STEP_JOB";;
		*) exit 1;;
	'

	run bash -c "bash \"$SCRIPT\" classify_release_failure 2>/dev/null"
	assert_success
	assert_output "failure"
	assert_file_contains_literal "$output_file" "reason=no-infra-signature"
}

@test "report-release-failure: classify reports logs-unavailable when the job listing fails" {
	export CHANNELS_JSON='{"npm":{"result":"failure"}}'
	export RUN_ATTEMPT=1
	export MAX_RERUNS=1
	local output_file="${BATS_TEST_TMPDIR}/github-output"
	export GITHUB_OUTPUT="$output_file"
	mock_command_multi "gh" '
		*--log-failed*) printf "npm\tUNKNOWN STEP\t%s\n" "error: lost communication with the server";;
		*"/attempts/"*"/jobs"*) exit 1;;
		*) exit 1;;
	'

	run bash -c "bash \"$SCRIPT\" classify_release_failure 2>/dev/null"
	assert_success
	assert_output "failure"
	assert_file_contains_literal "$output_file" "reason=logs-unavailable"
}

@test "report-release-failure: classify reports logs-unavailable when the job listing names no job" {
	export CHANNELS_JSON='{"npm":{"result":"failure"}}'
	export RUN_ATTEMPT=1
	export MAX_RERUNS=1
	local output_file="${BATS_TEST_TMPDIR}/github-output"
	export GITHUB_OUTPUT="$output_file"
	mock_command_multi "gh" '
		*--log-failed*) printf "npm\tUNKNOWN STEP\t%s\n" "error: lost communication with the server";;
		*"/attempts/"*"/jobs"*) exit 0;;
		*) exit 1;;
	'

	run bash -c "bash \"$SCRIPT\" classify_release_failure 2>/dev/null"
	assert_success
	assert_output "failure"
	assert_file_contains_literal "$output_file" "reason=logs-unavailable"
}

@test "report-release-failure: classify counts a step-named signature only when that step failed" {
	export CHANNELS_JSON='{"npm":{"result":"failure"}}'
	export RUN_ATTEMPT=1
	export MAX_RERUNS=1
	export INFRA_SIGNATURES=$'Publish\tregistry flake'
	local output_file="${BATS_TEST_TMPDIR}/github-output"
	export GITHUB_OUTPUT="$output_file"
	mock_command_multi "gh" '
		*--log-failed*) printf "npm\tUNKNOWN STEP\t%s\n" "a registry flake";;
		*"/attempts/"*"/jobs"*) echo "$STEP_JOB";;
		*) exit 1;;
	'

	local case step reason
	for case in Publish:rerun-may-follow Lint:no-infra-signature; do
		step="${case%%:*}"
		reason="${case#*:}"
		STEP_JOB="$(jq -nc --arg step "$step" '{id: 1, name: "npm", conclusion: "failure",
			steps: [{number: 1, name: $step, conclusion: "failure"}]}')"
		export STEP_JOB
		: >"$output_file"
		run bash -c "bash \"$SCRIPT\" classify_release_failure 2>/dev/null"
		assert_success
		assert_output "failure"
		assert_file_contains_literal "$output_file" "reason=${reason}"
	done
}

@test "report-release-failure: classify files a run the auto-rerun never re-runs (#1706)" {
	export CHANNELS_JSON='{"npm":{"result":"failure"}}'
	export RUN_ATTEMPT=1
	export MAX_RERUNS=3
	local output_file="${BATS_TEST_TMPDIR}/github-output"
	mock_command_multi "gh" '
		*--log-failed*) printf "npm\tUNKNOWN STEP\t%s\n" "error: lost communication with the server";;
		*"/attempts/"*"/jobs"*) echo "$RUNNER_LOSS_JOB";;
		*) exit 1;;
	'
	local case event ref_type
	# A release event, an unknown event, no event at all, and a push with no
	# ref type: the safety net declines every one, so nothing waits.
	for case in release:tag workflow_run:branch repository_dispatch:branch :branch push: workflow_dispatch:; do
		event="${case%%:*}"
		ref_type="${case#*:}"
		export GITHUB_EVENT_NAME="$event" GITHUB_REF_TYPE="$ref_type" GITHUB_OUTPUT="$output_file"
		: >"$output_file"
		run bash -c "bash \"$SCRIPT\" classify_release_failure 2>/dev/null"
		assert_success
		assert_output "failure"
		run grep -F 'reason=ref-not-rerun' "$output_file"
		assert_success
	done
	# The filed issue says why, not that retries were exhausted.
	run grep -A1 '^	ref-not-rerun)$' "$SCRIPT"
	assert_output --partial "never re-runs a run of this event (#1706), so no further attempt will fire."
}

@test "report-release-failure: classify files a run the auto-rerun may re-run, saying so (#1710)" {
	export CHANNELS_JSON='{"npm":{"result":"failure"}}'
	export RUN_ATTEMPT=1
	export MAX_RERUNS=3
	mock_command_multi "gh" '
		*--log-failed*) printf "npm\tUNKNOWN STEP\t%s\n" "error: lost communication with the server";;
		*"/attempts/"*"/jobs"*) echo "$RUNNER_LOSS_JOB";;
		*) exit 1;;
	'
	local case
	local output_file="${BATS_TEST_TMPDIR}/github-output"
	# Nothing waits any more: every one files, worded as a re-run that may follow.
	for case in push:branch push:tag workflow_dispatch:branch workflow_dispatch:tag schedule:branch pull_request: merge_group:; do
		export GITHUB_EVENT_NAME="${case%%:*}" GITHUB_REF_TYPE="${case#*:}" GITHUB_OUTPUT="$output_file"
		: >"$output_file"
		run bash -c "bash \"$SCRIPT\" classify_release_failure 2>/dev/null"
		assert_success
		assert_output "failure"
		run grep -F 'reason=rerun-may-follow' "$output_file"
		assert_success
	done
}

@test "report-release-failure: classify never promises a re-run by default (max-reruns 0 is opt-in)" {
	export CHANNELS_JSON='{"npm":{"result":"failure"}}'
	export RUN_ATTEMPT=1
	unset MAX_RERUNS
	local output_file="${BATS_TEST_TMPDIR}/github-output"
	export GITHUB_OUTPUT="$output_file"
	# A matching infra signature must still file: nothing will re-run this.
	mock_command_multi "gh" '
		*--log-failed*) printf "npm\tUNKNOWN STEP\t%s\n" "error: lost communication with the server";;
		*"/attempts/"*"/jobs"*) echo "$RUNNER_LOSS_JOB";;
		*) exit 1;;
	'

	run bash -c "bash \"$SCRIPT\" classify_release_failure 2>/dev/null"
	assert_success
	assert_output "failure"
	run grep -F 'reason=budget-exhausted' "$output_file"
	assert_success
}

@test "report-release-failure: classify reports no-infra-signature within budget" {
	export CHANNELS_JSON='{"npm":{"result":"failure"}}'
	export RUN_ATTEMPT=1
	export MAX_RERUNS=3
	local output_file="${BATS_TEST_TMPDIR}/github-output"
	export GITHUB_OUTPUT="$output_file"
	mock_command_multi "gh" '
		*--log-failed*) echo "npm ERR! 403 Forbidden";;
		*) exit 1;;
	'

	run bash -c "bash \"$SCRIPT\" classify_release_failure 2>/dev/null"
	assert_success
	assert_output "failure"
	run grep -F 'reason=no-infra-signature' "$output_file"
	assert_success
}

@test "report-release-failure: classify retries an empty log fetch and reports logs-unavailable" {
	export CHANNELS_JSON='{"npm":{"result":"failure"}}'
	export RUN_ATTEMPT=1
	export MAX_RERUNS=3
	# Real wall clock, kept to about one second: the loop stops once
	# elapsed + retry delay + command timeout would exceed the deadline.
	export GH_CMD_TIMEOUT=1
	export LOG_FETCH_DEADLINE=2
	export LOG_FETCH_RETRY_DELAY=0
	local output_file="${BATS_TEST_TMPDIR}/github-output"
	export GITHUB_OUTPUT="$output_file"
	mock_command_multi "gh" '
		*--log-failed*) echo "fetch" >> "'"${BATS_TEST_TMPDIR}"'/log-fetches"; exit 0;;
		*) exit 1;;
	'

	run bash -c "bash \"$SCRIPT\" classify_release_failure 2>/dev/null"
	assert_success
	assert_output "failure"
	run grep -F 'reason=logs-unavailable' "$output_file"
	assert_success
	# More than one attempt within the deadline: log ingestion can lag.
	run wc -l <"${BATS_TEST_TMPDIR}/log-fetches"
	assert_output --regexp '^[[:space:]]*([2-9]|[1-9][0-9]+)$'
}

@test "report-release-failure: classify files when the channel payload has an unrecognized shape" {
	export RUN_ATTEMPT=1
	export MAX_RERUNS=1
	local output_file="${BATS_TEST_TMPDIR}/github-output"
	export GITHUB_OUTPUT="$output_file"
	mock_command_multi "gh" '*) exit 1;;'

	for payload in 'null' '"pypi"' '{"pypi":"failure"}' '[1]'; do
		export CHANNELS_JSON="$payload"
		: >"$output_file"
		run bash -c "bash \"$SCRIPT\" classify_release_failure 2>/dev/null"
		assert_success
		assert_output "failure"
		run grep -F 'reason=channels-invalid' "$output_file"
		assert_success
	done
}

@test "report-release-failure: notify_release_failure renders an invalid-shape row and the reason wording" {
	export WORKFLOW_KEY=publish-python-release
	export RELEASE_TAG=v1.2.3
	export GITHUB_REF_NAME=v1.2.3
	export FAILURE_REASON=no-infra-signature
	export RUN_ATTEMPT=1
	export MAX_RERUNS=3
	mock_command_multi "gh" '
		*issue*list*) echo "[]";;
		*label*list*) printf 'bug\\nci\\nrelease\\nautomation\\ninfrastructure\\n';;
		*issue*create*)
			while [[ $# -gt 0 ]]; do
				if [[ "$1" == "--body-file" && -n "${2:-}" ]]; then
					cp "$2" "'"${BATS_TEST_TMPDIR}"'/issue-body.md"
				fi
				shift
			done
			echo "https://github.com/lgtm-hq/lgtm-ci/issues/66";;
		*) exit 1;;
	'
	export CHANNELS_JSON='{"pypi":"failure"}'

	run bash "$SCRIPT" notify_release_failure
	assert_success
	run grep -F 'unrecognized channel payload shape' "${BATS_TEST_TMPDIR}/issue-body.md"
	assert_success
	run grep -F 'failed on attempt 1; the failed-job logs match no known transient-infrastructure signature' \
		"${BATS_TEST_TMPDIR}/issue-body.md"
	assert_success
	run grep -F 'retries were exhausted' "${BATS_TEST_TMPDIR}/issue-body.md"
	assert_failure
}

@test "report-release-failure: close_release_failure falls back to the tracking key when the title search is empty" {
	export WORKFLOW_KEY=publish-python-release
	export RELEASE_TAG=v1.2.3
	export GITHUB_REF_NAME=v1.2.3
	# A retitled issue: the title search succeeds with no match, the visible
	# tracking key still finds it.
	LISTING="$(_listing 78 "renamed by hand" '**Tracking key:** `release-failure:publish-python-release:v1.2.3`')"
	export LISTING
	mock_command_multi "gh" '
		*issue*list*in:title*) echo "[]";;
		*issue*list*release-failure:publish-python-release:v1.2.3*) echo "$LISTING";;
		*issue*close*) echo "closed";;
		*) exit 1;;
	'

	run bash "$SCRIPT" close_release_failure
	assert_success
	assert_output --partial "Closed release failure issue #78"
}

@test "report-release-failure: notify_release_failure renders non-string channel fields instead of aborting" {
	export WORKFLOW_KEY=publish-python-release
	export RELEASE_TAG=v1.2.3
	export GITHUB_REF_NAME=v1.2.3
	mock_command_multi "gh" '
		*issue*list*) echo "[]";;
		*label*list*) printf 'bug\\nci\\nrelease\\nautomation\\ninfrastructure\\n';;
		*issue*create*)
			while [[ $# -gt 0 ]]; do
				if [[ "$1" == "--body-file" && -n "${2:-}" ]]; then
					cp "$2" "'"${BATS_TEST_TMPDIR}"'/issue-body.md"
				fi
				shift
			done
			echo "https://github.com/lgtm-hq/lgtm-ci/issues/67";;
		*) exit 1;;
	'
	export CHANNELS_JSON='[{"name":"pypi","result":3,"url":{"x":1}},{"name":7,"result":"failure"}]'

	run bash "$SCRIPT" notify_release_failure
	assert_success
	# A non-string url cannot be a link: it falls back to the run link.
	run grep -F '| pypi | 3 | [run](https://github.com/lgtm-hq/lgtm-ci/actions/runs/12345) | — |' \
		"${BATS_TEST_TMPDIR}/issue-body.md"
	assert_success
	run grep -F '| 7 | failure | [run](https://github.com/lgtm-hq/lgtm-ci/actions/runs/12345) | — |' \
		"${BATS_TEST_TMPDIR}/issue-body.md"
	assert_success
}

@test "report-release-failure: classify rejects a zero command timeout and deadline" {
	export CHANNELS_JSON='{"npm":{"result":"failure"}}'
	export RUN_ATTEMPT=1
	export MAX_RERUNS=3
	export GH_CMD_TIMEOUT=0
	export LOG_FETCH_DEADLINE=0
	export LOG_FETCH_RETRY_DELAY=0
	mock_command_multi "gh" '
		*--log-failed*) printf "npm\tUNKNOWN STEP\t%s\n" "error: lost communication with the server";;
		*"/attempts/"*"/jobs"*) echo "$RUNNER_LOSS_JOB";;
		*) exit 1;;
	'

	# Zero would disable GNU timeout; the defaults apply and the fetch still
	# runs bounded, so a matching signature is classified normally.
	run bash "$SCRIPT" classify_release_failure
	assert_success
	assert_output --partial "GH_CMD_TIMEOUT '0' is not a positive integer; using 60"
	assert_output --partial "LOG_FETCH_DEADLINE '0' is not a positive integer; using 180"
	assert_output --partial "Release-failure verdict: failure (rerun-may-follow)"
}

@test "report-release-failure: write_trigger_summary records the release verdict and reason" {
	export FAILURE_VERDICT=failure
	export FAILURE_REASON=rerun-may-follow
	run bash "$SCRIPT" write_trigger_summary
	assert_success
	run grep -F -- "- **Verdict:** failure (rerun-may-follow)" "$GITHUB_STEP_SUMMARY"
	assert_success

	export FAILURE_VERDICT=failure
	export FAILURE_REASON=no-infra-signature
	: >"$GITHUB_STEP_SUMMARY"
	run bash "$SCRIPT" write_trigger_summary
	assert_success
	run grep -F -- "- **Verdict:** failure (no-infra-signature)" "$GITHUB_STEP_SUMMARY"
	assert_success
}

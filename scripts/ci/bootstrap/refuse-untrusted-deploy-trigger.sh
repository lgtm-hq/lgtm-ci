#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Refuse to build or deploy a Pages site for an untrusted trigger (#1739)
#
# Source of truth for the inline "Refuse an untrusted deploy trigger" step of
# the build job of reusable-deploy-site-with-reports.yml and of the deploy job of
# reusable-deploy-pages.yml. The build job of the first checks
# out the commit it is given and runs the caller's build command, so the
# trigger is judged first: the step has no if:, runs right after the
# harden-runner checks and before the caller checkout, and a refusal fails
# the job, which leaves the deploy job (needs: build) unreachable.
#
# The step runs before any checkout and must never be loaded from the commit
# it judges, so it cannot call this file: it carries a generated copy.
# scripts/ci/bootstrap/sync_inline_blocks.py copies the lines between the
# markers below into the workflow and fails CI on drift. Keep the body
# self-contained (bash builtins only, bash 3.2 compatible).
#
# What is accepted:
#   - push, workflow_dispatch and schedule: the run is of this repository's
#     own workflow file on its own ref. commit-sha is the caller's own choice
#     there and is not judged.
#   - workflow_run, when all of these hold: the triggering run's head
#     repository is present and is this repository (same full name and same
#     id); the event that started the triggering run is push,
#     workflow_dispatch or schedule; the triggering run has a head commit;
#     and commit-sha is empty or is exactly that head commit.
#
#   - each event in MORE_EVENTS, like push, and for a triggering run too. The
#     deploy job of reusable-deploy-pages.yml builds nothing and has always
#     published on any event, so it keeps those that only somebody with write
#     access can cause, such as a release (#2203). deployment is none of them:
#     a preview service with write access makes one for the commit of a pull
#     request, also one from a fork.
#
# What is refused (each a red step with a ::error title):
#   - any other event, pull_request and pull_request_target included;
#   - a workflow_run whose head repository is missing (a deleted fork),
#     malformed, or another repository, such as a fork pull request from a
#     branch with the same name as the deployed one;
#   - a workflow_run started by a pull request event, by another
#     workflow_run, or by any event not listed above;
#   - a workflow_run without a head commit, and a commit-sha that is not
#     that head commit;
#   - a missing or malformed name of this repository, and for workflow_run
#     a missing or malformed id.
#
# Values from the event payload are never printed as they are: a message
# shows at most 100 bytes of one, with every byte outside A-Z a-z 0-9 . _ / -
# as ?, so a value cannot carry a workflow command or a line break.
#
# Environment variables (each from the step's env:, never interpolated):
#   EVENT_NAME             - github.event_name
#   REPOSITORY             - github.repository
#   REPOSITORY_ID          - github.repository_id
#   RUN_HEAD_REPOSITORY    - github.event.workflow_run.head_repository.full_name
#   RUN_HEAD_REPOSITORY_ID - github.event.workflow_run.head_repository.id
#   RUN_EVENT              - github.event.workflow_run.event
#   RUN_HEAD_SHA           - github.event.workflow_run.head_sha
#   COMMIT_SHA             - inputs.commit-sha
#   MORE_EVENTS            - a literal list of event names between blanks, or empty
#
# After editing, run: uv run python scripts/ci/bootstrap/sync_inline_blocks.py

set -euo pipefail

# lgtm-ci-inline:begin refuse-untrusted-deploy-trigger
# Byte semantics for the character classes and ${value:0:100} below.
LC_ALL=C
unsafe='[^A-Za-z0-9._/-]'
# Print a value for a message, quoted, cut to 100 bytes and with every byte
# outside the safe set as ?.
shown() {
	local value="${1:0:100}"
	printf "'%s'" "${value//$unsafe/?}"
}
refuse() {
	printf '::error title=deploy trigger refused::%s. This job stops before its checkout\n' "$1"
	exit 1
}
event="${EVENT_NAME:-}"
repository="${REPOSITORY:-}"
repository_id="${REPOSITORY_ID:-}"
run_repository="${RUN_HEAD_REPOSITORY:-}"
run_repository_id="${RUN_HEAD_REPOSITORY_ID:-}"
run_event="${RUN_EVENT:-}"
run_sha="${RUN_HEAD_SHA:-}"
commit="${COMMIT_SHA:-}"
name_re='^[A-Za-z0-9][A-Za-z0-9_-]*/[A-Za-z0-9._-]+$'
id_re='^[1-9][0-9]{0,18}$'
sha_re='^([0-9a-f]{40}|[0-9a-f]{64})$'
direct="push, workflow_dispatch or schedule"
[[ -z "${MORE_EVENTS:-}" ]] || direct="push, workflow_dispatch, schedule, ${MORE_EVENTS// /, }"
trusted() { [[ "$1" =~ ^[a-z_]+$ && " push workflow_dispatch schedule ${MORE_EVENTS:-} " == *" $1 "* ]]; }

[[ "$repository" =~ $name_re ]] ||
	refuse "this repository's name $(shown "$repository") is missing or malformed"
case "$event" in
workflow_run)
	[[ "$repository_id" =~ $id_re ]] ||
		refuse "this repository's id $(shown "$repository_id") is missing or malformed"
	if [[ ! "$run_repository" =~ $name_re || ! "$run_repository_id" =~ $id_re ]]; then
		line="the triggering run names no usable head repository (name $(shown "$run_repository"),"
		line+=" id $(shown "$run_repository_id")); a run whose origin is unknown is not trusted"
		refuse "$line"
	fi
	if [[ "$run_repository" != "$repository" || "$run_repository_id" != "$repository_id" ]]; then
		line="the triggering run's head repository $(shown "$run_repository") (id"
		line+=" $(shown "$run_repository_id")) is not this repository $(shown "$repository") (id"
		line+=" $(shown "$repository_id")); a run from a fork or another repository is not trusted,"
		line+=" whatever its branch is called"
		refuse "$line"
	fi
	if ! trusted "$run_event"; then
		line="the triggering run was started by the event $(shown "$run_event"); only a run"
		line+=" started by ${direct} is trusted"
		refuse "$line"
	fi
	[[ "$run_sha" =~ $sha_re ]] ||
		refuse "the triggering run's head commit $(shown "$run_sha") is missing or malformed"
	if [[ -n "$commit" && "$commit" != "$run_sha" ]]; then
		line="commit-sha $(shown "$commit") is not the triggering run's head commit"
		line+=" $(shown "$run_sha"); pass github.event.workflow_run.head_sha or leave commit-sha empty"
		refuse "$line"
	fi
	printf 'deploy trigger accepted: workflow_run in %s (triggering run: %s, head commit %s)\n' \
		"$repository" "$run_event" "$run_sha"
	;;
*)
	if trusted "$event"; then
		printf 'deploy trigger accepted: %s in %s\n' "$event" "$repository"
		exit 0
	fi
	line="the event $(shown "$event") is not one this workflow deploys for; it accepts"
	line+=" ${direct}, and workflow_run after one of them in this repository"
	refuse "$line"
	;;
esac
# lgtm-ci-inline:end refuse-untrusted-deploy-trigger

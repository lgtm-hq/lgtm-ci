#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Contract test - jobs that reach lib/testing/results.sh must check out schemas/ (#1370)

load "../../helpers/common"

VALIDATOR="${PROJECT_ROOT}/scripts/ci/quality/validate-results-schema-sparse-checkout.sh"

# Build a fixture repo whose job runs a composite -> script -> parse.sh -> results.sh.
# $1: extra sparse-checkout-extra line(s), already indented and newline-terminated.
_write_fixture() {
	local extra="$1"
	local root="${BATS_TEST_TMPDIR}/repo"
	mkdir -p "${root}/scripts/ci/lib/testing" "${root}/scripts/ci/actions" \
		"${root}/.github/actions/run-thing" "${root}/.github/workflows"
	printf '#!/usr/bin/env bash\n' >"${root}/scripts/ci/lib/testing/results.sh"
	printf '#!/usr/bin/env bash\nsource "$LIB/testing/results.sh"\n' \
		>"${root}/scripts/ci/lib/testing/parse.sh"
	printf '#!/usr/bin/env bash\nsource "$LIB/../lib/testing/parse.sh"\n' \
		>"${root}/scripts/ci/actions/run-thing.sh"
	cat >"${root}/.github/actions/run-thing/action.yml" <<'YAML'
---
name: Run thing
runs:
  using: composite
  steps:
    - shell: bash
      run: $SCRIPTS_DIR/ci/actions/run-thing.sh
YAML
	cat >"${root}/.github/workflows/reusable-thing.yml" <<YAML
---
name: Thing
on:
  workflow_call:
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - name: Checkout lgtm-ci tooling
        uses: ./.lgtm-ci-tooling/.github/actions/checkout-and-harden
        with:
          sparse-checkout-extra: |
            .github/actions/
${extra}            scripts/ci/
      - name: Run thing
        uses: ./.lgtm-ci-tooling/.github/actions/run-thing
YAML
	echo "${root}"
}

@test "results-schema sparse: every repository reusable job reaching results.sh lists schemas/" {
	run "${VALIDATOR}"
	assert_success
	assert_output --partial "OK:"
}

@test "results-schema sparse: flags a transitive results.sh consumer without schemas/" {
	local root
	root="$(_write_fixture "")"
	REPO_ROOT="${root}" run "${VALIDATOR}"
	assert_failure
	assert_output --partial "reusable-thing.yml"
	assert_output --partial "run-thing"
	assert_output --partial "schemas/"
}

@test "results-schema sparse: accepts the same job once schemas/ is listed" {
	local root
	root="$(_write_fixture $'            schemas/\n')"
	REPO_ROOT="${root}" run "${VALIDATOR}"
	assert_success
}

# A fixture repo whose composite stages its tooling and then runs a
# results.sh consumer from the staged copy (#1834). The staging script is a
# runnable stand-in: the validator runs it on a scratch repository. $1 is its
# line for schemas/ (empty: it copies none); ${scratch} is a directory beside
# the staged tree.
_write_staged_fixture() {
	local schemas_copy="$1"
	local root
	root="$(_write_fixture $'            schemas/\n')"
	mkdir -p "${root}/.github/actions/staged-thing"
	{
		printf '#!/usr/bin/env bash\n'
		printf 'set -euo pipefail\n'
		printf 'source_root="${GITHUB_ACTION_PATH%%/.github/actions/*}"\n'
		printf 'staging="${GITHUB_WORKSPACE}/.lgtm-ci-tooling"\n'
		printf 'scratch="${GITHUB_WORKSPACE}/scratch"\n'
		printf 'mkdir -p "$staging" "$scratch"\n'
		printf 'cp -Rp "${source_root}/scripts" "${staging}/scripts"\n'
		printf '%s\n' "$schemas_copy"
		printf 'printf "SCRIPTS_DIR=%%s\\n" "${staging}/scripts" >>"$GITHUB_ENV"\n'
	} >"${root}/scripts/ci/actions/stage-action-tooling.sh"
	cat >"${root}/.github/actions/staged-thing/action.yml" <<'YAML'
---
name: Staged thing
runs:
  using: composite
  steps:
    - shell: bash
      run: bash "${GITHUB_ACTION_PATH}/../../../scripts/ci/actions/stage-action-tooling.sh"
    - shell: bash
      run: bash "$SCRIPTS_DIR/ci/actions/run-thing.sh"
YAML
	echo "${root}"
}

@test "results-schema sparse: flags a staged action when staging does not copy schemas/ (#1834)" {
	local root
	root="$(_write_staged_fixture "")"
	REPO_ROOT="${root}" run "${VALIDATOR}"
	assert_failure
	assert_output --partial "action staged-thing: stages its tooling"
	assert_output --partial "does not copy 'schemas/'"
	refute_output --partial "action run-thing"
}

@test "results-schema sparse: a schemas/ copy to another destination does not count (#1834)" {
	local root
	root="$(_write_staged_fixture 'cp -R "${source_root}/schemas" "${scratch}/unused"')"
	REPO_ROOT="${root}" run "${VALIDATOR}"
	assert_failure
	assert_output --partial "action staged-thing: stages its tooling"
	assert_output --partial "does not copy 'schemas/' beside the staged scripts"
}

@test "results-schema sparse: a schemas/ copy that never runs does not count (#1834)" {
	local root
	root="$(_write_staged_fixture 'if false; then cp -Rp "${source_root}/schemas" "${staging}/schemas"; fi')"
	REPO_ROOT="${root}" run "${VALIDATOR}"
	assert_failure
	assert_output --partial "does not copy 'schemas/' beside the staged scripts"
}

@test "results-schema sparse: a staging script that fails is reported (#1834)" {
	local root
	root="$(_write_staged_fixture 'cp -Rp "${source_root}/schemas" "${staging}/schemas"; exit 3')"
	REPO_ROOT="${root}" run "${VALIDATOR}"
	assert_failure
	assert_output --partial "the staging script failed on a scratch repository (exit 3)"
}

@test "results-schema sparse: accepts a staged action once staging copies schemas/ (#1834)" {
	local root
	root="$(_write_staged_fixture $'\tcp -Rp "${source_root}/schemas" "${staging}/schemas"')"
	REPO_ROOT="${root}" run "${VALIDATOR}"
	assert_success
	assert_output --partial "OK:"
}

# The staged fixture with its staging moved into a sibling composite: the
# parent invokes stage-only (which stages and consumes nothing) and then runs
# the results.sh consumer itself, so the parent holds no direct staging
# reference (lintro review on #1873). $1 as for _write_staged_fixture; $2,
# when set, is a nested `uses:` line stage-only gets as its last step.
_write_nested_staged_fixture() {
	local schemas_copy="$1" back_reference="${2:-}"
	local root
	root="$(_write_staged_fixture "$schemas_copy")"
	rm -r "${root}/.github/actions/staged-thing"
	mkdir -p "${root}/.github/actions/stage-only" "${root}/.github/actions/parent-thing"
	{
		cat <<'YAML'
---
name: Stage only
runs:
  using: composite
  steps:
    - shell: bash
      run: bash "${GITHUB_ACTION_PATH}/../../../scripts/ci/actions/stage-action-tooling.sh"
YAML
		if [[ -n "$back_reference" ]]; then
			printf '    - %s\n' "$back_reference"
		fi
	} >"${root}/.github/actions/stage-only/action.yml"
	cat >"${root}/.github/actions/parent-thing/action.yml" <<'YAML'
---
name: Parent thing
runs:
  using: composite
  steps:
    - uses: ./.github/actions/stage-only
    - shell: bash
      run: bash "$SCRIPTS_DIR/ci/actions/run-thing.sh"
YAML
	echo "${root}"
}

@test "results-schema sparse: flags a parent that stages through a sibling composite and consumes results itself" {
	local root
	root="$(_write_nested_staged_fixture "")"
	REPO_ROOT="${root}" run "${VALIDATOR}"
	assert_failure
	assert_output --partial "action parent-thing: stages its tooling"
	assert_output --partial "does not copy 'schemas/' beside the staged scripts"
	refute_output --partial "action stage-only"
	refute_output --partial "action run-thing"
}

@test "results-schema sparse: a missing staging script reached through a sibling is reported" {
	local root
	root="$(_write_nested_staged_fixture "")"
	rm "$root/scripts/ci/actions/stage-action-tooling.sh"
	REPO_ROOT="$root" run "$VALIDATOR"
	assert_failure
	assert_output --partial "action parent-thing: stages its tooling"
	assert_output --partial "scripts/ci/actions/stage-action-tooling.sh is missing"
}

@test "results-schema sparse: a failing staging script reached through a sibling composite is reported" {
	local root
	root="$(_write_nested_staged_fixture 'cp -Rp "${source_root}/schemas" "${staging}/schemas"; exit 3')"
	REPO_ROOT="${root}" run "${VALIDATOR}"
	assert_failure
	assert_output --partial "action parent-thing: stages its tooling"
	assert_output --partial "the staging script failed on a scratch repository (exit 3)"
}

@test "results-schema sparse: accepts a parent staging through a sibling once staging copies schemas/" {
	local root
	root="$(_write_nested_staged_fixture $'\tcp -Rp "${source_root}/schemas" "${staging}/schemas"')"
	REPO_ROOT="${root}" run "${VALIDATOR}"
	assert_success
	assert_output --partial "OK:"
}

@test "results-schema sparse: a cycle of composites is followed once and still flagged" {
	local root
	root="$(_write_nested_staged_fixture "" "uses: ./.github/actions/parent-thing")"
	REPO_ROOT="${root}" run timeout 60 "${VALIDATOR}"
	assert_failure
	assert_output --partial "action parent-thing: stages its tooling"
	# stage-only now reaches the consumer through parent-thing and stages
	# itself, so it is probed too.
	assert_output --partial "action stage-only: stages its tooling"
}

@test "results-schema sparse: a wrapper script that runs the staging script counts as staging" {
	local root
	root="$(_write_staged_fixture "")"
	printf '#!/usr/bin/env bash\nbash "$(dirname "$0")/stage-action-tooling.sh"\n' \
		>"${root}/scripts/ci/actions/stage-wrapper.sh"
	sed -i.bak 's|actions/stage-action-tooling.sh"$|actions/stage-wrapper.sh"|' \
		"${root}/.github/actions/staged-thing/action.yml"
	run grep -c stage-wrapper.sh "${root}/.github/actions/staged-thing/action.yml"
	assert_output "1"
	REPO_ROOT="${root}" run "${VALIDATOR}"
	assert_failure
	assert_output --partial "action staged-thing: stages its tooling"
}

@test "results-schema sparse: the repository's pytest-results action is a staged results.sh consumer (#1834)" {
	# Without the copy line the real tree must fail, naming the action, so the
	# check above is not vacuous for it.
	local scripts="${BATS_TEST_TMPDIR}/scripts-ci"
	cp -R "${PROJECT_ROOT}/scripts/ci" "$scripts"
	sed -i.bak '/\/schemas" "\${staging}\/schemas"/d' "${scripts}/actions/stage-action-tooling.sh"
	SCRIPTS_CI_DIR="$scripts" run "${VALIDATOR}"
	assert_failure
	assert_output --partial "action pytest-results: stages its tooling"
	refute_output --partial "action prepare-pypi-upload"
}

@test "results-schema sparse: the repository's staging script really stages the schema (#1834)" {
	# The validator ran the real script on a scratch repository; check the
	# same thing directly so a pass is not an artefact of the validator.
	local work="${BATS_TEST_TMPDIR}/stage" env_file
	mkdir -p "${work}/workspace"
	env_file="${work}/github-env"
	: >"$env_file"
	GITHUB_ACTION_PATH="${PROJECT_ROOT}/.github/actions/pytest-results" \
		GITHUB_WORKSPACE="${work}/workspace" GITHUB_ENV="$env_file" \
		run bash "${PROJECT_ROOT}/scripts/ci/actions/stage-action-tooling.sh"
	assert_success
	run sed -n 's/^SCRIPTS_DIR=//p' "$env_file"
	assert_output "${work}/workspace/.lgtm-ci-tooling/scripts"
	run cmp "${PROJECT_ROOT}/schemas/results.v1.json" "${work}/workspace/.lgtm-ci-tooling/schemas/results.v1.json"
	assert_success
}

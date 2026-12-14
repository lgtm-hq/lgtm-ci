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
# results.sh consumer from the staged copy (#1834). $1 is the staging
# script's copy line for schemas/ (empty: it copies none).
_write_staged_fixture() {
	local schemas_copy="$1"
	local root
	root="$(_write_fixture $'            schemas/\n')"
	mkdir -p "${root}/.github/actions/staged-thing"
	{
		printf '#!/usr/bin/env bash\n'
		printf 'cp -Rp "${source_root}/scripts" "${staging}/scripts"\n'
		printf '%s\n' "$schemas_copy"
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

@test "results-schema sparse: accepts a staged action once staging copies schemas/ (#1834)" {
	local root
	root="$(_write_staged_fixture $'\tcp -Rp "${source_root}/schemas" "${staging}/schemas"')"
	REPO_ROOT="${root}" run "${VALIDATOR}"
	assert_success
	assert_output --partial "OK:"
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

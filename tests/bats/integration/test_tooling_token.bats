#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Contract tests for the optional tooling token (#1451)
#
# The rules themselves are unit-tested in tests/python/test_validate_tooling_token.py;
# this file covers the shell entry point and the real tree.

load "../../helpers/common"
load "../../helpers/fake_python"

VALIDATOR="${PROJECT_ROOT}/scripts/ci/quality/validate-tooling-token.sh"
ACTION="${PROJECT_ROOT}/.github/actions/checkout-and-harden/action.yml"
PILOT="${PROJECT_ROOT}/.github/workflows/reusable-semantic-pr-title.yml"
CALLER="${PROJECT_ROOT}/.github/workflows/semantic-pr-title.yml"

# The validator parses YAML; pick an interpreter that has PyYAML.
setup() {
	require_python_yaml
	export PYTHON="${PY}"
}

# Build a tree with a valid composite and one converted reusable.
write_fixture() {
	FIXTURE_WORKFLOWS="${BATS_TEST_TMPDIR}/.github/workflows"
	FIXTURE_ACTIONS="${BATS_TEST_TMPDIR}/.github/actions"
	mkdir -p "${FIXTURE_WORKFLOWS}" "${FIXTURE_ACTIONS}/checkout-and-harden"
	cat >"${FIXTURE_ACTIONS}/checkout-and-harden/action.yml" <<'YAML'
---
name: Checkout and harden
inputs:
  tooling-token:
    required: false
    default: ""
runs:
  using: composite
  steps:
    - name: Checkout lgtm-ci tooling
      uses: actions/checkout@v4
      with:
        path: .lgtm-ci-tooling
        token: ${{ inputs.tooling-token || github.token }}
        persist-credentials: false
YAML
	cat >"${FIXTURE_WORKFLOWS}/reusable-converted.yml" <<'YAML'
---
name: Converted
on:
  workflow_call:
    secrets:
      LGTM_CI_TOOLING_TOKEN:
        required: false
jobs:
  check:
    runs-on: ubuntu-latest
    steps:
      - name: Checkout lgtm-ci tooling
        uses: actions/checkout@v4
        with:
          path: .lgtm-ci-tooling
          token: ${{ secrets.LGTM_CI_TOOLING_TOKEN || github.token }}
          persist-credentials: false
      - name: Checkout and harden
        uses: ./.lgtm-ci-tooling/.github/actions/checkout-and-harden
        with:
          tooling-token: ${{ secrets.LGTM_CI_TOOLING_TOKEN }}
YAML
}

run_fixture() {
	WORKFLOWS_DIR="${FIXTURE_WORKFLOWS}" ACTIONS_DIR="${FIXTURE_ACTIONS}" \
		run "${VALIDATOR}"
}

# Add a reusable that checks out the tooling in flow style, without the token.
write_unconverted() {
	cat >"${FIXTURE_WORKFLOWS}/$1" <<'YAML'
---
name: Unconverted
on:
  workflow_call:
jobs:
  check:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with: {path: .lgtm-ci-tooling, persist-credentials: true}
YAML
}

@test "validate-tooling-token: passes on the repository" {
	run "${VALIDATOR}"
	assert_success
	assert_output --partial "OK: tooling token contract satisfied"
	refute_output --partial "allowlisted"
}

@test "validate-tooling-token: the pilot is converted, App credential included" {
	run grep -cxF "            && (steps.tooling-app-token.outputs.token || 'no-tooling-app-token')" "${PILOT}"
	assert_output "2"
	run grep -cxF '            || secrets.LGTM_CI_TOOLING_TOKEN || github.token }}' "${PILOT}"
	assert_output "1"
	run grep -cxF '            || secrets.LGTM_CI_TOOLING_TOKEN }}' "${PILOT}"
	assert_output "1"
}

@test "validate-tooling-token: every reusable that checks out tooling names the secret" {
	cd "${PROJECT_ROOT}/.github/workflows"
	run bash -c "grep -lE 'path: \\.lgtm-ci-tooling|actions/checkout-and-harden' reusable-*.yml |
		grep -vFxf <(grep -l 'LGTM_CI_TOOLING_TOKEN' reusable-*.yml)"
	assert_output ""
}

@test "validate-tooling-token: no allowlist or baseline is left" {
	run grep -nE 'ALLOWLIST|--allowlist|--baseline' \
		"${VALIDATOR}" "${PROJECT_ROOT}/scripts/ci/quality/validate_tooling_token.py"
	assert_failure 1
}

@test "validate-tooling-token: the composite reads the token only in its checkout" {
	run grep -cF 'inputs.tooling-token' "${ACTION}"
	assert_output "1"
	run grep -F 'token: ${{ inputs.tooling-token || github.token }}' "${ACTION}"
	assert_success
	run grep -E '^        persist-credentials: false$' "${ACTION}"
	assert_success
}

@test "validate-tooling-token: lgtm-ci passes its job token to the pilot" {
	run grep -F 'LGTM_CI_TOOLING_TOKEN: ${{ github.token }}' "${CALLER}"
	assert_success
	run grep -F 'secrets: inherit' "${CALLER}"
	assert_failure 1
}

@test "validate-tooling-token: passes on a converted fixture" {
	write_fixture
	run_fixture
	assert_success
	assert_output "OK: tooling token contract satisfied (1 converted)"
}

@test "validate-tooling-token: names file and line for a checkout without the token" {
	write_fixture
	grep -vF 'token: ${{ secrets.' "${FIXTURE_WORKFLOWS}/reusable-converted.yml" \
		>"${BATS_TEST_TMPDIR}/edited.yml"
	mv "${BATS_TEST_TMPDIR}/edited.yml" "${FIXTURE_WORKFLOWS}/reusable-converted.yml"
	run_fixture
	assert_failure 1
	assert_output --partial "reusable-converted.yml:13: [token] missing"
}

@test "validate-tooling-token: sees a flow-style checkout without the token" {
	write_fixture
	write_unconverted reusable-flow.yml
	run_fixture
	assert_failure 1
	assert_output --partial "reusable-flow.yml:9: [token] missing"
	assert_output --partial "reusable-flow.yml:10: [token] \`persist-credentials\` must be exactly \`false\`, found \`true\`"
}

@test "validate-tooling-token: checks a .yaml reusable and one named otherwise" {
	write_fixture
	write_unconverted reusable-flow.yaml
	write_unconverted called.yml
	run_fixture
	assert_failure 1
	assert_output --partial "reusable-flow.yaml:9: [token] missing"
	assert_output --partial "called.yml:9: [token] missing"
}

@test "validate-tooling-token: fails when the workflows directory is missing" {
	write_fixture
	FIXTURE_WORKFLOWS="${BATS_TEST_TMPDIR}/absent"
	run_fixture
	assert_failure 2
	assert_output --partial "workflows directory not found"
}

# Append one step to the converted fixture's job.
add_step() {
	printf '%s\n' "$@" >>"${FIXTURE_WORKFLOWS}/reusable-converted.yml"
}

@test "validate-tooling-token: a quote or a closing brace does not hide a secrets read" {
	write_fixture
	add_step '      - run: echo leak' '        env:' \
		"          T: \${{ format('}}{0}', toJSON(secrets)) }}"
	run_fixture
	assert_failure 1
	assert_output --partial "reusable-converted.yml:24: [leak] the expression reads the secrets context as a whole or by index"
}

@test "validate-tooling-token: an unconverted reusable may not misuse the token" {
	write_fixture
	cat >"${FIXTURE_WORKFLOWS}/reusable-old.yml" <<'YAML'
---
name: Unconverted
on:
  workflow_call:
jobs:
  check:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with:
          path: .lgtm-ci-tooling
          token: ${{ secrets.LGTM_CI_TOOLING_TOKEN }}
          persist-credentials: true
YAML
	run_fixture
	assert_failure 1
	assert_output --partial "reusable-old.yml:9: [declaration] uses the tooling token but does not declare"
	assert_output --partial "reusable-old.yml:12: [token] \`token\` must be exactly"
	assert_output --partial "reusable-old.yml:13: [token] \`persist-credentials\` must be exactly \`false\`, found \`true\`"
}

@test "validate-tooling-token: the secret does not go to a composite of another repository" {
	write_fixture
	add_step '      - uses: evil/repo/.github/actions/checkout-and-harden@main' \
		'        with:' '          tooling-token: ${{ secrets.LGTM_CI_TOOLING_TOKEN }}'
	run_fixture
	assert_failure 1
	assert_output --partial "reusable-converted.yml:22: [unclassified] \`uses: evil/repo/.github/actions/checkout-and-harden@main\` names checkout-and-harden but is not"
	assert_output --partial "reusable-converted.yml:24: [leak] LGTM_CI_TOOLING_TOKEN may only be declared"
}

@test "validate-tooling-token: the secret does not go to a remote reusable workflow" {
	write_fixture
	cat >"${FIXTURE_WORKFLOWS}/reusable-wrapper.yml" <<'YAML'
---
name: Wrapper
on:
  workflow_call:
    secrets:
      LGTM_CI_TOOLING_TOKEN:
        required: false
jobs:
  inner:
    uses: evil/repo/.github/workflows/reusable-converted.yml@main
    secrets:
      LGTM_CI_TOOLING_TOKEN: ${{ secrets.LGTM_CI_TOOLING_TOKEN }}
YAML
	run_fixture
	assert_failure 1
	assert_output --partial "reusable-wrapper.yml:12: [leak] forwards LGTM_CI_TOOLING_TOKEN to \`evil/repo/.github/workflows/reusable-converted.yml@main\`"
}

@test "validate-tooling-token: another composite may not check out the tooling" {
	write_fixture
	mkdir -p "${FIXTURE_ACTIONS}/stage"
	cat >"${FIXTURE_ACTIONS}/stage/action.yaml" <<'YAML'
---
name: Stage
runs:
  using: composite
  steps:
    - uses: actions/checkout@v4
      with: {path: .lgtm-ci-tooling, token: "${{ inputs.token }}"}
YAML
	run_fixture
	assert_failure 1
	assert_output --partial "stage/action.yaml:6: [composite] \`uses: actions/checkout@v4\` has \`path: .lgtm-ci-tooling\`; only checkout-and-harden may check out the tooling"
}

@test "validate-tooling-token: an unparseable workflow fails whatever its name" {
	write_fixture
	printf '[\n' >"${FIXTURE_WORKFLOWS}/callable.yml"
	run_fixture
	assert_failure 1
	assert_output --partial "callable.yml:2: [yaml] not valid YAML"
}

@test "validate-tooling-token: an empty reusable fails" {
	write_fixture
	: >"${FIXTURE_WORKFLOWS}/reusable-empty.yml"
	run_fixture
	assert_failure 1
	assert_output --partial "reusable-empty.yml:1: [yaml] the file is empty"
}

@test "validate-tooling-token: deeply nested YAML is a parse error, not a traceback" {
	write_fixture
	printf '[%.0s' $(seq 1 50000) >"${FIXTURE_WORKFLOWS}/callable.yml"
	run_fixture
	assert_failure 1
	assert_output --partial "callable.yml:1: [yaml] not valid YAML: nested too deeply to be parsed"
	refute_output --partial "Traceback"
}

@test "validate-tooling-token: an unclassified caller checkout is reported once" {
	write_fixture
	cat >"${FIXTURE_WORKFLOWS}/reusable-caller.yml" <<'YAML'
---
name: Caller checkout
on:
  workflow_call:
jobs:
  check:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with:
          path: ${{ inputs.working-directory }}
YAML
	run_fixture
	assert_failure 1
	assert_output --partial "reusable-caller.yml:11: [unclassified] checkout \`path: \${{ inputs.working-directory }}\` cannot be told apart"
	refute_output --partial "[declaration]"
}

# #1428: the validator needs Python 3.11 or newer.
@test "validate-tooling-token: Python older than 3.11 stops with 69 and runs nothing" {
	local marker="${BATS_TEST_TMPDIR}/ran"
	write_fake_python "${BATS_TEST_TMPDIR}/old-python" "echo ran >>'${marker}'" 3.10.12
	PYTHON="${BATS_TEST_TMPDIR}/old-python" run "${VALIDATOR}"
	assert_failure 69
	assert_output --regexp '^::error::Python 3\.10\.12 at .* is too old'
	assert [ ! -e "$marker" ]
}

@test "validate-tooling-token: a missing interpreter stops with 69" {
	PYTHON=/nonexistent/python3 run "${VALIDATOR}"
	assert_failure 69
	assert_output --regexp '^::error::PYTHON=/nonexistent/python3 is not an executable file'
}

# #1622: the tooling App credential, on a copy of the real pilot and composite.
write_pilot_fixture() {
	FIXTURE_WORKFLOWS="${BATS_TEST_TMPDIR}/.github/workflows"
	FIXTURE_ACTIONS="${BATS_TEST_TMPDIR}/.github/actions"
	mkdir -p "${FIXTURE_WORKFLOWS}" "${FIXTURE_ACTIONS}"
	cp -R "${PROJECT_ROOT}/.github/actions/checkout-and-harden" "${FIXTURE_ACTIONS}/"
	cp "${PILOT}" "${FIXTURE_WORKFLOWS}/"
}

# Replace the first exact occurrence of $1 with $2 in the pilot copy.
edit_pilot() {
	"${PY}" - "${FIXTURE_WORKFLOWS}/$(basename "${PILOT}")" "$1" "$2" <<'PY'
import sys
from pathlib import Path

path, old, new = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
text = path.read_text(encoding="utf-8")
if old not in text:
    sys.exit(f"not in the pilot: {old!r}")
path.write_text(text.replace(old, new, 1), encoding="utf-8")
PY
}

@test "validate-tooling-token: the pilot copy passes with the App credential (#1622)" {
	write_pilot_fixture
	run_fixture
	assert_success
	assert_output "OK: tooling token contract satisfied (1 converted)"
}

@test "validate-tooling-token: a mint with wider permissions fails (#1622)" {
	write_pilot_fixture
	edit_pilot "          permission-contents: read" "          permission-contents: write"
	run_fixture
	assert_failure 1
	assert_output --partial "[app] \`tooling-app-token.with.permission-contents\` must be exactly \`read\`, found \`write\`"
}

@test "validate-tooling-token: a mint for another repository fails (#1622)" {
	write_pilot_fixture
	edit_pilot "          repositories: \${{ steps.tooling-app-target.outputs.repository }}" \
		"          repositories: other-repo"
	run_fixture
	assert_failure 1
	assert_output --partial "[app] \`tooling-app-token.with.repositories\` must be exactly"
}

@test "validate-tooling-token: a later reader of the minted token fails (#1622)" {
	write_pilot_fixture
	edit_pilot "      - name: Prepare semantic PR lists" \
		"      - name: Late reader
        env:
          VALUE: \${{ steps.tooling-app-token.outputs.token }}
        run: echo done
      - name: Prepare semantic PR lists"
	run_fixture
	assert_failure 1
	assert_output --partial "[leak] \`tooling-app-token\` may appear only in the generated tooling App blocks"
}

@test "validate-tooling-token: a mint away from the tooling checkout fails (#1622)" {
	write_pilot_fixture
	edit_pilot "      # lgtm-ci-inline:end tooling-app-mint" \
		"      - name: Between
        run: echo between
      # lgtm-ci-inline:end tooling-app-mint"
	run_fixture
	assert_failure 1
	assert_output --partial "[app] \`tooling-app-target\` and \`tooling-app-token\` must be the two steps right before"
}

@test "validate-tooling-token: another use of an App secret fails (#1622)" {
	write_pilot_fixture
	edit_pilot "      - name: Prepare semantic PR lists" \
		"      - name: Late reader
        env:
          KEY: \${{ secrets.LGTM_CI_TOOLING_APP_PRIVATE_KEY }}
        run: echo done
      - name: Prepare semantic PR lists"
	run_fixture
	assert_failure 1
	assert_output --partial "[leak] \`LGTM_CI_TOOLING_APP_PRIVATE_KEY\` may appear only"
}

@test "validate-tooling-token: a job env that widens the mint fails (#1622)" {
	write_pilot_fixture
	edit_pilot "    env:
      # Every tooling consumer below" "    env:
      INPUT_PERMISSION-issues: write
      # Every tooling consumer below"
	run_fixture
	assert_failure 1
	assert_output --partial "[app] job \`semantic-title\` env may not set \`INPUT_PERMISSION-issues\`"
}

@test "validate-tooling-token: a GITHUB_ENV write before the mint fails (#1622)" {
	write_pilot_fixture
	edit_pilot "      - name: Checkout repository" "      - name: Early
        run: echo 'MODE=fast' >> \"\$GITHUB_ENV\"
      - name: Checkout repository"
	run_fixture
	assert_failure 1
	assert_output --partial "[app] step \`Early\` runs before the tooling App mint and is not a reviewed shape"
}

@test "validate-tooling-token: a job BASH_ENV is refused (#1622)" {
	write_pilot_fixture
	edit_pilot "    env:
      # Every tooling consumer below" "    env:
      BASH_ENV: \${{ github.workspace }}/startup.sh
      # Every tooling consumer below"
	run_fixture
	assert_failure 1
	assert_output --partial "[app] job \`semantic-title\` env may not set \`BASH_ENV\`"
}

@test "validate-tooling-token: a stale mint condition fails (#1622)" {
	write_pilot_fixture
	edit_pilot "LGTM_CI_TOOLING_APP_NEEDED: \${{ (github.event_name != 'merge_group') && 'true' || 'false' }}" \
		"LGTM_CI_TOOLING_APP_NEEDED: \${{ (github.event_name == 'pull_request') && 'true' || 'false' }}"
	run_fixture
	assert_failure 1
	assert_output --partial "[app] \`env.LGTM_CI_TOOLING_APP_NEEDED\` must be exactly"
}

@test "validate-tooling-token: git configuration through the job env is refused (#1622)" {
	write_pilot_fixture
	edit_pilot "    env:
      # Every tooling consumer below" "    env:
      GIT_CONFIG_COUNT: 1
      GIT_CONFIG_KEY_0: filter.review.smudge
      GIT_CONFIG_VALUE_0: cat
      # Every tooling consumer below"
	run_fixture
	assert_failure 1
	assert_output --partial "[app] job \`semantic-title\` env may not set \`GIT_CONFIG_KEY_0\`: only the names on the reviewed list"
}

@test "validate-tooling-token: an OpenSSL configuration in the job env is refused (#1622)" {
	write_pilot_fixture
	edit_pilot "    env:
      # Every tooling consumer below" "    env:
      OPENSSL_CONF: \${{ github.workspace }}/node-openssl.cnf
      # Every tooling consumer below"
	run_fixture
	assert_failure 1
	assert_output --partial "[app] job \`semantic-title\` env may not set \`OPENSSL_CONF\`: only the names on the reviewed list"
}

# The pin scope switch (#1829): global by default; the narrowed tooling scope
# only for another repository, never for the tooling's own.

@test "validate-tooling-token: the tooling scope is refused on the tooling's own repository" {
	LGTM_CI_TOOLING_PIN_SCOPE=tooling run "${VALIDATOR}"
	assert_failure 2
	assert_output "ERROR: LGTM_CI_TOOLING_PIN_SCOPE=tooling is refused when the tooling checks its own repository; its own pins are always held by the global rule"
}

@test "validate-tooling-token: the tooling scope is refused when REPO_ROOT names this checkout" {
	REPO_ROOT="${PROJECT_ROOT}" LGTM_CI_TOOLING_PIN_SCOPE=tooling run "${VALIDATOR}"
	assert_failure 2
	assert_output --partial "is refused when the tooling checks its own repository"
}

@test "validate-tooling-token: an unknown pin scope fails" {
	write_fixture
	REPO_ROOT="${BATS_TEST_TMPDIR}" LGTM_CI_TOOLING_PIN_SCOPE=narrow run_fixture
	assert_failure 2
	assert_output "ERROR: LGTM_CI_TOOLING_PIN_SCOPE must be \`global\` or \`tooling\` (unset or empty means \`global\`), found \`narrow\`"
}

@test "validate-tooling-token: the tooling scope holds a tag pin and says so once" {
	write_fixture
	REPO_ROOT="${BATS_TEST_TMPDIR}" LGTM_CI_TOOLING_PIN_SCOPE=tooling run_fixture
	# The fixture hands a secret to the composite, so its job is held, and
	# its checkout tag is not the tooling's commit; the global default passes it.
	assert_failure 1
	assert_output --partial "uses \`actions/checkout@v4\` in a job that takes the tooling App token"
	run grep -c '^::notice title=tooling pin scope::' <<<"${output}"
	assert_output "1"
}

@test "validate-tooling-token: an empty pin scope is the global default" {
	write_fixture
	LGTM_CI_TOOLING_PIN_SCOPE="" run_fixture
	assert_success
	assert_output "OK: tooling token contract satisfied (1 converted)"
}

@test "validate-tooling-token: overriding both directories cannot opt this checkout in" {
	REPO_ROOT="${BATS_TEST_TMPDIR}" WORKFLOWS_DIR="${PROJECT_ROOT}/.github/workflows" \
		ACTIONS_DIR="${PROJECT_ROOT}/.github/actions" LGTM_CI_TOOLING_PIN_SCOPE=tooling run "${VALIDATOR}"
	assert_failure 2
	assert_output --partial "is refused when the tooling checks its own repository"
}

@test "validate-tooling-token: both scopes report a missing repository the same way" {
	local root="${BATS_TEST_TMPDIR}/missing" scope
	for scope in global tooling; do
		REPO_ROOT="${root}" LGTM_CI_TOOLING_PIN_SCOPE="${scope}" run "${VALIDATOR}"
		assert_failure 2
		assert_output "ERROR: workflows directory not found: ${root}/.github/workflows"
	done
}

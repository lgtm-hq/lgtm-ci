#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Conformance tests for the results.v1 contract (#1080):
#          scripts/ci/lib/testing/results.sh and schemas/results.v1.json.
#          Also the tests of lib/testing/parse/osv.sh.
#
# Only audits write results.v1; test runs write results.v2 (#2123). Every fixture
# of an audit is converted and validated against the schema. The validator is a jq interpreter of the schema file itself (no
# extra binary to pin); the negative cases below prove it rejects what the
# schema forbids.

load "../../../../helpers/common"

SCHEMA="${PROJECT_ROOT}/schemas/results.v1.json"

setup() {
	setup_temp_dir
	# Drop the CI step variables a sharded coverage job exports (#1531).
	scrub_ci_step_env
	export LIB_DIR FIXTURES_DIR SCHEMA
	export GITHUB_OUTPUT="${BATS_TEST_TMPDIR}/github_output"
	: >"$GITHUB_OUTPUT"
}

teardown() {
	teardown_temp_dir
}

# Run a parser wrapper and validate its output; prints the document.
# Usage: _convert <wrapper> <args...>
_convert() {
	local out="${BATS_TEST_TMPDIR}/doc.json"
	bash -c '
		source "$LIB_DIR/testing.sh"
		"$@" >"$0"
	' "$out" "$@"
	bash -c 'source "$LIB_DIR/testing/results.sh"; results_v1_validate "$1"' _ "$out"
	cat "$out"
}

# =============================================================================
# Schema file
# =============================================================================

@test "results.v1 schema: is valid JSON and declares the six required properties" {
	run jq -c '.required' "$SCHEMA"
	assert_success
	assert_output '["tool","status","counts","duration_ms","artifacts","source"]'
}

@test "results_v1_validate: accepts the minimal valid document" {
	run bash -c 'source "$LIB_DIR/testing/results.sh"; results_v1_validate "$FIXTURES_DIR/results/valid-minimal.json"'
	assert_success
	assert_output ""
}

@test "results_v1_validate: reports every missing required property" {
	run bash -c 'source "$LIB_DIR/testing/results.sh"; results_v1_validate "$FIXTURES_DIR/results/invalid-missing-required.json"'
	assert_failure 1
	assert_output --partial '$: missing required property duration_ms'
	assert_output --partial '$.counts: missing required property total'
	assert_output --partial '$.source: missing required property version'
}

@test "results_v1_validate: rejects wrong types, bad enums, ranges, patterns and unknown properties" {
	run bash -c 'source "$LIB_DIR/testing/results.sh"; results_v1_validate "$FIXTURES_DIR/results/invalid-types-and-extras.json"'
	assert_failure 1
	assert_output --partial '$.tool: must be at least 1 character(s)'
	assert_output --partial '$.status: must be one of "passed", "failed", "no-tests", "error"'
	assert_output --partial '$.counts.passed: expected integer, got string'
	assert_output --partial '$.counts.failed: must be >= 0'
	assert_output --partial '$.counts.skipped: expected integer, got number'
	assert_output --partial '$.duration_ms: expected integer, got string'
	assert_output --partial '$: unexpected property coverage'
	assert_output --partial '$.artifacts[0].kind: must match ^[a-z][a-z0-9-]*$'
	assert_output --partial '$.artifacts[0].path: must be at least 1 character(s)'
	assert_output --partial '$: unexpected property summary'
}

@test "results_v1_validate: a file that is not JSON is a hard error (2), not a schema violation" {
	run bash -c 'source "$LIB_DIR/testing/results.sh"; results_v1_validate "$FIXTURES_DIR/results/invalid-not-json.json"'
	assert_failure 2
	assert_output --partial "not valid JSON"
}

@test "results_v1_validate: a missing file is a hard error (2)" {
	run bash -c 'source "$LIB_DIR/testing/results.sh"; results_v1_validate "$BATS_TEST_TMPDIR/absent.json"'
	assert_failure 2
	assert_output --partial "file not found"
}

@test "results_v1_validate: a missing schema is a hard error (2)" {
	run bash -c 'source "$LIB_DIR/testing/results.sh"; RESULTS_V1_SCHEMA=/nonexistent/schema.json results_v1_validate "$FIXTURES_DIR/results/valid-minimal.json"'
	assert_failure 2
	assert_output --partial "schema not found"
	refute_output --partial "add schemas/ to sparse-checkout-extra"
}

@test "results_v1_validate: a missing default schema names the sparse-checkout fix" {
	run bash -c 'source "$LIB_DIR/testing/results.sh"; unset RESULTS_V1_SCHEMA; RESULTS_V1_SCHEMA_DEFAULT=/nonexistent/schema.json results_v1_validate "$FIXTURES_DIR/results/valid-minimal.json"'
	assert_failure 2
	assert_output --partial "schema not found"
	assert_output --partial "add schemas/ to sparse-checkout-extra of the calling job"
}

@test "results_v1_validate: refuses a schema keyword the interpreter does not implement" {
	jq '.properties.tool.oneOf = [{"type": "string"}]' "$SCHEMA" >"${BATS_TEST_TMPDIR}/schema.json"
	run bash -c 'source "$LIB_DIR/testing/results.sh"; results_v1_validate "$FIXTURES_DIR/results/valid-minimal.json" "$1"' _ "${BATS_TEST_TMPDIR}/schema.json"
	assert_failure 2
	assert_output --partial "unsupported schema keyword(s): oneOf"
}

@test "results_v1_validate: resolves local \$ref definitions (artifact items)" {
	jq '.artifacts = [{"kind": "report", "path": "x"}, {"kind": "report"}]' \
		"$FIXTURES_DIR/results/valid-minimal.json" >"${BATS_TEST_TMPDIR}/doc.json"
	run bash -c 'source "$LIB_DIR/testing/results.sh"; results_v1_validate "$1"' _ "${BATS_TEST_TMPDIR}/doc.json"
	assert_failure 1
	assert_output --partial '$.artifacts[1]: missing required property path'
}

@test "results_v1_build: source.version falls back to LGTM_CI_TOOLING_SHA then unknown" {
	run bash -c '
		source "$LIB_DIR/testing/results.sh"
		export RESULTS_TOOL=t RESULTS_RUNNER=r RESULTS_STATUS=passed
		results_v1_build | jq -r .source.version
		LGTM_CI_TOOLING_SHA=abc123 results_v1_build | jq -r .source.version
		LGTM_CI_TOOLING_SHA=abc123 RESULTS_SOURCE_VERSION=explicit results_v1_build | jq -r .source.version
	'
	assert_success
	assert_line --index 0 "unknown"
	assert_line --index 1 "abc123"
	assert_line --index 2 "explicit"
}

@test "results_v1_path: single-leg runners land under default" {
	run bash -c 'source "$LIB_DIR/testing/results.sh"; results_v1_path run-bats-tests ""; echo; results_v1_path run-pytest 3.13'
	assert_success
	assert_line --index 0 "results/run-bats-tests/default/results.json"
	assert_line --index 1 "results/run-pytest/3.13/results.json"
}

@test "conformance: every osv-scanner fixture validates; findings land in failed and total" {
	local f
	for f in "$FIXTURES_DIR"/security/osv-results-*.json; do
		run _convert osv_results_v1 "$f"
		assert_success
		assert_output --partial '"tool": "osv-scanner"'
	done
	run _convert osv_results_v1 "$FIXTURES_DIR/security/osv-results-with-vuln.json"
	run jq -c '{status, counts}' "${BATS_TEST_TMPDIR}/doc.json"
	assert_output '{"status":"failed","counts":{"passed":0,"failed":1,"skipped":0,"total":1}}'
}

@test "conformance: a clean osv-scanner run is passed; a non-zero exit with no findings is error" {
	run _convert osv_results_v1 "$FIXTURES_DIR/security/osv-results-clean.json"
	assert_success
	run jq -r .status "${BATS_TEST_TMPDIR}/doc.json"
	assert_output "passed"
	EXIT_CODE=1 run _convert osv_results_v1 "$FIXTURES_DIR/security/osv-results-clean.json"
	assert_success
	run jq -r .status "${BATS_TEST_TMPDIR}/doc.json"
	assert_output "error"
}

@test "conformance: osv-scanner counts the listed issues when issues_count is smaller, and an unreadable count is error" {
	local file="${BATS_TEST_TMPDIR}/osv.json" body
	# A zero or missing count beside listed issues is failed, never passed.
	for body in '"issues_count": 0, "issues": [{"m": 1}, {"m": 2}]' '"issues": [{"m": 1}, {"m": 2}]' \
		'"issues_count": "x", "issues": [{"m": 1}, {"m": 2}]'; do
		printf '{"results": [{"tool": "osv_scanner", %s}]}\n' "$body" >"$file"
		run _convert osv_results_v1 "$file"
		assert_success
		run jq -r '"\(.status) \(.counts.failed) \(.counts.total)"' "${BATS_TEST_TMPDIR}/doc.json"
		assert_output "failed 2 2"
	done
	# The count wins when it is the larger; a whole-number float is a count.
	printf '%s\n' '{"results": [{"tool": "osv_scanner", "issues_count": 3.0, "issues": []}]}' >"$file"
	run _convert osv_results_v1 "$file"
	assert_success
	run jq -r '"\(.status) \(.counts.failed)"' "${BATS_TEST_TMPDIR}/doc.json"
	assert_output "failed 3"
	# Missing, negative, fractional or text count with nothing listed: error.
	for body in '"success": true' '"issues_count": -1' '"issues_count": 1.5' '"issues_count": "2"' \
		'"issues_count": null, "issues": []'; do
		printf '{"results": [{"tool": "osv_scanner", %s}]}\n' "$body" >"$file"
		run _convert osv_results_v1 "$file"
		assert_success
		run jq -r .status "${BATS_TEST_TMPDIR}/doc.json"
		assert_output "error"
	done
}

@test "results_v1_validate: schema preflight rejects a \$ref carrying sibling constraints" {
	jq '.properties.artifacts.items.minLength = 1' "$SCHEMA" >"${BATS_TEST_TMPDIR}/schema.json"
	run bash -c 'source "$LIB_DIR/testing/results.sh"; results_v1_validate "$FIXTURES_DIR/results/valid-minimal.json" "$1"' _ "${BATS_TEST_TMPDIR}/schema.json"
	assert_failure 2
	assert_output --partial "sibling keyword(s) is not supported: minLength"
}

@test "results_v1_validate: the shipped schema passes its own preflight" {
	run bash -c 'source "$LIB_DIR/testing/results.sh"; results_v1_schema_preflight "$SCHEMA"'
	assert_success
	assert_output ""
}

@test "results_v1_validate: a file holding two concatenated documents is a hard error" {
	cat "$FIXTURES_DIR/results/valid-minimal.json" "$FIXTURES_DIR/results/valid-minimal.json" >"${BATS_TEST_TMPDIR}/two.json"
	run bash -c 'source "$LIB_DIR/testing/results.sh"; results_v1_validate "$1"' _ "${BATS_TEST_TMPDIR}/two.json"
	assert_failure 2
	assert_output --partial "expected exactly one JSON document"
}

@test "results_v1_validate: schema preflight rejects a non-boolean additionalProperties and a non-local \$ref" {
	jq '.properties.source.additionalProperties = {"type": "number"}' "$SCHEMA" >"${BATS_TEST_TMPDIR}/schema.json"
	run bash -c 'source "$LIB_DIR/testing/results.sh"; results_v1_validate "$FIXTURES_DIR/results/valid-minimal.json" "$1"' _ "${BATS_TEST_TMPDIR}/schema.json"
	assert_failure 2
	assert_output --partial "additionalProperties must be a boolean"
	jq '.properties.artifacts.items = {"$ref": "https://example.invalid/artifact.json"}' "$SCHEMA" >"${BATS_TEST_TMPDIR}/schema2.json"
	run bash -c 'source "$LIB_DIR/testing/results.sh"; results_v1_validate "$FIXTURES_DIR/results/valid-minimal.json" "$1"' _ "${BATS_TEST_TMPDIR}/schema2.json"
	assert_failure 2
	assert_output --partial "only local #/\$defs/<name> references are supported"
}

_build() { # NAME=VALUE...
	run env RESULTS_TOOL=osv-scanner RESULTS_RUNNER=run-lintro-audit RESULTS_STATUS=passed "$@" \
		bash -c 'source "$LIB_DIR/testing/results.sh"; results_v1_build'
	assert_success
	printf '%s\n' "$output" >"${BATS_TEST_TMPDIR}/doc.json"
	run bash -c 'source "$LIB_DIR/testing/results.sh"; results_v1_validate "$BATS_TEST_TMPDIR/doc.json"'
	assert_success
}

@test "results_v1_build: emits a schema-valid document from the environment" {
	_build RESULTS_STATUS=failed RESULTS_FINDINGS=3 RESULTS_ARTIFACTS="report=osv.json" RESULTS_SOURCE_VERSION=abc
	run jq -c '[.status, .counts.failed, .counts.total, .artifacts, .source.version]' "${BATS_TEST_TMPDIR}/doc.json"
	assert_output '["failed",3,3,[{"kind":"report","path":"osv.json"}],"abc"]'
}

@test "results_v1_build: findings that are no count, or a report nobody can read, are an error (#1702)" {
	local given
	for given in RESULTS_FINDINGS=-1 RESULTS_FINDINGS=1.5 RESULTS_FINDINGS=x \
		RESULTS_FINDINGS=18446744073709551616 RESULTS_PARSE_STATUS=missing RESULTS_PARSE_STATUS=invalid; do
		_build "$given"
		run jq -r '.status' "${BATS_TEST_TMPDIR}/doc.json"
		assert_output "error"
	done
}

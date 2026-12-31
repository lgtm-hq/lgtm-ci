#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: results.v1 contract helpers (#1080): build and validate the results.json
#          of the audits. Test workflows write results.v2 instead (#2123,
#          scripts/ci/actions/results_report.py).
#
# Usage:
#   source "scripts/ci/lib/testing/results.sh"
#   results_v1_build >results.json          # from the environment below
#   results_v1_validate results.json        # schema check (jq, schemas/results.v1.json)
#
# Builder inputs (environment):
#   RESULTS_TOOL            (required) the audit's tool, such as osv-scanner
#   RESULTS_RUNNER          (required) lgtm-ci runner id, such as run-lintro-audit
#   RESULTS_SOURCE_VERSION  tooling revision (default: LGTM_CI_TOOLING_SHA or "unknown")
#   RESULTS_PARSE_STATUS    ok (default) | missing | invalid - native report state
#   RESULTS_STATUS          (required) passed or failed; a clean scan is passed
#   RESULTS_FINDINGS        number of findings, the failed and total counts (default 0)
#   RESULTS_ARTIFACTS       newline-separated "kind=path" entries (optional)
#
# The status is error when the native report is missing or invalid, or when the
# number of findings is no whole number of at most nine digits: a longer number is
# never read through bash's 64-bit arithmetic, which wraps 2^64 to 0 (#1702).

# Prevent multiple sourcing
[[ -n "${_LGTM_CI_TESTING_RESULTS_LOADED:-}" ]] && return 0
readonly _LGTM_CI_TESTING_RESULTS_LOADED=1

_LGTM_CI_TESTING_RESULTS_DIR="$(cd "$(dirname "${BASH_SOURCE:-$0}")" && pwd)"

# shellcheck source=../github/output.sh
source "$_LGTM_CI_TESTING_RESULTS_DIR/../github/output.sh"

# Schema location: the repository root for a full checkout, which the
# tooling sparse-checkout (schemas/ listed in sparse-checkout-extra) mirrors.
# RESULTS_V1_SCHEMA overrides it.
RESULTS_V1_SCHEMA_DEFAULT="$_LGTM_CI_TESTING_RESULTS_DIR/../../../../schemas/results.v1.json"
export RESULTS_V1_SCHEMA_DEFAULT

# Relative path a runner leg writes its document to.
# Usage: results_v1_path <runner> <matrix-value>
# Output: results/<runner>/<matrix-value>/results.json
results_v1_path() {
	local runner="${1:?runner is required}"
	local leg="${2:-default}"
	[[ -z "$leg" ]] && leg="default"
	printf 'results/%s/%s/results.json' "$runner" "$leg"
}

# Resolve the schema file; prints its path, fails when absent.
results_v1_schema() {
	local schema="${RESULTS_V1_SCHEMA:-$RESULTS_V1_SCHEMA_DEFAULT}"
	if [[ ! -f "$schema" ]]; then
		local hint=""
		if [[ -z "${RESULTS_V1_SCHEMA:-}" ]]; then
			hint=" (add schemas/ to sparse-checkout-extra of the calling job)"
		fi
		echo "results_v1: schema not found: ${schema}${hint}" >&2
		return 1
	fi
	printf '%s' "$schema"
}

# Internal: artifacts array as JSON from RESULTS_ARTIFACTS ("kind=path" lines).
_results_v1_artifacts_json() {
	local line kind path
	local entries="[]"
	while IFS= read -r line; do
		[[ -z "$line" ]] && continue
		kind="${line%%=*}"
		path="${line#*=}"
		[[ -z "$kind" || -z "$path" || "$kind" == "$line" ]] && continue
		entries="$(jq -c --arg kind "$kind" --arg path "$path" '. + [{kind: $kind, path: $path}]' <<<"$entries")"
	done <<<"${RESULTS_ARTIFACTS:-}"
	printf '%s' "$entries"
}

# Build a results.v1 document on stdout from the environment (see header).
results_v1_build() {
	local tool="${RESULTS_TOOL:?RESULTS_TOOL is required}"
	local runner="${RESULTS_RUNNER:?RESULTS_RUNNER is required}"
	local version="${RESULTS_SOURCE_VERSION:-${LGTM_CI_TOOLING_SHA:-unknown}}"
	local status="${RESULTS_STATUS:?RESULTS_STATUS is required}"
	local findings="${RESULTS_FINDINGS:-0}" artifacts
	if [[ "${RESULTS_PARSE_STATUS:-ok}" != ok ]]; then
		status="error"
	fi
	if [[ ! "$findings" =~ ^[0-9]{1,9}$ ]]; then
		status="error"
		findings=0
	fi
	artifacts="$(_results_v1_artifacts_json)"
	jq -n \
		--arg tool "$tool" \
		--arg status "$status" \
		--argjson findings "$((10#$findings))" \
		--argjson artifacts "$artifacts" \
		--arg runner "$runner" \
		--arg version "$version" \
		'{
			tool: $tool,
			status: $status,
			counts: {passed: 0, failed: $findings, skipped: 0, total: $findings},
			duration_ms: 0,
			artifacts: $artifacts,
			source: {runner: $runner, version: $version}
		}'
}

# jq program: a deliberately small JSON Schema interpreter driven by the
# schema file itself, so the schema stays the single source of truth without
# a second validator binary to pin (see docs/workflow-contract.md for why).
# Supported keywords: type, properties, required, additionalProperties
# (false), enum, minimum, maximum, minLength, maxLength, pattern, items,
# maxItems, $ref (local #/$defs/... only). String lengths count characters
# (code points), as JSON Schema does. Any other validation keyword in the schema is an error,
# so a schema edit that this interpreter does not understand fails loudly
# instead of validating nothing.
# shellcheck disable=SC2016 # jq program, not shell expansion
read -r -d '' _RESULTS_V1_JQ_VALIDATOR <<'JQ' || true
def known_keywords:
  ["$schema","$id","$defs","title","description","type","properties",
   "required","additionalProperties","enum","minimum","maximum","minLength",
   "maxLength","pattern","items","maxItems","$ref"];

def resolve($schema; $root):
  if ($schema | type) == "object" and ($schema | has("$ref")) then
    ($schema["$ref"] | ltrimstr("#/") | split("/")) as $p
    | ($root | getpath($p)) as $target
    | if $target == null then error("unresolvable $ref \($schema["$ref"])") else $target end
  else $schema end;

def type_ok($t; $v):
  if $t == "integer" then (($v | type) == "number" and ($v == ($v | floor)))
  elif $t == "number" then ($v | type) == "number"
  else ($v | type) == $t end;

def validate($schema; $v; $path; $root):
  resolve($schema; $root) as $s
  | ($s | keys - known_keywords) as $unknown
  | if ($unknown | length) > 0 then error("unsupported schema keyword(s) at \($path): \($unknown | join(", "))") else . end
  | (
      if ($s | has("type")) then
        ([$s.type] | flatten) as $types
        | if any($types[]; type_ok(.; $v)) then empty
          else "\($path): expected \($types | join("|")), got \($v | type)" end
      else empty end
    ),
    (
      if ($s | has("enum")) and (any($s.enum[]; . == $v) | not) then
        "\($path): must be one of \($s.enum | map(tojson) | join(", "))"
      else empty end
    ),
    (
      if ($s | has("minimum")) and ($v | type) == "number" and $v < $s.minimum then
        "\($path): must be >= \($s.minimum)"
      else empty end
    ),
    (
      if ($s | has("maximum")) and ($v | type) == "number" and $v > $s.maximum then
        "\($path): must be <= \($s.maximum)"
      else empty end
    ),
    (
      if ($s | has("minLength")) and ($v | type) == "string" and ($v | length) < $s.minLength then
        "\($path): must be at least \($s.minLength) character(s)"
      else empty end
    ),
    (
      if ($s | has("maxLength")) and ($v | type) == "string" and ($v | length) > $s.maxLength then
        "\($path): must be at most \($s.maxLength) character(s)"
      else empty end
    ),
    (
      if ($s | has("maxItems")) and ($v | type) == "array" and ($v | length) > $s.maxItems then
        "\($path): must have at most \($s.maxItems) item(s)"
      else empty end
    ),
    (
      if ($s | has("pattern")) and ($v | type) == "string" and (($v | test($s.pattern)) | not) then
        "\($path): must match \($s.pattern)"
      else empty end
    ),
    (
      if ($v | type) == "object" then
        (
          ($s.required // [])[] | . as $name
          | select(($v | has($name)) | not)
          | "\($path): missing required property \($name)"
        ),
        (
          $v | to_entries[] | . as $e
          | if (($s.properties // {}) | has($e.key)) then
              validate($s.properties[$e.key]; $e.value; "\($path).\($e.key)"; $root)
            elif ($s.additionalProperties == false) then
              "\($path): unexpected property \($e.key)"
            else empty end
        )
      else empty end
    ),
    (
      if ($v | type) == "array" and ($s | has("items")) then
        $v | to_entries[] | validate($s.items; .value; "\($path)[\(.key)]"; $root)
      else empty end
    );

[validate($schema; .; "$"; $schema)]
JQ
export _RESULTS_V1_JQ_VALIDATOR

# jq program: preflight the whole schema file, independent of any instance,
# so an unsupported keyword under an optional property the instance omits
# (or a $ref carrying sibling constraints, which this interpreter would
# drop) is a hard error rather than a silently weaker check.
# shellcheck disable=SC2016 # jq program, not shell expansion
read -r -d '' _RESULTS_V1_JQ_PREFLIGHT <<'JQ' || true
def known_keywords:
  ["$schema","$id","$defs","title","description","type","properties",
   "required","additionalProperties","enum","minimum","maximum","minLength",
   "maxLength","pattern","items","maxItems","$ref"];
def schema_nodes:
  .. | objects | select(has("type") or has("$ref") or has("properties") or has("items") or has("enum"));
(
  [schema_nodes | (keys - known_keywords)[]] | unique
  | if length > 0 then "unsupported schema keyword(s): \(join(", "))" else empty end
),
(
  [schema_nodes | select(has("$ref")) | (keys - ["$ref","description"])[]] | unique
  | if length > 0 then "$ref with sibling keyword(s) is not supported: \(join(", "))" else empty end
),
(
  [schema_nodes | select(has("$ref")) | .["$ref"] | select(test("^#/[$]defs/[A-Za-z0-9_-]+$") | not)] | unique
  | if length > 0 then "only local #/$defs/<name> references are supported: \(join(", "))" else empty end
),
(
  [schema_nodes | select(has("additionalProperties")) | .additionalProperties | select(type != "boolean")] | length
  | if . > 0 then "additionalProperties must be a boolean (a schema value would be ignored)" else empty end
)
JQ
export _RESULTS_V1_JQ_PREFLIGHT

# Fail when the schema uses anything the interpreter does not implement.
# Usage: results_v1_schema_preflight <schema>
results_v1_schema_preflight() {
	local schema="${1:?schema is required}"
	local problems
	if ! problems="$(jq -r "$_RESULTS_V1_JQ_PREFLIGHT" "$schema" 2>&1)"; then
		echo "results_v1: schema preflight failed on ${schema}: ${problems}" >&2
		return 2
	fi
	if [[ -n "$problems" ]]; then
		echo "results_v1: schema ${schema}: ${problems}" >&2
		return 2
	fi
	return 0
}

# Validate a results document against the schema.
# Usage: results_v1_validate <file> [schema]
# Returns 0 when valid; 1 with one "<file>: <message>" line per violation on
# stderr; 2 when the file or schema is missing or not JSON.
results_v1_validate() {
	local file="${1:-}"
	local schema="${2:-}"
	if [[ -z "$schema" ]]; then
		schema="$(results_v1_schema)" || return 2
	fi
	if [[ ! -f "$file" ]]; then
		echo "results_v1: file not found: ${file}" >&2
		return 2
	fi
	if ! jq -e 'true' "$file" >/dev/null 2>&1; then
		echo "results_v1: not valid JSON: ${file}" >&2
		return 2
	fi
	# jq would validate each value of a concatenated stream separately.
	if [[ "$(jq -s 'length' "$file" 2>/dev/null)" != "1" ]]; then
		echo "results_v1: expected exactly one JSON document: ${file}" >&2
		return 2
	fi
	results_v1_schema_preflight "$schema" || return 2
	local errors
	if ! errors="$(jq -r --slurpfile schema_doc "$schema" \
		'$schema_doc[0] as $schema | '"$_RESULTS_V1_JQ_VALIDATOR"' | .[]' "$file" 2>&1)"; then
		echo "results_v1: validator failed on ${file}: ${errors}" >&2
		return 2
	fi
	if [[ -n "$errors" ]]; then
		while IFS= read -r line; do
			echo "${file}: ${line}" >&2
		done <<<"$errors"
		return 1
	fi
	return 0
}

# Export functions
export -f results_v1_path results_v1_schema results_v1_build
export -f results_v1_schema_preflight results_v1_validate

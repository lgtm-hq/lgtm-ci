#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Unit tests for scripts/ci/bootstrap/validate-hook-inputs.sh (#1753)
#
# The script is the source of the generated "Validate version update hook
# inputs" blocks in the prepare and version-update-hook jobs of
# reusable-release-version-pr.yml; sync_inline_blocks.py --check keeps both
# copies equal to its body. One test per refusal.

load "../../../helpers/common"

SCRIPT="${PROJECT_ROOT}/scripts/ci/bootstrap/validate-hook-inputs.sh"
APPROVED="registry.npmjs.org:443 release-assets.githubusercontent.com:443"

# Run the validator with a valid hook-hosts call, overridden by NAME=VALUE
# arguments.
validate() {
	# env -i drops kcov's trace variables; pass them on so the script is measured.
	kcov_trace_env
	run env -i "${KCOV_TRACE_ENV[@]}" PATH="$PATH" \
		VERSION_UPDATE_SCRIPT=scripts/bump.sh \
		APPROVED_HOOK_ENDPOINTS="$APPROVED" \
		HOOK_ALLOWED_ENDPOINTS="registry.npmjs.org:443" \
		HOOK_ALLOWED_PATHS=$'package.json\nCHANGELOG.md\n' \
		HOOK_MAX_DIFF_BYTES=4194304 \
		HOOK_MAX_DIFF_FILES=50 \
		HOOK_BUN_VERSION="" \
		HOOK_BUN_VERSION_FILE="" \
		HOOK_NODE_VERSION="" \
		RUNNER_ENVIRONMENT=github-hosted \
		RUNNER_OS=Linux \
		"$@" bash "$SCRIPT"
}

refused() {
	assert_failure 1
	assert_output --partial "::error title=$1::"
}

@test "validate-hook-inputs: a valid call passes" {
	validate
	assert_success
	assert_output --partial "version update hook inputs accepted"
}

@test "validate-hook-inputs: both approved hosts, any whitespace between them" {
	validate HOOK_ALLOWED_ENDPOINTS=$'release-assets.githubusercontent.com:443\n\tregistry.npmjs.org:443\n'
	assert_success
}

@test "validate-hook-inputs: no hook inputs at all passes" {
	validate HOOK_ALLOWED_ENDPOINTS="" HOOK_ALLOWED_PATHS=""
	assert_success
}

# --- C1: approved hosts only -------------------------------------------------

@test "validate-hook-inputs: refuses a host that is not on the approved list" {
	validate HOOK_ALLOWED_ENDPOINTS="evil.example:443"
	refused "hook-allowed-endpoints refused"
	assert_output --partial "evil.example:443 is not on the approved list"
}

@test "validate-hook-inputs: refuses a wildcard" {
	validate HOOK_ALLOWED_ENDPOINTS="*.npmjs.org:443"
	refused "hook-allowed-endpoints refused"
	assert_output --partial "wildcard"
}

@test "validate-hook-inputs: refuses an IPv4 literal" {
	validate HOOK_ALLOWED_ENDPOINTS="104.16.0.35:443"
	refused "hook-allowed-endpoints refused"
	assert_output --partial "IP literal"
}

@test "validate-hook-inputs: refuses an IPv6 literal" {
	validate HOOK_ALLOWED_ENDPOINTS="[2606:4700::6810:1023]:443"
	refused "hook-allowed-endpoints refused"
	assert_output --partial "IP literal"
}

@test "validate-hook-inputs: refuses another port" {
	validate HOOK_ALLOWED_ENDPOINTS="registry.npmjs.org:80"
	refused "hook-allowed-endpoints refused"
	assert_output --partial "only port 443"
}

@test "validate-hook-inputs: refuses a host without a port" {
	validate HOOK_ALLOWED_ENDPOINTS="registry.npmjs.org"
	refused "hook-allowed-endpoints refused"
	assert_output --partial "only port 443"
}

@test "validate-hook-inputs: refuses a scheme" {
	validate HOOK_ALLOWED_ENDPOINTS="https://registry.npmjs.org:443"
	refused "hook-allowed-endpoints refused"
	assert_output --partial "scheme"
}

@test "validate-hook-inputs: refuses a path" {
	validate HOOK_ALLOWED_ENDPOINTS="registry.npmjs.org:443/pkg"
	refused "hook-allowed-endpoints refused"
	assert_output --partial "path"
}

@test "validate-hook-inputs: refuses userinfo" {
	validate HOOK_ALLOWED_ENDPOINTS="user@registry.npmjs.org:443"
	refused "hook-allowed-endpoints refused"
	assert_output --partial "userinfo"
}

@test "validate-hook-inputs: refuses a duplicate" {
	validate HOOK_ALLOWED_ENDPOINTS="registry.npmjs.org:443 registry.npmjs.org:443"
	refused "hook-allowed-endpoints refused"
	assert_output --partial "duplicate"
}

@test "validate-hook-inputs: refuses an uppercase spelling as not canonical" {
	validate HOOK_ALLOWED_ENDPOINTS="Registry.NPMJS.org:443"
	refused "hook-allowed-endpoints refused"
	assert_output --partial "not canonical"
}

@test "validate-hook-inputs: refuses a trailing dot as not canonical" {
	validate HOOK_ALLOWED_ENDPOINTS="registry.npmjs.org.:443"
	refused "hook-allowed-endpoints refused"
	assert_output --partial "not canonical"
}

@test "validate-hook-inputs: refuses a comma-separated list" {
	validate HOOK_ALLOWED_ENDPOINTS="registry.npmjs.org:443,release-assets.githubusercontent.com:443"
	refused "hook-allowed-endpoints refused"
}

@test "validate-hook-inputs: refuses a control character" {
	validate HOOK_ALLOWED_ENDPOINTS=$'registry.npmjs.org:443\r'
	refused "hook-allowed-endpoints refused"
	assert_output --partial "control character"
}

@test "validate-hook-inputs: refuses more entries than the approved list holds" {
	validate APPROVED_HOOK_ENDPOINTS="registry.npmjs.org:443" \
		HOOK_ALLOWED_ENDPOINTS="registry.npmjs.org:443 release-assets.githubusercontent.com:443"
	refused "hook-allowed-endpoints refused"
}

@test "validate-hook-inputs: refuses input longer than 512 bytes" {
	local long
	# One approved host padded with whitespace to 513 bytes.
	long="registry.npmjs.org:443$(printf '%491s' '')"
	[[ "${#long}" -eq 513 ]]
	validate HOOK_ALLOWED_ENDPOINTS="$long"
	refused "hook-allowed-endpoints refused"
	assert_output --partial "512 bytes"
}

@test "validate-hook-inputs: fails closed when the approved list is unreadable" {
	validate APPROVED_HOOK_ENDPOINTS=""
	refused "approved hook hosts unreadable"
}

@test "validate-hook-inputs: refuses a malformed approved list" {
	validate APPROVED_HOOK_ENDPOINTS="*.npmjs.org:443"
	refused "approved hook hosts unreadable"
}

# --- C2: only with a hook ----------------------------------------------------

@test "validate-hook-inputs: refuses hook hosts without a hook" {
	validate VERSION_UPDATE_SCRIPT=""
	refused "hook inputs without a hook"
	assert_output --partial "hook-allowed-endpoints"
}

@test "validate-hook-inputs: refuses a path list without a hook" {
	validate VERSION_UPDATE_SCRIPT="" HOOK_ALLOWED_ENDPOINTS=""
	refused "hook inputs without a hook"
	assert_output --partial "hook-allowed-paths"
}

@test "validate-hook-inputs: refuses a toolchain without a hook" {
	validate VERSION_UPDATE_SCRIPT="" HOOK_ALLOWED_ENDPOINTS="" HOOK_ALLOWED_PATHS="" \
		HOOK_NODE_VERSION=24.11.1
	refused "hook inputs without a hook"
	assert_output --partial "hook-node-version"
}

# --- C3: path list and caps --------------------------------------------------

@test "validate-hook-inputs: refuses hook hosts without a path list" {
	validate HOOK_ALLOWED_PATHS=""
	refused "hook-allowed-paths required"
}

@test "validate-hook-inputs: refuses an absolute path" {
	validate HOOK_ALLOWED_PATHS="/etc/passwd"
	refused "hook-allowed-paths refused"
}

@test "validate-hook-inputs: refuses a .. segment" {
	validate HOOK_ALLOWED_PATHS="docs/../package.json"
	refused "hook-allowed-paths refused"
}

@test "validate-hook-inputs: refuses a . segment" {
	validate HOOK_ALLOWED_PATHS="./package.json"
	refused "hook-allowed-paths refused"
}

@test "validate-hook-inputs: refuses a directory prefix (trailing slash)" {
	validate HOOK_ALLOWED_PATHS="dist/"
	refused "hook-allowed-paths refused"
}

@test "validate-hook-inputs: refuses a glob" {
	validate HOOK_ALLOWED_PATHS="dist/*.js"
	refused "hook-allowed-paths refused"
}

@test "validate-hook-inputs: refuses a path under .github" {
	validate HOOK_ALLOWED_PATHS=".GitHub/workflows/ci.yml"
	refused "hook-allowed-paths refused"
}

@test "validate-hook-inputs: refuses a path under .git" {
	validate HOOK_ALLOWED_PATHS=".git/config"
	refused "hook-allowed-paths refused"
}

@test "validate-hook-inputs: refuses a path under the tooling checkout" {
	validate HOOK_ALLOWED_PATHS=".lgtm-ci-tooling/scripts/ci/x.sh"
	refused "hook-allowed-paths refused"
}

@test "validate-hook-inputs: refuses a duplicate path" {
	validate HOOK_ALLOWED_PATHS=$'package.json\npackage.json'
	refused "hook-allowed-paths refused"
	assert_output --partial "duplicate"
}

@test "validate-hook-inputs: refuses leading whitespace on a path line" {
	validate HOOK_ALLOWED_PATHS=" package.json"
	refused "hook-allowed-paths refused"
}

@test "validate-hook-inputs: refuses a carriage return in the path list" {
	validate HOOK_ALLOWED_PATHS=$'package.json\r\n'
	refused "hook-allowed-paths refused"
}

@test "validate-hook-inputs: refuses more paths than the file cap maximum" {
	local list
	list="$(printf 'f%d\n' {1..501})"
	validate HOOK_ALLOWED_PATHS="$list"
	refused "hook-allowed-paths refused"
	assert_output --partial "500"
}

@test "validate-hook-inputs: refuses a byte cap that is not a positive integer" {
	validate HOOK_MAX_DIFF_BYTES="1.5"
	refused "hook-max-diff-bytes refused"
}

@test "validate-hook-inputs: refuses a byte cap above the hard maximum" {
	validate HOOK_MAX_DIFF_BYTES=16777217
	refused "hook-max-diff-bytes refused"
}

@test "validate-hook-inputs: an empty cap means its default (fix round 1, Sol 3 / Opus M2)" {
	validate HOOK_MAX_DIFF_BYTES="" HOOK_MAX_DIFF_FILES=""
	assert_success
}

@test "validate-hook-inputs: refuses a cap that is only whitespace" {
	validate HOOK_MAX_DIFF_BYTES=" "
	refused "hook-max-diff-bytes refused"
}

@test "validate-hook-inputs: refuses a file cap of zero" {
	validate HOOK_MAX_DIFF_FILES=0
	refused "hook-max-diff-files refused"
}

@test "validate-hook-inputs: refuses a file cap above the hard maximum" {
	validate HOOK_MAX_DIFF_FILES=501
	refused "hook-max-diff-files refused"
}

@test "validate-hook-inputs: accepts both caps at their hard maximum" {
	validate HOOK_MAX_DIFF_BYTES=16777216 HOOK_MAX_DIFF_FILES=500
	assert_success
}

# --- C4: enforced runners only -----------------------------------------------

@test "validate-hook-inputs: refuses hook hosts on a self-hosted runner" {
	validate RUNNER_ENVIRONMENT=self-hosted
	refused "hook-allowed-endpoints needs enforced egress"
}

@test "validate-hook-inputs: refuses hook hosts on a hosted macOS runner" {
	validate RUNNER_OS=macOS
	refused "hook-allowed-endpoints needs enforced egress"
}

@test "validate-hook-inputs: refuses hook hosts on a hosted Windows runner" {
	validate RUNNER_OS=Windows
	refused "hook-allowed-endpoints needs enforced egress"
}

@test "validate-hook-inputs: refuses hook hosts when the runner is unknown" {
	validate RUNNER_ENVIRONMENT="" RUNNER_OS=""
	refused "hook-allowed-endpoints needs enforced egress"
}

@test "validate-hook-inputs: a toolchain alone runs on any runner" {
	validate HOOK_ALLOWED_ENDPOINTS="" HOOK_ALLOWED_PATHS="" RUNNER_OS=macOS \
		HOOK_NODE_VERSION=24.11.1
	assert_success
}

# --- C5: toolchain -----------------------------------------------------------

@test "validate-hook-inputs: accepts exact Bun and Node versions" {
	validate HOOK_BUN_VERSION=1.3.5 HOOK_NODE_VERSION=24.11.1
	assert_success
}

@test "validate-hook-inputs: refuses a Bun range" {
	validate HOOK_BUN_VERSION="1.x"
	refused "hook-bun-version refused"
}

@test "validate-hook-inputs: refuses Bun latest" {
	validate HOOK_BUN_VERSION=latest
	refused "hook-bun-version refused"
}

@test "validate-hook-inputs: refuses a v-prefixed Node version" {
	validate HOOK_NODE_VERSION=v24.11.1
	refused "hook-node-version refused"
}

@test "validate-hook-inputs: refuses a major-only Node version" {
	validate HOOK_NODE_VERSION=24
	refused "hook-node-version refused"
}

@test "validate-hook-inputs: refuses Node lts aliases" {
	validate HOOK_NODE_VERSION="lts/*"
	refused "hook-node-version refused"
}

@test "validate-hook-inputs: refuses a Bun version and a version file together" {
	validate HOOK_BUN_VERSION=1.3.5 HOOK_BUN_VERSION_FILE=package.json
	refused "hook-bun-version refused"
	assert_output --partial "not both"
}

@test "validate-hook-inputs: accepts each version file setup-bun reads" {
	local file
	for file in package.json .bun-version .tool-versions .bumrc web/package.json; do
		validate HOOK_BUN_VERSION_FILE="$file"
		assert_success
	done
}

@test "validate-hook-inputs: refuses a version file setup-bun cannot read" {
	validate HOOK_BUN_VERSION_FILE=bun.lock
	refused "hook-bun-version-file refused"
}

@test "validate-hook-inputs: refuses a version file outside the checkout" {
	validate HOOK_BUN_VERSION_FILE=../package.json
	refused "hook-bun-version-file refused"
}

@test "validate-hook-inputs: refuses an absolute version file" {
	validate HOOK_BUN_VERSION_FILE=/tmp/package.json
	refused "hook-bun-version-file refused"
}

# --- data, not code ------------------------------------------------------------

@test "validate-hook-inputs: treats hostile values as data" {
	# shellcheck disable=SC2016 # the dollars must reach the script unexpanded
	validate HOOK_ALLOWED_ENDPOINTS='$(touch pwned):443' HOOK_ALLOWED_PATHS='$(touch pwned)'
	assert_failure 1
	[[ ! -e pwned ]]
}

@test "validate-hook-inputs: both workflow copies are generated" {
	local copies
	copies="$(grep -cF "lgtm-ci-inline:begin validate-hook-inputs" \
		"${PROJECT_ROOT}/.github/workflows/reusable-release-version-pr.yml")"
	assert_equal "$copies" 2
}

# --- fix round 1: a supplied input must hold entries (Sol 1, Sol 6, Opus M1) ---

@test "validate-hook-inputs: refuses a path list of blank lines with hook hosts (Sol 1)" {
	validate HOOK_ALLOWED_PATHS=$'\n\n'
	refused "hook-allowed-paths refused"
	assert_output --partial "no entries"
}

@test "validate-hook-inputs: refuses a path list of one LF (Opus M1)" {
	validate HOOK_ALLOWED_PATHS=$'\n'
	refused "hook-allowed-paths refused"
	assert_output --partial "no entries"
}

@test "validate-hook-inputs: refuses a blank path list without hook hosts too" {
	validate HOOK_ALLOWED_ENDPOINTS="" HOOK_ALLOWED_PATHS=$'\n\n\n'
	refused "hook-allowed-paths refused"
}

@test "validate-hook-inputs: refuses a host input that is only a space (Sol 6)" {
	validate HOOK_ALLOWED_ENDPOINTS=" "
	refused "hook-allowed-endpoints refused"
	assert_output --partial "no entries"
}

@test "validate-hook-inputs: refuses a host input that is only LFs (Sol 6)" {
	validate HOOK_ALLOWED_ENDPOINTS=$'\n\n'
	refused "hook-allowed-endpoints refused"
	assert_output --partial "no entries"
}

@test "validate-hook-inputs: refuses a host input that is only a tab (Sol 6)" {
	validate HOOK_ALLOWED_ENDPOINTS=$'\t'
	refused "hook-allowed-endpoints refused"
	assert_output --partial "no entries"
}

@test "validate-hook-inputs: whitespace around approved hosts is still accepted" {
	validate HOOK_ALLOWED_ENDPOINTS=$' \tregistry.npmjs.org:443 \n'
	assert_success
}

@test "validate-hook-inputs: refuses .gitattributes and .gitmodules in the path list (Opus F3)" {
	local path
	for path in .gitattributes .gitmodules sub/.gitattributes; do
		validate HOOK_ALLOWED_PATHS="$path"
		refused "hook-allowed-paths refused"
		assert_output --partial "git configuration"
	done
}

# --- Opt-out (#1790): LGTM_CI_EGRESS_POLICY=audit -----------------------------

@test "validate-hook-inputs: opted out, hook hosts run on any runner with a warning" {
	local runner
	for runner in self-hosted/Linux github-hosted/macOS github-hosted/Windows github-hosted/Linux; do
		validate EGRESS_POLICY=audit RUNNER_ENVIRONMENT="${runner%/*}" RUNNER_OS="${runner#*/}"
		assert_success
		assert_output --partial "::warning title=hook-allowed-endpoints not enforced::egress is not blocked (LGTM_CI_EGRESS_POLICY is audit), so the hook can reach any host"
		assert_output --partial "version update hook inputs accepted"
	done
}

@test "validate-hook-inputs: opted out, the host checks, paths and caps still apply" {
	validate EGRESS_POLICY=audit RUNNER_ENVIRONMENT=self-hosted HOOK_ALLOWED_ENDPOINTS="evil.example:443"
	refused "hook-allowed-endpoints refused"
	validate EGRESS_POLICY=audit RUNNER_ENVIRONMENT=self-hosted HOOK_ALLOWED_PATHS=""
	refused "hook-allowed-paths required"
	validate EGRESS_POLICY=audit HOOK_ALLOWED_PATHS=".github/workflows/x.yml"
	refused "hook-allowed-paths refused"
	validate EGRESS_POLICY=audit HOOK_MAX_DIFF_FILES=501
	refused "hook-max-diff-files refused"
}

@test "validate-hook-inputs: any other policy keeps the runner refusal" {
	local policy
	for policy in block Audit "" none; do
		validate EGRESS_POLICY="$policy" RUNNER_ENVIRONMENT=self-hosted
		refused "hook-allowed-endpoints needs enforced egress"
	done
}

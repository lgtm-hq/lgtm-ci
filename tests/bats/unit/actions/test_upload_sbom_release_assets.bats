#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Runner expressions and workflow text intentionally use literal quotes.
# Bats isolates each test environment, including exported variables.
# shellcheck disable=SC2016,SC2030,SC2031
# Purpose: Unit tests for scripts/ci/actions/upload-sbom-release-assets.sh and
# the checks it runs first in scripts/ci/actions/sbom_release_plan.py and
# scripts/ci/actions/sbom_release_inputs.py (#1750).

load "../../../helpers/common"

bats_require_minimum_version 1.5.0

SCRIPT="${PROJECT_ROOT}/scripts/ci/actions/upload-sbom-release-assets.sh"
PLAN="${PROJECT_ROOT}/scripts/ci/actions/sbom_release_plan.py"
GENERATOR="${PROJECT_ROOT}/scripts/ci/actions/generate-sbom-release-assets.sh"

setup() {
	setup_temp_dir
	export GH_TOKEN="fixture"
	export GITHUB_RUN_ID=123
	export WORKFLOW_REPOSITORY=owner/tooling
	WORKFLOW_SHA="$(printf 'a%.0s' {1..40})"
	export WORKFLOW_SHA
	unset SOURCE_RUN_ID PRODUCER_SHA SBOM_ARCHIVE
	# The pre-#1960 behaviour: keyless on a confirmed public repository.
	export VERIFICATION=keyless REPOSITORY_VISIBILITY=public REPOSITORY_PRIVATE=false
	unset ALLOWED_ENDPOINTS
	export GH_REPO="owner/repo"
	export RELEASE_TAG="v1.2.3"
	export ARTIFACT_NAME="sbom"
	export SBOM_ARTIFACT_DIR="${BATS_TEST_TMPDIR}/sbom-artifact"
	export RUNNER_TEMP="${BATS_TEST_TMPDIR}/runner-temp"
	unset ARTIFACT_ID EXPECTED_FILES EXPECTED_DIGESTS REPLACE_EXISTING_ASSETS \
		REQUIRE_EXPECTED_DIGESTS GITHUB_STEP_SUMMARY
	mkdir -p "${SBOM_ARTIFACT_DIR}" "${RUNNER_TEMP}"
	_stub_gh
}

teardown() {
	teardown_temp_dir
}

# Stub gh: records every call, answers the two release reads from files the
# test can rewrite, and serves asset bodies from GH_STUB_DIR/asset-<id>.
_stub_gh() {
	export GH_STUB_DIR="${BATS_TEST_TMPDIR}/gh-stub"
	export GH_CALLS="${BATS_TEST_TMPDIR}/gh-calls"
	mkdir -p "${GH_STUB_DIR}" "${BATS_TEST_TMPDIR}/bin"
	: >"${GH_CALLS}"
	printf '{"apiUrl":"https://api.github.com/repos/owner/repo/releases/42","tagName":"%s"}\n' \
		"${RELEASE_TAG}" >"${GH_STUB_DIR}/view.json"
	printf '[]\n' >"${GH_STUB_DIR}/assets.json"
	cat >"${BATS_TEST_TMPDIR}/bin/gh" <<'EOF'
#!/usr/bin/env bash
printf '%s\n' "$*" >>"${GH_CALLS}"
case "$1 $2" in
"release view")
	if [[ -n "${GH_STUB_MUTATE:-}" ]]; then
		printf 'rewritten after staging\n' >"${GH_STUB_MUTATE}"
	fi
	if [[ -n "${GH_STUB_VIEW_FAIL:-}" ]]; then
		echo "HTTP 502: Bad Gateway" >&2
		exit 1
	fi
	cat "${GH_STUB_DIR}/view.json"
	;;
"api repos/{owner}/{repo}/git/ref/tags/"*)
	[[ -z "${GH_STUB_MISSING_TAG:-}" ]] || exit 1
	printf '{"ref":"refs/tags/%s","object":{"type":"commit","sha":"%s"}}\n' \
		"$RELEASE_TAG" "$(printf 'b%.0s' {1..40})"
	;;
"api --paginate")
	if [[ -n "${GH_STUB_ASSETS_FAIL:-}" ]]; then
		echo "HTTP 500" >&2
		exit 1
	fi
	cat "${GH_STUB_DIR}/assets.json"
	;;
"api -H")
	if [[ ! -f "${GH_STUB_DIR}/asset-${4##*/}" ]]; then
		echo 'gh: Get "https://assets.example.invalid/missing?sig=secret" (HTTP 404)' >&2
		exit 1
	fi
	cat "${GH_STUB_DIR}/asset-${4##*/}"
	;;
"attestation verify")
	# Accepts only a GitHub attestation bundle that names the file's digest,
	# and only without the public-good instance (#1960). Like gh 2.108, it
	# reads --bundle only from a .json or .jsonl path.
	[[ " $* " == *" --no-public-good "* && "$4" == --bundle ]] || exit 98
	case "$5" in
	*.json | *.jsonl) ;;
	*)
		echo "Error: bundle file extension not supported, must be json or jsonl" >&2
		exit 1
		;;
	esac
	# The stub bundle is the statement itself; print it as gh's verified
	# statement once the file's digest is one of its subjects (by any name).
	python3 -c '
import hashlib, json, sys
statement = json.load(open(sys.argv[2], encoding="utf-8"))
sha = hashlib.sha256(open(sys.argv[1], "rb").read()).hexdigest()
if sha not in {s["digest"]["sha256"] for s in statement["subject"]}:
    sys.exit("digest not attested")
pin, commit = "a" * 40, "b" * 40
cert = {
    "buildSignerURI": "https://github.com/owner/tooling/.github/workflows/reusable-sbom.yml@" + pin,
    "buildSignerDigest": pin,
    "sourceRepositoryURI": "https://github.com/owner/repo",
    "sourceRepositoryDigest": commit,
    "runInvocationURI": "https://github.com/owner/repo/actions/runs/123/attempts/1",
}
result = {"signature": {"certificate": cert}, "statement": statement}
print(json.dumps([{"verificationResult": result}]))
' "$3" "$5"
	;;
"release upload")
	printf '%s\n' "${PWD}" >"${GH_STUB_DIR}/upload-cwd"
	# As gh does: a file argument is `path#label`, split at the first `#`.
	for arg in "$@"; do
		arg="${arg%%#*}"
		[[ -f "$arg" ]] || continue
		python3 -c 'import hashlib,sys; print(hashlib.sha256(open(sys.argv[1],"rb").read()).hexdigest() + "  " + sys.argv[1].rsplit("/",1)[1])' \
			"$arg" >>"${GH_STUB_DIR}/uploaded"
	done
	if [[ " $* " == *" --clobber "* ]]; then
		[[ -z "${GH_STUB_FAIL_CLOBBER:-}" ]] || exit 1
	else
		[[ -z "${GH_STUB_FAIL_NEW:-}" ]] || { echo "https://cdn.invalid/file?sig=secret" >&2; exit 1; }
	fi
	;;
*)
	echo "unexpected gh call: $*" >&2
	exit 99
	;;
esac
EOF
	cat >"${BATS_TEST_TMPDIR}/bin/cosign" <<'EOF'
#!/usr/bin/env bash
set -eu
printf '%s\n' "$*" >>"${GH_STUB_DIR}/cosign"
[[ -z "${GH_TOKEN:-}" && "$1" == verify-blob && "$2" == --bundle && "$3" == "${12}.bundle" ]]
[[ "$4" == --certificate-identity && "$5" == "https://github.com/owner/tooling/.github/workflows/reusable-sbom.yml@$(printf 'a%.0s' {1..40})" ]]
[[ "$6" == --certificate-oidc-issuer && "$7" == https://token.actions.githubusercontent.com ]]
[[ "$8" == --certificate-github-workflow-repository && "$9" == owner/repo ]]
[[ "${10}" == --certificate-github-workflow-sha && "${11}" == "$(printf 'b%.0s' {1..40})" ]]
[[ "${12}" != "$SBOM_ARTIFACT_DIR/"* && "${12##*/}" != "${FAIL_COSIGN:-}" ]]
EOF
	chmod +x "${BATS_TEST_TMPDIR}/bin/gh" "${BATS_TEST_TMPDIR}/bin/cosign"
	export PATH="${BATS_TEST_TMPDIR}/bin:${PATH}"
}

_sha() {
	python3 -c 'import hashlib,sys; print(hashlib.sha256(open(sys.argv[1],"rb").read()).hexdigest())' "$1"
}

# The default artifact of reusable-sbom.yml's release-assets mode, two formats.
_single_pair() {
	printf '{"spdxVersion":"SPDX-2.3"}\n' >"${SBOM_ARTIFACT_DIR}/sbom.spdx.json"
	python3 -I "$HELPERS_DIR/sbom_bundle.py" "$SBOM_ARTIFACT_DIR/sbom.spdx.json"
}

_default_artifact() {
	printf '{"spdxVersion":"SPDX-2.3"}\n' >"${SBOM_ARTIFACT_DIR}/sbom.spdx.json"
	printf '{"bomFormat":"CycloneDX"}\n' >"${SBOM_ARTIFACT_DIR}/sbom.cyclonedx.json"
	python3 -I "$HELPERS_DIR/sbom_bundle.py" "$SBOM_ARTIFACT_DIR"/*.json
}

_digests_of_artifact() {
	local f
	for f in "${SBOM_ARTIFACT_DIR}"/*; do
		printf '%s  %s\n' "$(_sha "$f")" "$(basename "$f")"
	done
}

_existing_asset() { # name id digest-or-null
	local digest="null"
	[[ "$3" == "null" ]] || digest="\"sha256:$3\""
	printf '[{"name":"%s","id":%s,"state":"uploaded","digest":%s}]\n' "$1" "$2" "$digest" \
		>"${GH_STUB_DIR}/assets.json"
}

_existing_pair() {
	local digest
	digest="$(_sha "$SBOM_ARTIFACT_DIR/sbom.spdx.json.bundle")"
	python3 - "$GH_STUB_DIR/assets.json" "$digest" <<'PYTHON'
import json, sys
from pathlib import Path
path = Path(sys.argv[1])
assets = json.loads(path.read_text())
assets.append(dict(name="sbom.spdx.json.bundle",id=8,state="uploaded",digest="sha256:"+sys.argv[2]))
path.write_text(json.dumps(assets))
PYTHON
}

assert_no_upload() {
	run grep -c '^release upload' "${GH_CALLS}"
	assert_output "0"
}

assert_no_gh_call() {
	run cat "${GH_CALLS}"
	refute_output
}

@test "upload-sbom-release-assets.sh: fails without GH_TOKEN" {
	run env -u GH_TOKEN bash "$SCRIPT"
	assert_failure
	assert_output --partial "GH_TOKEN is required"
}

# The upload job has no caller checkout, so gh cannot fall back to a git
# remote; the script refuses to run rather than fail inside gh (#935).
@test "upload-sbom-release-assets.sh: fails without GH_REPO" {
	run env -u GH_REPO bash "$SCRIPT"
	assert_failure
	assert_output --partial "GH_REPO is required"
}

@test "upload-sbom-release-assets.sh: fails when artifact dir missing" {
	run env SBOM_ARTIFACT_DIR="${BATS_TEST_TMPDIR}/missing" bash "$SCRIPT"
	assert_failure
	assert_output --partial "SBOM artifact directory not found"
}

@test "upload-sbom-release-assets.sh: fails when no files present" {
	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "No SBOM files found in downloaded artifact 'sbom'"
	assert_no_upload
}

# Golden: a caller that sets none of the #1750 inputs and uploads the default
# artifact to a release without those assets sees exactly the old output.
@test "upload-sbom-release-assets.sh: default artifact output is unchanged (golden)" {
	_default_artifact
	run --separate-stderr bash "$SCRIPT"
	assert_success
	assert_output "Uploaded 4 SBOM file(s) to release v1.2.3"
	run grep '^release upload' "${GH_CALLS}"
	assert_output --regexp '^release upload -- v1\.2\.3 \./sbom\.cyclonedx\.json \./sbom\.cyclonedx\.json\.bundle \./sbom\.spdx\.json \./sbom\.spdx\.json\.bundle$'
	refute_output --partial "--clobber"
}

@test "upload-sbom-release-assets.sh: looks up the release with the tag after --" {
	_default_artifact
	run bash "$SCRIPT"
	assert_success
	run head -n 2 "${GH_CALLS}"
	assert_line --index 0 "release view --json apiUrl,tagName -- v1.2.3"
	assert_line --index 1 "api --paginate repos/{owner}/{repo}/releases/42/assets?per_page=100"
}

@test "upload-sbom-release-assets.sh: rejects a nested path" {
	_default_artifact
	mkdir -p "${SBOM_ARTIFACT_DIR}/nested"
	printf 'c' >"${SBOM_ARTIFACT_DIR}/nested/sbom.syft.json"
	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "'nested/sbom.syft.json' is in a subdirectory; nested paths are rejected"
	assert_output --partial "'nested' is a directory; nested paths are not accepted"
	assert_no_gh_call
}

@test "upload-sbom-release-assets.sh: rejects a symlink" {
	_default_artifact
	ln -s /etc/hostname "${SBOM_ARTIFACT_DIR}/sbom.syft.json"
	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "'sbom.syft.json' is a symlink; only regular files are accepted"
	assert_no_gh_call
}

@test "upload-sbom-release-assets.sh: rejects a non-regular file" {
	_default_artifact
	mkfifo "${SBOM_ARTIFACT_DIR}/sbom.syft.json"
	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "'sbom.syft.json' is not a regular file"
	assert_no_gh_call
}

@test "upload-sbom-release-assets.sh: rejects a duplicate basename" {
	_default_artifact
	mkdir -p "${SBOM_ARTIFACT_DIR}/copy"
	printf 'other' >"${SBOM_ARTIFACT_DIR}/copy/sbom.spdx.json"
	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "the artifact names the same release asset more than once: 'sbom.spdx.json', 'sbom.spdx.json'"
	assert_no_gh_call
}

@test "upload-sbom-release-assets.sh: rejects a name with a leading -" {
	_default_artifact
	printf 'x' >"${SBOM_ARTIFACT_DIR}/--clobber"
	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "artifact entry '--clobber' has a name that starts with '-'"
	assert_no_gh_call
}

@test "upload-sbom-release-assets.sh: rejects a name with a control character" {
	_default_artifact
	printf 'x' >"${SBOM_ARTIFACT_DIR}/evil"$'\n'"::warning::x"
	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "'evil\\x0a\\x3a\\x3awarning\\x3a\\x3ax' has a name that contains a control character"
	refute_output --partial $'\n::warning::x'
	assert_no_gh_call
}

@test "upload-sbom-release-assets.sh: rejects a name with a path separator" {
	_default_artifact
	printf 'x' >"${SBOM_ARTIFACT_DIR}/a\\sbom.spdx.json"
	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "contains a path separator"
	assert_no_gh_call
}

@test "upload-sbom-release-assets.sh: rejects an expected-files entry with a path separator" {
	_default_artifact
	run env EXPECTED_FILES="sbom.spdx.json ../x" bash "$SCRIPT"
	assert_failure
	assert_output --partial "expected-files entry '../x' contains a path separator"
	assert_no_gh_call
}

@test "upload-sbom-release-assets.sh: rejects a file not on the expected list" {
	_default_artifact
	printf 'tarball' >"${SBOM_ARTIFACT_DIR}/package-1.2.3.tgz"
	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "'package-1.2.3.tgz' is not an expected SBOM file name"
	assert_no_gh_call
}

@test "upload-sbom-release-assets.sh: rejects a bundle without its SBOM file" {
	printf 'b' >"${SBOM_ARTIFACT_DIR}/sbom.spdx.json.bundle"
	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "'sbom.spdx.json.bundle' is a bundle without its SBOM file"
	assert_no_gh_call
}

@test "upload-sbom-release-assets.sh: expected-files narrows the signed pairs" {
	_default_artifact
	rm "$SBOM_ARTIFACT_DIR"/sbom.cyclonedx.*
	run env EXPECTED_FILES=$'sbom.spdx.json\nsbom.spdx.json.bundle' bash "$SCRIPT"
	assert_success
	assert_line "Uploaded 2 SBOM file(s) to release v1.2.3"
}

@test "upload-sbom-release-assets.sh: expected-files cannot authorize unrelated replacements" {
	printf 'package' >"$SBOM_ARTIFACT_DIR/package.tgz"
	_existing_asset "package.tgz" 7 "$(printf '%064d' 1)"
	run env EXPECTED_FILES="package.tgz package.tgz.bundle" REPLACE_EXISTING_ASSETS=true bash "$SCRIPT"
	assert_failure
	assert_output --partial "outside the SBOM allowlist"
	assert_no_gh_call
}

@test "upload-sbom-release-assets.sh: matching expected-digests uploads" {
	_default_artifact
	run env EXPECTED_DIGESTS="$(_digests_of_artifact)" bash "$SCRIPT"
	assert_success
	assert_line "Uploaded 4 SBOM file(s) to release v1.2.3"
	refute_output --partial "expected-digests is not set"
}

@test "upload-sbom-release-assets.sh: digest mismatch fails before upload" {
	_default_artifact
	local digests
	digests="$(_digests_of_artifact)"
	printf 'tampered\n' >"${SBOM_ARTIFACT_DIR}/sbom.spdx.json"
	run env EXPECTED_DIGESTS="$digests" bash "$SCRIPT"
	assert_failure
	assert_output --partial "SHA-256 of 'sbom.spdx.json' is $(_sha "${SBOM_ARTIFACT_DIR}/sbom.spdx.json")"
	assert_output --partial "the artifact differs from the verified bytes"
	assert_no_gh_call
}

@test "upload-sbom-release-assets.sh: a listed file missing from the artifact fails" {
	_default_artifact
	local digests
	digests="$(_digests_of_artifact)"
	rm "${SBOM_ARTIFACT_DIR}"/sbom.cyclonedx.json*
	run env EXPECTED_DIGESTS="$digests" bash "$SCRIPT"
	assert_failure
	assert_output --partial "'sbom.cyclonedx.json.bundle' is listed in expected-digests but missing from the artifact"
	assert_no_gh_call
}

@test "upload-sbom-release-assets.sh: an unlisted file present in the artifact fails" {
	_default_artifact
	local digests
	digests="$(_digests_of_artifact)"
	printf 'extra' >"${SBOM_ARTIFACT_DIR}/sbom.syft.json"
	python3 -I "$HELPERS_DIR/sbom_bundle.py" "$SBOM_ARTIFACT_DIR/sbom.syft.json"
	run env EXPECTED_DIGESTS="$digests" bash "$SCRIPT"
	assert_failure
	assert_output --partial "artifact file 'sbom.syft.json' is not listed in expected-digests"
	assert_no_gh_call
}

@test "upload-sbom-release-assets.sh: a malformed expected-digests line fails" {
	_default_artifact
	run env EXPECTED_DIGESTS="$(_digests_of_artifact | tr 'a-f' 'A-F')" bash "$SCRIPT"
	assert_failure
	assert_output --partial "expected-digests line 1 is not '<64 lowercase hex>  <name>'"
	assert_no_gh_call
}

@test "upload-sbom-release-assets.sh: an expected-digests name outside expected-files fails" {
	_default_artifact
	run env EXPECTED_DIGESTS="$(printf '%064d  package.tgz' 0)" bash "$SCRIPT"
	assert_failure
	assert_output --partial "expected-digests lists 'package.tgz', which is not in expected-files"
	assert_no_gh_call
}

# #1750 acceptance: the caller verified one artifact, the uploader got another
# (a re-run uploaded a second artifact of the same name). Nothing is uploaded
# and the release's existing assets are not touched.
@test "upload-sbom-release-assets.sh: artifact changed after the caller's check uploads nothing" {
	_default_artifact
	local digests
	digests="$(_digests_of_artifact)"
	printf '{"spdxVersion":"SPDX-2.3","poisoned":true}\n' >"${SBOM_ARTIFACT_DIR}/sbom.spdx.json"
	printf 'other bundle\n' >"${SBOM_ARTIFACT_DIR}/sbom.spdx.json.bundle"
	_existing_asset "sbom.spdx.json" 7 "$(printf '%064d' 1)"
	run env EXPECTED_DIGESTS="$digests" bash "$SCRIPT"
	assert_failure
	assert_output --partial "SHA-256 of 'sbom.spdx.json' is"
	assert_output --partial "SHA-256 of 'sbom.spdx.json.bundle' is"
	assert_no_upload
	run grep -cE 'release (upload|delete)|--method|-X' "${GH_CALLS}"
	assert_output "0"
}

@test "upload-sbom-release-assets.sh: identical existing asset is a no-op (API digest)" {
	_single_pair
	_existing_asset "sbom.spdx.json" 7 "$(_sha "${SBOM_ARTIFACT_DIR}/sbom.spdx.json")"
	_existing_pair
	run bash "$SCRIPT"
	assert_success
	assert_output --partial "sbom.spdx.json: identical asset already on release v1.2.3; not uploaded"
	assert_output --partial "Uploaded 0 SBOM file(s) to release v1.2.3"
	assert_no_upload
}

@test "upload-sbom-release-assets.sh: identical existing asset without API digest is downloaded and hashed" {
	_single_pair
	cp "${SBOM_ARTIFACT_DIR}/sbom.spdx.json" "${GH_STUB_DIR}/asset-7"
	_existing_asset "sbom.spdx.json" 7 null
	_existing_pair
	run bash "$SCRIPT"
	assert_success
	assert_output --partial "identical asset already on release v1.2.3"
	run grep -F 'api -H Accept: application/octet-stream repos/{owner}/{repo}/releases/assets/7' "${GH_CALLS}"
	assert_success
	assert_no_upload
}

@test "upload-sbom-release-assets.sh: different existing asset fails without opt-in" {
	_default_artifact
	_existing_asset "sbom.spdx.json" 7 "$(printf '%064d' 1)"
	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "already has an asset 'sbom.spdx.json' with different bytes; set replace-existing-assets: true"
	assert_no_upload
}

@test "upload-sbom-release-assets.sh: different existing asset is replaced with opt-in" {
	_default_artifact
	_existing_asset "sbom.spdx.json" 7 "$(printf '%064d' 1)"
	run env REPLACE_EXISTING_ASSETS=true bash "$SCRIPT"
	assert_success
	assert_line "Uploaded 4 SBOM file(s) to release v1.2.3"
	run grep '^release upload' "${GH_CALLS}"
	assert_line --index 0 --regexp '^release upload -- v1\.2\.3 .*sbom\.cyclonedx\.json .*sbom\.cyclonedx\.json\.bundle .*sbom\.spdx\.json\.bundle$'
	assert_line --index 1 --regexp '^release upload --clobber -- v1\.2\.3 \./sbom\.spdx\.json$'
}

@test "upload-sbom-release-assets.sh: an asset differing only in case fails" {
	_default_artifact
	_existing_asset "SBOM.spdx.json" 7 "$(printf '%064d' 1)"
	run env REPLACE_EXISTING_ASSETS=true bash "$SCRIPT"
	assert_failure
	assert_output --partial "has an asset 'SBOM.spdx.json' stored as 'sbom.spdx.json'"
	assert_no_upload
}

@test "upload-sbom-release-assets.sh: an unreadable existing asset digest fails" {
	_default_artifact
	printf '[{"name":"sbom.spdx.json","id":7,"state":"uploaded","digest":"md5:abc"}]\n' \
		>"${GH_STUB_DIR}/assets.json"
	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "the asset list is unreadable"
	assert_no_upload
}

@test "upload-sbom-release-assets.sh: other release assets are left alone" {
	_default_artifact
	_existing_asset "package-1.2.3.tgz" 9 "$(printf '%064d' 1)"
	run bash "$SCRIPT"
	assert_success
	run grep -c 'package-1.2.3.tgz' "${GH_CALLS}"
	assert_output "0"
}

@test "upload-sbom-release-assets.sh: rejects bad tag forms before any gh call" {
	_default_artifact
	local tag
	for tag in "-v1" "--clobber" "v1..2" "v1.lock" "v1." "v 1" "v1"$'\n'"x" "/v1" "foo.lock/bar" "a//b" ".v1" "v1@{1}" "v1~1" "v1^" "v1:x" "v1?" "v1*" "v1[" "a\\b"; do
		: >"${GH_CALLS}"
		run env RELEASE_TAG="$tag" bash "$SCRIPT"
		assert_failure
		assert_output --partial "::error::release-tag '"
		assert_no_gh_call
	done
	run env RELEASE_TAG="-v1" bash "$SCRIPT"
	assert_output --partial "starts with '-' and could be read as a flag"
	run env RELEASE_TAG="v1"$'\t' bash "$SCRIPT"
	assert_output --partial "contains a control character"
}

@test "upload-sbom-release-assets.sh: accepts tags with path segments and @" {
	_default_artifact
	local tag
	for tag in "pkg/v1.2.3+build" "pkg@1.2.3" "@scope/pkg@1.0.0"; do
		export RELEASE_TAG="$tag"
		_stub_gh
		run bash "$SCRIPT"
		assert_success
		assert_line "Uploaded 4 SBOM file(s) to release ${tag}"
	done
}

@test "upload-sbom-release-assets.sh: an API error on the release lookup fails closed" {
	_default_artifact
	run env GH_STUB_VIEW_FAIL=1 bash "$SCRIPT"
	assert_failure
	assert_output --partial "gh release view failed (exit 1): "
	# The stub is a bash script. Under kcov its trace shares stderr with its
	# message, and the bounded, escaped detail then holds only trace lines; the
	# message text is asserted where kcov is not collecting.
	if [[ -z "${KCOV_BASH_XTRACEFD:-}" ]]; then
		assert_output --partial "HTTP 502\\x3a Bad Gateway"
	fi
	assert_output --partial "cannot read release 'v1.2.3' in owner/repo: it does not exist yet, or the API failed or denied the read"
	assert_no_upload
}

@test "upload-sbom-release-assets.sh: a release answer for another tag fails closed" {
	_default_artifact
	printf '{"apiUrl":"https://api.github.com/repos/owner/repo/releases/42","tagName":"v9"}\n' \
		>"${GH_STUB_DIR}/view.json"
	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "gh release view returned an unreadable answer"
	assert_no_upload
}

@test "upload-sbom-release-assets.sh: an API error on the asset list fails closed" {
	_default_artifact
	run env GH_STUB_ASSETS_FAIL=1 bash "$SCRIPT"
	assert_failure
	assert_output --partial "gh api --paginate failed (exit 1)"
	assert_no_upload
}

@test "upload-sbom-release-assets.sh: an unreadable asset list fails closed" {
	_default_artifact
	printf '[{"name":"x"}]\n' >"${GH_STUB_DIR}/assets.json"
	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "the asset list is unreadable"
	assert_no_upload
}

@test "upload-sbom-release-assets.sh: an empty asset list answer fails closed" {
	_default_artifact
	: >"${GH_STUB_DIR}/assets.json"
	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "the asset list is unreadable"
	assert_no_upload
}

@test "upload-sbom-release-assets.sh: uploads the hashed copies, not the download" {
	_default_artifact
	run bash "$SCRIPT"
	assert_success
	run grep '^release upload' "${GH_CALLS}"
	refute_output --partial "${SBOM_ARTIFACT_DIR}"
	# gh is given bare names and runs inside the staging directory.
	run cat "${GH_STUB_DIR}/upload-cwd"
	assert_output --regexp '/runner-temp/sbom-upload\.[A-Za-z0-9_]+/files$'
}

@test "sbom_release_plan.py: check-inputs rejects a malformed artifact-id" {
	run env ARTIFACT_ID=12x python3 -I "$PLAN" check-inputs
	assert_failure
	assert_output --partial "artifact-id '12x' is not a decimal artifact ID from 1 to 9007199254740991"
	run env ARTIFACT_ID=123456 python3 -I "$PLAN" check-inputs
	assert_success
}

@test "sbom_release_plan.py: check-inputs rejects a non-boolean replace-existing-assets" {
	run env REPLACE_EXISTING_ASSETS=yes python3 -I "$PLAN" check-inputs
	assert_failure
	assert_output --partial "replace-existing-assets 'yes' is not true or false"
}

@test "sbom_release_plan.py: check-inputs needs an artifact name or ID" {
	run env ARTIFACT_NAME= python3 -I "$PLAN" check-inputs
	assert_failure
	assert_output --partial "artifact-name is empty: set artifact-name or artifact-id"
}

# The default list must name what reusable-sbom.yml really writes: every
# sbom_release_filename() name in the generator, plus each one's .bundle.
@test "sbom_release_plan.py: default expected files match the generator's names" {
	local generated
	generated="$(sed -n 's|^[[:space:]]*echo "\${output_dir}/\(sbom\.[a-z.]*\)"$|\1|p' "$GENERATOR" | sort)"
	[[ -n "$generated" ]]
	run python3 -I "$PLAN" defaults
	assert_success
	local expected
	expected="$(printf '%s\n' "$generated" | sed 'p;s/$/.bundle/' | sort)"
	assert_equal "$(printf '%s\n' "$output" | sort)" "$expected"
}

# --- Fix round 1 (#1750 reviews) ---

# Sol M1 / Opus M1: only the empty default turns the digest check off.
@test "upload-sbom-release-assets.sh: an expected-digests value with no digest line fails" {
	_default_artifact
	local value
	for value in $'\n' "  " $'\t' $'\r\n' $'\n\n'; do
		: >"${GH_CALLS}"
		run env EXPECTED_DIGESTS="$value" bash "$SCRIPT"
		assert_failure
		assert_output --partial "::error::expected-digests"
		assert_no_gh_call
	done
	run env EXPECTED_DIGESTS=$'\n' bash "$SCRIPT"
	assert_output --partial "expected-digests is set but holds no digest line"
	run env EXPECTED_DIGESTS=$'\r\n' bash "$SCRIPT"
	assert_output --partial "expected-digests contains a carriage return"
}

@test "upload-sbom-release-assets.sh: require-expected-digests makes an empty value fail" {
	_default_artifact
	run env REQUIRE_EXPECTED_DIGESTS=true EXPECTED_DIGESTS= bash "$SCRIPT"
	assert_failure
	assert_output --partial "expected-digests is empty but require-expected-digests is true"
	assert_no_gh_call
	run env REQUIRE_EXPECTED_DIGESTS=true EXPECTED_DIGESTS="$(_digests_of_artifact)" bash "$SCRIPT"
	assert_success
}

@test "sbom_release_plan.py: check-inputs rejects a non-boolean require-expected-digests" {
	run env REQUIRE_EXPECTED_DIGESTS=1 python3 -I "$PLAN" check-inputs
	assert_failure
	assert_output --partial "require-expected-digests '1' is not true or false"
}

@test "upload-sbom-release-assets.sh: an unbound upload says so in the log and the summary" {
	_default_artifact
	export GITHUB_STEP_SUMMARY="${BATS_TEST_TMPDIR}/summary.md"
	run --separate-stderr bash "$SCRIPT"
	assert_success
	assert_output "Uploaded 4 SBOM file(s) to release v1.2.3"
	[[ "$stderr" == *"::notice::expected-digests is not set"* ]]
	[[ "$stderr" == *"::notice::artifact-id is not set: the newest artifact named 'sbom'"* ]]
	run cat "${GITHUB_STEP_SUMMARY}"
	assert_line --partial "- expected-digests is not set"
	assert_line --partial "- artifact-id is not set"
}

@test "upload-sbom-release-assets.sh: a fully bound upload prints no binding notice" {
	_default_artifact
	run env ARTIFACT_ID=123 EXPECTED_DIGESTS="$(_digests_of_artifact)" bash "$SCRIPT"
	assert_success
	refute_output --partial "::notice::"
}

@test "upload-sbom-release-assets.sh: an expected-files value with no name fails" {
	_default_artifact
	run env EXPECTED_FILES=$' \n\t' bash "$SCRIPT"
	assert_failure
	assert_output --partial "expected-files is set but names no file"
	assert_no_gh_call
}

# Sol M2: the tag rule is git's, plus the leading '-' refusal.
@test "sbom_release_plan.py: tag verdicts match git check-ref-format" {
	command -v git >/dev/null || skip "git is not installed"
	local tag git_ok
	for tag in v1.2.3 _v1 +v1 rélease-1 'v1;rm' 'v1#2' release=1 pkg@1.2.3 @scope/pkg@1 @ \
		foo.lock/bar foo/bar.lock v1..2 v1. .v1 a/.b 'a//b' /v1 v1/ 'v1@{1}' 'v 1' v1~1 'v1^' \
		v1:x 'v1?' 'v1*' 'v1[' 'a\b' $'v1\x7f'; do
		git_ok=0
		git check-ref-format "refs/tags/${tag}" || git_ok=1
		run env RELEASE_TAG="$tag" python3 -I "$PLAN" check-inputs
		if ((git_ok == 0)); then
			assert_success
		else
			assert_failure
			assert_output --partial "::error::release-tag '"
		fi
	done
}

@test "upload-sbom-release-assets.sh: uploads to tags git accepts" {
	_default_artifact
	local tag
	for tag in _v1 +v1 rélease-1; do
		export RELEASE_TAG="$tag"
		_stub_gh
		run bash "$SCRIPT"
		assert_success
		assert_line "Uploaded 4 SBOM file(s) to release ${tag}"
		run grep -c -- "^release upload -- ${tag} " "${GH_CALLS}"
		assert_output "1"
	done
}

# Sol M3: names must already be what GitHub stores.
@test "upload-sbom-release-assets.sh: rejects expected names GitHub would rewrite" {
	local name
	for name in sbom.spdx.json. sbom..spdx.json; do
		rm -f "${SBOM_ARTIFACT_DIR:?}"/*
		printf '{}' >"${SBOM_ARTIFACT_DIR}/${name}"
		: >"${GH_CALLS}"
		run env EXPECTED_FILES="$name" bash "$SCRIPT"
		assert_failure
		assert_output --partial "expected-files entry '${name}' is not a canonical release asset name; GitHub would store it as 'sbom.spdx.json'"
		assert_no_gh_call
	done
}

@test "upload-sbom-release-assets.sh: rejects an artifact file GitHub would rename" {
	_default_artifact
	printf '{}' >"${SBOM_ARTIFACT_DIR}/sbom.syft.json."
	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "artifact entry 'sbom.syft.json.' has a name that is not a canonical release asset name"
	assert_no_gh_call
}

@test "upload-sbom-release-assets.sh: rejects expected names that collide as assets" {
	_default_artifact
	run env EXPECTED_FILES="sbom.spdx.json SBOM.spdx.json" bash "$SCRIPT"
	assert_failure
	assert_output --partial "expected-files names the same release asset more than once: 'sbom.spdx.json', 'SBOM.spdx.json'"
	assert_no_gh_call
}

@test "upload-sbom-release-assets.sh: a release listing two assets with one name fails" {
	_default_artifact
	printf '[{"name":"SBOM.spdx.json","id":7,"state":"uploaded","digest":null},' >"${GH_STUB_DIR}/assets.json"
	printf '{"name":"sbom.spdx.json","id":8,"state":"uploaded","digest":null}]\n' >>"${GH_STUB_DIR}/assets.json"
	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "lists 'SBOM.spdx.json' and 'sbom.spdx.json', which name the same asset"
	assert_no_upload
}

# Sol S1 / Opus S1: publication is not atomic; a failed call fails the job.
@test "upload-sbom-release-assets.sh: a failed new-file upload stops before any replacement" {
	_default_artifact
	_existing_asset "sbom.spdx.json" 7 "$(printf '%064d' 1)"
	run env REPLACE_EXISTING_ASSETS=true GH_STUB_FAIL_NEW=1 bash "$SCRIPT"
	refute_output --partial "sig=secret"
	assert_failure
	refute_output --partial "Uploaded"
	run grep -c '^release upload -- ' "${GH_CALLS}"
	assert_output "1"
	run grep -c -- '--clobber' "${GH_CALLS}"
	assert_output "0"
}

@test "upload-sbom-release-assets.sh: a failed replacement fails the job" {
	_default_artifact
	_existing_asset "sbom.spdx.json" 7 "$(printf '%064d' 1)"
	run env REPLACE_EXISTING_ASSETS=true GH_STUB_FAIL_CLOBBER=1 bash "$SCRIPT"
	assert_failure
	refute_output --partial "Uploaded"
	run grep -c '^release upload' "${GH_CALLS}"
	assert_output "2"
}

# Opus S2: an asset a failed upload left behind.
@test "upload-sbom-release-assets.sh: a half-uploaded asset gets its own message" {
	_default_artifact
	printf '[{"name":"sbom.spdx.json","id":7,"state":"starter","digest":null}]\n' >"${GH_STUB_DIR}/assets.json"
	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "has an incomplete asset 'sbom.spdx.json' (state starter): a failed or still running upload; once no other run is uploading, delete it or set replace-existing-assets: true"
	assert_no_upload
}

@test "upload-sbom-release-assets.sh: a half-uploaded asset is replaced with opt-in, unread" {
	_default_artifact
	printf '[{"name":"sbom.spdx.json","id":7,"state":"starter","digest":null}]\n' >"${GH_STUB_DIR}/assets.json"
	run env REPLACE_EXISTING_ASSETS=true bash "$SCRIPT"
	assert_success
	run grep -c 'releases/assets/7' "${GH_CALLS}"
	assert_output "0"
	run grep -- '--clobber' "${GH_CALLS}"
	assert_output --regexp ' \./sbom\.spdx\.json$'
}

# Sol S3 / Opus N2: malformed asset fields never reach the replace decision.
@test "upload-sbom-release-assets.sh: a malformed asset state fails even with opt-in" {
	_default_artifact
	local asset
	for asset in '{"name":"sbom.spdx.json","id":7,"state":"unknown","digest":"bad"}' \
		'{"name":"sbom.spdx.json","id":7,"state":"unknown","digest":null}' \
		'{"name":"sbom.spdx.json","id":true,"state":"uploaded","digest":null}' \
		'{"name":"sbom.spdx.json","id":0,"state":"uploaded","digest":null}'; do
		printf '[%s]\n' "$asset" >"${GH_STUB_DIR}/assets.json"
		: >"${GH_CALLS}"
		run env REPLACE_EXISTING_ASSETS=true bash "$SCRIPT"
		assert_failure
		assert_output --partial "the asset list is unreadable"
		assert_no_upload
	done
}

# Sol S4 / Opus N3: download-artifact's parseInt is exact only to 2^53-1.
@test "sbom_release_plan.py: artifact-id is bounded to JavaScript's safe integers" {
	run env ARTIFACT_ID=9007199254740991 python3 -I "$PLAN" check-inputs
	assert_success
	local id
	for id in 9007199254740992 18446744073709551615 0 007 -1 1,2; do
		run env ARTIFACT_ID="$id" python3 -I "$PLAN" check-inputs
		assert_failure
		assert_output --partial "is not a decimal artifact ID from 1 to 9007199254740991"
	done
}

# Opus S6: the report-mode sentinel says what to do.
@test "sbom_release_plan.py: artifact-id none names report mode" {
	run env ARTIFACT_ID=none python3 -I "$PLAN" check-inputs
	assert_failure
	assert_output --partial "artifact-id 'none' is 'none': reusable-sbom.yml ran in report mode"
}

# Sol S5: the name is optional when an ID selects the artifact.
@test "upload-sbom-release-assets.sh: ID-only mode needs no artifact name" {
	_default_artifact
	run env ARTIFACT_ID=123 ARTIFACT_NAME= bash "$SCRIPT"
	assert_success
	assert_line "Uploaded 4 SBOM file(s) to release v1.2.3"
	run env -u ARTIFACT_NAME ARTIFACT_ID=123 bash "$SCRIPT"
	assert_success
	run env ARTIFACT_NAME= bash "$SCRIPT"
	assert_failure
	assert_output --partial "artifact-name is empty: set artifact-name or artifact-id"
}

# Opus S4: a file swapped for a symlink after the scan is a clean error.
@test "sbom_release_plan.py: a file swapped for a symlink before staging fails cleanly" {
	mkdir -p "${BATS_TEST_TMPDIR}/staging"
	ln -s /etc/hosts "${SBOM_ARTIFACT_DIR}/sbom.spdx.json"
	run python3 -I -c '
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import sbom_release_plan as plan
try:
    plan.stage(Path(sys.argv[2]), names=["sbom.spdx.json"], staging=Path(sys.argv[3]))
except plan.CheckError:
    sys.exit(1)
' "${PROJECT_ROOT}/scripts/ci/actions" "${SBOM_ARTIFACT_DIR}" "${BATS_TEST_TMPDIR}/staging"
	assert_failure 1
	assert_output --partial "::error::artifact file 'sbom.spdx.json' changed during the check"
	refute_output --partial "Traceback"
}

# Opus S5: more pages, another repository, bytes really uploaded.
@test "upload-sbom-release-assets.sh: a conflict on the second asset page fails" {
	_default_artifact
	{
		printf '[{"name":"other.txt","id":5,"state":"uploaded","digest":null}]\n'
		printf '[{"name":"sbom.spdx.json","id":7,"state":"uploaded","digest":"sha256:%064d"}]\n' 1
	} >"${GH_STUB_DIR}/assets.json"
	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "already has an asset 'sbom.spdx.json' with different bytes"
	assert_no_upload
}

@test "upload-sbom-release-assets.sh: a release of another repository fails closed" {
	_default_artifact
	printf '{"apiUrl":"https://api.github.com/repos/other/repo/releases/42","tagName":"v1.2.3"}\n' \
		>"${GH_STUB_DIR}/view.json"
	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "gh release view returned an unreadable answer"
	assert_no_upload
}

@test "upload-sbom-release-assets.sh: the bytes uploaded are the bytes hashed" {
	_default_artifact
	local digests
	digests="$(_digests_of_artifact)"
	run env EXPECTED_DIGESTS="$digests" GH_STUB_MUTATE="${SBOM_ARTIFACT_DIR}/sbom.spdx.json" bash "$SCRIPT"
	assert_success
	run grep -c 'rewritten after staging' "${SBOM_ARTIFACT_DIR}/sbom.spdx.json"
	assert_output "1"
	run sort "${GH_STUB_DIR}/uploaded"
	assert_output "$(printf '%s\n' "$digests" | sort)"
}

# Opus N4: an '&' in the temp path must not alter the upload paths.
@test "upload-sbom-release-assets.sh: an ampersand in RUNNER_TEMP is kept" {
	_default_artifact
	export RUNNER_TEMP="${BATS_TEST_TMPDIR}/a&b"
	mkdir -p "${RUNNER_TEMP}"
	run bash "$SCRIPT"
	assert_success
	run wc -l <"${GH_STUB_DIR}/uploaded"
	assert_output --regexp '^ *4$'
}

@test "upload-sbom-release-assets.sh: a failed asset download fails closed" {
	_default_artifact
	_existing_asset "sbom.spdx.json" 7 null
	run env REPLACE_EXISTING_ASSETS=true bash "$SCRIPT"
	assert_failure
	assert_output --partial "gh api -H failed (exit 1)"
	refute_output --partial "sig=secret"
	assert_no_upload
}

@test "upload-sbom-release-assets: a # in the runner temp path cannot make gh open another file" {
	# gh splits a file argument at the first #. With the staging directory under
	# <dir>/package.tar.gz#temp, an absolute path would make it upload the
	# unrelated <dir>/package.tar.gz under that name.
	printf 'unverified package\n' >"${BATS_TEST_TMPDIR}/package.tar.gz"
	export RUNNER_TEMP="${BATS_TEST_TMPDIR}/package.tar.gz#temp"
	mkdir -p "${RUNNER_TEMP}"
	_single_pair
	EXPECTED_DIGESTS="$(_digests_of_artifact)"
	export EXPECTED_DIGESTS
	run "${SCRIPT}"
	assert_success
	run sort "${GH_STUB_DIR}/uploaded"
	assert_output "$(_digests_of_artifact | sort)"
	run tail -n 1 "${GH_CALLS}"
	assert_output 'release upload -- v1.2.3 ./sbom.spdx.json ./sbom.spdx.json.bundle'
}

@test "upload-sbom-release-assets: a # in the runner temp path cannot redirect a replacement" {
	printf 'unverified package\n' >"${BATS_TEST_TMPDIR}/package.tar.gz"
	export RUNNER_TEMP="${BATS_TEST_TMPDIR}/package.tar.gz#temp"
	mkdir -p "${RUNNER_TEMP}"
	_single_pair
	printf '[{"id":7,"name":"sbom.spdx.json","state":"starter","digest":null},{"id":8,"name":"package.tar.gz","state":"uploaded","digest":"sha256:%s"}]\n' \
		"$(_sha "${BATS_TEST_TMPDIR}/package.tar.gz")" >"${GH_STUB_DIR}/assets.json"
	export REPLACE_EXISTING_ASSETS=true
	run "${SCRIPT}"
	assert_success
	run sort "${GH_STUB_DIR}/uploaded"
	assert_output "$(_digests_of_artifact | sort)"
	run tail -n 1 "${GH_CALLS}"
	assert_output 'release upload --clobber -- v1.2.3 ./sbom.spdx.json'
}

@test "SBOM: failed verification of the last pair prevents every write including replacements" {
	_default_artifact
	_existing_asset "sbom.cyclonedx.json" 4 "$(printf '%064d' 1)"
	run env REPLACE_EXISTING_ASSETS=true FAIL_COSIGN=sbom.spdx.json bash "$SCRIPT"
	assert_failure
	assert_output --partial "sbom.spdx.json: cosign verification"
	assert_no_upload
	run wc -l <"$GH_STUB_DIR/cosign"
	assert_output --regexp '^ *2$'
}

@test "SBOM: modified staged input fails even without caller digests" {
	_default_artifact
	printf 'tampered' >"$SBOM_ARTIFACT_DIR/sbom.spdx.json"
	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "cosign verification"
	assert_no_upload
}

@test "SBOM: a missing tag ref fails even if the release exists" {
	_default_artifact
	run env GH_STUB_MISSING_TAG=1 bash "$SCRIPT"
	assert_failure
	assert_no_upload
}

@test "SBOM: missing bundle or symlinked root fails before writes" {
	_default_artifact
	ln -s "$SBOM_ARTIFACT_DIR" "$BATS_TEST_TMPDIR/root"
	run env SBOM_ARTIFACT_DIR="$BATS_TEST_TMPDIR/root" bash "$SCRIPT"
	assert_failure
	assert_no_gh_call
	rm "$SBOM_ARTIFACT_DIR/sbom.spdx.json.bundle"
	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "missing its cosign bundle"
	assert_no_gh_call
}

@test "SBOM: wrong run or workflow pin and absent provenance fail closed" {
	_default_artifact
	local setting
	for setting in GITHUB_RUN_ID=124 GITHUB_RUN_ID= WORKFLOW_REPOSITORY= WORKFLOW_SHA= \
		PRODUCER_SHA=main PRODUCER_SHA="$(printf 'c%.0s' {1..40})" \
		SOURCE_RUN_ID=124 SOURCE_RUN_ID=12x SOURCE_RUN_ID=001 SOURCE_RUN_ID=9007199254740992; do
		run env ARTIFACT_ID=45 "$setting" bash "$SCRIPT"
		assert_failure
		assert_no_upload
	done
	run env SOURCE_RUN_ID=123 bash "$SCRIPT"
	assert_failure
	assert_no_upload
}

@test "SBOM: recovery checks the original ZIP and signed source run, and only attaches assets" {
	_default_artifact
	mkdir "$BATS_TEST_TMPDIR/relay"
	python3 -m zipfile -c "$BATS_TEST_TMPDIR/relay/artifact" "$SBOM_ARTIFACT_DIR"/*
	_existing_asset "package.tar.gz" 8 "$(printf '%064d' 1)"
	export SBOM_ARCHIVE=true SBOM_ARTIFACT_DIR="$BATS_TEST_TMPDIR/relay" ARTIFACT_ID=98
	export GITHUB_RUN_ID=999 PRODUCER_SHA="$WORKFLOW_SHA"
	WORKFLOW_SHA="$(printf 'd%.0s' {1..40})"
	run env SOURCE_RUN_ID=456 bash "$SCRIPT"
	assert_failure
	assert_no_upload
	: >"$GH_CALLS"
	run env SOURCE_RUN_ID=123 bash "$SCRIPT"
	assert_success
	run cat "$GH_CALLS"
	assert_output 'release view --json apiUrl,tagName -- v1.2.3
api --paginate repos/{owner}/{repo}/releases/42/assets?per_page=100
api repos/{owner}/{repo}/git/ref/tags/v1.2.3
release upload -- v1.2.3 ./sbom.cyclonedx.json ./sbom.cyclonedx.json.bundle ./sbom.spdx.json ./sbom.spdx.json.bundle'
}

# --- Verification modes (#1960) ------------------------------------------------

# An unsigned digest-mode artifact: SBOM files only, as reusable-sbom.yml
# writes them with verification digest.
_unsigned_artifact() {
	printf '{"spdxVersion":"SPDX-2.3"}\n' >"${SBOM_ARTIFACT_DIR}/sbom.spdx.json"
	printf '{"bomFormat":"CycloneDX"}\n' >"${SBOM_ARTIFACT_DIR}/sbom.cyclonedx.json"
}

# A stub attestation statement naming each given file by basename and digest.
_statement() {
	python3 -c '
import hashlib, json, os, sys
subjects = [
    {"name": os.path.basename(f), "digest": {"sha256": hashlib.sha256(open(f, "rb").read()).hexdigest()}}
    for f in sys.argv[1:]
]
print(json.dumps({"_type": "https://in-toto.io/Statement/v1", "subject": subjects}))
' "$@"
}

# A github-attestation artifact: one attestation bundle naming every SBOM's
# name and digest, copied beside each SBOM, as the stub gh accepts it.
_attested_artifact() {
	local f bundle="${BATS_TEST_TMPDIR}/attestation.jsonl"
	_unsigned_artifact
	_statement "${SBOM_ARTIFACT_DIR}"/*.json >"$bundle"
	for f in "${SBOM_ARTIFACT_DIR}"/*.json; do
		cp "$bundle" "$f.bundle"
	done
}

@test "verification digest: same-run digests upload the unsigned files, integrity only" {
	_unsigned_artifact
	export VERIFICATION=digest
	run env EXPECTED_DIGESTS="$(_digests_of_artifact)" bash "$SCRIPT"
	assert_success
	assert_output --partial "Uploaded 2 SBOM file(s) to release v1.2.3"
	assert_output --partial "integrity only"
	run cat "${GH_STUB_DIR}/cosign"
	assert_failure
	run grep -c '^attestation' "${GH_CALLS}"
	assert_output "0"
}

@test "verification digest: a tampered file is refused before any write" {
	_unsigned_artifact
	local digests
	digests="$(_digests_of_artifact)"
	printf 'tampered\n' >"${SBOM_ARTIFACT_DIR}/sbom.spdx.json"
	run env VERIFICATION=digest EXPECTED_DIGESTS="$digests" bash "$SCRIPT"
	assert_failure
	assert_output --partial "the artifact differs from the verified bytes"
	assert_no_upload
}

@test "verification digest: missing expected-digests fails even without require-expected-digests" {
	_unsigned_artifact
	run env VERIFICATION=digest REQUIRE_EXPECTED_DIGESTS=false bash "$SCRIPT"
	assert_failure
	assert_output --partial "verification: digest needs expected-digests"
	assert_no_gh_call
}

@test "verification digest: a signed artifact is refused, so a mode mismatch cannot downgrade" {
	_default_artifact
	run env VERIFICATION=digest EXPECTED_DIGESTS="$(_digests_of_artifact | grep -v bundle)" bash "$SCRIPT"
	assert_failure
	assert_output --partial "verification: digest refuses a signed artifact"
	assert_no_upload
}

@test "verification github-attestation: auto on a private repository verifies with gh, never cosign" {
	_attested_artifact
	export VERIFICATION=auto REPOSITORY_VISIBILITY=private REPOSITORY_PRIVATE=true
	run bash "$SCRIPT"
	assert_success
	assert_output --partial "Uploaded 4 SBOM file(s) to release v1.2.3"
	run grep -c '^attestation verify .* --no-public-good --format json$' "${GH_CALLS}"
	assert_output "2"
	run cat "${GH_STUB_DIR}/cosign"
	assert_failure
}

@test "verification github-attestation: gh reads each bundle from a private .json copy" {
	_attested_artifact
	export VERIFICATION=auto REPOSITORY_VISIBILITY=private REPOSITORY_PRIVATE=true
	run bash "$SCRIPT"
	assert_success
	# gh 2.108 refuses any other --bundle suffix; the release keeps .bundle.
	run grep -cE '^attestation verify [^ ]+ --bundle [^ ]+\.bundle\.json --repo ' "${GH_CALLS}"
	assert_output "2"
	run grep -cE -- '--bundle [^ ]+\.bundle --repo ' "${GH_CALLS}"
	assert_output "0"
	run grep -cE '  sbom\.(spdx|cyclonedx)\.json\.bundle$' "${GH_STUB_DIR}/uploaded"
	assert_output "2"
}

@test "verification github-attestation: swapped SPDX and CycloneDX bytes are refused" {
	_attested_artifact
	local spdx="${SBOM_ARTIFACT_DIR}/sbom.spdx.json" cdx="${SBOM_ARTIFACT_DIR}/sbom.cyclonedx.json"
	cp "$spdx" "${BATS_TEST_TMPDIR}/swap"
	cp "$cdx" "$spdx"
	cp "${BATS_TEST_TMPDIR}/swap" "$cdx"
	export VERIFICATION=github-attestation REPOSITORY_VISIBILITY=internal REPOSITORY_PRIVATE=true
	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "GitHub attestation verification failed"
	assert_no_upload
}

@test "verification github-attestation: bundles from two statements are refused" {
	_attested_artifact
	# Same run, but the CycloneDX file carries a statement of its own.
	_statement "${SBOM_ARTIFACT_DIR}/sbom.cyclonedx.json" "${SBOM_ARTIFACT_DIR}/sbom.spdx.json" |
		python3 -c 'import json,sys; d=json.load(sys.stdin); d["predicateType"]="other"; print(json.dumps(d))' \
			>"${SBOM_ARTIFACT_DIR}/sbom.cyclonedx.json.bundle"
	export VERIFICATION=github-attestation REPOSITORY_VISIBILITY=internal REPOSITORY_PRIVATE=true
	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "do not share one GitHub attestation bundle"
	assert_no_upload
}

@test "verification github-attestation: a tampered file is refused before any write" {
	_attested_artifact
	printf 'tampered\n' >"${SBOM_ARTIFACT_DIR}/sbom.spdx.json"
	export VERIFICATION=github-attestation REPOSITORY_VISIBILITY=internal REPOSITORY_PRIVATE=true
	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "GitHub attestation verification failed"
	assert_no_upload
}

@test "verification github-attestation: a keyless-signed artifact is refused (mode mismatch)" {
	_default_artifact
	export VERIFICATION=auto REPOSITORY_VISIBILITY=private REPOSITORY_PRIVATE=true
	run bash "$SCRIPT"
	assert_failure
	# Per-file Cosign bundles differ, so the one-statement check refuses first.
	assert_output --partial "do not share one GitHub attestation bundle"
	assert_no_upload
}

@test "verification: none, unknown modes and unknown visibility fail before any gh call" {
	_default_artifact
	run env VERIFICATION=none bash "$SCRIPT"
	assert_failure
	assert_output --partial "'none' was removed"
	assert_no_gh_call
	run env VERIFICATION=auto REPOSITORY_VISIBILITY= REPOSITORY_PRIVATE= bash "$SCRIPT"
	assert_failure
	assert_output --partial "cannot confirm the repository visibility"
	assert_no_gh_call
	run env VERIFICATION=keyless REPOSITORY_VISIBILITY=private REPOSITORY_PRIVATE=true bash "$SCRIPT"
	assert_failure
	assert_output --partial "set keyless-public"
	assert_no_gh_call
}

@test "sbom_release_plan.py: check-inputs writes the resolved mode and refuses public Sigstore hosts" {
	local output_file="${BATS_TEST_TMPDIR}/output"
	run env GITHUB_OUTPUT="$output_file" VERIFICATION=auto REPOSITORY_VISIBILITY=internal \
		REPOSITORY_PRIVATE=true python3 -I "$PLAN" check-inputs
	assert_success
	run sed -n 2p "$output_file"
	assert_output "github-attestation"
	run env VERIFICATION=digest ALLOWED_ENDPOINTS="tuf-repo-cdn.sigstore.dev:443" \
		EXPECTED_DIGESTS="$(printf '%064d  sbom.spdx.json' 0)" python3 -I "$PLAN" check-inputs
	assert_failure
	assert_output --partial "never contacts public Sigstore"
}

# Write the run block of every step after the inline tooling checkout of the
# uploader's <job>, up to its input check, to <dir>/NN.sh in step order.
_steps_after_tooling_checkout() {
	"$PY" - "${PROJECT_ROOT}/.github/workflows/reusable-sbom-release-upload.yml" "$1" "$2" <<'PY'
import sys
from pathlib import Path

import yaml

workflow, job, out = sys.argv[1], sys.argv[2], Path(sys.argv[3])
steps = yaml.safe_load(Path(workflow).read_text())["jobs"][job]["steps"]
start = next(
    index
    for index, step in enumerate(steps)
    if str(step.get("uses", "")).startswith("actions/checkout@")
    and (step.get("with") or {}).get("path") == ".lgtm-ci-tooling"
)
count = 0
for step in steps[start + 1 :]:
    if "run" in step:
        count += 1
        (out / f"{count:02d}.sh").write_text(step["run"])
    if step.get("name") == "Check SBOM upload inputs":
        break
print(count)
PY
}

# Round 2 P1: the caller-selected tree must not run before its pin is judged.
@test "uploader: the divergence guard runs before any script from the tooling tree (#1960)" {
	require_python_yaml
	local job steps work tooling marker head
	local other="0123456789abcdef0123456789abcdef01234567"
	for job in validate upload-release-assets; do
		steps="${BATS_TEST_TMPDIR}/${job}-steps" work="${BATS_TEST_TMPDIR}/${job}-work"
		tooling="${work}/.lgtm-ci-tooling" marker="${BATS_TEST_TMPDIR}/${job}-ran"
		mkdir -p "$steps" "${tooling}/scripts/ci/actions"
		run _steps_after_tooling_checkout "$job" "$steps"
		assert_success
		# The caller-selected tree plants scripts that record that they ran.
		printf '#!/usr/bin/env bash\ntouch "${MARKER}"\n' \
			>"${tooling}/scripts/ci/actions/warn-tooling-ref-override.sh"
		printf 'import os, pathlib\npathlib.Path(os.environ["MARKER"]).touch()\n' \
			>"${tooling}/scripts/ci/actions/sbom_release_plan.py"
		git -C "$tooling" init -q
		git -C "$tooling" -c user.name=t -c user.email=t@example.com \
			-c commit.gpgsign=false commit -q --allow-empty -m planted
		head="$(git -C "$tooling" rev-parse HEAD)"
		# Run the steps in order as the runner does; the first failure stops the job.
		run env MARKER="$marker" TOOLING_REF_OVERRIDE=v0.1.0 WORKFLOW_SHA="$other" \
			ALLOW_DIVERGENCE=false \
			bash -c 'cd "$1" && for step in "$2"/*.sh; do bash -e "$step" || exit 1; done' \
			_ "$work" "$steps"
		assert_failure
		assert_output --partial "::error title=tooling-ref divergence::"
		assert_output --partial "$head"
		[[ ! -e "$marker" ]] || fail "${job}: a tooling-tree script ran before the divergence guard"
	done
}

#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Upload downloaded SBOM artifact files to a GitHub Release, after
# sbom_release_plan.py has accepted every file and the release (#1750).
#
# Required environment variables:
#   GH_TOKEN          - Token for gh release upload
#   GH_REPO           - owner/repo the release lives in. The upload job has no
#                       caller checkout, so gh cannot infer it from a git
#                       remote (#935)
#   RELEASE_TAG       - Release tag to attach assets to; it must already exist
#   SBOM_ARTIFACT_DIR - Directory containing downloaded SBOM files or raw ZIP
#   WORKFLOW_REPOSITORY - Owner/repo of the pinned reusable workflows
#   WORKFLOW_SHA      - Pinned workflow commit (default producer SHA)
#   GITHUB_RUN_ID     - Signing run unless SOURCE_RUN_ID is set
#
# Optional environment variables (#1750; see sbom_release_inputs.py):
#   SOURCE_RUN_ID           - Original signing run ID for a relayed artifact
#   PRODUCER_SHA            - Pinned producer SHA if different from WORKFLOW_SHA
#   SBOM_ARCHIVE            - true when download-artifact skipped decompression
#   ARTIFACT_NAME            - Artifact name; required when ARTIFACT_ID is empty
#   ARTIFACT_ID              - Artifact ID the files were downloaded by
#   EXPECTED_FILES           - Accepted file names (default: the names
#                              reusable-sbom.yml's release-assets mode writes)
#   EXPECTED_DIGESTS         - `<sha256>  <name>` lines the files must match
#   REQUIRE_EXPECTED_DIGESTS - true fails when EXPECTED_DIGESTS is empty
#   REPLACE_EXISTING_ASSETS  - true replaces an expected-name asset whose bytes
#                              differ; false (default) fails instead
#
# Nothing is written to the release until every check has passed. The files
# uploaded are the copies sbom_release_plan.py hashed and verified with cosign.
# Publication itself is not atomic: if a gh call fails, files it uploaded
# before the failure stay on the release, and a failed --clobber replacement
# can leave the old asset deleted. The job then fails; re-running it with the
# same artifact skips identical assets and uploads the rest.

set -euo pipefail

# shellcheck source=../lib/annotation.sh
source "$(dirname "${BASH_SOURCE[0]}")/../lib/annotation.sh"

: "${GH_TOKEN:?GH_TOKEN is required}"
: "${GH_REPO:?GH_REPO is required}"
: "${RELEASE_TAG:?RELEASE_TAG is required}"
: "${SBOM_ARTIFACT_DIR:?SBOM_ARTIFACT_DIR is required}"
export ARTIFACT_NAME="${ARTIFACT_NAME:-}"

if [[ ! -d "${SBOM_ARTIFACT_DIR}" ]]; then
	github_annotation "::error::SBOM artifact directory not found: ${SBOM_ARTIFACT_DIR}" >&2
	exit 1
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE:-$0}")" && pwd)"
plan_dir="$(mktemp -d "${RUNNER_TEMP:-${TMPDIR:-/tmp}}/sbom-upload.XXXXXX")"
trap 'rm -rf -- "${plan_dir}"' EXIT

python3 -I "${SCRIPT_DIR}/sbom_release_plan.py" plan "${plan_dir}"

upload=()
replace=()
while IFS= read -r name; do
	upload+=("./${name}")
done <"${plan_dir}/upload.list"
while IFS= read -r name; do
	replace+=("./${name}")
done <"${plan_dir}/replace.list"

# gh reads a file argument as `path#label` and splits at the first `#` anywhere
# in it, and expands glob characters, before it opens the file. A runner temp
# path containing `#` would therefore make it open another file under another
# asset name. So gh runs inside the staging directory and is given only
# `./<name>`: the names are validated, and no parent path reaches gh.
# `--` ends gh's flags: the tag and the names are never read as options.
if ((${#upload[@]} > 0)); then
	(cd -- "${plan_dir}/files" && with_request_errors "$SCRIPT_DIR/../lib/github/run-gh" release upload -- "${RELEASE_TAG}" "${upload[@]}")
fi
if ((${#replace[@]} > 0)); then
	(cd -- "${plan_dir}/files" && with_request_errors "$SCRIPT_DIR/../lib/github/run-gh" release upload --clobber -- "${RELEASE_TAG}" "${replace[@]}")
fi
echo "Uploaded $((${#upload[@]} + ${#replace[@]})) SBOM file(s) to release ${RELEASE_TAG}"

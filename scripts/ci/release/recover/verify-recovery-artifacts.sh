#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Verify the ORIGINAL release artifacts a recovery run downloaded,
#          before any resume step uses them (#966 resolve stage).
#
# Same-bytes-same-version is enforced here, by tooling rather than
# discipline:
#   1. Every file in the artifacts directory (or every FILES glob hit) must
#      match its SHA256SUMS manifest entry — artifacts re-downloaded from a
#      run can be truncated or swapped.
#   2. Every verified file must carry a provenance attestation binding it to
#      the original signer repo/workflow (`gh attestation verify`).
#   3. OPTIONAL channel equality: when the channel already has the artifact
#      published (GitHub Release asset `digest`), the published sha256 must
#      equal the local artifact's — a mismatch stops the run with tier-three
#      guidance before any publish.
#
# Environment:
#   ARTIFACTS_DIR    Downloaded artifacts directory (required)
#   CHECKSUMS_FILE   SHA256SUMS manifest inside it (required; relative to dir)
#   FILES            Optional JSON glob list to restrict verification;
#                    default: every manifest entry must exist and verify
#   SIGNER_REPO      Repository the attestations must come from (required)
#   SIGNER_WORKFLOW  Workflow the attestations must come from: a path inside
#                    SIGNER_REPO (.github/workflows/build.yml) or fully
#                    qualified ([host/]owner/repo/.github/workflows/build.yml)
#                    (required)
#   GH_CMD           gh binary override (default gh)
#   RELEASE_ASSET_DIGESTS  Optional JSON map {asset-name: "sha256:hex"} of
#                    already-published GitHub Release assets to compare
#                    against local files of the same name
#   RELEASE_TAG      Optional: when set (and RELEASE_ASSET_DIGESTS is not),
#                    the map is read from the published release under this
#                    tag in GITHUB_REPOSITORY (`gh release view --json
#                    assets`); no release yet means nothing to compare
#   ATTEST_ATTEMPTS  `gh attestation verify` attempts per file (default 3).
#                    A transient Sigstore or API error fails a single attempt
#                    exactly like an invalid attestation, so every failure is
#                    retried; an invalid attestation still fails every
#                    attempt, only later (#1081)
#   ATTEST_RETRY_SECONDS  Pause between attempts (default 10)

set -euo pipefail

: "${ARTIFACTS_DIR:?ARTIFACTS_DIR is required}"
: "${CHECKSUMS_FILE:?CHECKSUMS_FILE is required}"
: "${SIGNER_REPO:?SIGNER_REPO is required}"
: "${SIGNER_WORKFLOW:?SIGNER_WORKFLOW is required}"
# `gh attestation verify --signer-workflow` wants `[host/]owner/repo/path`;
# the input is documented as a path inside the signer repository. Same rule
# as scripts/ci/actions/npm/verify-artifacts.sh: qualify a bare path with
# SIGNER_REPO, pass a value that already names a repository through unchanged.
if [[ "$SIGNER_WORKFLOW" != */.github/workflows/* ]]; then
	SIGNER_WORKFLOW="${SIGNER_REPO}/${SIGNER_WORKFLOW#/}"
fi
FILES="${FILES:-[]}"
RELEASE_ASSET_DIGESTS="${RELEASE_ASSET_DIGESTS:-}"
ATTEST_ATTEMPTS="${ATTEST_ATTEMPTS:-3}"
ATTEST_RETRY_SECONDS="${ATTEST_RETRY_SECONDS:-10}"
[[ "$ATTEST_ATTEMPTS" =~ ^[1-9][0-9]*$ ]] || {
	echo "ERROR: ATTEST_ATTEMPTS must be a positive integer" >&2
	exit 2
}
[[ "$ATTEST_RETRY_SECONDS" =~ ^[0-9]+$ ]] || {
	echo "ERROR: ATTEST_RETRY_SECONDS must be a non-negative integer" >&2
	exit 2
}
RELEASE_TAG="${RELEASE_TAG:-}"
GH="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../lib/github" && pwd)/run-chosen-gh"
"${GH%run-chosen-gh}check-input" repository SIGNER_REPO "$SIGNER_REPO"

# Published asset digests come from the release itself when a tag is given:
# the equality check is what turns "already published, different bytes"
# into a refusal before any resume write.
if [[ -z "$RELEASE_ASSET_DIGESTS" && -n "$RELEASE_TAG" ]]; then
	: "${GITHUB_REPOSITORY:?GITHUB_REPOSITORY is required with RELEASE_TAG}"
	if RELEASE_ASSET_DIGESTS="$("$GH" release view "$RELEASE_TAG" --repo "$GITHUB_REPOSITORY" --json assets \
		--jq '[.assets[] | select(.digest != null) | {(.name): .digest}] | add // {}' 2>/dev/null)"; then
		echo "Published assets under $RELEASE_TAG: $(printf '%s' "$RELEASE_ASSET_DIGESTS" | jq 'length') with digests"
	else
		echo "No published release under $RELEASE_TAG yet; nothing to compare against."
		RELEASE_ASSET_DIGESTS=""
	fi
fi

[[ -d "$ARTIFACTS_DIR" ]] || {
	echo "ERROR: ARTIFACTS_DIR '$ARTIFACTS_DIR' not found" >&2
	exit 1
}
manifest="$ARTIFACTS_DIR/$CHECKSUMS_FILE"
[[ -f "$manifest" ]] || {
	echo "ERROR: checksums manifest '$manifest' not found" >&2
	exit 1
}
printf '%s' "$FILES" | jq -e 'type == "array"' >/dev/null 2>&1 ||
	{
		echo "ERROR: FILES must be a JSON array" >&2
		exit 1
	}

failures=0
verify_file() {
	local rel="$1"
	local file="$ARTIFACTS_DIR/$rel"
	echo "==> Verifying $rel"
	[[ -f "$file" ]] || {
		echo "ERROR: '$rel' listed in the manifest but missing from the downloaded artifacts" >&2
		failures=$((failures + 1))
		return 0
	}
	local expected
	# Exact string match on the path (no regex): the hash is $1, the rest of
	# the line is the path.
	expected="$(awk -v p="$rel" '{ h = $1; $1 = ""; sub(/^[[:space:]]+/, ""); if ($0 == p) print h }' "$manifest")"
	if [[ "$expected" == *$'\n'* ]]; then
		echo "ERROR: the manifest lists '$rel' more than once" >&2
		failures=$((failures + 1))
		return 0
	fi
	if [[ -z "$expected" ]]; then
		echo "ERROR: no manifest entry for '$rel'" >&2
		failures=$((failures + 1))
		return 0
	fi
	local actual
	if command -v sha256sum >/dev/null 2>&1; then
		actual="$(sha256sum "$file" | awk '{print $1}')"
	else
		actual="$(shasum -a 256 "$file" | awk '{print $1}')"
	fi
	if [[ "$actual" != "$expected" ]]; then
		echo "ERROR: sha256 mismatch for '$rel': manifest $expected, actual $actual" >&2
		failures=$((failures + 1))
		return 0
	fi
	local attempt=1 attest_out=""
	until attest_out="$("$GH" attestation verify "$file" --repo "$SIGNER_REPO" \
		--signer-workflow "$SIGNER_WORKFLOW" 2>&1)"; do
		if ((attempt >= ATTEST_ATTEMPTS)); then
			# gh's own reason (no attestation, wrong signer, service error)
			# is what an operator needs to choose between retry and tier three.
			printf '%s\n' "$attest_out" | tail -n 20 | sed 's/^/    gh: /' >&2
			echo "ERROR: attestation verification failed for '$rel' (expected $SIGNER_REPO / $SIGNER_WORKFLOW) after ${ATTEST_ATTEMPTS} attempt(s)" >&2
			failures=$((failures + 1))
			return 0
		fi
		echo "    attestation verification attempt ${attempt}/${ATTEST_ATTEMPTS} failed; retrying in ${ATTEST_RETRY_SECONDS}s" >&2
		sleep "$ATTEST_RETRY_SECONDS"
		attempt=$((attempt + 1))
	done
	# Optional channel equality: a GitHub Release asset already published for
	# this name must hash to the same bytes. A published digest that differs
	# from the attested artifact is the tier-three trigger, checked BEFORE any
	# resume write.
	if [[ -n "$RELEASE_ASSET_DIGESTS" ]]; then
		local published
		published="$(printf '%s' "$RELEASE_ASSET_DIGESTS" | jq -r --arg k "$(basename "$rel")" '.[$k] // empty' 2>/dev/null || true)"
		if [[ -n "$published" && "$published" != "sha256:$actual" ]]; then
			echo "ERROR: published GitHub Release asset '$(basename "$rel")' has $published but the attested original artifact is sha256:$actual — same version, different bytes; recovery refused (tier three: cut a new patch version)" >&2
			failures=$((failures + 1))
			return 0
		fi
	fi
	echo "    sha256 ok, attestation ok"
}

if [[ "$FILES" == "[]" ]]; then
	# Verify every manifest entry: the conservative default for a recovery.
	# || -n: the last entry counts without a trailing newline too.
	while IFS= read -r line || [[ -n "$line" ]]; do
		[[ -n "${line//[[:space:]]/}" ]] || continue
		rel="$(printf '%s\n' "$line" | awk '{ $1 = ""; sub(/^[[:space:]]+/, ""); print }')"
		if [[ -z "$rel" ]]; then
			echo "ERROR: the manifest has a line that names no file" >&2
			failures=$((failures + 1))
			continue
		fi
		verify_file "$rel"
	done <"$manifest"
else
	while IFS= read -r pattern; do
		[[ -n "$pattern" ]] || continue
		shopt -s nullglob
		for hit in "$ARTIFACTS_DIR"/$pattern; do
			[[ -f "$hit" ]] && verify_file "${hit#"$ARTIFACTS_DIR"/}"
		done
		shopt -u nullglob
	done < <(printf '%s' "$FILES" | jq -r '.[]')
fi

if [[ "$failures" -gt 0 ]]; then
	echo "ERROR: recovery artifact verification failed for $failures file(s); nothing was resumed." >&2
	exit 1
fi

echo "Recovery artifacts verified against manifest, attestations, and any published digests."

#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Tests for scripts/ci/release/create-github-release.sh

load "../../../helpers/common"
load "../../../helpers/mocks"
load "../../../helpers/github_env"

SCRIPT="scripts/ci/release/create-github-release.sh"

# Install a `gh` mock that answers `release view` and `release create`
# independently and records every invocation, so the exists-guard and the
# create path can be driven apart.
#
# Controlled via exported MOCK_* variables (defaults set in setup):
#   MOCK_EXISTING_TAG        - tag that already has a release ("" for none)
#   MOCK_EXISTING_RELEASE_*  - id/url reported for that pre-existing release
#   MOCK_CREATED_RELEASE_*   - id/url reported for a release created this run
#   MOCK_CREATE_ERROR        - when set, `release create` fails with this stderr
#   MOCK_UPLOAD_ERROR        - when set, `release upload` fails with this stderr
mock_gh() {
	local mock_bin="${BATS_TEST_TMPDIR}/bin"
	mkdir -p "$mock_bin"

	local calls_file="${BATS_TEST_TMPDIR}/mock_calls_gh"
	local created_marker="${BATS_TEST_TMPDIR}/gh_created_release"
	: >"$calls_file"
	rm -f "$created_marker"

	cat >"${mock_bin}/gh" <<EOF
#!/usr/bin/env bash
echo "\$@" >>'${calls_file}'

if [[ "\$1" == "release" && "\$2" == "view" ]]; then
	if [[ -n "\${MOCK_EXISTING_TAG:-}" && "\$3" == "\${MOCK_EXISTING_TAG}" ]]; then
		if [[ "\$*" == *"--json assets"* ]]; then
			printf '%s\n' "\${MOCK_EXISTING_ASSETS:-}"
		elif [[ "\$*" == *"--json id"* ]]; then
			echo "\${MOCK_EXISTING_RELEASE_ID}"
		else
			echo "\${MOCK_EXISTING_RELEASE_URL}"
		fi
		exit 0
	fi
	if [[ -f '${created_marker}' && "\$3" == "\$(cat '${created_marker}')" ]]; then
		if [[ "\$*" == *"--json id"* ]]; then
			echo "\${MOCK_CREATED_RELEASE_ID}"
		else
			echo "\${MOCK_CREATED_RELEASE_URL}"
		fi
		exit 0
	fi
	echo "release not found" >&2
	exit 1
fi

if [[ "\$1" == "release" && "\$2" == "create" ]]; then
	if [[ -n "\${MOCK_CREATE_ERROR:-}" ]]; then
		echo "\${MOCK_CREATE_ERROR}" >&2
		exit 1
	fi
	# Real gh rejects a create for a tag that already has a release.
	if [[ -n "\${MOCK_EXISTING_TAG:-}" && "\$3" == "\${MOCK_EXISTING_TAG}" ]]; then
		echo "HTTP 422: Validation Failed" >&2
		echo "Release.tag_name already exists" >&2
		exit 1
	fi
	printf '%s\n' "\$3" >'${created_marker}'
	echo "\${MOCK_CREATED_RELEASE_URL}"
	exit 0
fi

if [[ "\$1" == "release" && "\$2" == "upload" ]]; then
	if [[ -n "\${MOCK_UPLOAD_ERROR:-}" ]]; then
		echo "\${MOCK_UPLOAD_ERROR}" >&2
		exit 1
	fi
	exit 0
fi

exit 0
EOF
	chmod +x "${mock_bin}/gh"

	if [[ ":$PATH:" != *":${mock_bin}:"* ]]; then
		export PATH="${mock_bin}:$PATH"
	fi
}

setup() {
	setup_temp_dir
	setup_github_env

	export MOCK_EXISTING_TAG=""
	export MOCK_EXISTING_RELEASE_ID="987654"
	export MOCK_EXISTING_RELEASE_URL="https://github.com/test-org/test-repo/releases/tag/v1.0.0"
	export MOCK_CREATED_RELEASE_ID="111222"
	export MOCK_CREATED_RELEASE_URL="https://github.com/test-org/test-repo/releases/tag/v1.0.0"
	export MOCK_CREATE_ERROR=""
	export MOCK_UPLOAD_ERROR=""
	export MOCK_EXISTING_ASSETS=""

	mock_gh
}

teardown() {
	teardown_github_env
	teardown_temp_dir
}

# Assert gh was invoked with a literal substring (safe for leading dashes)
assert_gh_called_with() {
	if ! grep -qF -- "$1" "${BATS_TEST_TMPDIR}/mock_calls_gh"; then
		echo "# expected gh call containing: $1" >&2
		cat "${BATS_TEST_TMPDIR}/mock_calls_gh" >&2
		return 1
	fi
}

refute_gh_called_with() {
	if grep -qF -- "$1" "${BATS_TEST_TMPDIR}/mock_calls_gh"; then
		echo "# expected no gh call containing: $1" >&2
		return 1
	fi
}

@test "create-github-release: fails without TAG" {
	run env -u TAG bash "${PROJECT_ROOT}/${SCRIPT}"
	assert_failure
	assert_output --partial "TAG is required"
}

@test "create-github-release: creates release with repo from GITHUB_REPOSITORY" {
	TAG="v1.0.0" BODY="notes" run bash "${PROJECT_ROOT}/${SCRIPT}"
	assert_success
	assert_output --partial "release-url=https://github.com/test-org/test-repo/releases/tag/v1.0.0"

	assert_gh_called_with "release create v1.0.0 --repo test-org/test-repo --title v1.0.0"
}

@test "create-github-release: honors explicit REPO and TITLE" {
	TAG="v1.0.0" BODY="notes" REPO="other/repo" TITLE="My Release" \
		run bash "${PROJECT_ROOT}/${SCRIPT}"
	assert_success

	assert_gh_called_with "--repo other/repo"
	assert_gh_called_with "--title My Release"
}

@test "create-github-release: passes --draft when DRAFT=true" {
	TAG="v1.0.0" BODY="notes" DRAFT="true" run bash "${PROJECT_ROOT}/${SCRIPT}"
	assert_success

	assert_gh_called_with "--draft"
}

@test "create-github-release: passes --prerelease when PRERELEASE=true" {
	TAG="v1.0.0" BODY="notes" PRERELEASE="true" run bash "${PROJECT_ROOT}/${SCRIPT}"
	assert_success

	assert_gh_called_with "--prerelease"
}

@test "create-github-release: uses --generate-notes when GENERATE_NOTES=true" {
	TAG="v1.0.0" GENERATE_NOTES="true" run bash "${PROJECT_ROOT}/${SCRIPT}"
	assert_success

	assert_gh_called_with "--generate-notes"
	refute_gh_called_with "--notes "
}

@test "create-github-release: uses BODY as release notes" {
	TAG="v1.0.0" BODY="release body text" run bash "${PROJECT_ROOT}/${SCRIPT}"
	assert_success

	assert_gh_called_with "--notes release body text"
}

@test "create-github-release: attaches existing FILES and skips missing ones" {
	local asset="${BATS_TEST_TMPDIR}/artifact.tar.gz"
	echo "data" >"$asset"

	TAG="v1.0.0" BODY="notes" FILES="$asset ${BATS_TEST_TMPDIR}/missing.zip" \
		run bash "${PROJECT_ROOT}/${SCRIPT}"
	assert_success
	assert_output --partial "File not found, skipping"

	assert_gh_called_with "$asset"
	refute_gh_called_with "missing.zip"
}

@test "create-github-release: fails when FILE_PATTERNS matches nothing" {
	TAG="v1.0.0" BODY="notes" FILE_PATTERNS="${BATS_TEST_TMPDIR}/nope-*.tgz" \
		run bash "${PROJECT_ROOT}/${SCRIPT}"
	assert_failure
	assert_output --partial "No release assets matched FILE_PATTERNS"
}

@test "create-github-release: fails when gh release create fails" {
	export MOCK_CREATE_ERROR="boom https://cdn.invalid/file?sig=hidden"

	TAG="v1.0.0" BODY="notes" run bash "${PROJECT_ROOT}/${SCRIPT}"
	assert_failure
	assert_output --partial "Failed to create release"
	refute_output --partial "sig=hidden"
}

@test "create-github-release: writes GitHub Actions outputs" {
	TAG="v1.0.0" BODY="notes" run bash "${PROJECT_ROOT}/${SCRIPT}"
	assert_success

	assert_file_contains "$GITHUB_OUTPUT" "release-url=https://github.com/test-org/test-repo/releases/tag/v1.0.0"
	assert_file_contains "$GITHUB_OUTPUT" "release-id=111222"
	assert_file_contains "$GITHUB_OUTPUT" "tag=v1.0.0"
}

# =============================================================================
# Rerun safety (#698)
# =============================================================================

@test "create-github-release: skips creation when release already exists (rerun)" {
	export MOCK_EXISTING_TAG="v1.0.0"
	export MOCK_EXISTING_RELEASE_ID="987654"
	export MOCK_EXISTING_RELEASE_URL="https://github.com/test-org/test-repo/releases/tag/v1.0.0"

	TAG="v1.0.0" BODY="notes" run bash "${PROJECT_ROOT}/${SCRIPT}"
	assert_success
	assert_output --partial "Release v1.0.0 already exists"
	assert_output --partial "skipping creation"

	refute_gh_called_with "release create"
}

@test "create-github-release: rerun still populates outputs from the existing release" {
	export MOCK_EXISTING_TAG="v1.0.0"
	export MOCK_EXISTING_RELEASE_ID="987654"
	export MOCK_EXISTING_RELEASE_URL="https://github.com/test-org/test-repo/releases/tag/v1.0.0"

	TAG="v1.0.0" BODY="notes" run bash "${PROJECT_ROOT}/${SCRIPT}"
	assert_success

	assert_output --partial "release-url=https://github.com/test-org/test-repo/releases/tag/v1.0.0"
	assert_output --partial "release-id=987654"

	assert_file_contains "$GITHUB_OUTPUT" "release-url=https://github.com/test-org/test-repo/releases/tag/v1.0.0"
	assert_file_contains "$GITHUB_OUTPUT" "release-id=987654"
	assert_file_contains "$GITHUB_OUTPUT" "tag=v1.0.0"
}

@test "create-github-release: a release for a different tag does not trigger the skip" {
	export MOCK_EXISTING_TAG="v0.9.0"

	TAG="v1.0.0" BODY="notes" run bash "${PROJECT_ROOT}/${SCRIPT}"
	assert_success
	refute_output --partial "skipping creation"

	assert_gh_called_with "release create v1.0.0"
}

# The release object and its assets are created by two separate API calls, so
# an attempt can die between them. Skipping creation must not also skip the
# uploads, or the rerun reports success on a release missing its artifacts.
@test "create-github-release: rerun re-uploads assets to the existing release" {
	local asset="${BATS_TEST_TMPDIR}/artifact.tar.gz"
	echo "data" >"$asset"
	export MOCK_EXISTING_TAG="v1.0.0"

	TAG="v1.0.0" BODY="notes" FILES="$asset" run bash "${PROJECT_ROOT}/${SCRIPT}"
	assert_success
	assert_output --partial "skipping creation"
	assert_output --partial "Uploading 1 asset(s) to existing release v1.0.0"

	refute_gh_called_with "release create"
	# --clobber: an asset the previous attempt did land must overwrite, not fail.
	assert_gh_called_with "release upload v1.0.0 --repo test-org/test-repo --clobber ${asset}"
}

@test "create-github-release: rerun with no requested assets skips the upload" {
	export MOCK_EXISTING_TAG="v1.0.0"

	TAG="v1.0.0" BODY="notes" run bash "${PROJECT_ROOT}/${SCRIPT}"
	assert_success

	refute_gh_called_with "release upload"
}

@test "create-github-release: rerun fails when the asset upload fails" {
	local asset="${BATS_TEST_TMPDIR}/artifact.tar.gz"
	echo "data" >"$asset"
	export MOCK_EXISTING_TAG="v1.0.0"
	export MOCK_UPLOAD_ERROR="HTTP 502: Bad gateway https://cdn.invalid/file?sig=hidden"

	TAG="v1.0.0" BODY="notes" FILES="$asset" run bash "${PROJECT_ROOT}/${SCRIPT}"
	assert_failure
	assert_output --partial "Failed to upload assets to existing release v1.0.0"
	refute_output --partial "sig=hidden"
}

# The empty-match guard is a hard error about the caller's own build output, so
# it must not become a silent no-op just because the release already exists.
@test "create-github-release: rerun still fails when FILE_PATTERNS matches nothing" {
	export MOCK_EXISTING_TAG="v1.0.0"

	TAG="v1.0.0" BODY="notes" FILE_PATTERNS="${BATS_TEST_TMPDIR}/nope-*.tgz" \
		run bash "${PROJECT_ROOT}/${SCRIPT}"
	assert_failure
	assert_output --partial "No release assets matched FILE_PATTERNS"
}

@test "create-github-release: unrelated gh failure still exits non-zero" {
	export MOCK_CREATE_ERROR="HTTP 403: Resource not accessible by integration"

	TAG="v1.0.0" BODY="notes" run bash "${PROJECT_ROOT}/${SCRIPT}"
	assert_failure
	assert_output --partial "Failed to create release"
	assert_output --partial "Resource not accessible by integration"
	refute_output --partial "skipping creation"
}

_sha256() {
	if command -v sha256sum >/dev/null 2>&1; then
		sha256sum "$1" | awk '{print $1}'
	else
		shasum -a 256 "$1" | awk '{print $1}'
	fi
}

@test "create-github-release: CHECKSUMS writes a SHA256SUMS manifest and attaches it (#963)" {
	local dir="${BATS_TEST_TMPDIR}/assets"
	mkdir -p "$dir"
	echo "one" >"$dir/a.tar.gz"
	echo "two" >"$dir/b.whl"

	TAG="v1.0.0" BODY="notes" CHECKSUMS="true" FILE_PATTERNS="$dir/*" \
		run bash "${PROJECT_ROOT}/${SCRIPT}"
	assert_success
	assert_output --partial "Wrote $dir/SHA256SUMS for 2 asset(s)"
	[ -f "$dir/SHA256SUMS" ]
	run cat "$dir/SHA256SUMS"
	assert_output --partial "$(_sha256 "$dir/a.tar.gz")  a.tar.gz"
	assert_output --partial "$(_sha256 "$dir/b.whl")  b.whl"
	refute_output --partial "SHA256SUMS SHA256SUMS"
	assert_gh_called_with "$dir/SHA256SUMS"
}

@test "create-github-release: CHECKSUMS attaches a manifest shipped with the assets as is" {
	local dir="${BATS_TEST_TMPDIR}/assets"
	mkdir -p "$dir"
	echo "one" >"$dir/a.tar.gz"
	printf 'deadbeef  a.tar.gz\n' >"$dir/SHA256SUMS"

	TAG="v1.0.0" BODY="notes" CHECKSUMS="true" FILE_PATTERNS="$dir/*" \
		run bash "${PROJECT_ROOT}/${SCRIPT}"
	assert_success
	assert_output --partial "Attaching the SHA256SUMS manifest shipped with the assets"
	run cat "$dir/SHA256SUMS"
	assert_output "deadbeef  a.tar.gz"
	assert_gh_called_with "$dir/SHA256SUMS"
}

@test "create-github-release: checksums and immutable assets together on a rerun (#963)" {
	# The production default for both: the manifest is generated before the
	# immutability check, so a regenerated manifest identical to the one
	# already published is a no-op and a missing asset still uploads.
	local dir="${BATS_TEST_TMPDIR}/assets"
	mkdir -p "$dir"
	echo "one" >"$dir/a.tar.gz"
	echo "two" >"$dir/b.whl"
	printf '%s  a.tar.gz\n%s  b.whl\n' "$(_sha256 "$dir/a.tar.gz")" "$(_sha256 "$dir/b.whl")" >"${BATS_TEST_TMPDIR}/expected-manifest"
	export MOCK_EXISTING_TAG="v1.0.0"
	export MOCK_EXISTING_ASSETS="$(printf 'a.tar.gz\tsha256:%s\nSHA256SUMS\tsha256:%s' "$(_sha256 "$dir/a.tar.gz")" "$(_sha256 "${BATS_TEST_TMPDIR}/expected-manifest")")"

	TAG="v1.0.0" BODY="notes" CHECKSUMS="true" IMMUTABLE_ASSETS="true" FILE_PATTERNS="$dir/*" \
		run bash "${PROJECT_ROOT}/${SCRIPT}"
	assert_success
	assert_output --partial "Asset a.tar.gz already published with the same digest; skipping"
	assert_output --partial "Asset SHA256SUMS already published with the same digest; skipping"
	assert_output --partial "Uploading 1 asset(s) to existing release v1.0.0"
	assert_gh_called_with "--clobber $dir/b.whl"
	refute_gh_called_with "--clobber $dir/a.tar.gz"
}

@test "create-github-release: CHECKSUMS off leaves the assets alone" {
	local dir="${BATS_TEST_TMPDIR}/assets"
	mkdir -p "$dir"
	echo "one" >"$dir/a.tar.gz"

	TAG="v1.0.0" BODY="notes" FILE_PATTERNS="$dir/*" run bash "${PROJECT_ROOT}/${SCRIPT}"
	assert_success
	[ ! -e "$dir/SHA256SUMS" ]
	refute_gh_called_with "SHA256SUMS"
}

@test "create-github-release: immutable rerun skips an asset already published with the same bytes" {
	local asset="${BATS_TEST_TMPDIR}/artifact.tar.gz"
	echo "data" >"$asset"
	export MOCK_EXISTING_TAG="v1.0.0"
	export MOCK_EXISTING_ASSETS="$(printf 'artifact.tar.gz\tsha256:%s' "$(_sha256 "$asset")")"

	TAG="v1.0.0" BODY="notes" IMMUTABLE_ASSETS="true" FILES="$asset" \
		run bash "${PROJECT_ROOT}/${SCRIPT}"
	assert_success
	assert_output --partial "already published with the same digest; skipping"
	assert_output --partial "nothing to upload"
	refute_gh_called_with "release upload"
}

@test "create-github-release: immutable rerun refuses to overwrite an asset with different bytes" {
	local asset="${BATS_TEST_TMPDIR}/artifact.tar.gz"
	echo "data" >"$asset"
	export MOCK_EXISTING_TAG="v1.0.0"
	export MOCK_EXISTING_ASSETS="$(printf 'artifact.tar.gz\tsha256:0000000000000000000000000000000000000000000000000000000000000000')"

	TAG="v1.0.0" BODY="notes" IMMUTABLE_ASSETS="true" FILES="$asset" \
		run bash "${PROJECT_ROOT}/${SCRIPT}"
	assert_failure
	assert_output --partial "Refusing to overwrite published assets of release v1.0.0"
	assert_output --partial "artifact.tar.gz (published sha256:0000"
	assert_output --partial "recovery tier 2"
	refute_gh_called_with "release upload"
}

@test "create-github-release: immutable rerun uploads only the assets that never landed" {
	local dir="${BATS_TEST_TMPDIR}/assets"
	mkdir -p "$dir"
	echo "one" >"$dir/a.tar.gz"
	echo "two" >"$dir/b.whl"
	export MOCK_EXISTING_TAG="v1.0.0"
	export MOCK_EXISTING_ASSETS="$(printf 'a.tar.gz\tsha256:%s' "$(_sha256 "$dir/a.tar.gz")")"

	TAG="v1.0.0" BODY="notes" IMMUTABLE_ASSETS="true" FILE_PATTERNS="$dir/*" \
		run bash "${PROJECT_ROOT}/${SCRIPT}"
	assert_success
	assert_output --partial "Uploading 1 asset(s) to existing release v1.0.0"
	assert_gh_called_with "release upload v1.0.0 --repo test-org/test-repo --clobber $dir/b.whl"
	refute_gh_called_with "--clobber $dir/a.tar.gz"
}

@test "create-github-release: immutable rerun fails closed when a published digest is unknown" {
	local asset="${BATS_TEST_TMPDIR}/artifact.tar.gz"
	echo "data" >"$asset"
	export MOCK_EXISTING_TAG="v1.0.0"
	export MOCK_EXISTING_ASSETS="$(printf 'artifact.tar.gz\t')"

	TAG="v1.0.0" BODY="notes" IMMUTABLE_ASSETS="true" FILES="$asset" \
		run bash "${PROJECT_ROOT}/${SCRIPT}"
	assert_failure
	assert_output --partial "published digest unknown; cannot verify"
	refute_gh_called_with "release upload"
}

@test "create-github-release: immutable rerun matches an asset name containing spaces" {
	local dir="${BATS_TEST_TMPDIR}/assets"
	mkdir -p "$dir"
	echo "one" >"$dir/my package.tar.gz"
	export MOCK_EXISTING_TAG="v1.0.0"
	export MOCK_EXISTING_ASSETS="$(printf 'my package.tar.gz\tsha256:0000000000000000000000000000000000000000000000000000000000000000')"

	TAG="v1.0.0" BODY="notes" IMMUTABLE_ASSETS="true" FILE_PATTERNS="$dir/*" \
		run bash "${PROJECT_ROOT}/${SCRIPT}"
	assert_failure
	assert_output --partial "my package.tar.gz (published sha256:0000"
	refute_gh_called_with "release upload"
}

@test "create-github-release: depth one without tags keeps the heading and gives one notice" {
	setup_mock_git_repo
	git -C "$MOCK_GIT_REPO" tag v1.0.0
	add_commit "feat: unrelated"
	git clone -q --depth 1 --no-tags "file://$MOCK_GIT_REPO" "$BATS_TEST_TMPDIR/shallow"
	cd "$BATS_TEST_TMPDIR/shallow"
	TAG=v1.0.0 run bash "$PROJECT_ROOT/$SCRIPT"
	assert_success
	assert_equal "$(grep -c '^::notice::' <<<"$output")" 1
	assert_output --partial "not in the checkout"
	assert_gh_called_with "--notes ## [1.0.0] - "
	refute_gh_called_with "unrelated"
}

@test "create-github-release: a tag in another repository needs no local history" {
	setup_mock_git_repo
	cd "$MOCK_GIT_REPO"
	git branch v1.0.0
	TAG=v1.0.0 REPO=other/repo run bash "$PROJECT_ROOT/$SCRIPT"
	assert_success
	assert_output --partial "not in the checkout"
	assert_gh_called_with "release create v1.0.0 --repo other/repo"
	assert_gh_called_with "--notes ## [1.0.0] - "
}

@test "create-github-release: a local tag must resolve to a readable commit" {
	setup_mock_git_repo
	cd "$MOCK_GIT_REPO"
	git tag v1.0.0 HEAD^{tree}
	TAG=v1.0.0 run bash "$PROJECT_ROOT/$SCRIPT"
	assert_failure
	assert_output --partial "v1.0.0"
	refute_gh_called_with "release create"
}

@test "create-github-release: a failed look at a tag stops the release with a reason" {
	setup_mock_git_repo
	cd "$MOCK_GIT_REPO"
	git tag v1.0.0
	add_commit "feat: change"
	git tag v1.1.0
	export REAL_GIT
	REAL_GIT="$(command -v git)"
	mkdir -p "$BATS_TEST_TMPDIR/bin"
	printf '%s\n' '#!/usr/bin/env bash' '[[ "$1" != "$BROKEN" ]] || exit 128' 'exec "$REAL_GIT" "$@"' >"$BATS_TEST_TMPDIR/bin/git"
	chmod +x "$BATS_TEST_TMPDIR/bin/git"
	export PATH="$BATS_TEST_TMPDIR/bin:$PATH"
	BROKEN=show-ref TAG=v1.1.0 run bash "$PROJECT_ROOT/$SCRIPT"
	assert_failure
	assert_output --partial "Could not look up refs/tags/v1.1.0 in the checkout"
	# Git refuses a checkout of another user: that is not a missing checkout.
	GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1 GIT_TEST_ASSUME_DIFFERENT_OWNER=1 TAG=v1.1.0 run bash "$PROJECT_ROOT/$SCRIPT"
	assert_failure
	assert_output --partial "Could not look up refs/tags/v1.1.0 in the checkout"
	mv .git/HEAD .git/HEAD.lost
	TAG=v1.1.0 run bash "$PROJECT_ROOT/$SCRIPT"
	mv .git/HEAD.lost .git/HEAD
	assert_failure
	assert_output --partial "Could not look up refs/tags/v1.1.0 in the checkout"
	BROKEN=tag TAG=v1.1.0 run bash "$PROJECT_ROOT/$SCRIPT"
	assert_failure
	assert_output --partial "Could not read the commits with git tag"
	refute_gh_called_with "release create"
}

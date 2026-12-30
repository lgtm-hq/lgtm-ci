#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Integration tests for scripts/ci/release/update-changelog.sh

load "../../helpers/common"
load "../../helpers/mocks"
load "../../helpers/github_env"

setup() {
	setup_temp_dir
	save_path
	setup_github_env
	export LIB_DIR
	export BATS_TEST_TMPDIR
	export PROJECT_ROOT
}

teardown() {
	restore_path
	teardown_github_env
	teardown_temp_dir
}

# =============================================================================
# Helpers
# =============================================================================

# Create a mock repo with a CHANGELOG.md and a remote
setup_changelog_repo() {
	setup_mock_git_repo || return 1
	cd "$MOCK_GIT_REPO" || return 1

	local bare_dir="${BATS_TEST_TMPDIR}/bare.git"
	git init -q --bare "$bare_dir" || return 1
	git remote add origin "$bare_dir" || return 1
	git push -q origin HEAD:main 2>/dev/null || return 1
}

# Write a changelog file with the given content
write_changelog() {
	local content="$1"
	printf '%s' "$content" >"${MOCK_GIT_REPO}/CHANGELOG.md"
}

# Run update-changelog.sh with the given version and body
run_update_changelog() {
	local version="${1:-1.0.0}"
	local body="${2:-}"
	local changelog_file="${MOCK_GIT_REPO}/CHANGELOG.md"

	# Write body to a temp file to avoid single-quote escaping issues
	local body_file
	body_file=$(mktemp "${BATS_TEST_TMPDIR}/changelog-body.XXXXXX") || {
		echo "mktemp failed for changelog body file" >&2
		return 1
	}
	if [[ -z "$body_file" || ! -e "$body_file" ]]; then
		echo "body_file is empty or does not exist: '$body_file'" >&2
		rm -f "$body_file"
		return 1
	fi
	printf '%s' "$body" >"$body_file"

	run bash -c "
		cd '$MOCK_GIT_REPO'
		export VERSION='$version'
		export CHANGELOG_BODY=\"\$(cat '$body_file')\"
		export CHANGELOG_FILE='$changelog_file'
		export TAG_PREFIX='v'
		export REPO_URL='https://github.com/test-org/test-repo'
		export PUSH='false'
		'$PROJECT_ROOT/scripts/ci/release/update-changelog.sh' 2>&1
	"
	rm -f "$body_file"
}

# =============================================================================
# Tests: duplicate header prevention
# =============================================================================

@test "update-changelog: does not produce duplicate version headers" {
	setup_changelog_repo

	write_changelog '# Changelog

## [Unreleased]

### Added

### Changed

### Deprecated

### Removed

### Fixed

### Security

[Unreleased]: https://github.com/test-org/test-repo/compare/v0.0.0...HEAD'

	run_update_changelog "1.0.0" "### Added

- add new feature (abc1234)"
	assert_success

	# Count occurrences of the version header
	local count
	count=$(grep -c '## \[1\.0\.0\]' "${MOCK_GIT_REPO}/CHANGELOG.md")
	[[ "$count" -eq 1 ]] || {
		echo "Expected exactly 1 version header, found $count" >&2
		cat "${MOCK_GIT_REPO}/CHANGELOG.md" >&2
		return 1
	}
}

@test "update-changelog: strips leading H2 from generated body (MD024 fix)" {
	setup_changelog_repo

	write_changelog '# Changelog

## [Unreleased]

### Added

### Changed

### Deprecated

### Removed

### Fixed

### Security

[Unreleased]: https://github.com/test-org/test-repo/compare/v0.0.0...HEAD'

	# Simulate what generate-changelog.sh produces when VERSION is unset:
	# a "## Unreleased" heading followed by section content
	run_update_changelog "1.0.0" "## Unreleased

### Added

- add new feature (abc1234)"
	assert_success

	local changelog
	changelog=$(cat "${MOCK_GIT_REPO}/CHANGELOG.md")

	# Must NOT contain a bare "## Unreleased" sibling to "## [1.0.0]"
	# (the [Unreleased] reset section is expected, the bare one is not)
	local bare_count
	bare_count=$(echo "$changelog" | grep -c '^## Unreleased$') || true
	[[ "$bare_count" -eq 0 ]] || {
		echo "Expected 0 bare '## Unreleased' headings, found $bare_count" >&2
		echo "$changelog" >&2
		return 1
	}

	# Version header should appear exactly once
	local version_count
	version_count=$(grep -c '## \[1\.0\.0\]' "${MOCK_GIT_REPO}/CHANGELOG.md")
	[[ "$version_count" -eq 1 ]] || {
		echo "Expected exactly 1 version header '## [1.0.0]', found $version_count" >&2
		echo "$changelog" >&2
		return 1
	}

	# The feature entry should still be present
	echo "$changelog" | grep -q 'add new feature' || {
		echo "Expected changelog to contain feature entry 'add new feature'" >&2
		echo "$changelog" >&2
		return 1
	}
}

# =============================================================================
# Tests: preserve existing unreleased entries
# =============================================================================

@test "update-changelog: merges hand-curated entries into standard sections" {
	setup_changelog_repo

	write_changelog '# Changelog

## [Unreleased]

### Added

- Existing feature one ([#1])

### Changed

- Existing workflow change ([#2])

### Deprecated

### Removed

### Fixed

### Security

[Unreleased]: https://github.com/test-org/test-repo/compare/v0.0.0...HEAD
[#1]: https://github.com/test-org/test-repo/pull/1
[#2]: https://github.com/test-org/test-repo/pull/2'

	run_update_changelog "1.0.0" "### Added

- new auto-generated entry (def5678)"
	assert_success

	local changelog
	changelog=$(cat "${MOCK_GIT_REPO}/CHANGELOG.md")

	echo "$changelog" | grep -q 'Previously Unreleased' && fail "Previously Unreleased should not appear"
	echo "$changelog" | grep -q 'Existing feature one' || fail "'Existing feature one' not found in changelog"
	echo "$changelog" | grep -q 'Existing workflow change' || fail "'Existing workflow change' not found in changelog"
	echo "$changelog" | grep -q 'new auto-generated entry' || fail "'new auto-generated entry' not found in changelog"

	run bash -c "awk '/^## \\[1\\.0\\.0\\]/{capture=1;next} capture && /^## \\[/{exit} capture' '${MOCK_GIT_REPO}/CHANGELOG.md' | grep -q '^### Added$'"
	assert_success

	run bash -c "awk '/^## \\[1\\.0\\.0\\]/{capture=1;next} capture && /^## \\[/{exit} capture' '${MOCK_GIT_REPO}/CHANGELOG.md' | grep -q '^### Changed$'"
	assert_success
}

@test "update-changelog: preserves bare unreleased bullets without subsection headings" {
	setup_changelog_repo

	write_changelog '# Changelog

## [Unreleased]

- Legacy flat entry ([#9])

### Added

### Changed

### Deprecated

### Removed

### Fixed

### Security

[Unreleased]: https://github.com/test-org/test-repo/compare/v0.0.0...HEAD
[#9]: https://github.com/test-org/test-repo/pull/9'

	run_update_changelog "1.0.0" "### Added

- generated entry (abc1234)"
	assert_success

	local changelog
	changelog=$(cat "${MOCK_GIT_REPO}/CHANGELOG.md")

	echo "$changelog" | grep -q 'Legacy flat entry' || fail "'Legacy flat entry' not found in changelog"
	echo "$changelog" | grep -q 'generated entry' || fail "'generated entry' not found in changelog"
}

@test "update-changelog: preserves hand-curated unreleased entries" {
	setup_changelog_repo

	write_changelog '# Changelog

## [Unreleased]

### Added

- Existing feature one ([#1])
- Existing feature two ([#2])

### Changed

### Deprecated

### Removed

### Fixed

### Security

[Unreleased]: https://github.com/test-org/test-repo/compare/v0.0.0...HEAD
[#1]: https://github.com/test-org/test-repo/pull/1
[#2]: https://github.com/test-org/test-repo/pull/2'

	run_update_changelog "1.0.0" "### Added

- new auto-generated entry (def5678)"
	assert_success

	local changelog
	changelog=$(cat "${MOCK_GIT_REPO}/CHANGELOG.md")

	# Existing entries should be present in the versioned section
	echo "$changelog" | grep -q 'Existing feature one' || fail "'Existing feature one' not found in changelog"
	echo "$changelog" | grep -q 'Existing feature two' || fail "'Existing feature two' not found in changelog"

	# Auto-generated entry should also be present
	echo "$changelog" | grep -q 'new auto-generated entry' || fail "'new auto-generated entry' not found in changelog"
}

@test "update-changelog: preserves unreleased entries even without generated content" {
	setup_changelog_repo

	write_changelog '# Changelog

## [Unreleased]

### Added

- Manual entry ([#5])

### Changed

### Deprecated

### Removed

### Fixed

### Security

[Unreleased]: https://github.com/test-org/test-repo/compare/v0.0.0...HEAD
[#5]: https://github.com/test-org/test-repo/pull/5'

	# Empty generated body — existing entries should still appear
	run_update_changelog "1.0.0" ""
	assert_success

	local changelog
	changelog=$(cat "${MOCK_GIT_REPO}/CHANGELOG.md")
	echo "$changelog" | grep -q 'Manual entry' || fail "'Manual entry' not found in changelog"
}

# =============================================================================
# Tests: preserve reference links
# =============================================================================

@test "update-changelog: preserves PR reference links" {
	setup_changelog_repo

	write_changelog '# Changelog

## [Unreleased]

### Added

- Feature A ([#10])
- Feature B ([#20])

### Changed

### Deprecated

### Removed

### Fixed

### Security

[Unreleased]: https://github.com/test-org/test-repo/compare/v0.0.0...HEAD
[#10]: https://github.com/test-org/test-repo/pull/10
[#20]: https://github.com/test-org/test-repo/pull/20'

	run_update_changelog "1.0.0" "### Added

- auto feature (aaa1111)"
	assert_success

	local changelog
	changelog=$(cat "${MOCK_GIT_REPO}/CHANGELOG.md")

	# PR reference links must be preserved
	echo "$changelog" | grep -q '\[#10\]: https://github.com/test-org/test-repo/pull/10' || {
		echo "Missing [#10] reference link" >&2
		echo "$changelog" >&2
		return 1
	}
	echo "$changelog" | grep -q '\[#20\]: https://github.com/test-org/test-repo/pull/20' || {
		echo "Missing [#20] reference link" >&2
		echo "$changelog" >&2
		return 1
	}
}

@test "update-changelog: updates Unreleased comparison link" {
	setup_changelog_repo

	write_changelog '# Changelog

## [Unreleased]

### Added

### Changed

### Deprecated

### Removed

### Fixed

### Security

[Unreleased]: https://github.com/test-org/test-repo/compare/v0.0.0...HEAD'

	run_update_changelog "1.0.0" "### Added

- a feature (abc1234)"
	assert_success

	local changelog
	changelog=$(cat "${MOCK_GIT_REPO}/CHANGELOG.md")

	# Unreleased link should point to the new tag
	echo "$changelog" | grep -q '\[Unreleased\]: https://github.com/test-org/test-repo/compare/v1.0.0...HEAD' || {
		echo "Unreleased link not updated correctly" >&2
		echo "$changelog" >&2
		return 1
	}

	# Version comparison link should exist
	echo "$changelog" | grep -q '\[1\.0\.0\]:' || {
		echo "Missing version comparison link" >&2
		echo "$changelog" >&2
		return 1
	}
}

# =============================================================================
# Tests: first release (no prior tags)
# =============================================================================

@test "update-changelog: handles first release from v0.0.0" {
	setup_changelog_repo

	write_changelog '# Changelog

## [Unreleased]

### Added

- Initial feature ([#1])

### Changed

### Deprecated

### Removed

### Fixed

### Security

[Unreleased]: https://github.com/test-org/test-repo/compare/v0.0.0...HEAD
[#1]: https://github.com/test-org/test-repo/pull/1'

	run_update_changelog "0.1.0" "### Added

- auto feature (bbb2222)"
	assert_success

	local changelog
	changelog=$(cat "${MOCK_GIT_REPO}/CHANGELOG.md")

	# Should have a clean [Unreleased] section
	echo "$changelog" | grep -q '## \[Unreleased\]' || fail "'## [Unreleased]' not found in changelog"

	# Should have the versioned section
	echo "$changelog" | grep -q '## \[0\.1\.0\]' || fail "'## [0.1.0]' not found in changelog"

	# Hand-curated entry should be preserved
	echo "$changelog" | grep -q 'Initial feature' || fail "'Initial feature' not found in changelog"

	# Auto-generated entry should be present
	echo "$changelog" | grep -q 'auto feature' || fail "'auto feature' not found in changelog"

	# Reference link for [#1] should be preserved
	echo "$changelog" | grep -q '\[#1\]: https://github.com/test-org/test-repo/pull/1' || fail "'[#1]' reference link not found in changelog"
}

# =============================================================================
# Tests: empty unreleased section
# =============================================================================

@test "update-changelog: works with empty unreleased section" {
	setup_changelog_repo

	write_changelog '# Changelog

## [Unreleased]

### Added

### Changed

### Deprecated

### Removed

### Fixed

### Security

[Unreleased]: https://github.com/test-org/test-repo/compare/v0.0.0...HEAD'

	run_update_changelog "1.0.0" "### Added

- new feature (ccc3333)"
	assert_success

	local changelog
	changelog=$(cat "${MOCK_GIT_REPO}/CHANGELOG.md")

	# Should not have "Previously Unreleased" section when there are no existing entries
	if echo "$changelog" | grep -q 'Previously Unreleased'; then
		echo "Should not have Previously Unreleased when unreleased section was empty" >&2
		echo "$changelog" >&2
		return 1
	fi

	# Should have the feature from generated body
	echo "$changelog" | grep -q 'new feature' || fail "'new feature' not found in changelog"
}

# =============================================================================
# Tests: absent CHANGELOG.md is bootstrapped (#1092)
# =============================================================================

@test "update-changelog: creates CHANGELOG.md with a Keep a Changelog header when absent" {
	setup_changelog_repo
	rm -f "${MOCK_GIT_REPO}/CHANGELOG.md"

	run_update_changelog "0.1.0" "### Added

- first feature (ddd4444)"
	assert_success
	assert_output --partial "CHANGELOG.md not found"
	assert_output --partial "creating it"

	[[ -f "${MOCK_GIT_REPO}/CHANGELOG.md" ]] || fail "CHANGELOG.md was not created"
	local changelog
	changelog=$(cat "${MOCK_GIT_REPO}/CHANGELOG.md")

	# Header, then a fresh [Unreleased] section, then the first release.
	[[ "$changelog" == "# Changelog"* ]] || fail "file does not start with '# Changelog'"
	echo "$changelog" | grep -q 'keepachangelog.com/en/1.1.0' || fail "Keep a Changelog reference missing"
	echo "$changelog" | grep -q 'semver.org/spec/v2.0.0' || fail "Semantic Versioning reference missing"
	echo "$changelog" | grep -q '^## \[Unreleased\]$' || fail "'## [Unreleased]' not found"
	echo "$changelog" | grep -q '^## \[0\.1\.0\] - ' || fail "'## [0.1.0]' not found"
	echo "$changelog" | grep -q 'first feature' || fail "generated entry missing"
	# The placeholder link was rewritten into real compare links.
	if echo "$changelog" | grep -q 'placeholder'; then
		echo "placeholder link survived" >&2
		echo "$changelog" >&2
		return 1
	fi
	echo "$changelog" | grep -q '^\[Unreleased\]: https://github.com/test-org/test-repo/compare/v0.1.0...HEAD$' || fail "Unreleased compare link not rewritten"
	echo "$changelog" | grep -q '^\[0\.1\.0\]: https://github.com/test-org/test-repo/releases/tag/v0.1.0$' || fail "first-release link missing"
	# Exactly one [Unreleased] heading and one 0.1.0 section.
	[[ "$(echo "$changelog" | grep -c '^## \[Unreleased\]')" -eq 1 ]] || fail "duplicate [Unreleased] headings"
	[[ "$(echo "$changelog" | grep -c '^## \[0\.1\.0\]')" -eq 1 ]] || fail "duplicate 0.1.0 sections"
}

@test "update-changelog: bootstrapped CHANGELOG.md is registered as an added path, not untracked" {
	setup_changelog_repo
	rm -f "${MOCK_GIT_REPO}/CHANGELOG.md"

	run_update_changelog "0.1.0" "### Added

- first feature (ddd4444)"
	assert_success

	# check-version-files-changed.sh drops `??` lines, so the new file must
	# show up as intent-to-add (` A`) for a CHANGELOG-only caller to open a PR.
	run git -C "$MOCK_GIT_REPO" status --porcelain -- CHANGELOG.md
	assert_success
	assert_output --regexp '^ A CHANGELOG\.md$'
}

@test "update-changelog: bootstrapped CHANGELOG.md counts as a change for a CHANGELOG-only caller" {
	setup_changelog_repo
	rm -f "${MOCK_GIT_REPO}/CHANGELOG.md"

	run_update_changelog "0.1.0" "### Added

- first feature (ddd4444)"
	assert_success

	# The reusable's next step: with no ecosystems configured, the seeded
	# file alone must yield has-pr-changes=true.
	run bash -c "cd '$MOCK_GIT_REPO' && EXPECT_VERSION_FILES=false '$PROJECT_ROOT/scripts/ci/release/check-version-files-changed.sh' 2>&1"
	assert_success
	run grep -F 'has-pr-changes=true' "$GITHUB_OUTPUT"
	assert_success
}

@test "update-changelog: PUSH=true commits the bootstrapped CHANGELOG.md" {
	setup_changelog_repo
	rm -f "${MOCK_GIT_REPO}/CHANGELOG.md"

	run bash -c "
		cd '$MOCK_GIT_REPO'
		export VERSION='0.1.0'
		export CHANGELOG_BODY='### Added

- pushed (fff6666)'
		export CHANGELOG_FILE='CHANGELOG.md'
		export TAG_PREFIX='v'
		export REPO_URL='https://github.com/test-org/test-repo'
		export PUSH='true'
		export GITHUB_REF_NAME='main'
		'$PROJECT_ROOT/scripts/ci/release/update-changelog.sh' 2>&1
	"
	assert_success
	run git -C "$MOCK_GIT_REPO" show --stat --format=%s HEAD
	assert_success
	assert_line 'docs: update CHANGELOG.md for 0.1.0'
	assert_output --partial 'CHANGELOG.md'
	run git -C "$MOCK_GIT_REPO" status --porcelain -- CHANGELOG.md
	assert_output ""
}

@test "update-changelog: fails by name when the bootstrapped path is gitignored" {
	setup_changelog_repo
	rm -f "${MOCK_GIT_REPO}/CHANGELOG.md"
	echo 'CHANGELOG.md' >"${MOCK_GIT_REPO}/.gitignore"

	run_update_changelog "0.1.0" "### Added

- ignored (aaa7777)"
	assert_failure
	assert_output --partial "Could not register"
	assert_output --partial "ignored by .gitignore"
}

@test "update-changelog: bootstraps a CHANGELOG.md in a nested directory" {
	setup_changelog_repo
	rm -f "${MOCK_GIT_REPO}/CHANGELOG.md"

	run bash -c "
		cd '$MOCK_GIT_REPO'
		export VERSION='0.1.0'
		export CHANGELOG_BODY='### Added

- nested (eee5555)'
		export CHANGELOG_FILE='docs/CHANGELOG.md'
		export TAG_PREFIX='v'
		export REPO_URL='https://github.com/test-org/test-repo'
		export PUSH='false'
		'$PROJECT_ROOT/scripts/ci/release/update-changelog.sh' 2>&1
	"
	assert_success
	[[ -f "${MOCK_GIT_REPO}/docs/CHANGELOG.md" ]] || fail "docs/CHANGELOG.md was not created"
	run grep -c '^## \[0\.1\.0\] - ' "${MOCK_GIT_REPO}/docs/CHANGELOG.md"
	assert_output "1"
}

# =============================================================================
# Tests: existing versioned sections preserved
# =============================================================================

@test "update-changelog: preserves existing versioned sections" {
	setup_changelog_repo

	write_changelog '# Changelog

## [Unreleased]

### Added

### Changed

### Deprecated

### Removed

### Fixed

### Security

## [0.1.0] - 2026-01-01

### Added

- old feature (aaa1111)

[Unreleased]: https://github.com/test-org/test-repo/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/test-org/test-repo/releases/tag/v0.1.0'

	(cd "$MOCK_GIT_REPO" && git tag v0.1.0)

	run_update_changelog "0.2.0" "### Added

- newer feature (ddd4444)"
	assert_success

	local changelog
	changelog=$(cat "${MOCK_GIT_REPO}/CHANGELOG.md")

	# Both versions should exist
	echo "$changelog" | grep -q '## \[0\.2\.0\]' || fail "'## [0.2.0]' not found in changelog"
	echo "$changelog" | grep -q '## \[0\.1\.0\]' || fail "'## [0.1.0]' not found in changelog"

	# Old feature preserved
	echo "$changelog" | grep -q 'old feature' || fail "'old feature' not found in changelog"

	# New feature present
	echo "$changelog" | grep -q 'newer feature' || fail "'newer feature' not found in changelog"

	# Old version link preserved
	echo "$changelog" | grep -q '\[0\.1\.0\]: https://github.com/test-org/test-repo/' || {
		echo "Missing [0.1.0] comparison link" >&2
		echo "$changelog" >&2
		return 1
	}
}

# =============================================================================
# Tests: lint compliance (MD034, prettier formatting)
# =============================================================================

@test "update-changelog: blank line before link definitions" {
	setup_changelog_repo

	write_changelog '# Changelog

## [Unreleased]

### Added

- Feature ([#1])

### Changed

### Deprecated

### Removed

### Fixed

### Security

[Unreleased]: https://github.com/test-org/test-repo/compare/v0.0.0...HEAD
[#1]: https://github.com/test-org/test-repo/pull/1'

	run_update_changelog "1.0.0" "### Added

- new feature (abc1234)"
	assert_success

	# The line immediately before [Unreleased]: must be blank (prevents
	# prettier violations when content runs directly into link definitions)
	run bash -c "awk '/^\[Unreleased\]:/{print prev} {prev=\$0}' '${MOCK_GIT_REPO}/CHANGELOG.md'"
	assert_output ""
}

@test "update-changelog: generates valid reference link definitions" {
	setup_changelog_repo

	write_changelog '# Changelog

## [Unreleased]

### Added

### Changed

### Deprecated

### Removed

### Fixed

### Security

[Unreleased]: https://github.com/test-org/test-repo/compare/v0.0.0...HEAD'

	run_update_changelog "1.0.0" "### Added

- a feature (abc1234)"
	assert_success

	# New [Unreleased] link must be present with correct tag
	run bash -c "grep '^\[Unreleased\]:' '${MOCK_GIT_REPO}/CHANGELOG.md'"
	assert_output --partial "compare/v1.0.0...HEAD"

	# New version link must be present
	run bash -c "grep '^\[1\.0\.0\]:' '${MOCK_GIT_REPO}/CHANGELOG.md'"
	assert_success
}

@test "update-changelog: deduplicates when same version already exists" {
	setup_changelog_repo

	# Simulate the scenario where a version PR was merged but the tag was
	# never created, so the next run calculates the same version again.
	write_changelog '# Changelog

## [Unreleased]

### Added

### Changed

### Deprecated

### Removed

### Fixed

### Security

## [0.6.0] - 2026-02-10

### Added

- old feature from first run (aaa1111)

## [0.5.0] - 2026-02-09

### Added

- even older feature (bbb2222)

[Unreleased]: https://github.com/test-org/test-repo/compare/v0.6.0...HEAD
[0.6.0]: https://github.com/test-org/test-repo/compare/v0.5.0...v0.6.0
[0.5.0]: https://github.com/test-org/test-repo/releases/tag/v0.5.0'

	(cd "$MOCK_GIT_REPO" && git tag v0.5.0)

	run_update_changelog "0.6.0" "### Added

- old feature from first run (aaa1111)

### Fixed

- new fix added since first run (ccc3333)"
	assert_success

	local changelog
	changelog=$(cat "${MOCK_GIT_REPO}/CHANGELOG.md")

	# Exactly one version header for 0.6.0
	local count
	count=$(echo "$changelog" | grep -c '## \[0\.6\.0\]')
	[[ "$count" -eq 1 ]] || {
		echo "Expected exactly 1 version header for 0.6.0, found $count" >&2
		echo "$changelog" >&2
		return 1
	}

	# Exactly one link definition for 0.6.0 (no MD053 duplicate)
	local link_count
	link_count=$(echo "$changelog" | grep -c '^\[0\.6\.0\]:')
	[[ "$link_count" -eq 1 ]] || {
		echo "Expected exactly 1 link definition for [0.6.0], found $link_count" >&2
		echo "$changelog" >&2
		return 1
	}

	# The 0.5.0 section should still be preserved
	echo "$changelog" | grep -q '## \[0\.5\.0\]' || fail "'## [0.5.0]' not found in changelog"
	echo "$changelog" | grep -q 'even older feature' || fail "'even older feature' not found in changelog"

	# The 0.5.0 link should still be preserved
	echo "$changelog" | grep -q '\[0\.5\.0\]:' || fail "'[0.5.0]' link not found in changelog"

	# The new fix should be present in the updated 0.6.0 section
	echo "$changelog" | grep -q 'new fix added since first run' || fail "'new fix added since first run' not found in changelog"
}

@test "update-changelog: deduplicates when duplicate is the only version section" {
	setup_changelog_repo

	# Edge case: the duplicate version is the last (and only) section before
	# the link definitions. in_dup_version must be cleared so the
	# [Unreleased]: handler still fires.
	write_changelog '# Changelog

## [Unreleased]

### Added

### Changed

### Deprecated

### Removed

### Fixed

### Security

## [1.0.0] - 2026-02-10

### Added

- initial release feature (aaa1111)

[Unreleased]: https://github.com/test-org/test-repo/compare/v1.0.0...HEAD
[1.0.0]: https://github.com/test-org/test-repo/releases/tag/v1.0.0'

	run_update_changelog "1.0.0" "### Added

- initial release feature (aaa1111)

### Fixed

- hotfix after version PR merged (bbb2222)"
	assert_success

	local changelog
	changelog=$(cat "${MOCK_GIT_REPO}/CHANGELOG.md")

	# Exactly one version header
	local count
	count=$(echo "$changelog" | grep -c '## \[1\.0\.0\]')
	[[ "$count" -eq 1 ]] || {
		echo "Expected exactly 1 version header for 1.0.0, found $count" >&2
		echo "$changelog" >&2
		return 1
	}

	# Exactly one link definition (no MD053 duplicate)
	local link_count
	link_count=$(echo "$changelog" | grep -c '^\[1\.0\.0\]:')
	[[ "$link_count" -eq 1 ]] || {
		echo "Expected exactly 1 link definition for [1.0.0], found $link_count" >&2
		echo "$changelog" >&2
		return 1
	}

	# Unreleased link must still be emitted
	echo "$changelog" | grep -q '^\[Unreleased\]: https://github.com/test-org/test-repo/compare/v1.0.0...HEAD' || {
		echo "Missing or incorrect [Unreleased] link" >&2
		echo "$changelog" >&2
		return 1
	}

	# The hotfix should be present
	echo "$changelog" | grep -q 'hotfix after version PR merged' || fail "'hotfix after version PR merged' not found in changelog"
}

@test "update-changelog: preserves breaking changes table with MD032 spacing" {
	setup_changelog_repo

	write_changelog '# Changelog

## [Unreleased]

Target release: **v0.25.0** (breaking).

### Added

- **actions**: new composite (#99)

### Changed

### Deprecated

### Removed

### Fixed

### Security

### Breaking changes

| Removed | Use instead |
| --- | --- |
| old-workflow.yml | new-workflow.yml |

See [docs/example.md](docs/example.md).

[Unreleased]: https://github.com/test-org/test-repo/compare/v0.0.0...HEAD'

	run_update_changelog "0.25.0" "### Changed

- **ci**: breaking change (abc1234)"
	assert_success

	local changelog
	changelog=$(cat "${MOCK_GIT_REPO}/CHANGELOG.md")

	run bash -c 'grep -c "Target release: \*\*v0.25.0\*\*" <<<"$1"' _ "$changelog"
	assert_success
	[ "$output" -eq 1 ] || fail "expected exactly one Target release line, found ${output}"

	run bash -c 'grep -c "new composite" <<<"$1"' _ "$changelog"
	assert_success
	[ "$output" -eq 1 ] || fail "expected exactly one new composite line, found ${output}"

	run bash -c 'grep -c "| Removed | Use instead |" <<<"$1"' _ "$changelog"
	assert_success
	[ "$output" -eq 1 ] || fail "expected exactly one migration table header, found ${output}"

	run bash -c 'grep -c "### Breaking changes" <<<"$1"' _ "$changelog"
	assert_success
	[ "$output" -eq 1 ] || fail "expected exactly one breaking changes heading, found ${output}"

	# MD032: blank line between list and table (no bullet line immediately before |)
	run bash -c "
		awk '
			/^-/ { last = \$0; next }
			/^\|/ && last ~ /^-/ {
				print \"bullet immediately before table row\" > \"/dev/stderr\"
				exit 1
			}
			{ last = \"\" }
		' '${MOCK_GIT_REPO}/CHANGELOG.md'
	"
	assert_success

	# MD032: blank line between prose and first bullet
	run bash -c "
		awk '
			/^Target release:/ { prose = 1; prev = \$0; next }
			prose && /^-/ {
				if (prev !~ /^$/) {
					print \"prose immediately before bullet\" > \"/dev/stderr\"
					exit 1
				}
				prose = 0
			}
			{ prev = \$0 }
		' '${MOCK_GIT_REPO}/CHANGELOG.md'
	"
	assert_success
}

@test "update-changelog: no triple-blank-line runs" {
	setup_changelog_repo

	write_changelog '# Changelog

## [Unreleased]

### Added

- Feature A ([#1])
- Feature B ([#2])

### Changed

### Deprecated

### Removed

### Fixed

### Security

[Unreleased]: https://github.com/test-org/test-repo/compare/v0.0.0...HEAD
[#1]: https://github.com/test-org/test-repo/pull/1
[#2]: https://github.com/test-org/test-repo/pull/2'

	run_update_changelog "1.0.0" "### Added

- new feature (abc1234)"
	assert_success

	# Check for 3+ consecutive blank lines (violates prettier/markdownlint)
	run bash -c "
		awk '
			/^$/ { blank++; next }
			{ if (blank >= 3) { found=1 }; blank=0 }
			END { exit found ? 1 : 0 }
		' '${MOCK_GIT_REPO}/CHANGELOG.md'
	"
	assert_success
}

@test "update-changelog: compare link starts at the latest stable tag, not a newer prerelease" {
	setup_changelog_repo
	git tag "v1.0.0"
	git commit -q --allow-empty -m "ci(release): checkpoint prerelease 1.0.1a1"
	git tag "v1.0.1a1"
	git commit -q --allow-empty -m "fix: a bug"
	write_changelog '# Changelog

## [Unreleased]

[Unreleased]: https://github.com/test-org/test-repo/compare/v1.0.0...HEAD'

	run_update_changelog "1.0.1" "### Fixed
- a bug"
	assert_success
	run cat "${MOCK_GIT_REPO}/CHANGELOG.md"
	assert_output --partial "compare/v1.0.0...v1.0.1"
	refute_output --partial "v1.0.1a1"
}

@test "update-changelog: a failed tag lookup leaves the changelog untouched" {
	setup_changelog_repo
	write_changelog "# Changelog"
	export GIT_DIR="$BATS_TEST_TMPDIR/missing"
	run_update_changelog "1.0.0" "New feature"
	assert_failure
	assert_output --partial "git tag"
	assert_output --partial "not a git repository"
	refute_output --partial "$GIT_DIR"
	assert_equal "$(cat CHANGELOG.md)" "# Changelog"
}

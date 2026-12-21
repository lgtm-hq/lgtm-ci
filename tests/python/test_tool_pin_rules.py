# SPDX-License-Identifier: MIT
"""Tests for ``scripts/ci/release/tool_pin_rules.py`` (#1946)."""

from __future__ import annotations

from collections.abc import Callable
from types import ModuleType

import pytest
from assertpy import assert_that

OLD = "sha256:" + "1" * 64
NEW = "sha256:" + "2" * 64
VERSIONS_ENV = (
    "@@ -1,2 +1,2 @@\n"
    " # renovate: datasource=pypi depName=lintro\n"
    '-DEFAULT_LINTRO_VERSION="0.190.0"\n'
    '+DEFAULT_LINTRO_VERSION="0.191.0"'
)
IMAGE = (
    "@@ -9 +9 @@\n"
    f'-        default: "ghcr.io/lgtm-hq/py-lintro@{OLD}"\n'
    f'+        default: "ghcr.io/lgtm-hq/py-lintro@{NEW}"'
)
PYPROJECT = '@@ -31 +31 @@\n-  "lintro==0.190.0",\n+  "lintro==0.191.0",'
UV_LOCK = (
    "@@ -10,3 +10,3 @@\n"
    ' name = "lintro"\n'
    '-version = "0.190.0"\n'
    '-sdist = { url = "https://files.pythonhosted.org/packages/ab/cd/'
    + "e" * 56
    + '/lintro-0.190.0.tar.gz", hash = "sha256:'
    + "3" * 64
    + '", size = 1234, upload-time = "2026-12-16T10:32:46Z" }\n'
    '+version = "0.191.0"\n'
    '+sdist = { url = "https://files.pythonhosted.org/packages/0f/9a/'
    + "f" * 56
    + '/lintro-0.191.0.tar.gz", hash = "sha256:'
    + "4" * 64
    + '", size = 1301, upload-time = "2026-12-18T09:00:00Z" }'
)


@pytest.fixture(name="rules", scope="module")
def fixture_rules(load_script: Callable[[str], ModuleType]) -> ModuleType:
    """Load the rules module once."""
    return load_script("scripts/ci/release/tool_pin_rules.py")


@pytest.mark.parametrize(
    ("path", "patch", "paths"),
    [
        ("scripts/ci/versions.env", VERSIONS_ENV, set()),
        (".github/workflows/reusable-quality-lint.yml", IMAGE, set()),
        ("docs/reference/reusable-security-audit.md", IMAGE, set()),
        ("pyproject.toml", PYPROJECT, set()),
        ("uv.lock", UV_LOCK, {"uv.lock", "pyproject.toml"}),
    ],
)
def test_managed_pin_swaps_pass(
    rules: ModuleType, path: str, patch: str, paths: set[str]
) -> None:
    """Version and digest swaps in managed locations are tool-pin bumps."""
    assert_that(rules.file_problems(path, patch, paths)).is_empty()


@pytest.mark.parametrize(
    ("path", "patch", "paths", "reason"),
    [
        (".github/workflows/ci.yml", IMAGE, set(), "not a managed tool-pin location"),
        (
            "scripts/ci/actions/run-ai-review.sh",
            PYPROJECT,
            set(),
            "not a managed tool-pin location",
        ),
        (
            ".github/workflows/reusable-quality-lint.yml",
            "@@ -1 +1 @@\n-  timeout-minutes: 1.2\n+  timeout-minutes: 1.3",
            set(),
            "not its managed pin",
        ),
        (
            "pyproject.toml",
            '@@ -3 +3 @@\n-  "pytest==9.0.1",\n+  "pytest==9.0.2",',
            set(),
            "not its managed pin",
        ),
        (
            "scripts/ci/versions.env",
            "@@ -1 +1 @@\n"
            '-DEFAULT_LINTRO_VERSION="0.190.0"\n'
            '+DEFAULT_LINTRO_VERSION="0.191.0"',
            set(),
            "one line under a renovate annotation",
        ),
        (
            "scripts/ci/versions.env",
            VERSIONS_ENV.replace('"0.191.0"', '"0.189.0"'),
            set(),
            "downgrades a pin",
        ),
        (
            "pyproject.toml",
            PYPROJECT + '\n+  "evil==1.0.0",',
            set(),
            "adds or removes lines",
        ),
        ("uv.lock", UV_LOCK, {"uv.lock"}, "changes without pyproject.toml"),
        (
            "uv.lock",
            UV_LOCK.replace(
                "https://files.pythonhosted.org/packages/0f",
                "https://evil.example/packages/0f",
            ),
            {"uv.lock", "pyproject.toml"},
            "URL on evil.example",
        ),
        ("scripts/ci/versions.env", None, set(), "no diff to verify"),
        ("scripts/ci/versions.env", "@@ -1 +1 @@\n x", set(), "no change to verify"),
    ],
)
def test_anything_else_is_refused(
    rules: ModuleType,
    path: str,
    patch: str | None,
    paths: set[str],
    reason: str,
) -> None:
    """Unmanaged paths, other lines, missing annotations, downgrades, odd locks fail."""
    problems = rules.file_problems(path, patch, paths)

    assert_that(problems).is_not_empty()
    assert_that(" ".join(problems)).contains(reason)


def test_double_dash_content_lines_are_changes_not_headers(rules: ModuleType) -> None:
    """A removed line reading '-- x' is a removal; skipping it would fail open."""
    patch = (
        '@@ -1,2 +1,1 @@\n " # renovate: x"\n--- removed config\n-x="1.0.0"\n+x="1.0.1"'
    )

    assert_that(
        rules.line_problems(rules.location("scripts/ci/versions.env"), "v", patch)
    ).contains(
        "v: adds or removes lines, not only swaps pins",
    )


def test_swaps_are_compared_pairwise_not_as_a_bag(rules: ModuleType) -> None:
    """Reordering two pinned lines is not a version swap."""
    patch = (
        "@@ -1,3 +1,3 @@\n # renovate: a\n"
        '-A="1.0.0"\n-B="2.0.0"\n'
        '+B="2.0.1"\n+A="1.0.1"'
    )

    assert_that(
        rules.line_problems(rules.location("scripts/ci/versions.env"), "v", patch)
    ).contains(
        "v: changes more than version or digest tokens",
    )


def test_unexpected_patch_text_is_refused(rules: ModuleType) -> None:
    """Text outside the hunk grammar is a problem, not ignored."""
    problems = rules.file_problems("scripts/ci/versions.env", "@@ -1 +1 @@\n*x", set())

    assert_that(" ".join(problems)).contains("unexpected patch line")


NPM_PATCH = (
    "@@ -5,2 +5,2 @@\n"
    '-      "resolved": "https://registry.npmjs.org/@openai/codex/-/codex-0.177.4.tgz",\n'
    '+      "resolved": "https://registry.npmjs.org/@openai/codex/-/codex-0.179.0.tgz",'
)
LOCK_PATHS = {
    "scripts/ci/ai-review-cli/codex/package-lock.json",
    "scripts/ci/ai-review-cli/codex/package.json",
}


def test_a_version_bump_of_the_same_lock_package_passes(rules: ModuleType) -> None:
    """Same registry, same package path, only the version differs."""
    problems = rules.file_problems(
        "scripts/ci/ai-review-cli/codex/package-lock.json", NPM_PATCH, LOCK_PATHS
    )

    assert_that(problems).is_empty()


@pytest.mark.parametrize(
    ("path", "patch", "paths"),
    [
        (
            "scripts/ci/ai-review-cli/codex/package-lock.json",
            NPM_PATCH.replace(
                "@openai/codex/-/codex-0.179.0.tgz", "evil-pkg/-/evil-pkg-9.9.9.tgz"
            ),
            LOCK_PATHS,
        ),
        (
            "uv.lock",
            UV_LOCK.replace("/lintro-0.191.0.tar.gz", "/evil-9.9.9.tar.gz"),
            {"uv.lock", "pyproject.toml"},
        ),
    ],
)
def test_a_lock_url_for_another_package_is_refused(
    rules: ModuleType, path: str, patch: str, paths: set[str]
) -> None:
    """A lock URL may change its version, never its package, even on the same host."""
    problems = rules.file_problems(path, patch, paths)

    assert_that(" ".join(problems)).contains("changes more than version or digest")


def test_two_lines_under_one_annotation_are_refused(rules: ModuleType) -> None:
    """Each renovate annotation covers one pin line, so a two-line swap fails."""
    patch = (
        "@@ -1,3 +1,3 @@\n # renovate: datasource=pypi depName=lintro\n"
        '-DEFAULT_LINTRO_VERSION="0.190.0"\n-DEFAULT_X_VERSION="1.0.0"\n'
        '+DEFAULT_LINTRO_VERSION="0.191.0"\n+DEFAULT_X_VERSION="1.0.1"'
    )

    problems = rules.file_problems("scripts/ci/versions.env", patch, set())

    assert_that(" ".join(problems)).contains("one line under a renovate annotation")


@pytest.mark.parametrize(
    ("old", "new", "expected"),
    [
        ("0.131.0", "0.131.0-rc1", True),
        ("0.131.0", "0.131.0rc1", True),
        ("0.131.0rc1", "0.131.0", False),
        ("0.131.0", "0.131.1", False),
        ("1.2", "1.10", False),
    ],
)
def test_pre_releases_sort_below_their_release(
    rules: ModuleType, old: str, new: str, expected: bool
) -> None:
    """Moving from a release to its pre-release is a downgrade."""
    assert_that(rules.downgraded(f"x {old}", f"x {new}")).is_equal_to(expected)


def test_an_ip_address_is_not_a_version(rules: ModuleType) -> None:
    """Changing an IP address is not a version swap."""
    patch = (
        "@@ -1,2 +1,2 @@\n # renovate: x\n"
        '-DEFAULT_HOST_VERSION="10.0.0.1"\n+DEFAULT_HOST_VERSION="10.0.0.2"'
    )

    problems = rules.file_problems("scripts/ci/versions.env", patch, set())

    assert_that(" ".join(problems)).contains("changes more than version or digest")


@pytest.mark.parametrize(
    "path",
    [
        "scripts/ci/ai-review-cli/codex/nested/package-lock.json",
        "docs/reference/sub/page.md",
    ],
)
def test_globs_do_not_cross_directories(rules: ModuleType, path: str) -> None:
    """A '*' in a managed location matches one path segment only."""
    assert_that(rules.location(path)).is_none()


@pytest.mark.parametrize("status", ["renamed", "added", "removed", "copied"])
def test_only_in_place_modifications_qualify(rules: ModuleType, status: str) -> None:
    """A renamed, added, removed or copied file is never a pin bump."""
    problems = rules.file_problems(
        "scripts/ci/versions.env", VERSIONS_ENV, set(), status=status
    )

    assert_that(problems).is_equal_to(
        [f"scripts/ci/versions.env is {status}, not modified in place"],
    )


NPM_OK = "https://registry.npmjs.org/@openai/codex/-/codex-0.179.0.tgz"


@pytest.mark.parametrize(
    "url",
    [
        "https://evil.example\\\\@registry.npmjs.org/@openai/codex/-/codex-0.179.0.tgz",
        "https://evil.example\\@registry.npmjs.org/@openai/codex/-/codex-0.179.0.tgz",
        "https://user@registry.npmjs.org/@openai/codex/-/codex-0.179.0.tgz",
        "https://registry.npmjs.org:8443/@openai/codex/-/codex-0.179.0.tgz",
        "http://registry.npmjs.org/@openai/codex/-/codex-0.179.0.tgz",
        f"{NPM_OK}?x=1",
        f"{NPM_OK}#frag",
        "https://registry.npmjs.org.evil.example/@openai/codex/-/codex-0.179.0.tgz",
    ],
)
def test_lock_urls_must_be_plain_https_registry_urls(
    rules: ModuleType, url: str
) -> None:
    """Backslashes, userinfo, ports, http, queries and fragments are refused."""
    patch = NPM_PATCH.replace(NPM_OK, url)

    problems = rules.file_problems(
        "scripts/ci/ai-review-cli/codex/package-lock.json", patch, LOCK_PATHS
    )

    assert_that(problems).is_not_empty()


def test_a_uv_lock_backslash_url_is_refused(rules: ModuleType) -> None:
    """The strict URL check applies to uv.lock too."""
    patch = UV_LOCK.replace(
        "https://files.pythonhosted.org/packages/0f",
        "https://evil.example\\@files.pythonhosted.org/packages/0f",
    )

    problems = rules.file_problems("uv.lock", patch, {"uv.lock", "pyproject.toml"})

    assert_that(" ".join(problems)).contains("not a plain https registry URL")


def test_a_lock_line_must_keep_its_url(rules: ModuleType) -> None:
    """Replacing a URL with text shaped like its normal form is not a swap."""
    patch = NPM_PATCH.replace(
        NPM_OK, "<registry.npmjs.org/@openai/codex/-/codex-<v>.tgz>"
    )

    problems = rules.file_problems(
        "scripts/ci/ai-review-cli/codex/package-lock.json", patch, LOCK_PATHS
    )

    assert_that(" ".join(problems)).contains("adds or drops a URL")


@pytest.mark.parametrize(
    ("old", "new", "expected"),
    [
        ("1.2.3rc10", "1.2.3rc2", True),
        ("1.2.3rc2", "1.2.3rc10", False),
        ("1.2.3b1", "1.2.3rc1", False),
        ("1.2.3rc1", "1.2.3b1", True),
        ("1.2.3-beta.11", "1.2.3-beta.2", True),
        ("1.2.3-alpha.1", "1.2.3-beta.1", False),
    ],
)
def test_pre_release_numbers_compare_numerically(
    rules: ModuleType, old: str, new: str, expected: bool
) -> None:
    """rc10 is newer than rc2; labels order dev < a < b < rc."""
    assert_that(rules.downgraded(f"x {old}", f"x {new}")).is_equal_to(expected)


@pytest.mark.parametrize(
    ("old", "new", "expected"),
    [
        ("1.2.3post2", "1.2.3post1", True),
        ("1.0.0.post1", "1.0.0", True),
        ("1.0.0", "1.0.0.post1", False),
        ("1.0.0", "1.0.0.dev5", True),
        ("1.0.0a1", "1.0.0.dev1", True),
        ("1.0.0rc1", "1.0.0.dev1", True),
        ("1.0.0.dev1", "1.0.0a1", False),
        ("1.2.0", "1.2", False),
        ("1.2", "1.2.0", False),
        ("1.2.0", "1.1.9", True),
    ],
)
def test_pep440_order_is_dev_pre_final_post(
    rules: ModuleType, old: str, new: str, expected: bool
) -> None:
    """post > final > rc > b > a > dev; trailing zero release parts are equal."""
    assert_that(rules.downgraded(f"x {old}", f"x {new}")).is_equal_to(expected)


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("1.2.3", "1.2.3-nightly"),
        ("1.0.0", "1.0.0-hotfix"),
        ("1.0.0-next.4", "1.0.0-next.5"),
        ("1.0.0", "1.0.0-canary"),
        ("1.0.0", "1.0.0+build.7"),
        ("1.0.0-nightly", "1.0.1"),
        ("1.2.3", "1.2.3-1"),
        ("1.2.3", "1.2.3-01"),
        ("1.2.3", "1.2.3-1.dev2"),
    ],
)
def test_a_suffix_the_check_cannot_order_fails_closed(
    rules: ModuleType, old: str, new: str
) -> None:
    """An unknown suffix on either side is refused, so a person merges it."""
    patch = (
        "@@ -1,2 +1,2 @@\n # renovate: datasource=pypi depName=x\n"
        f'-DEFAULT_X_VERSION="{old}"\n+DEFAULT_X_VERSION="{new}"'
    )

    with pytest.raises(rules.UnorderedVersion):
        rules.downgraded(f"x {old}", f"x {new}")
    problems = rules.file_problems("scripts/ci/versions.env", patch, set())
    assert_that(" ".join(problems)).contains("cannot order version")


def test_lock_urls_are_not_read_as_versions(rules: ModuleType) -> None:
    """A file name in a lock URL (codex-0.177.4.tgz) is not an unordered version."""
    assert_that(
        rules.downgraded(NPM_PATCH.split("\n")[1], NPM_PATCH.split("\n")[2])
    ).is_false()


CODEX_JSON = "scripts/ci/ai-review-cli/codex/package.json"


def codex_bump(old: str, new: str) -> str:
    """Return a package.json patch moving @openai/codex from ``old`` to ``new``."""
    return f'@@ -7 +7 @@\n-    "@openai/codex": "{old}"\n+    "@openai/codex": "{new}"'


@pytest.mark.parametrize(
    ("old", "new", "reason"),
    [
        ("1.2.3", "1.2.3-post.1", "downgrades a pin"),
        ("1.2.3", "1.2.3-1", "downgrades a pin"),
        ("1.2.3", "1.2.3-rc.1", "downgrades a pin"),
        ("1.2.3-beta.11", "1.2.3-beta.2", "downgrades a pin"),
        ("1.2.3-beta.1", "1.2.3-alpha.9", "downgrades a pin"),
        ("1.2.3-alpha.1", "1.2.3-alpha", "downgrades a pin"),
        ("1.2.3", "1.2.3.post1", "changes more than version or digest"),
        ("1.2.3", "1.2.4rc1", "changes more than version or digest"),
        ("1.2.3", "1.2.4+b7", "cannot order version"),
        ("1.2.3", "1.2.4-01", "cannot order version"),
        ("1.2.3", "1.3", "cannot order version"),
        ("1.2.3", "01.2.4", "cannot order version"),
        ("1.2.3", "1.2.4-rc.", "cannot order version"),
        ("1.2.3", "1.2.4-rc..1", "cannot order version"),
        ("1.2.3", "1.2.4-rc.01", "cannot order version"),
        ("1.2.3", "1.02.4", "cannot order version"),
        ("1.2.3", "v1.2.4", "cannot order version"),
        ("1.2", "1.2.4", "cannot order version"),
    ],
)
def test_npm_pins_are_ordered_by_semver(
    rules: ModuleType, old: str, new: str, reason: str
) -> None:
    """Every SemVer pre-release sorts below its release (#1971)."""
    problems = rules.file_problems(CODEX_JSON, codex_bump(old, new), set())

    assert_that(" ".join(problems)).contains(reason)


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("1.2.3", "1.2.4"),
        ("1.2.3-rc.1", "1.2.3"),
        ("1.2.3-alpha.2", "1.2.3-beta.1"),
        ("1.2.3-beta.2", "1.2.3-beta.11"),
        ("1.2.3-alpha", "1.2.3-alpha.1"),
    ],
)
def test_npm_semver_upgrades_pass(rules: ModuleType, old: str, new: str) -> None:
    """SemVer upgrades of an npm pin still qualify."""
    assert_that(rules.file_problems(CODEX_JSON, codex_bump(old, new), set())).is_empty()


def test_the_annotation_datasource_picks_the_ordering(rules: ModuleType) -> None:
    """A -post.1 suffix is a PEP 440 upgrade for PyPI but a SemVer downgrade."""
    patch = (
        "@@ -1,2 +1,2 @@\n # renovate: datasource={ds} depName=x\n"
        '-DEFAULT_X_VERSION="1.2.3"\n+DEFAULT_X_VERSION="1.2.3-post.1"'
    )

    pypi = rules.file_problems(
        "scripts/ci/versions.env", patch.format(ds="pypi"), set()
    )
    npm = rules.file_problems("scripts/ci/versions.env", patch.format(ds="npm"), set())

    assert_that(pypi).is_empty()
    assert_that(" ".join(npm)).contains("downgrades a pin")


@pytest.mark.parametrize(
    ("old", "new"),
    [
        (f'X="1.2.3" # {"a" * 40}', f'X="{"a" * 40}" # 1.2.3'),
        (f'X="1.2.3" # {"b" * 64}', f'X="{"b" * 64}" # 1.2.3'),
        (f'X="{"a" * 40}"', f'X="{"c" * 64}"'),
        (f'X="{"c" * 64}"', f'X="sha256:{"c" * 64}"'),
    ],
)
def test_a_version_or_digest_never_turns_into_another_kind(
    rules: ModuleType, old: str, new: str
) -> None:
    """Placeholders keep the kind, so a version-to-hash swap is refused (#1971)."""
    patch = (
        "@@ -1,2 +1,2 @@\n # renovate: datasource=github-tags depName=x\n"
        f"-{old}\n+{new}"
    )

    problems = rules.file_problems("scripts/ci/versions.env", patch, set())

    assert_that(" ".join(problems)).contains("changes more than version or digest")


def test_unequal_version_counts_are_refused(rules: ModuleType) -> None:
    """downgraded() pairs versions exactly; a count mismatch cannot pass (#1971)."""
    with pytest.raises(rules.UnorderedVersion):
        rules.downgraded("x 1.2.3 1.2.4", "x 1.2.4")


def github_release_bump(old: str, new: str) -> str:
    """Return a versions.env patch for a github-releases pin from old to new."""
    return (
        "@@ -1,2 +1,2 @@\n"
        " # renovate: datasource=github-releases depName=x\n"
        f"-X={old}\n+X={new}"
    )


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ('"1.2.3"', '"1.3"'),
        ('"1.2.3"', '"01.2.4"'),
        ('"1.2.3"', '"1.2.4-rc."'),
        ('"v1.2.3"', '"v1.3"'),
    ],
)
def test_annotated_semver_pins_stay_exact(
    rules: ModuleType, old: str, new: str
) -> None:
    """A SemVer pin never becomes a partial, zero-padded or malformed version."""
    problems = rules.file_problems(
        "scripts/ci/versions.env", github_release_bump(old, new), set()
    )

    assert_that(" ".join(problems)).contains("cannot order version")


def test_annotated_v_prefixed_semver_upgrade_passes(rules: ModuleType) -> None:
    """GitHub tags keep their v prefix (v0.3.0 -> v0.4.0)."""
    patch = github_release_bump('"v0.3.0"', '"v0.4.0"')

    assert_that(rules.file_problems("scripts/ci/versions.env", patch, set())).is_empty()


@pytest.mark.parametrize(
    "new",
    [
        '"https://example.org/v1.0.0/bin"',
        '"https://example.org/v3.0.0/bin"',
    ],
)
def test_annotated_url_changes_are_refused(rules: ModuleType, new: str) -> None:
    """URL versions cannot be ordered, so a changed URL is never a pin bump."""
    patch = github_release_bump('"https://example.org/v2.0.0/bin"', new)

    problems = rules.file_problems("scripts/ci/versions.env", patch, set())

    assert_that(" ".join(problems)).contains("changes a URL")

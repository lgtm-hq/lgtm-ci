# SPDX-License-Identifier: MIT
"""Tests for ``scripts/ci/maintenance/check-lintro-pins.py`` (#1943).

The check fails when a lintro version or image pin exists that no Renovate
manager updates, so a second, unmanaged lintro pin cannot drift silently.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from types import ModuleType

import pytest
from assertpy import assert_that

SCRIPT = "scripts/ci/maintenance/check-lintro-pins.py"
PROJECT_ROOT = Path(__file__).resolve().parents[2]
DIGEST_A = "sha256:" + "a" * 64
DIGEST_B = "sha256:" + "b" * 64
RENOVATE = {
    "customManagers": [
        {
            "customType": "regex",
            "description": "versions.env",
            "managerFilePatterns": ["/^scripts/ci/versions\\.env$/"],
            "matchStrings": [
                "# renovate: datasource=(?<datasource>[a-z-]+) "
                "depName=(?<depName>\\S+)\\s*\\n"
                'DEFAULT_[A-Z0-9_]+_VERSION="(?<currentValue>[0-9.]+)"',
            ],
        },
        {
            "customType": "regex",
            "description": "image",
            "managerFilePatterns": ["/^\\.github/workflows/q\\.yml$/"],
            "matchStrings": [
                "ghcr\\.io/lgtm-hq/py-lintro@(?<currentDigest>sha256:[a-f0-9]+)"
            ],
        },
    ],
}
VERSIONS_ENV = (
    '# renovate: datasource=pypi depName=lintro\nDEFAULT_LINTRO_VERSION="0.190.0"\n'
)


@pytest.fixture(name="checker", scope="module")
def fixture_checker(load_script: Callable[[str], ModuleType]) -> ModuleType:
    """Load the checker once per module."""
    return load_script(SCRIPT)


def make_repo(root: Path, files: dict[str, str]) -> Path:
    """Write a minimal repository with renovate.json and the given files."""
    root.mkdir(parents=True, exist_ok=True)
    (root / "renovate.json").write_text(json.dumps(RENOVATE), encoding="utf-8")
    for rel_path, text in files.items():
        path = root / rel_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return root


def managed_files(digest: str = DIGEST_A) -> dict[str, str]:
    """Return a repository whose lintro pins are all managed."""
    return {
        "scripts/ci/versions.env": VERSIONS_ENV,
        "pyproject.toml": (
            '[project.optional-dependencies]\ndev = ["lintro==0.190.0"]\n'
        ),
        ".github/workflows/q.yml": f'default: "ghcr.io/lgtm-hq/py-lintro@{digest}"\n',
        "docs/workflows/testing.md": (
            "Compared: line 31 (lintro==0.184.1)\n"
            "Update pyproject.toml line 31 to: lintro==0.184.2\n"
        ),
        "scripts/ci/actions/classify-lint-timeout.py": (
            '"""Re-derived against lintro >= 0.93.0."""\n'
        ),
        "scripts/ci/security/format-security-comment.py": (
            "#: key lintro >= 0.94 attaches\n"
        ),
    }


def test_managed_pins_pass(checker: ModuleType, tmp_path: Path) -> None:
    """Regex-managed, pep621-managed and allowlisted pins are all accepted."""
    report = checker.scan(root=make_repo(tmp_path, managed_files()))

    assert_that(report.ok).is_true()
    assert_that(report.unmanaged).is_empty()


@pytest.mark.parametrize(
    ("rel_path", "text", "kind"),
    [
        ("scripts/ci/install.sh", "uv pip install lintro==0.191.0\n", "pypi"),
        ("scripts/ci/install.sh", "uv pip install lintro==0.191\n", "pypi"),
        ("scripts/ci/install.sh", "uv pip install 'lintro>=0.191'\n", "pypi"),
        ("scripts/ci/install.sh", "uv pip install 'lintro~=0.191.0'\n", "pypi"),
        (
            "scripts/ci/install.sh",
            'LINTRO_VERSION="${LINTRO_VERSION:-0.191.0}"\n',
            "assignment",
        ),
        ("scripts/ci/install.sh", 'lintro_version="0.191.0"\n', "assignment"),
        ("scripts/ci/install.sh", "local lintro_version=0.191\n", "assignment"),
        (
            ".github/actions/x/action.yml",
            "LINTRO_VERSION: ${{ inputs.lintro-version || '0.191.0' }}\n",
            "assignment",
        ),
        (
            ".github/workflows/r.yml",
            "      lintro-version:\n"
            "        description: >-\n"
            "          Pinned lintro PyPI version.\n"
            "\n"
            "        type: string\n"
            '        default: "0.191.0"\n',
            "input",
        ),
        (
            ".github/workflows/r.yml",
            "image: ghcr.io/lgtm-hq/py-lintro:latest\n",
            "image",
        ),
        (
            ".github/workflows/r.yml",
            "      lintro-version: ${{ inputs.lintro-version || '0.191.0' }}\n",
            "input",
        ),
        (
            "scripts/ci/install.sh",
            ': "${LINTRO_VERSION:=0.191.0}"\n',
            "assignment",
        ),
        (
            "scripts/ci/install.sh",
            'LINTRO_VERSION="${INPUT_LINTRO:-${DEFAULT:-0.191.0}}"\n',
            "assignment",
        ),
        ("scripts/ci/pins.json", '{"lintro_version": "0.191.0"}\n', "assignment"),
        ("scripts/ci/review.sh", "lintro-review --lintro-version 0.191.0\n", "flag"),
        ("scripts/ci/review.sh", "lintro-review --lintro-version=0.191\n", "flag"),
        ("scripts/ci/install.sh", 'uv tool install "lintro[ai]@0.191.0"\n', "pypi"),
        (".github/actions/x/action.yml", 'LINTRO_VERSION: "0.191.0"\n', "assignment"),
        (".github/workflows/r.yml", "      lintro-version: '0.191.0'\n", "input"),
        (
            ".github/workflows/r.yml",
            "image: ghcr.io/lgtm-hq/py-lintro:0.191.0\n",
            "image",
        ),
        (
            ".github/workflows/other.yml",
            f"image: ghcr.io/lgtm-hq/py-lintro@{DIGEST_A}\n",
            "image",
        ),
    ],
)
def test_unmanaged_pin_fails(
    checker: ModuleType,
    tmp_path: Path,
    rel_path: str,
    text: str,
    kind: str,
) -> None:
    """A lintro pin outside every manager is reported with its file and kind."""
    files = managed_files() | {rel_path: text}

    report = checker.scan(root=make_repo(tmp_path, files))

    assert_that(report.ok).is_false()
    assert_that([(pin.path, str(pin.kind)) for pin in report.unmanaged]).is_equal_to(
        [(rel_path, kind)],
    )


def test_input_default_of_a_sibling_input_is_not_a_lintro_pin(
    checker: ModuleType,
    tmp_path: Path,
) -> None:
    """A default: under the next input does not belong to lintro-version."""
    files = managed_files() | {
        ".github/workflows/r.yml": (
            "      lintro-version:\n"
            "        type: string\n"
            '        default: ""\n'
            "      python-version:\n"
            '        default: "3.14"\n'
        ),
    }

    report = checker.scan(root=make_repo(tmp_path, files))

    assert_that(report.ok).is_true()


@pytest.mark.parametrize(
    "pyproject",
    [
        '[project]\nname = "x"\ndependencies = [\n  "lintro==0.191.0",\n]\n',
        '[dependency-groups]\ndev = ["lintro[ai]>=0.191"]\n',
    ],
)
def test_pyproject_dependency_tables_are_managed(
    checker: ModuleType,
    tmp_path: Path,
    pyproject: str,
) -> None:
    """Requirement strings in pep621 dependency tables are Renovate-managed."""
    files = managed_files() | {"pyproject.toml": pyproject}

    report = checker.scan(root=make_repo(tmp_path, files))

    assert_that(report.unmanaged).is_empty()


@pytest.mark.parametrize(
    "extra",
    [
        "# keep in sync: lintro==0.191.0\n",
        '[tool.example]\nrequirement = "lintro==0.191.0"\n',
        '[project.urls]\nnote = "lintro==0.191.0"\n',
    ],
)
def test_pyproject_pins_outside_dependency_tables_fail(
    checker: ModuleType,
    tmp_path: Path,
    extra: str,
) -> None:
    """A lintro pin in a pyproject comment or a non-dependency table is unmanaged."""
    files = managed_files()
    files["pyproject.toml"] += extra

    report = checker.scan(root=make_repo(tmp_path, files))

    assert_that([pin.text for pin in report.unmanaged]).is_equal_to(
        ["lintro==0.191.0"],
    )


@pytest.mark.parametrize(
    ("rel_path", "text"),
    [
        (".github/actions/x/action.yml", "LINTRO_VERSION: ${{ matrix.python-3.14 }}\n"),
        (".github/actions/x/action.yml", "lintro-version: ${{ inputs.v || '' }}\n"),
        (
            ".github/workflows/r.yml",
            "      lintro-version:\n"
            "        description: >-\n"
            "          Leave empty; default: 0.191.0 is only an example.\n"
            "        type: string\n"
            '        default: ""\n',
        ),
        (
            ".github/workflows/r.yml",
            "      lintro-version:\n"
            "        type: string\n"
            "        options:\n"
            '          default: "0.191.0"\n',
        ),
    ],
)
def test_non_pin_shapes_are_not_reported(
    checker: ModuleType,
    tmp_path: Path,
    rel_path: str,
    text: str,
) -> None:
    """Expressions without a version literal and non-direct default: keys pass."""
    files = managed_files() | {rel_path: text}

    report = checker.scan(root=make_repo(tmp_path, files))

    assert_that(report.unmanaged).is_empty()


def test_stale_allowlist_message_names_the_rules_module(
    checker: ModuleType,
    tmp_path: Path,
) -> None:
    """The stale-entry error points at lintro_pin_rules.py, where ALLOWLIST lives."""
    files = managed_files()
    del files["docs/workflows/testing.md"]
    report = checker.scan(root=make_repo(tmp_path, files))

    lines = checker.render(report=report)

    assert_that(lines[0]).contains("stale ALLOWLIST entry in lintro_pin_rules.py")


def test_pyproject_assignment_is_not_builtin_managed(
    checker: ModuleType, tmp_path: Path
) -> None:
    """pep621 owns dependency strings in pyproject.toml, not other pin shapes."""
    files = managed_files()
    files["pyproject.toml"] += 'LINTRO_VERSION = "0.191.0"\n'

    report = checker.scan(root=make_repo(tmp_path, files))

    assert_that([str(pin.kind) for pin in report.unmanaged]).is_equal_to(["assignment"])


def test_versions_env_line_without_annotation_fails(
    checker: ModuleType, tmp_path: Path
) -> None:
    """A second lintro variable in versions.env without an annotation is unmanaged."""
    files = managed_files()
    files["scripts/ci/versions.env"] = VERSIONS_ENV + 'OTHER_LINTRO_VERSION="0.180.0"\n'

    report = checker.scan(root=make_repo(tmp_path, files))

    assert_that([pin.line for pin in report.unmanaged]).is_equal_to([3])


def test_disagreeing_digests_fail(checker: ModuleType, tmp_path: Path) -> None:
    """Two managed image copies on different digests are a drift failure."""
    files = managed_files()
    files[
        ".github/workflows/q.yml"
    ] += f'other: "ghcr.io/lgtm-hq/py-lintro@{DIGEST_B}"\n'

    report = checker.scan(root=make_repo(tmp_path, files))

    assert_that(report.unmanaged).is_empty()
    assert_that(sorted(report.digests)).is_equal_to([DIGEST_A, DIGEST_B])
    assert_that(report.ok).is_false()


def test_allowlist_covers_only_the_listed_text(
    checker: ModuleType,
    tmp_path: Path,
) -> None:
    """A new pin in an allowlisted file is still unmanaged."""
    files = managed_files()
    files["docs/workflows/testing.md"] += "Run: uv pip install lintro==0.191.0\n"

    report = checker.scan(root=make_repo(tmp_path, files))

    assert_that([pin.text for pin in report.unmanaged]).is_equal_to(
        ["lintro==0.191.0"],
    )


def test_tag_and_digest_ref_counts_its_digest(
    checker: ModuleType,
    tmp_path: Path,
) -> None:
    """A tag@digest ref is one pin whose digest joins the agreement check."""
    files = managed_files()
    files[
        ".github/workflows/q.yml"
    ] += f'other: "ghcr.io/lgtm-hq/py-lintro:0.190.0@{DIGEST_B}"\n'

    report = checker.scan(root=make_repo(tmp_path, files))

    assert_that([pin.line for pin in report.unmanaged]).is_equal_to([2])
    assert_that(sorted(report.digests)).is_equal_to([DIGEST_A, DIGEST_B])


def test_stale_allowlist_entry_fails(checker: ModuleType, tmp_path: Path) -> None:
    """An allowlist entry that no longer matches a pin must be removed."""
    files = managed_files()
    del files["docs/workflows/testing.md"]

    report = checker.scan(root=make_repo(tmp_path, files))

    assert_that(report.stale_allowlist).is_length(2)
    assert_that(report.ok).is_false()


def test_tests_and_lockfiles_are_out_of_scope(
    checker: ModuleType, tmp_path: Path
) -> None:
    """Fixtures under tests/, uv.lock and CHANGELOG.md are out of scope."""
    files = managed_files() | {
        "tests/fixtures/x.yml": "lintro==0.1.0\n",
        "uv.lock": 'name = "lintro"\nversion = "0.190.0"\nlintro==0.190.0\n',
        "CHANGELOG.md": "- bump lintro==0.100.0\n",
    }

    report = checker.scan(root=make_repo(tmp_path, files))

    assert_that(report.ok).is_true()


def test_render_names_each_failure(checker: ModuleType, tmp_path: Path) -> None:
    """Every failure becomes one GitHub error annotation."""
    files = managed_files() | {"scripts/ci/install.sh": "pip install lintro==0.191.0\n"}
    report = checker.scan(root=make_repo(tmp_path, files))

    lines = checker.render(report=report)

    assert_that(lines).is_length(1)
    assert_that(lines[0]).starts_with("::error file=scripts/ci/install.sh,line=1::")


def test_main_exit_codes(checker: ModuleType, tmp_path: Path) -> None:
    """main exits 0 on a clean repository and 1 when a pin is unmanaged."""
    clean = make_repo(tmp_path / "clean", managed_files())
    dirty = make_repo(
        tmp_path / "dirty",
        managed_files() | {"scripts/ci/install.sh": "pip install lintro==0.191.0\n"},
    )

    assert_that(checker.main(argv=["--root", str(clean)])).is_equal_to(0)
    assert_that(checker.main(argv=["--root", str(dirty)])).is_equal_to(1)


def test_repository_lintro_pins_are_all_managed(checker: ModuleType) -> None:
    """This repository has no lintro pin that Renovate does not update."""
    report = checker.scan(root=PROJECT_ROOT)

    assert_that(checker.render(report=report)).is_empty()
    assert_that(report.ok).is_true()

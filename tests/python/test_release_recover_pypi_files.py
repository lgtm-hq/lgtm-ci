# SPDX-License-Identifier: MIT
"""Tests for ``scripts/ci/release/recover/pypi_files.py`` (#1938).

Fully offline: every PyPI answer comes from a fake fetcher.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from assertpy import assert_that

SCRIPT = "scripts/ci/release/recover/pypi_files.py"
VERSION = "1.2.3"
SDIST = "my_pkg-1.2.3.tar.gz"
WHEEL = "my_pkg-1.2.3-py3-none-any.whl"
CATALOG = "my_pkg_catalog-1.2.3-py3-none-any.whl"
MANIFEST = f"{'a' * 64}  {SDIST}\n{'b' * 64}  {WHEEL}\n"


@pytest.fixture(name="pypi")
def fixture_pypi(load_script: Callable[[str], ModuleType]) -> ModuleType:
    """Load the comparison module."""
    return load_script(SCRIPT)


def _fetcher(pypi: ModuleType, answers: dict[str, Any]) -> Callable[..., Any]:
    """Answer each project from ``answers``: a file map or an exception name."""

    def fetch(url: str, headers: object = None) -> object:
        """Return the release document of the project named in ``url``."""
        del headers
        project = url.removeprefix("https://pypi.org/pypi/").split("/")[0]
        answer = answers[project]
        if isinstance(answer, str):
            raise getattr(pypi, answer)("HTTP 503")
        entries = [
            {"filename": name, "digests": {"sha256": digest}}
            for name, digest in answer.items()
        ]
        body = json.dumps({"urls": entries})
        return pypi.fetch.__globals__["Response"](body, {})

    return fetch


def _compare(
    pypi: ModuleType,
    answers: dict[str, Any],
    manifest: str = MANIFEST,
    projects: tuple[str, ...] = ("my-pkg",),
) -> Any:
    """Compare ``manifest`` with a fake PyPI."""
    return pypi.compare(manifest, list(projects), VERSION, _fetcher(pypi, answers))


def test_every_file_published_is_done(pypi: ModuleType) -> None:
    """The same names and digests leave nothing to upload."""
    verdict = _compare(pypi, {"my-pkg": {SDIST: "a" * 64, WHEEL: "b" * 64}})

    assert_that(verdict.state).is_equal_to("DONE")
    assert_that(verdict.files).is_empty()


def test_one_absent_wheel_is_resumable_and_listed(pypi: ModuleType) -> None:
    """A partial upload names exactly the file that never arrived."""
    verdict = _compare(pypi, {"my-pkg": {SDIST: "a" * 64}})

    assert_that(verdict.state).is_equal_to("MISSING")
    assert_that(verdict.files).is_equal_to([WHEEL])
    assert_that(verdict.detail).contains("resumable: 1/2", WHEEL)


def test_absent_version_is_resumable(pypi: ModuleType) -> None:
    """HTTP 404 means no file of the version was published."""
    verdict = _compare(pypi, {"my-pkg": "NotFound"})

    assert_that(verdict.state).is_equal_to("MISSING")
    assert_that(verdict.files).is_equal_to([WHEEL, SDIST])


@pytest.mark.parametrize(
    "published",
    [{SDIST: "f" * 64}, {SDIST: "a" * 64, "my_pkg-1.2.3-cp314-none-any.whl": "c" * 64}],
    ids=["digest-differs", "never-attested"],
)
def test_other_published_bytes_are_refused(
    pypi: ModuleType,
    published: dict[str, str],
) -> None:
    """Published bytes that are not the attested ones are tier three."""
    verdict = _compare(pypi, {"my-pkg": published})

    assert_that(verdict.state).is_equal_to("MISMATCH")
    assert_that(verdict.detail).contains("Tier three")
    assert_that(verdict.files).is_empty()


def test_unreachable_pypi_uploads_nothing(pypi: ModuleType) -> None:
    """An answer that proves nothing is neither complete nor resumable."""
    verdict = _compare(pypi, {"my-pkg": "Unreachable"})

    assert_that(verdict.state).is_equal_to("UNKNOWN")
    assert_that(verdict.files).is_empty()


def test_two_projects_are_compared_separately(pypi: ModuleType) -> None:
    """A second project's wheel is looked up under its own name."""
    manifest = MANIFEST + f"{'c' * 64} *dist/{CATALOG}\n"

    verdict = _compare(
        pypi,
        {
            "my-pkg": {SDIST: "a" * 64, WHEEL: "b" * 64},
            "my-pkg-catalog": "NotFound",
        },
        manifest=manifest,
        projects=("my-pkg", "my-pkg-catalog"),
    )

    assert_that(verdict.files).is_equal_to([CATALOG])


def test_mismatch_outranks_an_unreachable_project(pypi: ModuleType) -> None:
    """One project's bad bytes refuse the run even if another cannot be read."""
    verdict = _compare(
        pypi,
        {"my-pkg": "Unreachable", "my-pkg-catalog": {CATALOG: "f" * 64}},
        manifest=MANIFEST + f"{'c' * 64}  {CATALOG}\n",
        projects=("my-pkg", "my-pkg-catalog"),
    )

    assert_that(verdict.state).is_equal_to("MISMATCH")


@pytest.mark.parametrize(
    ("manifest", "projects"),
    [
        (MANIFEST + f"{'c' * 64}  {CATALOG}\n", ("my-pkg",)),
        (MANIFEST, ("my-pkg", "my-pkg-catalog")),
        (f"{'a' * 64}  my_pkg-1.2.4-py3-none-any.whl\n", ("my-pkg",)),
    ],
    ids=["unconfigured-wheel", "project-without-file", "other-version"],
)
def test_manifest_that_cannot_be_assigned_is_unknown(
    pypi: ModuleType,
    manifest: str,
    projects: tuple[str, ...],
) -> None:
    """Completeness is never claimed for files the comparison would skip."""
    verdict = _compare(pypi, {}, manifest=manifest, projects=projects)

    assert_that(verdict.state).is_equal_to("UNKNOWN")


def test_binary_archives_in_the_manifest_are_ignored(pypi: ModuleType) -> None:
    """A release manifest may also list tarballs that are no Python sdist."""
    expected = pypi.expected_files(
        MANIFEST + f"{'d' * 64}  tool-x86_64-linux.tar.gz\n",
        ["my-pkg"],
        VERSION,
    )

    assert_that(list(expected["my-pkg"])).is_equal_to([SDIST, WHEEL])


@pytest.mark.parametrize(
    "value",
    ["My_Pkg my.pkg.catalog", "my-pkg,my-pkg-catalog", '["my-pkg","my-pkg-catalog"]'],
)
def test_project_list_forms_are_normalised(pypi: ModuleType, value: str) -> None:
    """Spaces, commas and JSON all name the same normalised projects."""
    assert_that(pypi.parse_projects(value)).is_equal_to(["my-pkg", "my-pkg-catalog"])


def test_main_reports_a_missing_manifest(
    pypi: ModuleType,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Without the verified manifest the three lines say nothing is known."""
    monkeypatch.setenv("RELEASE_MANIFEST", str(tmp_path / "SHA256SUMS"))

    pypi.main()

    lines = capsys.readouterr().out.splitlines()
    assert_that(lines[0]).is_equal_to("UNKNOWN")
    assert_that(lines[2]).is_equal_to("[]")

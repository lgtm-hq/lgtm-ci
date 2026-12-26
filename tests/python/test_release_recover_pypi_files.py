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


def _entry(filename: object, sha256: object) -> dict[str, object]:
    """Return one element of PyPI's ``urls`` list."""
    return {"filename": filename, "digests": {"sha256": sha256}}


def _planned(*files: tuple[str, str]) -> list[dict[str, str]]:
    """Return the resume list for ``(filename, sha256)`` pairs."""
    return [{"filename": name, "sha256": digest} for name, digest in files]


def _fetcher(pypi: ModuleType, answers: dict[str, Any]) -> Callable[..., Any]:
    """Answer each project: a file map, a raw ``urls`` value or an exception name."""

    def fetch(url: str, headers: object = None) -> object:
        """Return the release document of the project named in ``url``."""
        del headers
        project = url.removeprefix("https://pypi.org/pypi/").split("/")[0]
        answer = answers[project]
        if isinstance(answer, str):
            raise getattr(pypi, answer)("HTTP 503")
        entries = answer
        if isinstance(answer, dict):
            entries = [_entry(name, digest) for name, digest in answer.items()]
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
    assert_that(verdict.files).is_equal_to(_planned((WHEEL, "b" * 64)))
    assert_that(verdict.detail).contains("resumable: 1/2", WHEEL)


def test_absent_version_is_resumable(pypi: ModuleType) -> None:
    """HTTP 404 means no file of the version was published."""
    verdict = _compare(pypi, {"my-pkg": "NotFound"})

    assert_that(verdict.state).is_equal_to("MISSING")
    assert_that(verdict.files).is_equal_to(
        _planned((WHEEL, "b" * 64), (SDIST, "a" * 64)),
    )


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

    assert_that(verdict.files).is_equal_to(_planned((CATALOG, "c" * 64)))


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
        (MANIFEST + f"{'c' * 64}  my_pkg-1.2.4.tar.gz\n", ("my-pkg",)),
        (MANIFEST + f"{'c' * 64}  other/{WHEEL}\n", ("my-pkg",)),
        (MANIFEST + f"{'b' * 64}  {WHEEL}\n", ("my-pkg",)),
        (MANIFEST + "c" * 64 + "\n", ("my-pkg",)),
        (MANIFEST + f"{'c' * 63}  {CATALOG}\n", ("my-pkg",)),
    ],
    ids=[
        "unconfigured-wheel",
        "project-without-file",
        "other-version",
        "other-version-sdist",
        "same-name-in-two-directories",
        "same-entry-twice",
        "digest-without-a-name",
        "short-digest",
    ],
)
def test_manifest_that_cannot_be_assigned_is_unknown(
    pypi: ModuleType,
    manifest: str,
    projects: tuple[str, ...],
) -> None:
    """Completeness is never claimed for files the comparison would skip."""
    published = {SDIST: "a" * 64, WHEEL: "b" * 64}

    verdict = _compare(
        pypi,
        {"my-pkg": published, "my-pkg-catalog": "NotFound"},
        manifest=manifest,
        projects=projects,
    )

    assert_that(verdict.state).is_equal_to("UNKNOWN")
    assert_that(verdict.files).is_empty()


@pytest.mark.parametrize(
    "urls",
    [
        None,
        {"filename": SDIST},
        [None],
        ["my_pkg"],
        [_entry(None, "a" * 64)],
        [_entry("", "a" * 64)],
        [{"filename": SDIST}],
        [{"filename": SDIST, "digests": None}],
        [{"filename": SDIST, "digests": {}}],
        [_entry(SDIST, None)],
        [_entry(SDIST, "")],
        [_entry(SDIST, "a" * 63)],
        [_entry(SDIST, "a" * 64 + "\n")],
        [_entry(SDIST, "g" * 64)],
        [_entry(SDIST, "a" * 64), _entry(SDIST, "a" * 64)],
        [_entry(SDIST, "f" * 64), _entry(SDIST, "a" * 64)],
    ],
)
def test_malformed_pypi_answer_is_unknown_not_a_mismatch(
    pypi: ModuleType,
    urls: object,
) -> None:
    """A file list that cannot be trusted neither completes nor refuses."""

    def fetch(url: str, headers: object = None) -> object:
        """Return ``urls`` as the file list of any project."""
        del url, headers
        return pypi.fetch.__globals__["Response"](json.dumps({"urls": urls}), {})

    verdict = pypi.compare(MANIFEST, ["my-pkg"], VERSION, fetch)

    assert_that(verdict.state).is_equal_to("UNKNOWN")
    assert_that(verdict.files).is_empty()


def test_last_manifest_line_counts_without_a_newline(pypi: ModuleType) -> None:
    """An unterminated manifest still lists its last file."""
    verdict = _compare(
        pypi,
        {"my-pkg": {SDIST: "a" * 64}},
        manifest=MANIFEST.removesuffix("\n"),
    )

    assert_that(verdict.files).is_equal_to(_planned((WHEEL, "b" * 64)))


def test_unicode_line_separators_do_not_split_an_entry(pypi: ModuleType) -> None:
    """The shell verifier would read one entry here, so two are never seen."""
    manifest = f"{'c' * 64}  notes\u2028{'b' * 64}  {WHEEL}\n{'a' * 64}  {SDIST}\n"

    verdict = _compare(pypi, {"my-pkg": "NotFound"}, manifest=manifest)

    assert_that(verdict.state).is_equal_to("UNKNOWN")
    assert_that(verdict.files).is_empty()


@pytest.mark.parametrize(
    ("version", "filename", "matches"),
    [
        ("1.2.3", "my_pkg-1.2.3.0.tar.gz", True),
        ("1.2.3-post1", "my_pkg-1.2.3.post1.tar.gz", True),
        ("1.2.3", "my_pkg-1.2.3+local.tar.gz", False),
        ("1.2.3", "my_pkg-1.2.3.post1.tar.gz", False),
        ("not-a-version", "my_pkg-not-a-version.tar.gz", False),
    ],
)
def test_versions_are_compared_in_canonical_form(
    pypi: ModuleType,
    version: str,
    filename: str,
    *,
    matches: bool,
) -> None:
    """Spellings of one PEP 440 version match, other releases never do."""
    fetcher = _fetcher(pypi, {"my-pkg": "NotFound"})

    verdict = pypi.compare(f"{'a' * 64}  {filename}\n", ["my-pkg"], version, fetcher)

    assert_that(verdict.state).is_equal_to("MISSING" if matches else "UNKNOWN")


def test_epoch_files_are_planned(pypi: ModuleType) -> None:
    """A PEP 440 epoch is part of the version in both filename shapes."""
    names = ("my_pkg-1!2.3.4-py3-none-any.whl", "my_pkg-1!2.3.4.tar.gz")
    manifest = "".join(f"{'a' * 64}  {name}\n" for name in names)
    fetcher = _fetcher(pypi, {"my-pkg": "NotFound"})

    verdict = pypi.compare(manifest, ["my-pkg"], "1!2.3.4", fetcher)

    assert_that(verdict.state).is_equal_to("MISSING")
    assert_that([file["filename"] for file in verdict.files]).contains_only(*names)


@pytest.mark.parametrize(
    "version",
    ["1.2.3 ", "1.2.3\t", "1.2.3\n", "1.2.3+local ", "1.2.3\u00a0", " 1.2.3"],
)
def test_version_with_surrounding_whitespace_is_no_version(
    pypi: ModuleType,
    version: str,
) -> None:
    """Surrounding whitespace is never stripped into a matching version."""
    with pytest.raises(ValueError, match="not a PEP 440 version"):
        pypi.expected_files(MANIFEST, ["my-pkg"], version)
    verdict = pypi.compare(
        MANIFEST,
        ["my-pkg"],
        version,
        _fetcher(pypi, {"my-pkg": "NotFound"}),
    )

    assert_that(verdict.state).is_equal_to("UNKNOWN")


@pytest.mark.parametrize(
    "filename",
    [
        "my_pkg-1.2.3 .tar.gz",
        "my_pkg-1.2.3\t.zip",
        "my_pkg -1.2.3.tar.gz",
        "my_pkg-1.2.3\u00a0.tar.gz",
        "my_pkg-1.2.3\x00.tar.gz",
    ],
)
def test_unsafe_distribution_name_is_never_skipped(
    pypi: ModuleType,
    filename: str,
) -> None:
    """A name the upload would refuse stops the plan, even beside good files.

    Leaving it out instead would report the release complete without it.
    """
    manifest = f"{MANIFEST}{'c' * 64}  {filename}\n"
    published = {SDIST: "a" * 64, WHEEL: "b" * 64}

    verdict = _compare(pypi, {"my-pkg": published}, manifest=manifest)

    assert_that(verdict.state).is_equal_to("UNKNOWN")
    assert_that(verdict.detail).contains("unsafe filename")


@pytest.mark.parametrize(
    "suffix",
    [
        "\u200b",
        "\ufeff",
        "\ufe0f",
        "\u034f",
        "\u3164",
        " ",
        "\t",
        "\r",
        "\u00a0",
        "\x00",
        "\x7f",
        "/",
    ],
    ids=ascii,
)
@pytest.mark.parametrize("name", [WHEEL, "notes.txt"])
def test_suffixed_entry_is_never_skipped_or_trimmed(
    pypi: ModuleType,
    name: str,
    suffix: str,
) -> None:
    """A suffix never hides a missing wheel behind a published sdist.

    Every entry is checked, whether or not it names a distribution.
    """
    manifest = f"{'a' * 64}  {SDIST}\n{'b' * 64}  {name}{suffix}\n"

    verdict = _compare(pypi, {"my-pkg": {SDIST: "a" * 64}}, manifest=manifest)

    assert_that(verdict.state).is_equal_to("UNKNOWN")
    assert_that(verdict.detail).contains("unsafe filename")
    assert_that(verdict.files).is_empty()


@pytest.mark.parametrize(
    "separator",
    ["   ", "\t", "  \t", " \t", " ", "  *", " **"],
    ids=ascii,
)
def test_non_standard_separator_never_trims_the_filename(
    pypi: ModuleType,
    separator: str,
) -> None:
    """``sha256sum --check`` finds no such file, so it is never complete."""
    manifest = f"{'a' * 64}  {SDIST}\n{'b' * 64}{separator}{WHEEL}\n"

    verdict = _compare(pypi, {"my-pkg": {SDIST: "a" * 64}}, manifest=manifest)

    assert_that(verdict.state).is_equal_to("UNKNOWN")
    assert_that(verdict.files).is_empty()


def test_binary_mode_separator_is_accepted(pypi: ModuleType) -> None:
    """``sha256sum -b`` writes `` *`` between the digest and the name."""
    manifest = f"{'a' * 64} *{SDIST}\n{'b' * 64} *{WHEEL}\n"

    verdict = _compare(pypi, {"my-pkg": {SDIST: "a" * 64}}, manifest=manifest)

    assert_that(verdict.state).is_equal_to("MISSING")
    assert_that(verdict.files).is_equal_to(_planned((WHEEL, "b" * 64)))


def test_text_mode_asterisk_never_hides_an_sdist(pypi: ModuleType) -> None:
    """An sdist read as ``*name`` matches no project and must not be skipped."""
    manifest = f"{'b' * 64}  {WHEEL}\n{'a' * 64}  *{SDIST}\n"

    verdict = _compare(pypi, {"my-pkg": {WHEEL: "b" * 64}}, manifest=manifest)

    assert_that(verdict.state).is_equal_to("UNKNOWN")
    assert_that(verdict.files).is_empty()


@pytest.mark.parametrize("line", [" ", "\t", "\r"], ids=ascii)
def test_whitespace_only_line_is_no_entry(pypi: ModuleType, line: str) -> None:
    """Only an empty line is skipped."""
    verdict = _compare(pypi, {"my-pkg": "NotFound"}, manifest=f"{MANIFEST}{line}\n")

    assert_that(verdict.state).is_equal_to("UNKNOWN")


def test_url_segments_are_quoted(pypi: ModuleType) -> None:
    """A version cannot leave its path segment."""
    urls: list[str] = []

    def fetch(url: str, headers: object = None) -> object:
        """Record ``url`` and answer that nothing is there."""
        del headers
        urls.append(url)
        raise pypi.NotFound("HTTP 404")

    pypi.published_files("my-pkg", "1.0/../x?y#z", fetch)

    assert_that(urls).is_equal_to(
        ["https://pypi.org/pypi/my-pkg/1.0%2F..%2Fx%3Fy%23z/json"],
    )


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


@pytest.mark.parametrize(
    "value",
    ["", "  ", ",", "[]", "[null]", '["my-pkg", ""]', "[1]", "-pkg", '["a b"]', "[x"],
)
def test_project_list_without_valid_names_is_refused(
    pypi: ModuleType,
    value: str,
) -> None:
    """A null never becomes a project called none."""
    assert_that(pypi.parse_projects).raises(ValueError).when_called_with(value)


@pytest.mark.parametrize("value", ["[]", "[null]", ","])
def test_main_reports_a_bad_project_list(
    pypi: ModuleType,
    value: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The three lines are printed for a configuration that names nothing."""
    manifest = tmp_path / "SHA256SUMS"
    manifest.write_text(MANIFEST, encoding="utf-8")
    monkeypatch.setenv("PYPI_MANIFEST", str(manifest))
    monkeypatch.setenv("PYPI_PACKAGE", value)
    monkeypatch.setenv("VERSION", VERSION)

    pypi.main()

    lines = capsys.readouterr().out.splitlines()
    assert_that(lines).is_length(3)
    assert_that(lines[0]).is_equal_to("UNKNOWN")


def test_main_reports_a_missing_manifest(
    pypi: ModuleType,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Without the verified manifest the three lines say nothing is known."""
    monkeypatch.setenv("PYPI_MANIFEST", str(tmp_path / "SHA256SUMS"))

    pypi.main()

    lines = capsys.readouterr().out.splitlines()
    assert_that(lines[0]).is_equal_to("UNKNOWN")
    assert_that(lines[2]).is_equal_to("[]")

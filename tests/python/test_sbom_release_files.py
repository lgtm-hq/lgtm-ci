# SPDX-License-Identifier: MIT
"""Exercise the exact generated-file tracking of release-assets mode (#1960)."""

import hashlib
import importlib
from pathlib import Path
from types import ModuleType

import pytest
from assertpy import assert_that

ROOT = Path(__file__).resolve().parents[2] / "scripts/ci/actions"
SPDX = "sbom.spdx.json"
CDX = "sbom.cyclonedx.json"


@pytest.fixture(name="files")
def fixture_files(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    """Load the module as sbom_release_mode.py loads it under python3 -I."""
    monkeypatch.syspath_prepend(str(ROOT))
    return importlib.import_module("sbom_release_files")


@pytest.fixture(name="generated")
def fixture_generated(tmp_path: Path) -> tuple[Path, str]:
    """A fresh SBOM directory with two generated files and their listing."""
    sbom = tmp_path / "lgtm-ci-sbom.abc"
    sbom.mkdir()
    (sbom / SPDX).write_bytes(b"spdx")
    (sbom / CDX).write_bytes(b"cdx")
    return sbom, f"{sbom / SPDX}\n{sbom / CDX}\n"


def test_bundles_and_digests_cover_exactly_the_generated_files(
    files: ModuleType, generated: tuple[Path, str], tmp_path: Path
) -> None:
    """Every SBOM gets the attestation bundle, and every file a digest line."""
    sbom, listed = generated
    bundle = tmp_path / "attestation.json"
    bundle.write_bytes(b"{}")
    files.attach_bundle(sbom, listed, bundle)
    lines = files.digests(sbom, listed, bundles=True).splitlines()
    assert_that(lines).is_length(4)
    assert_that(lines).contains(f"{hashlib.sha256(b'spdx').hexdigest()}  {SPDX}")
    assert_that((sbom / f"{SPDX}.bundle").read_bytes()).is_equal_to(b"{}")
    with pytest.raises(files.CheckError):
        files.attach_bundle(sbom, listed, tmp_path / "missing")


def test_a_file_the_run_did_not_generate_is_refused(
    files: ModuleType, generated: tuple[Path, str]
) -> None:
    """A tracked sbom.syft.json outside the requested formats never joins the set."""
    sbom, listed = generated
    (sbom / "sbom.syft.json").write_bytes(b"planted")
    with pytest.raises(files.CheckError):
        files.digests(sbom, listed, bundles=False)


def test_a_symbolic_link_is_refused_not_skipped(
    files: ModuleType, generated: tuple[Path, str], tmp_path: Path
) -> None:
    """A link in place of a generated file fails instead of being ignored."""
    sbom, listed = generated
    (sbom / CDX).unlink()
    (tmp_path / "elsewhere").write_bytes(b"cdx")
    (sbom / CDX).symlink_to(tmp_path / "elsewhere")
    with pytest.raises(files.CheckError):
        files.digests(sbom, listed, bundles=False)
    with pytest.raises(files.CheckError):
        files.listed_names(sbom, listed)


def test_an_existing_bundle_destination_is_not_followed(
    files: ModuleType, generated: tuple[Path, str], tmp_path: Path
) -> None:
    """Copying the bundle never writes through a link that is already there."""
    sbom, listed = generated
    target = tmp_path / "victim"
    target.write_bytes(b"keep")
    (sbom / f"{SPDX}.bundle").symlink_to(target)
    bundle = tmp_path / "attestation.json"
    bundle.write_bytes(b"{}")
    with pytest.raises(files.CheckError):
        files.attach_bundle(sbom, listed, bundle)
    assert_that(target.read_bytes()).is_equal_to(b"keep")


@pytest.mark.parametrize(
    "line",
    ["/elsewhere/sbom.spdx.json", "{dir}/notes.txt", "{dir}/sbom.spdx.json"],
)
def test_the_listing_must_name_distinct_sbom_files_in_the_directory(
    files: ModuleType, generated: tuple[Path, str], line: str
) -> None:
    """A path outside the directory, a non-SBOM name or a repeat fails."""
    sbom, listed = generated
    with pytest.raises(files.CheckError):
        files.listed_names(sbom, listed + line.format(dir=sbom) + "\n")


def test_an_unsigned_set_refuses_bundles(
    files: ModuleType, generated: tuple[Path, str]
) -> None:
    """Digest mode holds SBOM files only; a bundle there was not generated."""
    sbom, listed = generated
    assert_that(files.digests(sbom, listed, bundles=False).splitlines()).is_length(2)
    (sbom / f"{SPDX}.bundle").write_bytes(b"{}")
    with pytest.raises(files.CheckError):
        files.digests(sbom, listed, bundles=False)

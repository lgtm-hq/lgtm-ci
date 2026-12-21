# SPDX-License-Identifier: MIT
"""Exercise SBOM verification mode resolution and GitHub attestation checks (#1960)."""

import hashlib
import importlib
import json
import subprocess
from pathlib import Path
from types import ModuleType
from unittest.mock import Mock

import pytest
from assertpy import assert_that
from sbom_bundle import COMMIT, IDENTITY, PIN

ROOT = Path(__file__).resolve().parents[2] / "scripts/ci/actions"
NAME = "sbom.spdx.json"
RUN = "https://github.com/owner/repo/actions/runs/123/attempts/1"


@pytest.fixture(name="mode")
def fixture_mode(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    """Load the mode module as the isolated entry points do, with no visibility."""
    monkeypatch.syspath_prepend(str(ROOT))
    for name in ("REPOSITORY_VISIBILITY", "REPOSITORY_PRIVATE", "ALLOWED_ENDPOINTS"):
        monkeypatch.delenv(name, raising=False)
    return importlib.import_module("sbom_release_mode")


@pytest.fixture(name="verifier")
def fixture_verifier(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    """Load the verifier with a pinned producer identity and run."""
    monkeypatch.syspath_prepend(str(ROOT))
    monkeypatch.setenv("GH_REPO", "owner/repo")
    monkeypatch.setenv("GITHUB_RUN_ID", "123")
    monkeypatch.setenv("WORKFLOW_SHA", PIN)
    monkeypatch.setenv("WORKFLOW_REPOSITORY", "owner/tooling")
    monkeypatch.delenv("PRODUCER_SHA", raising=False)
    monkeypatch.delenv("SOURCE_RUN_ID", raising=False)
    return importlib.import_module("sbom_release_verify")


def visible(monkeypatch: pytest.MonkeyPatch, visibility: str, private: str) -> None:
    """Set the repository visibility the workflow passes from the event payload."""
    monkeypatch.setenv("REPOSITORY_VISIBILITY", visibility)
    monkeypatch.setenv("REPOSITORY_PRIVATE", private)


@pytest.mark.parametrize(
    ("visibility", "private", "expected"),
    [
        ("public", "false", "keyless"),
        ("private", "true", "github-attestation"),
        ("internal", "true", "github-attestation"),
    ],
)
def test_auto_follows_confirmed_visibility(
    mode: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    visibility: str,
    private: str,
    expected: str,
) -> None:
    """Only a confirmed public repository resolves auto to public Rekor."""
    visible(monkeypatch, visibility, private)
    assert_that(mode.resolve("auto")).is_equal_to(expected)


@pytest.mark.parametrize(
    ("visibility", "private"),
    [("", ""), ("public", ""), ("", "false"), ("public", "true"), ("private", "false")],
)
def test_auto_fails_closed_on_unknown_or_contradictory_visibility(
    mode: ModuleType, monkeypatch: pytest.MonkeyPatch, visibility: str, private: str
) -> None:
    """Missing or contradictory metadata never falls back to public Rekor."""
    visible(monkeypatch, visibility, private)
    with pytest.raises(mode.CheckError):
        mode.resolve("auto")


@pytest.mark.parametrize("requested", ["none", "", "Keyless", "cosign"])
def test_unknown_modes_are_refused(mode: ModuleType, requested: str) -> None:
    """none was removed: digest is the floor, and nothing unlisted is accepted."""
    with pytest.raises(mode.CheckError):
        mode.resolve(requested)


def test_private_repository_needs_explicit_public_opt_in(
    mode: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """keyless on a private repository fails; keyless-public is the opt-in."""
    visible(monkeypatch, "private", "true")
    with pytest.raises(mode.CheckError):
        mode.resolve("keyless")
    assert_that(mode.resolve("keyless-public")).is_equal_to("keyless-public")


def test_github_attestation_is_refused_for_a_public_repository(
    mode: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A public repository's attestations would go to public Rekor."""
    visible(monkeypatch, "public", "false")
    with pytest.raises(mode.CheckError):
        mode.resolve("github-attestation")
    assert_that(mode.resolve("digest")).is_equal_to("digest")


def test_unsigned_auto_is_digest_and_signed_modes_need_sign(mode: ModuleType) -> None:
    """sign: false records digests only and cannot claim a signing mode."""
    assert_that(mode.resolve("auto", sign=False)).is_equal_to("digest")
    with pytest.raises(mode.CheckError):
        mode.resolve("keyless-public", sign=False)


@pytest.mark.parametrize("verification", ["digest", "github-attestation"])
def test_private_modes_refuse_public_sigstore_endpoints(
    mode: ModuleType, monkeypatch: pytest.MonkeyPatch, verification: str
) -> None:
    """A caller allowlist cannot re-add public Sigstore to a private mode."""
    visible(monkeypatch, "private", "true")
    monkeypatch.setenv("VERIFICATION", verification)
    monkeypatch.setenv("ALLOWED_ENDPOINTS", "github.com:443 rekor.sigstore.dev:443")
    with pytest.raises(mode.CheckError):
        mode.resolve_env()
    monkeypatch.setenv("ALLOWED_ENDPOINTS", "github.com:443")
    assert_that(mode.resolve_env()).is_equal_to(verification)


def test_resolve_writes_the_mode_output(
    mode: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The validate job hands the resolved mode to the signing job."""
    visible(monkeypatch, "internal", "true")
    output = tmp_path / "output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    monkeypatch.setenv("VERIFICATION", "auto")
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    assert_that(mode.main(["x", "resolve"])).is_equal_to(0)
    lines = output.read_text(encoding="utf-8").splitlines()
    assert_that(lines[0]).starts_with("verification-mode<<EOF_")
    assert_that(lines[1:]).is_equal_to(["github-attestation", lines[0].split("<<")[1]])


def test_digests_and_bundles_cover_every_file(mode: ModuleType, tmp_path: Path) -> None:
    """Every SBOM gets the attestation bundle, and every file a digest line."""
    sbom = tmp_path / "sbom"
    sbom.mkdir()
    (sbom / NAME).write_bytes(b"spdx")
    (sbom / "sbom.cyclonedx.json").write_bytes(b"cdx")
    bundle = tmp_path / "attestation.jsonl"
    bundle.write_bytes(b"{}")
    mode.attach_bundle(sbom, bundle)
    lines = mode.digests(sbom).splitlines()
    assert_that(lines).is_length(4)
    want = f"{hashlib.sha256(b'spdx').hexdigest()}  {NAME}"
    assert_that(lines).contains(want)
    assert_that((sbom / f"{NAME}.bundle").read_bytes()).is_equal_to(b"{}")
    with pytest.raises(mode.CheckError):
        mode.attach_bundle(sbom, tmp_path / "missing")


def test_attest_failure_names_both_remedies(
    mode: ModuleType, capsys: pytest.CaptureFixture[str]
) -> None:
    """A plan or permission failure points to digest and keyless-public."""
    assert_that(mode.main(["x", "attest-failed"])).is_equal_to(1)
    err = capsys.readouterr().err
    assert_that(err.splitlines()).is_length(1)
    assert_that(err).contains("verification: digest", "verification: keyless-public")


def certificate(**changes: str) -> dict[str, str]:
    """Return the certificate summary gh prints for the pinned producer."""
    return {
        "buildSignerURI": IDENTITY,
        "buildSignerDigest": PIN,
        "sourceRepositoryURI": "https://github.com/owner/repo",
        "sourceRepositoryDigest": COMMIT,
        "runInvocationURI": RUN,
        **changes,
    }


def answer(cert: dict[str, str]) -> Mock:
    """Return a subprocess.run result with gh's JSON verification output."""
    body = [{"verificationResult": {"signature": {"certificate": cert}}}]
    return Mock(stdout=json.dumps(body).encode())


def test_attestation_is_verified_without_public_good(
    verifier: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """gh is pinned to the repository, producer workflow, its SHA and the tag commit."""
    run = Mock(return_value=answer(certificate()))
    monkeypatch.setattr(subprocess, "run", run)
    verifier.verify_attestation(
        tmp_path, digests={NAME: "0" * 64, f"{NAME}.bundle": "1" * 64}, commit=COMMIT
    )
    run.assert_called_once()
    assert_that(run.call_args.args[0]).is_equal_to(
        [
            "gh",
            "attestation",
            "verify",
            str(tmp_path / NAME),
            "--bundle",
            str(tmp_path / f"{NAME}.bundle"),
            "--repo",
            "owner/repo",
            "--signer-workflow",
            "github.com/owner/tooling/.github/workflows/reusable-sbom.yml",
            "--signer-digest",
            PIN,
            "--source-digest",
            COMMIT,
            "--no-public-good",
            "--format",
            "json",
        ]
    )


@pytest.mark.parametrize(
    "change",
    [
        {"buildSignerURI": IDENTITY.replace("owner/tooling", "evil/tooling")},
        {"buildSignerDigest": "c" * 40},
        {"sourceRepositoryURI": "https://github.com/owner/other"},
        {"sourceRepositoryDigest": "c" * 40},
        {"runInvocationURI": RUN.replace("/123/", "/999/")},
    ],
)
def test_attestation_from_another_producer_is_refused(
    verifier: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    change: dict[str, str],
) -> None:
    """A valid attestation of another workflow, commit or run is not accepted."""
    monkeypatch.setattr(
        subprocess, "run", Mock(return_value=answer(certificate(**change)))
    )
    with pytest.raises(verifier.CheckError):
        verifier.verify_attestation(tmp_path, digests={NAME: "0" * 64}, commit=COMMIT)


def test_tampered_file_fails_attestation(
    verifier: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """gh refusing the digest (a tampered SBOM) fails before any upload."""
    error = subprocess.CalledProcessError(1, ["gh"], stderr=b"digest mismatch")
    monkeypatch.setattr(subprocess, "run", Mock(side_effect=error))
    with pytest.raises(verifier.CheckError):
        verifier.verify_attestation(tmp_path, digests={NAME: "0" * 64}, commit=COMMIT)

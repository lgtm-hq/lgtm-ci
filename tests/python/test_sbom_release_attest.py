# SPDX-License-Identifier: MIT
"""Exercise GitHub attestation verification of a staged SBOM set (#1960)."""

import hashlib
import importlib
import json
import shutil
import stat
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType
from typing import Any
from unittest.mock import Mock

import pytest
from assertpy import assert_that
from sbom_bundle import COMMIT, IDENTITY, PIN

ROOT = Path(__file__).resolve().parents[2] / "scripts/ci/actions"
SPDX = "sbom.spdx.json"
CDX = "sbom.cyclonedx.json"
RUN = "https://github.com/owner/repo/actions/runs/123/attempts/1"


@pytest.fixture(name="attest")
def fixture_attest(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    """Load the verifier with a pinned producer identity and run."""
    monkeypatch.syspath_prepend(str(ROOT))
    monkeypatch.setenv("GH_REPO", "owner/repo")
    monkeypatch.setenv("GITHUB_RUN_ID", "123")
    monkeypatch.setenv("WORKFLOW_SHA", PIN)
    monkeypatch.setenv("WORKFLOW_REPOSITORY", "owner/tooling")
    monkeypatch.delenv("PRODUCER_SHA", raising=False)
    monkeypatch.delenv("SOURCE_RUN_ID", raising=False)
    return importlib.import_module("sbom_release_attest")


def sha(data: bytes) -> str:
    """Return the hex SHA-256 of data."""
    return hashlib.sha256(data).hexdigest()


def statement(subjects: dict[str, bytes]) -> dict[str, Any]:
    """Return an SLSA statement naming each subject by name and digest."""
    return {
        "_type": "https://in-toto.io/Statement/v1",
        "subject": [
            {"name": name, "digest": {"sha256": sha(data)}}
            for name, data in subjects.items()
        ],
        "predicateType": "https://slsa.dev/provenance/v1",
    }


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


def stage(
    tmp_path: Path, contents: dict[str, bytes], bundles: dict[str, bytes] | None = None
) -> tuple[Path, dict[str, str]]:
    """Stage SBOM files and bundles as plan() does; return the digest map."""
    staging = tmp_path / "files"
    staging.mkdir()
    default = json.dumps(statement(contents)).encode()
    for name, data in contents.items():
        (staging / name).write_bytes(data)
        bundle = (bundles or {}).get(name, default)
        (staging / f"{name}.bundle").write_bytes(bundle)
    digests = {p.name: sha(p.read_bytes()) for p in staging.iterdir()}
    return staging, digests


@dataclass
class FakeGh:
    """Stand in for gh: verify the digest is a subject, print the statement."""

    cert: dict[str, str] = field(default_factory=certificate)
    calls: list[list[str]] = field(default_factory=list)
    bundles: list[tuple[str, int, bytes]] = field(default_factory=list)

    def __call__(self, command: list[str], **_: object) -> Mock:
        """Record the call and answer as gh does for a valid bundle."""
        self.calls.append(command)
        bundle = Path(command[command.index("--bundle") + 1])
        mode = stat.S_IMODE(bundle.stat().st_mode)
        self.bundles.append((str(bundle), mode, bundle.read_bytes()))
        signed = json.loads(bundle.read_bytes())
        digest = sha(Path(command[3]).read_bytes())
        if digest not in {s["digest"]["sha256"] for s in signed["subject"]}:
            raise subprocess.CalledProcessError(1, command, stderr=b"digest mismatch")
        result = {"signature": {"certificate": self.cert}, "statement": signed}
        return Mock(stdout=json.dumps([{"verificationResult": result}]).encode())

    def call_count(self) -> int:
        """Return how many times gh ran."""
        return len(self.calls)


def test_gh_reads_a_private_json_copy_of_the_staged_bundle(
    attest: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """gh 2.108 accepts --bundle only as .json or .jsonl; the copy is 0600."""
    staging, digests = stage(tmp_path, {SPDX: b"spdx", CDX: b"cdx"})
    gh = FakeGh()
    monkeypatch.setattr(subprocess, "run", gh)
    attest.verify_attestation(staging, digests=digests, commit=COMMIT)
    assert_that(gh.call_count()).is_equal_to(2)
    for path, mode, data in gh.bundles:
        assert_that(path).ends_with(".bundle.json")
        assert_that(path.startswith(str(staging))).is_false()
        assert_that(mode).is_equal_to(0o600)
        assert_that(data).is_equal_to((staging / f"{SPDX}.bundle").read_bytes())
        assert_that(Path(path).exists()).is_false()
    assert_that(gh.calls[0][:5]).is_equal_to(
        [attest.launcher(), "attestation", "verify", str(staging / CDX), "--bundle"]
    )
    assert_that(gh.calls[0][6:]).is_equal_to(
        [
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


@pytest.mark.skipif(shutil.which("gh") is None, reason="gh is not installed")
def test_the_real_gh_cli_accepts_the_bundle_path(
    attest: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Run the installed gh on the exact arguments: no extension error.

    The stub bundle fails later (it is not a Sigstore bundle); only gh's
    suffix check, which runs first, is asserted.
    """
    staging, digests = stage(tmp_path, {SPDX: b"spdx"})
    seen: list[bytes] = []
    real_run = subprocess.run

    def real(command: list[str], **_: object) -> Mock:
        done = real_run(command, capture_output=True, check=False, timeout=120)
        seen.append(done.stderr)
        raise subprocess.CalledProcessError(done.returncode, command)

    monkeypatch.setattr(subprocess, "run", real)
    with pytest.raises(attest.CheckError):
        attest.verify_attestation(staging, digests=digests, commit=COMMIT)
    assert_that(seen).is_length(1)
    assert_that(seen[0].decode()).does_not_contain("extension not supported")
    # The same call with the release asset's own .bundle name is refused.
    bundle = str(staging / f"{SPDX}.bundle")
    done = real_run(
        [
            "gh",
            "attestation",
            "verify",
            str(staging / SPDX),
            "--bundle",
            bundle,
            "--repo",
            "owner/repo",
            "--no-public-good",
        ],
        capture_output=True,
        check=False,
        timeout=120,
    )
    assert_that(done.stderr.decode()).contains("extension not supported")


def test_swapped_spdx_and_cyclonedx_bytes_are_refused(
    attest: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Both digests are subjects, but under the other file's name."""
    signed = json.dumps(statement({SPDX: b"spdx", CDX: b"cdx"})).encode()
    bundles = {SPDX: signed, CDX: signed}
    staging, digests = stage(tmp_path, {SPDX: b"cdx", CDX: b"spdx"}, bundles)
    monkeypatch.setattr(subprocess, "run", FakeGh())
    with pytest.raises(attest.CheckError):
        attest.verify_attestation(staging, digests=digests, commit=COMMIT)


def test_a_staged_file_missing_from_the_statement_is_refused(
    attest: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The statement must list every staged SBOM, not only the one checked."""
    signed = json.dumps(statement({SPDX: b"spdx"})).encode()
    staging, digests = stage(
        tmp_path, {SPDX: b"spdx", CDX: b"cdx"}, {SPDX: signed, CDX: signed}
    )
    monkeypatch.setattr(subprocess, "run", FakeGh())
    with pytest.raises(attest.CheckError):
        attest.verify_attestation(staging, digests=digests, commit=COMMIT)


def test_an_extra_subject_is_refused(
    attest: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A statement over more files than were staged is not this set."""
    signed = json.dumps(statement({SPDX: b"spdx", "sbom.syft.json": b"syft"})).encode()
    staging, digests = stage(tmp_path, {SPDX: b"spdx"}, {SPDX: signed})
    monkeypatch.setattr(subprocess, "run", FakeGh())
    with pytest.raises(attest.CheckError):
        attest.verify_attestation(staging, digests=digests, commit=COMMIT)


def test_two_statements_from_the_same_run_attempt_are_refused(
    attest: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Each file's own valid statement, same run and attempt, is not one set."""
    both = {SPDX: b"spdx", CDX: b"cdx"}
    first = statement(both)
    second = {**statement(both), "predicate": {"other": True}}
    bundles = {SPDX: json.dumps(first).encode(), CDX: json.dumps(second).encode()}
    staging, digests = stage(tmp_path, both, bundles)
    monkeypatch.setattr(subprocess, "run", FakeGh())
    with pytest.raises(attest.CheckError):
        attest.verify_attestation(staging, digests=digests, commit=COMMIT)


def test_one_bundle_with_differing_verified_statements_is_refused(
    attest: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The statement gh verified must be the same for every file."""
    both = {SPDX: b"spdx", CDX: b"cdx"}
    staging, digests = stage(tmp_path, both)
    gh = FakeGh()
    answers = iter([statement(both), {**statement(both), "predicate": {"x": 1}}])

    def run(command: list[str], **kwargs: object) -> Mock:
        result = json.loads(gh(command, **kwargs).stdout)
        result[0]["verificationResult"]["statement"] = next(answers)
        return Mock(stdout=json.dumps(result).encode())

    monkeypatch.setattr(subprocess, "run", run)
    with pytest.raises(attest.CheckError):
        attest.verify_attestation(staging, digests=digests, commit=COMMIT)


def test_a_repeated_subject_name_is_refused(
    attest: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A name listed twice is ambiguous, even with the right digest once."""
    signed = statement({SPDX: b"spdx"})
    signed["subject"].append({"name": SPDX, "digest": {"sha256": sha(b"other")}})
    staging, digests = stage(
        tmp_path, {SPDX: b"spdx"}, {SPDX: json.dumps(signed).encode()}
    )
    monkeypatch.setattr(subprocess, "run", FakeGh())
    with pytest.raises(attest.CheckError):
        attest.verify_attestation(staging, digests=digests, commit=COMMIT)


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
    attest: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    change: dict[str, str],
) -> None:
    """A valid attestation of another workflow, commit or run is not accepted."""
    staging, digests = stage(tmp_path, {SPDX: b"spdx"})
    monkeypatch.setattr(subprocess, "run", FakeGh(certificate(**change)))
    with pytest.raises(attest.CheckError):
        attest.verify_attestation(staging, digests=digests, commit=COMMIT)


def test_tampered_file_fails_attestation(
    attest: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """gh refusing the digest (a tampered SBOM) fails before any upload."""
    staging, digests = stage(tmp_path, {SPDX: b"spdx"})
    (staging / SPDX).write_bytes(b"tampered")
    monkeypatch.setattr(subprocess, "run", FakeGh())
    with pytest.raises(attest.CheckError):
        attest.verify_attestation(staging, digests=digests, commit=COMMIT)


def test_a_symbolic_link_bundle_is_not_followed(
    attest: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The private copy opens the staged bundle without following a link."""
    staging, digests = stage(tmp_path, {SPDX: b"spdx"})
    real = tmp_path / "real.bundle"
    (staging / f"{SPDX}.bundle").rename(real)
    (staging / f"{SPDX}.bundle").symlink_to(real)
    run = Mock()
    monkeypatch.setattr(subprocess, "run", run)
    with pytest.raises(attest.CheckError):
        attest.verify_attestation(staging, digests=digests, commit=COMMIT)
    run.assert_not_called()

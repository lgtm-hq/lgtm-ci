# SPDX-License-Identifier: MIT
"""Exercise SBOM verification and raw artifact checks with isolated tools."""

import hashlib
import importlib
import json
import stat
import subprocess
import zipfile
from pathlib import Path
from types import ModuleType
from unittest.mock import Mock

import pytest
from assertpy import assert_that
from sbom_bundle import CLAIMS, COMMIT, IDENTITY, PIN, bundle, certificate

ROOT = Path(__file__).resolve().parents[2] / "scripts/ci/actions"
NAME = "sbom.spdx.json"


@pytest.fixture(name="verifier")
def fixture_verifier(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    """Load the same verification module as the isolated upload entry point."""
    monkeypatch.syspath_prepend(str(ROOT))
    return importlib.import_module("sbom_release_verify")


def test_signed_fields(verifier: ModuleType) -> None:
    """Only specific Fulcio extensions are read, regardless of other values."""
    assert_that(verifier.claims(certificate({**CLAIMS, 24: "irrelevant"}))).is_equal_to(
        CLAIMS
    )


@pytest.mark.parametrize(
    "data", [b"", b"\x30\x80", b"\x30\x82", b"\x30\x05abc", b"\x04\x00"]
)
def test_malformed_der(verifier: ModuleType, data: bytes) -> None:
    """A missing field or invalid DER length cannot provide any claims."""
    with pytest.raises(ValueError):
        verifier.claims(data)


@pytest.mark.parametrize("bad_key", [9, 10, 12, 13, 21, None])
def test_wrong_or_missing_signed_claim(
    verifier: ModuleType,
    bad_key: int | None,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Missing run or wrong signer, caller, commit or run defeats a valid signature."""
    claims = dict(CLAIMS)
    if bad_key is None:
        del claims[21]
    else:
        claims[bad_key] += "0" if bad_key != 21 else "/suffix"
    blob = tmp_path / NAME
    blob.write_bytes(b"sbom")
    bundle(blob, claims=claims)
    monkeypatch.setenv("GH_REPO", "owner/repo")
    monkeypatch.setenv("GITHUB_RUN_ID", "123")
    monkeypatch.setenv("WORKFLOW_SHA", PIN)
    monkeypatch.setenv("WORKFLOW_REPOSITORY", "owner/tooling")
    run = Mock()
    monkeypatch.setattr(subprocess, "run", run)
    with pytest.raises(verifier.CheckError):
        verifier.verify(tmp_path, digests={NAME: digest(blob)}, commit=COMMIT)
    run.assert_called_once()
    assert_that(run.call_args.args[0]).is_equal_to(
        [
            "cosign",
            "verify-blob",
            "--bundle",
            str(blob) + ".bundle",
            "--certificate-identity",
            IDENTITY,
            "--certificate-oidc-issuer",
            "https://token.actions.githubusercontent.com",
            "--certificate-github-workflow-repository",
            "owner/repo",
            "--certificate-github-workflow-sha",
            COMMIT,
            str(blob),
        ]
    )
    assert_that(run.call_args.kwargs["check"]).is_true()


def digest(blob: Path) -> str:
    """Return the digest of the staged test file."""
    return hashlib.sha256(blob.read_bytes()).hexdigest()


def test_ambiguous_leaf(verifier: ModuleType, tmp_path: Path) -> None:
    """No other certificate or duplicate JSON key can substitute for the signed leaf."""
    blob = tmp_path / NAME
    blob.write_bytes(b"sbom")
    path = bundle(blob)
    raw = path.read_text()
    path.write_text(raw.replace('"certificate":', '"certificate": {}, "certificate":'))
    with pytest.raises(ValueError):
        verifier.leaf(path, digest=digest(blob))
    obj = json.loads(raw)
    obj["verificationMaterial"]["x509CertificateChain"] = {}
    path.write_text(json.dumps(obj))
    with pytest.raises(ValueError):
        verifier.leaf(path, digest=digest(blob))


def test_annotated_tag(verifier: ModuleType) -> None:
    """Annotated tags are peeled by object SHA and unusual tags URL-encoded."""
    ref = {"ref": "refs/tags/pkg/v1+#", "object": {"type": "tag", "sha": PIN}}
    obj = {"sha": PIN, "object": {"type": "commit", "sha": COMMIT}}
    gh = Mock(side_effect=[json.dumps(ref), json.dumps(obj)])
    assert_that(verifier.tag_commit("pkg/v1+#", gh=gh)).is_equal_to(COMMIT)
    assert_that(gh.call_args_list[0].args[0][1]).ends_with("/ref/tags/pkg/v1%2B%23")
    assert_that(gh.call_args_list[1].args[0][1]).ends_with("/git/tags/" + PIN)


@pytest.mark.parametrize(
    "kind", ["wrong-ref", "garbage", "blob", "short-sha", "mismatched-tag"]
)
def test_bad_tag(verifier: ModuleType, kind: str) -> None:
    """Never infer a commit from an unrelated or unreadable tag response."""
    target = {"type": "commit", "sha": COMMIT}
    ref = {"ref": "refs/tags/v1", "object": target}
    if kind == "wrong-ref":
        ref["ref"] = "refs/heads/v1"
    if kind == "blob":
        target["type"] = "blob"
    if kind == "short-sha":
        target["sha"] = COMMIT[:7]
    if kind == "mismatched-tag":
        target["type"] = "tag"
    gh = Mock(
        side_effect=[
            "bad" if kind == "garbage" else json.dumps(ref),
            json.dumps({"sha": PIN}),
        ]
    )
    with pytest.raises(verifier.CheckError):
        verifier.tag_commit("v1", gh=gh)


@pytest.mark.parametrize(
    "kind", ["valid", "nested", "duplicate", "link", "fifo", "extra", "invalid"]
)
def test_raw_zip(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str) -> None:
    """Reject ambiguous ZIP members before extraction can flatten or overwrite them."""
    monkeypatch.syspath_prepend(str(ROOT))
    archive = importlib.import_module("sbom_release_archive")

    root = tmp_path / "download"
    root.mkdir()
    target = tmp_path / "out"
    path = root / "artifact"
    with zipfile.ZipFile(path, "w") as data:
        info = zipfile.ZipInfo(NAME)
        if kind in ("link", "fifo"):
            info.external_attr = (
                stat.S_IFLNK if kind == "link" else stat.S_IFIFO
            ) << 16
        data.writestr(info, b"original")
        if kind == "duplicate":
            with pytest.warns(UserWarning):
                data.writestr(NAME, b"other")
        if kind in ("nested", "extra"):
            data.writestr(
                "dir/" + NAME if kind == "nested" else "package.zip", b"extra"
            )
    if kind == "invalid":
        path.write_bytes(b"bad")
    if kind == "valid":
        archive.unpack(root, names=[NAME], destination=target)
        assert_that((target / NAME).read_bytes()).is_equal_to(b"original")
    else:
        with pytest.raises(archive.CheckError):
            archive.unpack(root, names=[NAME], destination=target)
        assert_that(target.exists()).is_false()

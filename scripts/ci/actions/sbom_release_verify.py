#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Bind a cosign-verified SBOM to the reusable, caller, tag commit and run."""

import base64
import json
import os
import re
import subprocess
from collections.abc import Callable, Iterator
from pathlib import Path
from urllib.parse import quote

from sbom_release_inputs import CheckError, fail

SHA = re.compile(r"[0-9a-f]{40}")
ISSUER = "https://token.actions.githubusercontent.com"
# Fulcio 1.3.6.1.4.1.57264.1, followed by one subidentifier for each claim.
FULCIO = bytes.fromhex("2b0601040183bf3001")


def tag_commit(tag: str, *, gh: Callable[[list[str]], bytes]) -> str:
    """Resolve the exact tag ref, peeling annotated tags without branch fallback."""
    endpoint = "repos/{owner}/{repo}/git"
    try:
        ref = json.loads(gh(["api", f"{endpoint}/ref/tags/{quote(tag, safe='/')}"]))
        if ref["ref"] != f"refs/tags/{tag}":
            raise ValueError
        target = ref["object"]
        for _ in range(10):
            sha = target["sha"]
            if not isinstance(sha, str) or not SHA.fullmatch(sha):
                break
            if target["type"] == "commit":
                return sha
            if target["type"] != "tag":
                break
            annotated = json.loads(gh(["api", f"{endpoint}/tags/{sha}"]))
            if annotated["sha"] != sha:
                break
            target = annotated["object"]
    except (ValueError, KeyError, TypeError):
        pass
    fail("release-tag does not resolve to a valid tag commit")
    raise CheckError


def fields(data: bytes) -> Iterator[tuple[int, bytes]]:
    """Read one level of definite-length DER from a verified X.509 certificate."""
    pos = 0
    while pos < len(data):
        tag, size = data[pos : pos + 2]
        pos += 2
        if size >= 128:
            width = size - 128
            if not 1 <= width <= 4 or pos + width > len(data):
                raise ValueError
            size = int.from_bytes(data[pos : pos + width], "big")
            pos += width
        if pos + size > len(data):
            raise ValueError
        yield tag, data[pos : pos + size]
        pos += size


def unwrap(data: bytes, *, tag: int) -> bytes:
    """Require one DER value of the given type and return its contents."""
    (item,) = fields(data)
    if item[0] != tag:
        raise ValueError
    return item[1]


def claims(certificate: bytes) -> dict[int, str]:
    """Read specific Fulcio extensions only from TBSCertificate.extensions [3].

    Cosign checks the signature, chain, log, SAN, issuer and workflow claims.
    Its verify-blob CLI has no run selector. Read the DER UTF8String at OID
    1.3.6.1.4.1.57264.1.21, never a run URL elsewhere in the bundle or cert.
    """
    tbs, _, _ = fields(unwrap(certificate, tag=0x30))
    if tbs[0] != 0x30:
        raise ValueError
    (extensions,) = (value for tag, value in fields(tbs[1]) if tag == 0xA3)
    result = {}
    for kind, extension in fields(unwrap(extensions, tag=0x30)):
        if kind != 0x30:
            raise ValueError
        oid, *rest = fields(extension)
        if oid[0] != 6 or oid[1][:-1] != FULCIO:
            continue
        key = oid[1][-1]
        if key in (9, 10, 12, 13, 21):
            (item,) = rest
            if key in result or item[0] != 4:
                raise ValueError
            result[key] = str(unwrap(item[1], tag=12), "utf-8")
    return result


def unique_object(items: list[tuple[str, object]]) -> dict[str, object]:
    """Reject duplicate JSON keys so every check reads the same certificate."""
    value = dict(items)
    if len(value) != len(items):
        raise ValueError
    return value


def leaf(bundle: Path, *, digest: str) -> bytes:
    """Accept the producer's v0.3 single-certificate blob bundle only."""
    data = json.loads(
        bundle.read_text(encoding="utf-8"), object_pairs_hook=unique_object
    )
    if (
        data["mediaType"] != "application/vnd.dev.sigstore.bundle.v0.3+json"
        or set(data) != {"mediaType", "messageSignature", "verificationMaterial"}
        or data["messageSignature"]["messageDigest"]
        != {
            "algorithm": "SHA2_256",
            "digest": base64.b64encode(bytes.fromhex(digest)).decode("ascii"),
        }
    ):
        raise ValueError
    material = data["verificationMaterial"]
    if set(material) - {"certificate", "tlogEntries", "timestampVerificationData"}:
        raise ValueError
    cert = material["certificate"]
    if set(cert) != {"rawBytes"}:
        raise ValueError
    return base64.b64decode(cert["rawBytes"], validate=True)


def verify_blob(
    blob: Path, *, digest: str, identity: str, commit: str
) -> dict[int, str]:
    """Authenticate the blob and certificate before parsing claims."""
    repo = os.environ["GH_REPO"]
    bundle = blob.with_name(f"{blob.name}.bundle")
    cert = leaf(bundle, digest=digest)
    command = [
        "cosign",
        "verify-blob",
        "--bundle",
        str(bundle),
        "--certificate-identity",
        identity,
        "--certificate-oidc-issuer",
        ISSUER,
        "--certificate-github-workflow-repository",
        repo,
        "--certificate-github-workflow-sha",
        commit,
        str(blob),
    ]
    subprocess.run(
        command,
        check=True,
        capture_output=True,
        timeout=180,
        env={k: v for k, v in os.environ.items() if k != "GH_TOKEN"},
    )
    return claims(cert)


def producer() -> tuple[str, str, str]:
    """Return the pinned producer identity, its SHA and the run invocation pattern."""
    pin = os.environ.get("PRODUCER_SHA") or os.environ.get("WORKFLOW_SHA", "")
    tooling = os.environ.get("WORKFLOW_REPOSITORY", "")
    repo = os.environ["GH_REPO"]
    run = os.environ.get("SOURCE_RUN_ID") or os.environ.get("GITHUB_RUN_ID", "")
    if not SHA.fullmatch(pin) or not tooling or not re.fullmatch(r"[1-9][0-9]*", run):
        fail("missing or invalid pinned SBOM workflow identity or run ID")
        raise CheckError
    identity = f"https://github.com/{tooling}/.github/workflows/reusable-sbom.yml@{pin}"
    source = f"https://github.com/{repo}"
    invocation = re.escape(f"{source}/actions/runs/{run}/attempts/") + "[1-9][0-9]*"
    return identity, pin, invocation


def verify(staging: Path, *, digests: dict[str, str], commit: str) -> None:
    """Verify every staged pair before either upload list can be published."""
    identity, pin, invocation = producer()
    source = f"https://github.com/{os.environ['GH_REPO']}"
    expected = {9: identity, 10: pin, 12: source, 13: commit}
    for name, digest in digests.items():
        if name.endswith(".bundle"):
            continue
        try:
            signed = verify_blob(
                staging / name, digest=digest, identity=identity, commit=commit
            )
            if not re.fullmatch(invocation, signed[21]):
                raise ValueError
            # A rerun may legitimately reuse an earlier attempt's artifact,
            # but files from different attempts cannot form a single set.
            expected.setdefault(21, signed[21])
            if signed != expected:
                raise ValueError
        except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError):
            fail(f"{name}: cosign verification or signed provenance check failed")
            raise CheckError from None


def attested(blob: Path, *, identity: str, pin: str, commit: str) -> dict[str, str]:
    """Verify one SBOM against its GitHub attestation bundle, never public good.

    gh checks the bundle against GitHub's own Sigstore trust root, the SBOM's
    SHA-256 against the attested subjects, and the repository, signer workflow,
    signer commit and source commit. Returns the certificate summary.
    """
    repo = os.environ["GH_REPO"]
    workflow = identity.removeprefix("https://").split("@", 1)[0]
    command = [
        "gh",
        "attestation",
        "verify",
        str(blob),
        "--bundle",
        str(blob.with_name(f"{blob.name}.bundle")),
        "--repo",
        repo,
        "--signer-workflow",
        workflow,
        "--signer-digest",
        pin,
        "--source-digest",
        commit,
        "--no-public-good",
        "--format",
        "json",
    ]
    result = subprocess.run(command, check=True, capture_output=True, timeout=180)
    (only,) = json.loads(result.stdout, object_pairs_hook=unique_object)
    summary = only["verificationResult"]["signature"]["certificate"]
    if not isinstance(summary, dict):
        raise ValueError
    return summary


def verify_attestation(staging: Path, *, digests: dict[str, str], commit: str) -> None:
    """Verify every SBOM's GitHub attestation and bind it to one producer run."""
    identity, pin, invocation = producer()
    source = f"https://github.com/{os.environ['GH_REPO']}"
    run = None
    for name in sorted(digests):
        if name.endswith(".bundle"):
            continue
        try:
            cert = attested(staging / name, identity=identity, pin=pin, commit=commit)
            claimed = (
                (cert.get("buildSignerURI"), identity),
                (cert.get("buildSignerDigest"), pin),
                (cert.get("sourceRepositoryURI"), source),
                (cert.get("sourceRepositoryDigest"), commit),
            )
            uri = cert.get("runInvocationURI")
            if any(got != want for got, want in claimed):
                raise ValueError
            if not isinstance(uri, str) or not re.fullmatch(invocation, uri):
                raise ValueError
            if run not in (None, uri):  # one producer run for the whole set
                raise ValueError
            run = uri
        except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError):
            fail(f"{name}: GitHub attestation verification failed")
            raise CheckError from None

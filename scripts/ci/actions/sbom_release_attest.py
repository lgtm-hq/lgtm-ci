#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Verify a staged SBOM set against one GitHub attestation statement (#1960).

The producer attests every SBOM in one SLSA provenance statement and copies the
same bundle beside each file as <sbom>.bundle. gh checks the signature, the
certificate identity and that the file's SHA-256 is one of the subjects, but
not under which name: swapping two SBOMs' bytes would still verify. So the
statement gh verified must list exactly the staged {name: sha256} set, and all
files must carry one bundle holding one statement.

gh 2.108 reads --bundle only from a .json or .jsonl path, so each check runs on
a private temporary .json copy of the staged bundle bytes; the release asset
keeps its .bundle name. Standard library only: imported by sbom_release_plan.py.
"""

import json
import os
import re
import stat
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
for _path in (str(HERE.parent / "lib/github"), str(HERE)):
    if _path not in sys.path:  # python3 -I leaves them off
        sys.path.insert(0, _path)

# pylint: disable=wrong-import-position
from gh_launcher import launcher  # noqa: E402
from sbom_release_inputs import CheckError, fail  # noqa: E402
from sbom_release_verify import producer, unique_object  # noqa: E402

BUNDLE = ".bundle"
SHA256 = re.compile(r"[0-9a-f]{64}")


def private_json_copy(bundle: Path, directory: Path) -> Path:
    """Copy the bundle's exact bytes to a new 0600 .json file in directory."""
    handle = os.open(bundle, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(handle, "rb") as source:
        if not stat.S_ISREG(os.fstat(source.fileno()).st_mode):
            raise ValueError
        data = source.read()
    target = directory / f"{bundle.name}.json"
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
    with os.fdopen(os.open(target, flags, 0o600), "wb") as copy:
        copy.write(data)
    return target


def attested(blob: Path, *, identity: str, pin: str, commit: str) -> dict[str, Any]:
    """Verify one SBOM against its GitHub attestation bundle, never public good.

    gh checks the bundle against GitHub's own Sigstore trust root, the SBOM's
    SHA-256 against the attested subjects, and the repository, signer workflow,
    signer commit and source commit.

    Returns:
        gh's verification result for the single attestation in the bundle.
    """
    repo = os.environ["GH_REPO"]
    workflow = identity.removeprefix("https://").split("@", 1)[0]
    # mkdtemp: a new 0700 directory, removed with the copy when the check ends.
    with tempfile.TemporaryDirectory(prefix="sbom-attestation-") as private:
        bundle = private_json_copy(
            blob.with_name(f"{blob.name}{BUNDLE}"), Path(private)
        )
        command = [
            launcher(),
            "attestation",
            "verify",
            str(blob),
            "--bundle",
            str(bundle),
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
    if not isinstance(only, dict) or not isinstance(only["verificationResult"], dict):
        raise ValueError
    return only


def subjects(statement: object) -> dict[str, str]:
    """Return the statement's {subject name: sha256}; refuse a repeated name."""
    if not isinstance(statement, dict) or not isinstance(statement["subject"], list):
        raise ValueError
    found: dict[str, str] = {}
    for subject in statement["subject"]:
        name, sha = subject["name"], subject["digest"]["sha256"]
        if not isinstance(name, str) or not isinstance(sha, str):
            raise ValueError
        if name in found or not SHA256.fullmatch(sha):
            raise ValueError
        found[name] = sha
    return found


def check_certificate(cert: object, *, want: dict[str, str], invocation: str) -> str:
    """Compare the certificate summary with the producer; return its run URI."""
    if not isinstance(cert, dict):
        raise ValueError
    if any(cert.get(key) != value for key, value in want.items()):
        raise ValueError
    uri = cert.get("runInvocationURI")
    if not isinstance(uri, str) or not re.fullmatch(invocation, uri):
        raise ValueError
    return uri


def one_bundle(digests: dict[str, str], sboms: list[str]) -> None:
    """Require every SBOM's .bundle to hold the same bytes: one envelope."""
    if len({digests[f"{name}{BUNDLE}"] for name in sboms}) != 1:
        raise ValueError


def verify_attestation(staging: Path, *, digests: dict[str, str], commit: str) -> None:
    """Verify every SBOM's attestation and bind the set to one statement and run.

    Args:
        staging: The private directory holding the staged files.
        digests: SHA-256 of every staged file, SBOMs and bundles.
        commit: The release tag commit the producer must have scanned.

    Raises:
        CheckError: Any SBOM fails gh, the certificate is not the producer's,
            the bundles differ, or the verified statement's subjects are not
            exactly the staged SBOM names and digests.
    """
    identity, pin, invocation = producer()
    want = {
        "buildSignerURI": identity,
        "buildSignerDigest": pin,
        "sourceRepositoryURI": f"https://github.com/{os.environ['GH_REPO']}",
        "sourceRepositoryDigest": commit,
    }
    sboms = sorted(name for name in digests if not name.endswith(BUNDLE))
    staged = {name: digests[name] for name in sboms}
    try:
        one_bundle(digests, sboms)
    except (ValueError, KeyError):
        fail("the staged SBOMs do not share one GitHub attestation bundle")
        raise CheckError from None
    seen: set[tuple[str, str]] = set()
    for name in sboms:
        try:
            result = attested(staging / name, identity=identity, pin=pin, commit=commit)
            verified = result["verificationResult"]
            uri = check_certificate(
                verified["signature"]["certificate"], want=want, invocation=invocation
            )
            statement = verified["statement"]
            if subjects(statement) != staged:
                raise ValueError
            seen.add((uri, json.dumps(statement, sort_keys=True)))
            if len(seen) != 1:  # one statement from one producer run for the set
                raise ValueError
        except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError):
            fail(f"{name}: GitHub attestation verification failed")
            raise CheckError from None

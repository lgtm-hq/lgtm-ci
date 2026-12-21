#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Resolve and apply the SBOM release verification mode (#1960).

Commands:
  resolve          validate VERIFICATION and write verification-mode to GITHUB_OUTPUT
  attach-bundle    copy the GitHub attestation bundle beside every SBOM in SBOM_DIR
  digests          write SHA-256 of every file in SBOM_DIR as expected-digests
  attest-failed    print the one-line remedy for a failed GitHub attestation

Modes: keyless and keyless-public sign with Cosign keyless and write the signer
identity to the public Rekor log; github-attestation uses GitHub's private
Sigstore instance (no public log); digest checks same-run SHA-256 digests only.
auto picks keyless only for a confirmed public repository, github-attestation
for a private or internal one, and fails when the visibility is unknown.
Standard library only: run as `python3 -I` from the tooling checkout.
"""

import hashlib
import os
import secrets
import shutil
import sys
from pathlib import Path

HERE = str(Path(__file__).resolve().parent)
if HERE not in sys.path:  # python3 -I leaves this directory off sys.path
    sys.path.insert(0, HERE)

# pylint: disable=wrong-import-position
from sbom_release_inputs import CheckError, fail, notice, shown  # noqa: E402

MODES = ("auto", "keyless", "keyless-public", "github-attestation", "digest")
KEYLESS = ("keyless", "keyless-public")
SIGNED = KEYLESS + ("github-attestation",)
VISIBILITIES = {"public": "false", "private": "true", "internal": "true"}
GUARANTEES = {
    "keyless": "Cosign keyless; the signer identity is in the public Rekor log",
    "keyless-public": "Cosign keyless; the signer identity is in the public Rekor"
    " log (explicit opt-in)",
    "github-attestation": "GitHub attestation in GitHub's private Sigstore"
    " instance; nothing is written to a public log",
    "digest": "integrity only: same-run SHA-256 digests, no signer identity claim",
}
REMEDY = (
    "set verification: digest (pass the producer's expected-digests output with"
    " require-expected-digests: true) or verification: keyless-public (writes to"
    " the public Rekor log)"
)


def visibility() -> str | None:
    """Return public, private or internal; None when unknown or contradictory."""
    value = os.environ.get("REPOSITORY_VISIBILITY", "")
    private = os.environ.get("REPOSITORY_PRIVATE", "")
    return value if VISIBILITIES.get(value) == private else None


def resolve(requested: str, *, sign: bool = True) -> str:
    """Return the concrete mode for a request; raise CheckError when refused."""
    if requested not in MODES:
        removed = " ('none' was removed; digest is the minimum)" * (requested == "none")
        fail(
            f"verification '{shown(requested)}' is not one of"
            f" {', '.join(MODES)}{removed}",
        )
        raise CheckError
    seen = visibility()
    if requested == "auto":
        if not sign:
            return "digest"
        if seen is None:
            fail(
                "verification: auto cannot confirm the repository visibility"
                " (github.event.repository.visibility and .private are missing or"
                " disagree); refusing to pick a mode. Set verification explicitly",
            )
            raise CheckError
        return "keyless" if seen == "public" else "github-attestation"
    if requested in SIGNED and not sign:
        fail(f"verification: {requested} needs sign: true; use digest to skip signing")
        raise CheckError
    if requested == "keyless" and seen != "public":
        fail(
            "verification: keyless writes the signer identity to the public Rekor"
            " log and is only for a confirmed public repository; set keyless-public"
            " to publish it from this repository on purpose",
        )
        raise CheckError
    if requested == "github-attestation" and seen not in ("private", "internal"):
        fail(
            "verification: github-attestation needs a confirmed private or internal"
            " repository; a public repository's attestations go to the public"
            " Rekor log, so use keyless",
        )
        raise CheckError
    return requested


def check_endpoints(mode: str) -> None:
    """Refuse a caller allowlist that re-adds public Sigstore in a private mode."""
    if mode in KEYLESS:
        return
    hosts = os.environ.get("ALLOWED_ENDPOINTS", "").split()
    public = [h for h in hosts if h.split(":")[0].lower().endswith("sigstore.dev")]
    if public:
        fail(
            f"verification: {mode} never contacts public Sigstore; remove"
            f" {shown(' '.join(public))} from allowed-endpoints",
        )
        raise CheckError


def resolve_env() -> str:
    """Resolve VERIFICATION and SIGN from the environment and check endpoints."""
    sign = os.environ.get("SIGN", "true")
    if sign not in ("true", "false"):
        fail(f"sign '{shown(sign)}' is not true or false")
        raise CheckError
    mode = resolve(os.environ.get("VERIFICATION", "auto"), sign=sign == "true")
    check_endpoints(mode)
    return mode


def write_output(name: str, value: str) -> None:
    """Append one (possibly multi-line) output to GITHUB_OUTPUT."""
    target = os.environ.get("GITHUB_OUTPUT", "")
    if not target:
        print(f"{name}={value}")
        return
    delimiter = f"EOF_{secrets.token_hex(16)}"
    with open(target, "a", encoding="utf-8") as handle:
        handle.write(f"{name}<<{delimiter}\n{value}\n{delimiter}\n")


def sbom_files(directory: Path) -> list[Path]:
    """Return the regular top-level files of the SBOM directory, sorted."""
    files = sorted(p for p in directory.iterdir() if not p.is_symlink())
    if not files or not all(p.is_file() for p in files):
        fail(f"{shown(str(directory))} must hold only regular SBOM files")
        raise CheckError
    return files


def attach_bundle(directory: Path, bundle: Path) -> None:
    """Copy the attestation bundle (one statement, every SBOM) to <sbom>.bundle."""
    if not bundle.is_file() or bundle.is_symlink():
        fail("the GitHub attestation step wrote no bundle")
        raise CheckError
    for path in sbom_files(directory):
        shutil.copyfile(bundle, path.with_name(f"{path.name}.bundle"))


def digests(directory: Path) -> str:
    """Return sha256sum-style lines for every file the artifact will hold."""
    lines = []
    for path in sbom_files(directory):
        lines.append(f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.name}")
    return "\n".join(lines)


def run_resolve() -> int:
    """Validate VERIFICATION and write the resolved verification-mode output."""
    mode = resolve_env()
    write_output("verification-mode", mode)
    notice(f"SBOM verification mode {mode}: {GUARANTEES[mode]}")
    return 0


def run_attach_bundle() -> int:
    """Copy the GitHub attestation bundle beside every SBOM in SBOM_DIR."""
    attach_bundle(Path(os.environ["SBOM_DIR"]), Path(os.environ["BUNDLE"]))
    return 0


def run_digests() -> int:
    """Write the SHA-256 of every file in SBOM_DIR as expected-digests."""
    write_output("expected-digests", digests(Path(os.environ["SBOM_DIR"])))
    return 0


def run_attest_failed() -> int:
    """Print the one-line remedy for a failed GitHub attestation."""
    fail(
        "verification: github-attestation could not mint a GitHub"
        " attestation (needs attestations: write, id-token: write and a"
        f" plan with private-repository attestations); {REMEDY}",
    )
    return 1


COMMANDS = {
    "resolve": run_resolve,
    "attach-bundle": run_attach_bundle,
    "digests": run_digests,
    "attest-failed": run_attest_failed,
}


def main(argv: list[str]) -> int:
    """Run the command named by the single argument."""
    handler = COMMANDS.get(argv[1]) if len(argv) == 2 else None
    if handler is None:
        fail(f"usage: sbom_release_mode.py {'|'.join(COMMANDS)}")
        return 2
    try:
        return handler()
    except CheckError:
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))

#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Resolve and apply the SBOM release verification mode (#1960).

Commands:
  resolve          validate VERIFICATION and allowed-endpoints; write verification-mode
  check-tag        require the checked-out HEAD to be the exact release tag commit
  attach-bundle    write the GitHub attestation bundle beside every generated SBOM
  digests          write SHA-256 of every generated file as expected-digests
  attest-failed    print the one-line remedy for a failed GitHub attestation

Modes: keyless and keyless-public sign with Cosign keyless and write the signer
identity to the public Rekor log; github-attestation uses GitHub's private
Sigstore instance (no public log); digest checks same-run SHA-256 digests only.
auto picks keyless only for a confirmed public repository, github-attestation
for a private or internal one, and fails when the visibility is unknown.
MODE=report or an empty MODE (reusable-sbom.yml's report mode) accepts only
verification: auto, refuses create-attestation on an unconfirmed visibility and
reaches public Sigstore only for an attestation from a confirmed public
repository. Standard library only: run as `python3 -I` from the tooling checkout.
"""

import os
import secrets
import subprocess
import sys
from pathlib import Path

HERE = str(Path(__file__).resolve().parent)
if HERE not in sys.path:  # python3 -I leaves this directory off sys.path
    sys.path.insert(0, HERE)
GITHUB = str(Path(HERE).parent / "lib/github")
if GITHUB not in sys.path:
    sys.path.insert(0, GITHUB)

# pylint: disable=wrong-import-position
from gh_launcher import launcher  # noqa: E402
from sbom_release_egress import check_endpoints  # noqa: E402
from sbom_release_files import attach_bundle, digests  # noqa: E402
from sbom_release_inputs import (  # noqa: E402
    CheckError,
    fail,
    network_detail,
    notice,
    shown,
    tag_problem,
)  # noqa: E402
from sbom_release_verify import tag_commit  # noqa: E402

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


def flag(name: str, default: str) -> bool:
    """Read a true/false workflow input from the environment; refuse anything else."""
    value = os.environ.get(name, default)
    if value not in ("true", "false"):
        fail(f"{name.lower().replace('_', '-')} '{shown(value)}' is not true or false")
        raise CheckError
    return value == "true"


def resolve_report() -> None:
    """Refuse a verification input report mode would ignore; check its endpoints.

    Report mode never signs release assets: its only Sigstore use is the
    optional create-attestation, which reaches public Sigstore for a confirmed
    public repository only. Any verification but the default would promise a
    guarantee report mode does not give, so it fails before any job signs.
    """
    requested = os.environ.get("VERIFICATION", "auto")
    if requested != "auto":
        fail(
            f"verification '{shown(requested)}' applies to release-assets mode only;"
            " leave it at auto in report mode",
        )
        raise CheckError
    attest = flag("CREATE_ATTESTATION", "false")
    seen = visibility()
    if attest and seen is None:
        # actions/attest picks public Sigstore from visibility alone, so an
        # unconfirmed payload must stop the job before it attests (#1960).
        fail(
            "create-attestation cannot confirm the repository visibility"
            " (github.event.repository.visibility and .private are missing or"
            " disagree); refusing to attest. Set create-attestation: false",
        )
        raise CheckError
    public = attest and seen == "public"
    check_endpoints(
        os.environ.get("ALLOWED_ENDPOINTS", ""),
        public=public,
        label="report mode without a public attestation",
    )


def resolve_env() -> str:
    """Resolve the mode from the environment and check the caller's endpoints.

    MODE is set by reusable-sbom.yml, where an empty value means report, as in
    validate-sbom-mode.sh and the sbom job's condition; the uploader never sets
    MODE, and an absent MODE means release-assets.

    Returns:
        The concrete release mode, or '' in report mode (MODE=report or empty).
    """
    if os.environ.get("MODE", "release-assets") in ("report", ""):
        resolve_report()
        return ""
    sign = flag("SIGN", "true")
    mode = resolve(os.environ.get("VERIFICATION", "auto"), sign=sign)
    check_endpoints(
        os.environ.get("ALLOWED_ENDPOINTS", ""),
        public=mode in KEYLESS,
        label=f"verification: {mode}",
    )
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


def run_gh(args: list[str]) -> bytes:
    """Run a read-only gh command; any failure is an error."""
    result = subprocess.run(
        [launcher(), *args], capture_output=True, check=False, timeout=300
    )
    if result.returncode != 0:
        detail = shown(network_detail(result.stderr.decode("utf-8", "replace")))
        fail(f"gh {' '.join(args[:2])} failed (exit {result.returncode}): {detail}")
        raise CheckError
    return result.stdout


def check_tag() -> None:
    """Require HEAD to be the commit the exact refs/tags/<tag> names on GitHub.

    actions/checkout tries a branch before a tag for a short name, so a branch
    called like the tag would be scanned instead; the workflow checks out
    refs/tags/<tag>, and this confirms the scanned commit before signing.
    """
    tag = os.environ.get("RELEASE_TAG", "").removeprefix("refs/tags/")
    if problem := tag_problem(tag):
        fail(f"release-tag {problem}")
        raise CheckError
    want = tag_commit(tag, gh=run_gh)
    head = subprocess.run(
        ["git", "rev-parse", "--verify", "HEAD^{commit}"],
        capture_output=True,
        check=False,
        timeout=60,
    )
    got = head.stdout.decode("ascii", "replace").strip()
    if head.returncode != 0 or got != want:
        fail(
            f"the checked-out commit {shown(got)} is not release-tag"
            f" '{shown(tag)}' ({want}); refusing to scan and sign another commit",
        )
        raise CheckError


def run_resolve() -> int:
    """Validate VERIFICATION and write the resolved verification-mode output."""
    mode = resolve_env()
    write_output("verification-mode", mode)
    if mode:
        notice(f"SBOM verification mode {mode}: {GUARANTEES[mode]}")
    return 0


def run_check_tag() -> int:
    """Refuse a checkout that is not the exact release tag commit."""
    check_tag()
    return 0


def run_attach_bundle() -> int:
    """Write the GitHub attestation bundle beside every generated SBOM."""
    attach_bundle(
        Path(os.environ["SBOM_DIR"]),
        os.environ.get("SBOM_FILES", ""),
        Path(os.environ["BUNDLE"]),
    )
    return 0


def run_digests() -> int:
    """Write the SHA-256 of every generated file as expected-digests."""
    bundles = os.environ.get("VERIFICATION_MODE", "") != "digest"
    lines = digests(
        Path(os.environ["SBOM_DIR"]), os.environ.get("SBOM_FILES", ""), bundles=bundles
    )
    write_output("expected-digests", lines)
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
    "check-tag": run_check_tag,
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

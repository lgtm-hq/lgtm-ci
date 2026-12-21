#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Check a caller's allowed-endpoints before an SBOM job applies it (#1960).

harden-runner's agent lower-cases DNS names, drops a trailing dot and honours
`*.` wildcards, so a string test such as endswith('sigstore.dev') misses
`rekor.sigstore.dev.:443` and `*.dev:443`. Without public Sigstore egress,
every entry must therefore be one exact `host:port` DNS name, never a
wildcard, URL, IP literal in any notation or anything else the agent could
widen, and no host may sit at or under sigstore.dev. Standard library only:
imported by sbom_release_mode.py, which runs as `python3 -I`.
"""

import re
import socket

from sbom_release_inputs import CheckError, fail, shown

# Entries are separated by spaces or newlines; any other whitespace or control
# character stays inside an entry and fails the exact-name check.
SEPARATORS = re.compile(r"[ \n]+")
LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
PORT = re.compile(r"[1-9][0-9]{0,4}")
# A last label in decimal, octal or hex: no top-level domain looks like this.
NUMERIC = re.compile(r"0x[0-9a-f]*|[0-9]+")
PUBLIC_SIGSTORE = "sigstore.dev"


def host_name(entry: str) -> str | None:
    """Return the normalized DNS name of an exact `host:port`, else None."""
    if not entry.isascii():
        return None
    host, colon, port = entry.rpartition(":")
    if not colon or not PORT.fullmatch(port) or int(port) > 65535:
        return None
    name = host.lower()
    name = name.removesuffix(".")
    labels = name.split(".")
    if len(labels) < 2 or not all(LABEL.fullmatch(label) for label in labels):
        return None
    # A numeric last label is no real top-level domain, and the system parser
    # reads legacy forms such as 0x7f.0x1, 0177.1 or 127.1 as IPv4 (#1960).
    if NUMERIC.fullmatch(labels[-1]) or is_ipv4(name):
        return None
    return name


def is_ipv4(name: str) -> bool:
    """Return whether the system IPv4 parser accepts a name in any notation."""
    try:
        socket.inet_aton(name)
    except OSError:
        return False
    return True


def is_public_sigstore(name: str) -> bool:
    """Return whether a normalized DNS name is sigstore.dev or under it."""
    return name == PUBLIC_SIGSTORE or name.endswith(f".{PUBLIC_SIGSTORE}")


def check_endpoints(raw: str, *, public: bool, label: str) -> None:
    """Refuse an allowlist entry a private job must not apply.

    Args:
        raw: The caller's allowed-endpoints input, unmodified.
        public: True when the job may reach public Sigstore (keyless modes,
            or a report-mode attestation from a confirmed public repository).
        label: What the job runs as, for the error message.

    Raises:
        CheckError: An entry is not an exact DNS `host:port`, or names public
            Sigstore, while the job runs without public Sigstore egress.
    """
    if public:
        return
    bad = False
    for entry in (item for item in SEPARATORS.split(raw) if item):
        name = host_name(entry)
        if name is None:
            fail(
                f"{label} applies allowed-endpoints only as exact DNS host:port"
                f" entries; '{shown(entry)}' is a wildcard, URL, IP literal or"
                " other ambiguous form",
            )
            bad = True
        elif is_public_sigstore(name):
            fail(
                f"{label} never contacts public Sigstore; remove '{shown(entry)}'"
                " from allowed-endpoints",
            )
            bad = True
    if bad:
        raise CheckError

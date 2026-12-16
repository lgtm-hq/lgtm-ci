# SPDX-License-Identifier: MIT
"""Make synthetic Fulcio extensions for mocked cosign tests. No signing key."""

import base64
import hashlib
import json
import sys
from pathlib import Path

PIN = "a" * 40
COMMIT = "b" * 40
SOURCE = "https://github.com/owner/repo"
IDENTITY = f"https://github.com/owner/tooling/.github/workflows/reusable-sbom.yml@{PIN}"
CLAIMS = {
    9: IDENTITY,
    10: PIN,
    12: SOURCE,
    13: COMMIT,
    21: f"{SOURCE}/actions/runs/123/attempts/1",
}


def der(tag: int, data: bytes) -> bytes:
    """Encode one fixture value."""
    length = len(data)
    encoded = bytes([length]) if length < 128 else b"\x82" + length.to_bytes(2, "big")
    return bytes([tag]) + encoded + data


def certificate(claims: dict[int, str]) -> bytes:
    """Create just the DER structure traversed after the mocked verification."""
    fields = b""
    for key, value in claims.items():
        oid = der(6, bytes.fromhex("2b0601040183bf3001") + bytes([key]))
        fields += der(48, oid + der(4, der(12, value.encode())))
    body = der(48, der(163, der(48, fields)))
    return der(48, body + der(48, b"") + der(3, b""))


def bundle(path: Path, *, claims: dict[int, str] | None = None) -> Path:
    """Write a synthetic bundle for the bytes at path and return its location."""
    raw = base64.b64encode(certificate(CLAIMS if claims is None else claims)).decode()
    digest = base64.b64encode(hashlib.sha256(path.read_bytes()).digest()).decode()
    data = {
        "mediaType": "application/vnd.dev.sigstore.bundle.v0.3+json",
        "verificationMaterial": {"certificate": {"rawBytes": raw}},
        "messageSignature": {
            "messageDigest": {"algorithm": "SHA2_256", "digest": digest},
        },
    }
    output = path.with_name(path.name + ".bundle")
    output.write_text(json.dumps(data))
    return output


if __name__ == "__main__":
    for argument in sys.argv[1:]:
        bundle(Path(argument))

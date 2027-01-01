#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Name the artifact with the report of a failed validation (#2241).

Usage: python3 -I validation_artifact.py

The name depends on COMMENT_MARKER alone: not on whether a comment is published, nor on
an answer of GitHub. The default marker keeps ``validation-report``. Any other one gets
a digest of all its characters, so no two markers of a run share an artifact. It is
written to the output ``name``. Standard library only.
"""

from __future__ import annotations

import hashlib
import os
import re
import sys
from pathlib import Path

ARTIFACT = "validation-report"


def artifact(marker: str) -> str:
    """Return the name for a marker, in letters an artifact may have."""
    if marker == ARTIFACT:
        return ARTIFACT
    plain = re.sub(r"[^A-Za-z0-9._-]+", "-", marker)[:60]
    digest = hashlib.sha256(marker.encode()).hexdigest()[:12]
    return f"{ARTIFACT}-{plain}-{digest}"


def main() -> int:
    """Write the output."""
    with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as file:
        file.write(f"name={artifact(os.environ.get('COMMENT_MARKER', ''))}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())

# SPDX-License-Identifier: MIT
"""Parse the newline-separated fields input without interpreting YAML values."""

import re


def parse(raw: str) -> list[tuple[str, str]]:
    """Keep ordered name/value pairs, including duplicates and empty values."""
    pairs = []
    for line in raw.split("\n"):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = re.split("[:=]", line.removeprefix("- "), maxsplit=1)
        if len(parts) != 2:
            raise ValueError("invalid fields line (expected KEY=VALUE or KEY: VALUE)")
        name, value = parts
        if not name.strip():
            raise ValueError("invalid fields line (empty key)")
        pairs.append((name.strip(), value.strip()))
    return pairs

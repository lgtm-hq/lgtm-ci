# SPDX-License-Identifier: MIT
"""Print one field of a package.json (#2221).

Usage: python3 -I package_json.py FIELD FILE

Exit status: 1 when the field is missing, or is no text on one line; 2 when the file
is no JSON object. Each has its reason on stderr, except for a missing field.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import NoReturn


def _no_json(word: str) -> NoReturn:
    """Refuse NaN and Infinity, which Python reads and npm does not."""
    raise ValueError(f"{word} is no JSON")


def main(field: str, name: str) -> int:
    """Print the field; npm also reads a file that starts with a byte order mark."""
    try:
        text = Path(name).read_text(encoding="utf-8-sig")
        document = json.loads(text, parse_constant=_no_json)
    except (OSError, RecursionError, ValueError) as exc:
        print(f"{name} is no valid JSON: {exc}", file=sys.stderr)
        return 2
    if not isinstance(document, dict):
        print(f"{name} is no JSON object", file=sys.stderr)
        return 2
    value = document.get(field, "")
    if not isinstance(value, str) or not value.isprintable():
        print(f"{field} in {name} is no text on one line", file=sys.stderr)
        return 1
    if value:
        print(value)
    return 0 if value else 1


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))

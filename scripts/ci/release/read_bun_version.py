#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Read the Bun version a hook-bun-version-file names, and require it exact.

``check-hook-version-file.sh`` runs this in the version-update-hook job of
reusable-release-version-pr.yml (#1753). It reads the file the way
``oven-sh/setup-bun`` at the pinned commit 0c5077e5 does
(``readVersionFromFile`` in ``src/utils.ts``), by file name:

- ``package.json``: ``packageManager.split("bun@")[1]``, else
  ``engines.bun``;
- ``.tool-versions``: the first ``^bun\\s*(.*?)$`` match, multi-line;
- ``.bun-version`` and ``.bumrc``: the whole content;

each trimmed with JavaScript's whitespace set (``JS_WHITESPACE``, which
``trim()`` and ``\\s`` use), and JSON without ``NaN`` or ``Infinity``, as
``JSON.parse`` reads it. One difference is left on purpose, and it only
refuses more: JavaScript's multi-line ``^`` and ``$`` also break at CR,
U+2028 and U+2029, Python's only at LF, so such a ``.tool-versions`` is
refused rather than read. The workflow then passes the result to setup-bun as
``bun-version``, so the action never reads the file itself and never falls
back to another file, a range or the latest release. Anything that is not
an exact ``X.Y.Z`` is refused: no value, a range, an alias such as
``latest``, a ``v`` prefix or a build suffix.

Usage:
    read_bun_version.py FILE

Prints the version on stdout and exits 0, or prints the reason on stderr and
exits 1.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

EXACT = re.compile(r"(0|[1-9][0-9]{0,5})\.(0|[1-9][0-9]{0,5})\.(0|[1-9][0-9]{0,5})")
# JavaScript's whitespace for trim() and \s: WhiteSpace and LineTerminator,
# U+FEFF included, U+0085 and U+001C-U+001F not (Python's differ both ways).
JS_WHITESPACE = (
    "\t\n\v\f\r \u00a0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006"
    "\u2007\u2008\u2009\u200a\u2028\u2029\u202f\u205f\u3000\ufeff"
)
TOOL_VERSIONS = re.compile(
    rf"^bun[{re.escape(JS_WHITESPACE)}]*(?P<version>.*?)$",
    re.MULTILINE,
)


class Refused(ValueError):
    """The file yields no exact Bun version."""


def _not_json(name: str) -> None:
    """Refuse NaN and Infinity, which JSON.parse refuses.

    Args:
        name: The constant Python's json module met.

    Raises:
        ValueError: Always.
    """
    raise ValueError(f"{name} is not JSON")


def _from_package_json(text: str) -> str | None:
    """Return what setup-bun reads from a package.json, or None.

    Args:
        text: The file content.

    Returns:
        ``packageManager.split("bun@")[1]``, else ``engines.bun``, else None.

    Raises:
        Refused: When the content is not JSON.
    """
    try:
        package = json.loads(text, parse_constant=_not_json)
    except ValueError as error:
        raise Refused(f"is not valid JSON ({error})") from error
    if not isinstance(package, dict):
        return None
    manager = package.get("packageManager")
    if isinstance(manager, str):
        parts = manager.split("bun@")
        if len(parts) > 1:
            return parts[1]
    elif manager is not None:
        # setup-bun's .split() throws on a non-string; it then reads nothing.
        return None
    engines = package.get("engines")
    bun = engines.get("bun") if isinstance(engines, dict) else None
    return bun if isinstance(bun, str) else None


def read_version(path: Path) -> str:
    """Return the exact version the file names.

    Args:
        path: The version file; its name selects the reader.

    Returns:
        The exact ``X.Y.Z`` version.

    Raises:
        Refused: When the file yields no exact version.
    """
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise Refused(f"cannot be read ({error})") from error
    value: str | None
    if path.name == "package.json":
        value = _from_package_json(text)
    elif path.name == ".tool-versions":
        match = TOOL_VERSIONS.search(text)
        value = match["version"] if match else None
    elif path.name in (".bun-version", ".bumrc"):
        value = text
    else:
        raise Refused("is not a file setup-bun reads a version from")
    value = (value or "").strip(JS_WHITESPACE)
    if not value:
        raise Refused("holds no Bun version")
    if not EXACT.fullmatch(value):
        raise Refused(f"names '{value}', which is not an exact version X.Y.Z")
    return value


def main(argv: list[str]) -> int:
    """Print the exact version of the file in ``argv[1]``.

    Args:
        argv: The command line.

    Returns:
        The exit status.
    """
    if len(argv) != 2:
        print("usage: read_bun_version.py FILE", file=sys.stderr)
        return 2
    try:
        print(read_version(Path(argv[1])))
    except Refused as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

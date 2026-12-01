#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Read the Bun version a version file names, and require it exact.

``scripts/ci/actions/check-bun-version-file.sh`` runs this for the
``hook-bun-version-file`` input of reusable-release-version-pr.yml (#1753)
and the ``bun-version-file`` input of the Node test facades (#1779);
``scripts/ci/actions/resolve-bun-version.sh`` runs it with ``--exact`` for
their ``bun-version`` input and the pinned default. It reads the file the
way ``oven-sh/setup-bun`` at the pinned commit 0c5077e5 does
(``readVersionFromFile`` in ``src/utils.ts``), by file name:

- ``package.json``: ``packageManager.split("bun@")[1]``, else
  ``engines.bun``;
- ``.tool-versions``: the first ``^bun\\s*(.*?)$`` match, multi-line;
- ``.bun-version`` and ``.bumrc``: the whole content;

each trimmed with JavaScript's whitespace set, and JSON read as
``JSON.parse`` reads it (both from ``js_json.py``). One difference is left
on purpose, and it only refuses more: JavaScript's multi-line ``^`` and
``$`` also break at CR, U+2028 and U+2029, Python's only at LF, so such a
``.tool-versions`` is refused rather than read. The workflow then passes
the result to setup-bun as ``bun-version``, so the action never reads the
file itself and never falls back to another file, a range or the latest
release. Anything that is not an exact ``X.Y.Z`` is refused: no value, a
range, an alias such as ``latest``, a ``v`` prefix or a build suffix such
as corepack's ``+sha512.`` hash.

Usage:
    read_bun_version.py FILE
    read_bun_version.py --exact VALUE

Prints the version on stdout and exits 0, or prints the reason on stderr and
exits 1.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

HERE = str(Path(__file__).resolve().parent)
if HERE not in sys.path:  # python3 -I leaves this directory off sys.path
    sys.path.insert(0, HERE)

# pylint: disable=wrong-import-position
from js_json import JS_WHITESPACE, parse  # noqa: E402

EXACT = re.compile(r"(0|[1-9][0-9]{0,5})\.(0|[1-9][0-9]{0,5})\.(0|[1-9][0-9]{0,5})")
TOOL_VERSIONS = re.compile(
    rf"^bun[{re.escape(JS_WHITESPACE)}]*(?P<version>.*?)$",
    re.MULTILINE,
)
USAGE = "usage: read_bun_version.py FILE | --exact VALUE"


class Refused(ValueError):
    """The file or value yields no exact Bun version."""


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
        package = parse(text)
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


def require_exact(value: str) -> str:
    """Return the value when it is an exact ``X.Y.Z`` version.

    Args:
        value: The version as given, untrimmed.

    Returns:
        The value unchanged.

    Raises:
        Refused: When the value is empty or not exactly ``X.Y.Z``.
    """
    if not value:
        raise Refused("holds no Bun version")
    if not EXACT.fullmatch(value):
        # Escaped, so a newline in the value cannot start a workflow command.
        shown = value.encode("unicode_escape").decode("ascii")
        raise Refused(f"names '{shown}', which is not an exact version X.Y.Z")
    return value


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
    return require_exact((value or "").strip(JS_WHITESPACE))


def main(argv: list[str]) -> int:
    """Print the exact version of ``FILE`` or of ``--exact VALUE``.

    Args:
        argv: The command line.

    Returns:
        The exit status.
    """
    arguments = argv[1:]
    try:
        if len(arguments) == 2 and arguments[0] == "--exact":
            print(require_exact(arguments[1]))
        elif len(arguments) == 1 and arguments[0] != "--exact":
            print(read_version(Path(arguments[0])))
        else:
            print(USAGE, file=sys.stderr)
            return 2
    except Refused as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

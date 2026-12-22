#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# For license details, see the repository root LICENSE file.
"""List the virtualenv options of a project's poetry.toml that lgtm-ci refuses (#1972).

Poetry merges the ``[virtualenvs.options]`` table of a project's
``poetry.toml`` into its configuration and passes every key to virtualenv as
a command-line flag (``--<key>`` or ``--<key>=<value>``) when it creates the
environment. A project could then choose virtualenv's app-data directory
(``app-data``, written to inside the checkout), the wheels it seeds from
(``extra-search-dir``), the interpreter it tries first (``try-first-with``)
or its creator, seeder and discovery plugins. ``scripts/ci/lib/python/pm.sh``
therefore accepts only the options Poetry documents: ``always-copy``,
``no-pip`` and ``system-site-packages`` (the last is forced off by the
environment anyway).

Usage: ``python -I poetry_options.py POETRY_TOML``. It prints the refused
keys, sorted and one per line, and exits 0; nothing printed means the file
is acceptable. A ``virtualenvs`` or ``virtualenvs.options`` value that is not
a table is refused as ``virtualenvs`` or ``virtualenvs.options``. A file
that cannot be read or parsed exits 1 with the reason on stderr.

Runs on the interpreter of lgtm-ci's Poetry install (Python 3.11 or newer,
for ``tomllib``): standard library only.
"""

from __future__ import annotations

import sys
import tomllib
from pathlib import Path

ALLOWED = frozenset({"always-copy", "no-pip", "system-site-packages"})


def refused_options(document: dict[str, object]) -> list[str]:
    """Return the virtualenv option keys of a parsed poetry.toml lgtm-ci refuses.

    Args:
        document: The parsed poetry.toml.

    Returns:
        The refused keys, sorted; empty when every key is allowed.
    """
    virtualenvs = document.get("virtualenvs", {})
    if not isinstance(virtualenvs, dict):
        return ["virtualenvs"]
    options = virtualenvs.get("options", {})
    if not isinstance(options, dict):
        return ["virtualenvs.options"]
    return sorted(str(key) for key in options if key not in ALLOWED)


def main(argv: list[str]) -> int:
    """Print the refused virtualenv options of the poetry.toml named in ARGV.

    Args:
        argv: The command-line arguments after the script name.

    Returns:
        0 when the file was read, 1 when it cannot be read or parsed, 2 on
        wrong usage.
    """
    if len(argv) != 1:
        print("usage: poetry_options.py POETRY_TOML", file=sys.stderr)
        return 2
    try:
        document = tomllib.loads(Path(argv[0]).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
        print(f"{argv[0]}: {error}", file=sys.stderr)
        return 1
    for key in refused_options(document):
        print(key)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

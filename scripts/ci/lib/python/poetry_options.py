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
environment anyway), each set to ``true`` or ``false``. Any other key,
the empty key included, and any other value (a table, a string, a number)
is refused.

Usage: ``python -I poetry_options.py POETRY_TOML``. An acceptable file
prints nothing and exits 0. Otherwise it prints the refused keys, sorted
and one per line, each as a Python ``repr`` (so an empty key or a control
character stays visible and no key spans two lines), an allowed key with a
non-boolean value followed by `` (not true or false)``, and exits 3. A
``virtualenvs`` or ``virtualenvs.options`` value that is not a table is
refused as ``'virtualenvs'`` or ``'virtualenvs.options'``. A file that cannot
be read or parsed exits 1 with the reason on stderr; wrong usage exits 2.

Runs on the interpreter of lgtm-ci's Poetry install (Python 3.11 or newer,
for ``tomllib``): standard library only.
"""

from __future__ import annotations

import sys
import tomllib
from pathlib import Path

ALLOWED = frozenset({"always-copy", "no-pip", "system-site-packages"})
REFUSED = 3


def refused_options(document: dict[str, object]) -> list[str]:
    """Return the virtualenv option keys of a parsed poetry.toml lgtm-ci refuses.

    Args:
        document: The parsed poetry.toml.

    Returns:
        The refused entries, sorted by key and each a ``repr`` of the key,
        with `` (not true or false)`` after an allowed key whose value is
        not a boolean; empty when every key is allowed and boolean.
    """
    virtualenvs = document.get("virtualenvs", {})
    if not isinstance(virtualenvs, dict):
        return [repr("virtualenvs")]
    options = virtualenvs.get("options", {})
    if not isinstance(options, dict):
        return [repr("virtualenvs.options")]
    refused = []
    for key in sorted(options):
        if key not in ALLOWED:
            refused.append(repr(key))
        elif not isinstance(options[key], bool):
            refused.append(f"{key!r} (not true or false)")
    return refused


def main(argv: list[str]) -> int:
    """Print the refused virtualenv options of the poetry.toml named in ARGV.

    Args:
        argv: The command-line arguments after the script name.

    Returns:
        0 when the file is acceptable, 3 when it sets a refused option, 1
        when it cannot be read or parsed, 2 on wrong usage.
    """
    if len(argv) != 1:
        print("usage: poetry_options.py POETRY_TOML", file=sys.stderr)
        return 2
    try:
        document = tomllib.loads(Path(argv[0]).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
        print(f"{argv[0]}: {error}", file=sys.stderr)
        return 1
    refused = refused_options(document)
    for entry in refused:
        print(entry)
    return REFUSED if refused else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

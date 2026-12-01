#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Read text the way the JavaScript of the pinned setup actions reads it.

``read_bun_version.py`` (setup-bun's ``readVersionFromFile``) and
``setup_node_npm_cache.py`` (setup-node's ``getNameFromPackageManagerField``)
both mirror a JavaScript action. Two pieces of JavaScript behaviour they
share live here so neither copies them:

- ``JS_WHITESPACE``: the characters ``trim()`` and ``\\s`` match
  (WhiteSpace and LineTerminator, U+FEFF included, U+0085 and
  U+001C-U+001F not; Python's ``str.strip()`` and ``\\s`` differ both ways);
- ``parse``: ``JSON.parse``, which refuses ``NaN`` and ``Infinity`` where
  Python's ``json`` module accepts them.
"""

from __future__ import annotations

import json

JS_WHITESPACE = (
    "\t\n\v\f\r \u00a0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006"
    + "\u2007\u2008\u2009\u200a\u2028\u2029\u202f\u205f\u3000\ufeff"
)


def _not_json(name: str) -> None:
    """Refuse NaN and Infinity, which JSON.parse refuses.

    Args:
        name: The constant Python's json module met.

    Raises:
        ValueError: Always.
    """
    raise ValueError(f"{name} is not JSON")


def parse(text: str) -> object:
    """Parse text as ``JSON.parse`` does.

    Args:
        text: The JSON text.

    Returns:
        The parsed value.

    Raises:
        ValueError: When ``JSON.parse`` would throw.
    """
    return json.loads(text, parse_constant=_not_json)

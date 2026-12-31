# SPDX-License-Identifier: MIT
"""How a list of a report names one test: by its place and a name (#2123)."""

from __future__ import annotations

from .markup import unchanged
from .tested import Entry as Named
from .tested import Test

NAME_LIMIT = 200


def place_of(test: Named) -> str:
    """Return file and line, as an editor opens them."""
    if not test.file:
        return ""
    return f"{test.file}:{test.line}" if test.line else test.file


def short_name(test: Named) -> str:
    """Return the name a table shows instead of the id: a short one beside a place."""
    name = (test.name if isinstance(test, Test) and place_of(test) else None) or ""
    return name if len(name) <= NAME_LIMIT and unchanged(name) else ""

# SPDX-License-Identifier: MIT
"""Order versions by PEP 440. Pure, standard library only, no I/O (#1965).

The one PEP 440 ordering in lgtm-ci: the OSV advisory reader and the
tool-pin release gate both import it. It must stay free of ties to scripts
that write anything, because read-only callers depend on it.
"""

from __future__ import annotations

import re
from typing import NamedTuple

# PEP 440, the public part (a local "+..." label is ignored).
PEP440 = re.compile(
    r"v?(?:(\d+)!)?(\d+(?:\.\d+)*)"
    r"(?:[-_.]?(a|alpha|b|beta|c|rc|pre|preview)[-_.]?(\d*))?"
    r"(?:-(\d+)|[-_.]?(?:post|rev|r)[-_.]?(\d*))?"
    r"(?:[-_.]?dev[-_.]?(\d*))?(?:\+[a-z0-9]+(?:[-_.][a-z0-9]+)*)?",
    re.IGNORECASE,
)
PRE_RANK = {
    "a": 0,
    "alpha": 0,
    "b": 1,
    "beta": 1,
    "c": 2,
    "rc": 2,
    "pre": 2,
    "preview": 2,
}

# A large number standing for "none" in a release-ordering slot.
NONE = 10**18


class Key(NamedTuple):
    """A comparable form of one version."""

    parts: tuple[object, ...]


def pep440_key(version: str) -> Key | None:
    """Return the PEP 440 ordering key of ``version``, or None if unreadable."""
    match = PEP440.fullmatch(version.strip())
    if not match:
        return None
    epoch, release, pre_l, pre_n, post_a, post_b, dev = match.groups()
    numbers = [int(n) for n in release.split(".")]
    while len(numbers) > 1 and numbers[-1] == 0:
        numbers.pop()
    # dev of a final release sorts before its pre-releases; no pre sorts after.
    if pre_l is not None:
        pre = (PRE_RANK[pre_l.lower()], int(pre_n or 0))
    elif dev is not None and post_a is None and post_b is None:
        pre = (-1, 0)
    else:
        pre = (NONE, 0)
    post_text = post_a if post_a is not None else post_b
    post = -1 if post_text is None else int(post_text or 0)
    dev_n = NONE if dev is None else int(dev or 0)
    return Key((int(epoch or 0), tuple(numbers), pre, post, dev_n))

# SPDX-License-Identifier: MIT
"""Compare package versions the way their ecosystem does, or not at all.

Used by ``osv_advisory.py`` to decide whether a locked version is at or
above a fix (#1940), and by ``release/tool_pin_rules.py`` (``pep440_key``) to
refuse tool-pin downgrades (#1946): the one PEP 440 ordering in lgtm-ci.
Deliberately narrow: SemVer 2.0.0 for npm, crates.io, Go, Packagist, Pub, Hex
and NuGet, PEP 440 for PyPI. Any
other ecosystem, or a version its rules cannot read, gives None, and the
caller then makes no claim about the range. Standard library only.
"""

from __future__ import annotations

import re
from typing import NamedTuple

_SEMVER_ECOSYSTEMS = {"npm", "crates.io", "go", "packagist", "pub", "hex", "nuget"}
_SEMVER = re.compile(
    r"v?(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
    r"(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?(?:\+[0-9A-Za-z.-]+)?",
)
# PEP 440, the public part (a local "+..." label is ignored).
_PEP440 = re.compile(
    r"v?(?:(\d+)!)?(\d+(?:\.\d+)*)"
    r"(?:[-_.]?(a|alpha|b|beta|c|rc|pre|preview)[-_.]?(\d*))?"
    r"(?:-(\d+)|[-_.]?(?:post|rev|r)[-_.]?(\d*))?"
    r"(?:[-_.]?dev[-_.]?(\d*))?(?:\+[a-z0-9]+(?:[-_.][a-z0-9]+)*)?",
    re.IGNORECASE,
)
_PRE_RANK = {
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
_NONE = 10**18


class _Key(NamedTuple):
    """A comparable form of one version."""

    parts: tuple[object, ...]


def _semver_key(version: str) -> _Key | None:
    """Return the SemVer 2.0.0 precedence key of ``version``."""
    match = _SEMVER.fullmatch(version.strip())
    if not match:
        return None
    core = tuple(int(match.group(i)) for i in (1, 2, 3))
    pre = match.group(4)
    if pre is None:
        return _Key((core, 1, ()))
    ids = tuple(
        (0, int(part), "") if part.isdigit() else (1, 0, part)
        for part in pre.split(".")
    )
    return _Key((core, 0, ids))


def pep440_key(version: str) -> _Key | None:
    """Return the PEP 440 ordering key of ``version``."""
    match = _PEP440.fullmatch(version.strip())
    if not match:
        return None
    epoch, release, pre_l, pre_n, post_a, post_b, dev = match.groups()
    numbers = [int(n) for n in release.split(".")]
    while len(numbers) > 1 and numbers[-1] == 0:
        numbers.pop()
    # dev of a final release sorts before its pre-releases; no pre sorts after.
    if pre_l is not None:
        pre = (_PRE_RANK[pre_l.lower()], int(pre_n or 0))
    elif dev is not None and post_a is None and post_b is None:
        pre = (-1, 0)
    else:
        pre = (_NONE, 0)
    post_text = post_a if post_a is not None else post_b
    post = -1 if post_text is None else int(post_text or 0)
    dev_n = _NONE if dev is None else int(dev or 0)
    return _Key((int(epoch or 0), tuple(numbers), pre, post, dev_n))


def version_key(ecosystem: str, version: str) -> _Key | None:
    """Return a sort key for ``version`` in ``ecosystem``, or None if unknown."""
    eco = ecosystem.split(":", 1)[0].casefold()
    if eco == "pypi":
        return pep440_key(version)
    if eco in _SEMVER_ECOSYSTEMS:
        return _semver_key(version)
    return None


def at_least(ecosystem: str, version: str, bound: str) -> bool | None:
    """Return ``version >= bound``, or None when they cannot be compared.

    An OSV ``introduced`` of ``"0"`` is below every version.
    """
    if bound == "0":
        return True
    left, right = version_key(ecosystem, version), version_key(ecosystem, bound)
    if left is None or right is None:
        return None
    return left >= right

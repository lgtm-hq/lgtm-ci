# SPDX-License-Identifier: MIT
"""Compare package versions the way their ecosystem does, or not at all.

Used by ``osv_advisory.py`` to decide whether a locked version is at or
above a fix (#1940). PEP 440 ordering comes from the shared version_order
module (#1965). Deliberately narrow: SemVer 2.0.0 for npm, crates.io, Go,
Packagist, Pub, Hex and NuGet, PEP 440 for PyPI. Any other ecosystem, or a
version its rules cannot read, gives None, and the caller then makes no claim
about the range. Standard library only.
"""

from __future__ import annotations

import re
from pathlib import Path

try:
    import version_order
except ImportError:  # python3 -I leaves this lib/ directory off sys.path
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import version_order

# A comparable key: version_order.Key, a NamedTuple over one parts tuple.
VersionKey = tuple[tuple[object, ...]]

_SEMVER_ECOSYSTEMS = {"npm", "crates.io", "go", "packagist", "pub", "hex", "nuget"}
_SEMVER = re.compile(
    r"v?(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
    r"(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?(?:\+[0-9A-Za-z.-]+)?",
)


def _semver_key(version: str) -> VersionKey | None:
    """Return the SemVer 2.0.0 precedence key of ``version``."""
    match = _SEMVER.fullmatch(version.strip())
    if not match:
        return None
    core = tuple(int(match.group(i)) for i in (1, 2, 3))
    pre = match.group(4)
    if pre is None:
        final: VersionKey = version_order.Key((core, 1, ()))
        return final
    ids = tuple(
        (0, int(part), "") if part.isdigit() else (1, 0, part)
        for part in pre.split(".")
    )
    pre_key: VersionKey = version_order.Key((core, 0, ids))
    return pre_key


def version_key(ecosystem: str, version: str) -> VersionKey | None:
    """Return a sort key for ``version`` in ``ecosystem``, or None if unknown."""
    eco = ecosystem.split(":", 1)[0].casefold()
    if eco == "pypi":
        key: VersionKey | None = version_order.pep440_key(version)
        return key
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

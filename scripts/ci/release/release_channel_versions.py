# SPDX-License-Identifier: MIT
"""Compare versions as the release channels spell them (#1937)."""

from __future__ import annotations

import importlib
import re
import sys
from pathlib import Path
from typing import Any

LIB = Path(__file__).resolve().parents[1] / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))

version_order = importlib.import_module("version_order")

_CORE = re.compile(r"[vV]?(\d+(?:\.\d+)*)")
#: Orders a SemVer label PEP 440 does not know after rc, before the release.
_OTHER_LABEL = (3, 0)


def version_key(version: str) -> tuple[Any, str]:
    """Return a key that orders versions and equates their spellings.

    ``1.2.3rc1`` (PyPI) and ``1.2.3-rc.1`` (npm) give the same key. A SemVer
    label unknown to PEP 440 sorts after ``rc`` and before the release.
    """
    key = version_order.pep440_key(version)
    if key is not None:
        return key.parts, ""
    match = _CORE.match(version)
    if match is None:
        return (-1,), version
    epoch, numbers, _pre, post, dev = version_order.pep440_key(match[1]).parts
    return (epoch, numbers, _OTHER_LABEL, post, dev), version[match.end() :]


def same_version(left: str, right: str) -> bool:
    """Return whether two spellings name one version."""
    return version_key(left) == version_key(right)


def is_prerelease(version: str) -> bool:
    """Return whether ``version`` is a prerelease or development version."""
    key = version_order.pep440_key(version)
    if key is None:
        return True
    _epoch, _numbers, pre, _post, dev = key.parts
    return bool(pre[0] != version_order.NONE or dev != version_order.NONE)

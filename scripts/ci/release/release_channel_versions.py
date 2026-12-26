# SPDX-License-Identifier: MIT
"""Validate and compare versions as the release channels spell them (#1937)."""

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

_ALPHABET = re.compile(r"[0-9A-Za-z][0-9A-Za-z.!+_-]{0,127}")
_NUMBER = r"(?:0|[1-9][0-9]*)"
_LABEL = rf"(?:{_NUMBER}|[0-9]*[A-Za-z-][0-9A-Za-z-]*)"
_SEMVER = re.compile(
    rf"[vV]?(?P<core>{_NUMBER}\.{_NUMBER}\.{_NUMBER})"
    rf"(?:-(?P<pre>{_LABEL}(?:\.{_LABEL})*))?"
    r"(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?",
)
#: Orders a SemVer label PEP 440 does not know after rc, before the release.
_OTHER_LABEL = (3, 0)
#: Orders a numeric SemVer label before alpha.
_NUMERIC_LABEL = (-1, 1)


def valid_version(version: str) -> bool:
    """Return whether ``version`` is a SemVer or PEP 440 version."""
    return _ALPHABET.fullmatch(version) is not None and (
        _SEMVER.fullmatch(version) is not None
        or version_order.pep440_key(version) is not None
    )


def without_v(version: str) -> str:
    """Return ``version`` without its one leading ``v``, if it has one."""
    return version[1:] if version[:1] in ("v", "V") else version


def _label_key(label: str) -> tuple[tuple[int, int, str], ...]:
    """Return the SemVer precedence of a dotted prerelease label."""
    return tuple(
        (0, int(part), "") if part.isdigit() else (1, 0, part)
        for part in label.split(".")
    )


def version_key(version: str) -> tuple[Any, Any]:
    """Return a key that orders versions and equates their spellings.

    ``1.2.3rc1`` (PyPI) and ``1.2.3-rc.1`` (npm) give the same key. A SemVer
    label unknown to PEP 440 sorts after ``rc`` and before the release, a
    numeric one (``1.2.3-1``) before ``alpha``. Text that is no version sorts
    first.
    """
    if not valid_version(version):
        return (-1,), version
    semver = _SEMVER.fullmatch(version)
    label = semver["pre"] if semver else None
    # PEP 440 reads 1.2.3-1 as a post-release; PyPI itself shows 1.2.3.post1.
    numeric = label is not None and label.split(".")[0].isdigit()
    # Build metadata orders nothing, and PEP 440 cannot read all of SemVer's.
    public = version.partition("+")[0] if semver else version
    key = version_order.pep440_key(public)
    if semver is None or label is None or (key is not None and not numeric):
        return key.parts, ()
    epoch, numbers, _pre, post, dev = version_order.pep440_key(semver["core"]).parts
    rank = _NUMERIC_LABEL if numeric else _OTHER_LABEL
    return (epoch, numbers, rank, post, dev), _label_key(label)


def same_version(left: str, right: str) -> bool:
    """Return whether two spellings name one version."""
    return version_key(left) == version_key(right)


def is_prerelease(version: str) -> bool:
    """Return whether ``version`` is a prerelease or development version.

    Args:
        version: A SemVer or PEP 440 version.

    Returns:
        Whether it precedes a final release.

    Raises:
        ValueError: When ``version`` is neither; guessing would skip channels.
    """
    if not valid_version(version):
        raise ValueError("not a SemVer or PEP 440 version")
    _epoch, _numbers, pre, _post, dev = version_key(version)[0]
    return bool(pre[0] != version_order.NONE or dev != version_order.NONE)

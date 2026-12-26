# SPDX-License-Identifier: MIT
"""Read the versions a Homebrew formula installs (#1937).

A formula may install another file per platform, each with its own ``url``. All
of them count: a tap that updated one platform only is still behind.
"""

from __future__ import annotations

import re
from collections.abc import Iterator

#: Blocks whose urls and versions are not the formula's own.
_ASIDE = re.compile(
    r"(\s*)(?:resource|head|livecheck|patch)\b.*\bdo\s*(?:\|[^|]*\|\s*)?(?:#.*)?$",
)
_URL = re.compile(r"\s*url(?:\s+(?!=)|\()")
_VERSION = re.compile(r'\s*version\s+"([^"]+)"')
_SDIST = re.compile(
    r'\s*url\s+"https://files\.pythonhosted\.org/packages/[0-9a-f/]+/'
    r'([A-Za-z0-9._-]+)-(\d[^-/"]*)\.tar\.gz"',
)


def pypi_name(name: str) -> str:
    """Return the normalised project name, which PyPI serves without redirect."""
    return re.sub(r"[-_.]+", "-", name).lower()


def _own_lines(body: str) -> Iterator[str]:
    """Yield the lines outside ``resource``, ``head`` and similar blocks.

    A block ends at the ``end`` in its own column, the layout ``brew style``
    enforces.

    Raises:
        ValueError: When another line comes first there, so that no url is
            hidden by a block that seems to go on.
    """
    column: int | None = None
    for line in body.splitlines():
        if column is None:
            if aside := _ASIDE.match(line):
                column = len(aside[1])
            else:
                yield line
        elif line.strip() and len(line) - len(line.lstrip()) <= column:
            if not re.fullmatch(rf"\s{{{column}}}end\s*(?:#.*)?", line):
                raise ValueError("a block is not closed in its own column")
            column = None
    if column is not None:
        raise ValueError("a block is not closed")


def formula_versions(
    body: str,
    source_repository: str,
    pypi_packages: tuple[str, ...] = (),
) -> tuple[str, ...]:
    """Read every version a Homebrew formula installs, one per platform.

    Each ``url`` outside a ``resource`` or similar block counts, in whatever
    ``on_arm``, ``on_intel`` or ``if`` branch it stands. A release-asset url of
    ``source_repository`` shows its tag and an sdist of one of
    ``pypi_packages`` its version. For any other url the ``version`` lines
    count, which ``brew audit --strict`` rejects beside a url that shows one.

    Args:
        body: The formula source.
        source_repository: Repository whose release the formula installs.
        pypi_packages: PyPI projects the same release publishes.

    Returns:
        The distinct versions, or nothing when any url's version is unknown.
    """
    # Only owner/name compares case-insensitively, as on GitHub. A tag with
    # an interpolated #{version} is left to the version lines.
    release = re.compile(
        rf'\s*url\s+"https://github\.com/(?i:{re.escape(source_repository)})/'
        r'releases/download/v?([^/"#]+)/[^"]+"',
    )
    own = {pypi_name(name) for name in pypi_packages}
    shown: list[str] = []
    stated: list[str] = []
    unknown = False
    try:
        for line in _own_lines(body):
            if match := release.match(line):
                shown.append(match[1])
            elif (match := _SDIST.match(line)) and pypi_name(match[1]) in own:
                shown.append(match[2])
            elif match := _VERSION.match(line):
                stated.append(match[1])
            elif _URL.match(line):
                unknown = True
    except ValueError:
        return ()
    if unknown and not stated:
        return ()
    if unknown or not shown:
        shown += stated
    return tuple(dict.fromkeys(shown))

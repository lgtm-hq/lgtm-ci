# SPDX-License-Identifier: MIT
"""Read the versions a Homebrew formula installs (#1937).

A formula may install another file per platform, each with its own ``url``. All
of them count: a tap that updated one platform only is still behind. So a
``version`` line speaks only for the urls in its own block and the blocks inside
it, never for those of a sibling platform.
"""

from __future__ import annotations

import re
from collections.abc import Iterator

#: Blocks whose urls and versions are not the formula's own.
_ASIDE = re.compile(r"(?:resource|head|livecheck|patch)\b")
#: Heredocs, strings and comments, none of which open or close a block.
_QUOTED = re.compile(
    r"""<<[~-]?(["']?)([A-Za-z_]\w*)\1|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|#.*""",
)
_DO = re.compile(r"\bdo(?:\s*\|[^|]*\|)?$")
_KEYWORD = re.compile(
    r"(?:^|=\s*)(?:if|unless|case|begin|while|until)\b|^(?:def|class|module|for)\b",
)
_BRANCH = re.compile(r"(?:else|elsif|when|in|rescue|ensure)\b")
_CLOSE = re.compile(r"\bend\b")
#: ``on_arm``, ``on_macos`` and the like, but not ``on_arch_conditional``.
_PLATFORM = re.compile(r"on_(?!\w+_conditional\b)\w+")
_URL = re.compile(r"\s*url(?:\s+(?!=)|\()")
#: A conditional line (``version "1" if ...``) does not speak for its block.
_VERSION = re.compile(r'\s*version\s+"([^"]+)"\s*(?:#.*)?$')
_SDIST = re.compile(
    r'\s*url\s+"https://files\.pythonhosted\.org/packages/[0-9a-f/]+/'
    r'([A-Za-z0-9._-]+)-(\d[^-/"]*)\.tar\.gz"',
)


def pypi_name(name: str) -> str:
    """Return the normalised project name, which PyPI serves without redirect."""
    return re.sub(r"[-_.]+", "-", name).lower()


def _code_lines(body: str) -> Iterator[tuple[int, str, str]]:
    """Yield each line of code, also without its strings and comment.

    Heredoc text and whatever follows ``__END__`` are data, not code.

    Raises:
        ValueError: When a heredoc is not closed.
    """
    heredocs: list[str] = []
    for number, line in enumerate(body.splitlines()):
        if heredocs:
            if line.strip() == heredocs[0]:
                heredocs.pop(0)
            continue
        if line == "__END__":
            break
        heredocs += [match[2] for match in _QUOTED.finditer(line) if match[2]]
        bare = _QUOTED.sub(lambda m: "" if m[0].startswith("#") else '""', line)
        if bare.strip():
            yield number, line, bare.strip()
    if heredocs:
        raise ValueError("a heredoc is not closed")


def _scoped_lines(body: str) -> Iterator[tuple[tuple[int, ...], str]]:
    """Yield the formula's own lines with the blocks around each, outermost first.

    A block runs from its ``do``, ``if``, ``def`` or similar to its ``end``,
    and each side of an ``else`` is a block of its own. Lines in ``resource``,
    ``head`` and similar blocks are not the formula's own. Indentation never
    decides a scope; it only has to agree with the keywords, as ``brew style``
    enforces.

    Raises:
        ValueError: When the nesting is unbalanced or the indentation says
            otherwise, a platform block is not a plain ``do`` block, or a line
            holds a ``;`` or anything beside an ``end``.
    """
    #: One (column, line number, set aside) for each open block.
    blocks: list[tuple[int, int, bool]] = []
    for number, line, code in _code_lines(body):
        # A second statement on a line would not be read, so none is allowed.
        if code != "end" and (";" in code or _CLOSE.search(code)):
            raise ValueError("a line holds more than one statement")
        column = len(line) - len(line.lstrip())
        opened = blocks[-1][0] if blocks else -1
        aside = bool(blocks) and blocks[-1][2]
        closes = _CLOSE.match(code)
        if closes or _BRANCH.match(code):
            if column != opened:
                raise ValueError("a block keyword is not in its opener's column")
            _column, _number, aside = blocks.pop()
            if not closes:
                blocks.append((column, number, aside))
                continue
            aside = bool(blocks) and blocks[-1][2]
        elif column <= opened:
            raise ValueError("a line is not indented inside its block")
        do_block = _DO.search(code)
        if _PLATFORM.match(code) and not do_block:
            raise ValueError("a platform block cannot be read")
        opens = do_block or (not closes and _KEYWORD.search(code))
        if opens:
            aside = aside or bool(_ASIDE.match(code))
        if not closes and not aside:
            yield tuple(block[1] for block in blocks), line
        if opens:
            blocks.append((column, number, aside))
    if blocks:
        raise ValueError("a block is not closed")


def _stated_for(
    scope: tuple[int, ...],
    stated: dict[tuple[int, ...], list[str]],
) -> list[str]:
    """Return the ``version`` lines of the nearest block around ``scope``."""
    for depth in range(len(scope), -1, -1):
        if versions := stated.get(scope[:depth]):
            return versions
    return []


def formula_versions(
    body: str,
    source_repository: str,
    pypi_packages: tuple[str, ...] = (),
) -> tuple[str, ...]:
    """Read every version a Homebrew formula installs, one per platform.

    Each ``url`` outside a ``resource`` or similar block counts, in whatever
    ``on_arm``, ``on_intel`` or ``if`` branch it stands. A release-asset url of
    ``source_repository`` shows its tag and an sdist of one of
    ``pypi_packages`` its version. For any other url the ``version`` lines of
    its own block count, or else of the nearest block around it.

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
        # One leading v is the tag prefix; a second one stays and is rejected.
        r'releases/download/(?:v(?![vV]))?([^/"#]+)/[^"]+"',
    )
    own = {pypi_name(name) for name in pypi_packages}
    shown: list[str] = []
    stated: dict[tuple[int, ...], list[str]] = {}
    unknown: list[tuple[int, ...]] = []
    try:
        for scope, line in _scoped_lines(body):
            if match := release.match(line):
                shown.append(match[1])
            elif (match := _SDIST.match(line)) and pypi_name(match[1]) in own:
                shown.append(match[2])
            elif match := _VERSION.match(line):
                stated.setdefault(scope, []).append(match[1])
            elif _URL.match(line):
                unknown.append(scope)
    except ValueError:
        return ()
    for scope in unknown:
        if not (versions := _stated_for(scope, stated)):
            return ()
        shown += versions
    if not shown:
        shown = [version for versions in stated.values() for version in versions]
    return tuple(dict.fromkeys(shown))

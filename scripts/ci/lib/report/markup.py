# SPDX-License-Identifier: MIT
"""The Markdown pieces every report is made of (#2123).

Text of a run is untrusted. It becomes ``Safe`` only in the functions here, which
pass it through ``comment_sanitize``; the pieces take nothing else, and mypy
checks that. ``Safe(...)`` elsewhere holds only words of the report itself.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping, Sequence
from typing import NewType
from urllib.parse import urlsplit

import comment_sanitize

Safe = NewType("Safe", str)
NOTHING = Safe("")
SQUARES = 10
LEFT, RIGHT, CENTRE = ":--", "--:", ":-:"
_SHORTCODE = re.compile(r":[a-z0-9_+-]+:")
_KEYCAP = "\u20e3"


def text(value: str, limit: int = comment_sanitize.MAX_TEXT_CHARS) -> Safe:
    """Return text for a line or a table cell."""
    return Safe(comment_sanitize.cell(value, max_chars=limit))


def summary_text(value: str, limit: int = comment_sanitize.MAX_TEXT_CHARS) -> Safe:
    """Return text for a ``<summary>``, where GitHub reads no Markdown."""
    return Safe(comment_sanitize.html(value, max_chars=limit))


def code(value: str) -> Safe:
    """Return text as code, for a line of its own; it can be copied as it is."""
    return Safe(comment_sanitize.code(value))


def cell_code(value: str) -> Safe:
    """Return text as code for a table cell; it can be copied as it is."""
    return Safe(comment_sanitize.cell_code(value))


def block(value: str) -> Safe:
    """Return text as a block of code."""
    return Safe(comment_sanitize.fence(value, info="text"))


def bold(value: Safe) -> Safe:
    """Return bold text."""
    return Safe(f"**{value}**")


def joined(parts: Sequence[Safe], between: str = " · ") -> Safe:
    """Join the parts that are there."""
    return Safe(between.join(part for part in parts if part))


def link(label: Safe, url: str | None, server: str | None = None) -> Safe:
    """Return a link, or nothing when there is no address that is safe to link.

    A link to an issue, a pull request or a commit would leave a mention there,
    so an address from a record never links to one.
    """
    safe = comment_sanitize.url(url) if url else None
    if safe is None:
        return NOTHING
    hosts = {"github.com", urlsplit(server or "").hostname}
    marked = comment_sanitize.break_references(safe) != safe
    if marked and comment_sanitize.host(safe) in hosts:
        return NOTHING
    return Safe(comment_sanitize.labelled_link(safe, label))


def commit_link(commit: str, url: str | None) -> Safe:
    """Return a commit with its link, when the repository is known."""
    short = code(commit[:7])
    safe = comment_sanitize.url(url) if url else None
    return Safe(comment_sanitize.labelled_link(safe, short)) if safe else short


def with_icon(label: str, icon: str) -> str:
    """Put an icon before a label that does not start with one already."""
    first = label[:1]
    has = (
        bool(first)
        and unicodedata.category(first) == "So"
        or _KEYCAP in label[1:3]
        or _SHORTCODE.match(label)
    )
    return label if has else f"{icon} {label}"


def tables(
    columns: Mapping[str, tuple[str, str]], rows: Sequence[Mapping[str, Safe]]
) -> Safe:
    """Return rows as a table without an empty cell.

    A column that no row fills disappears. Rows that fill different columns
    stand in tables of their own.

    Args:
        columns: Heading and alignment of each column, in order.
        rows: The cells of each row; a cell that is absent or "" is empty.

    Returns:
        The tables, or nothing when there is no row.
    """
    shapes: dict[tuple[str, ...], list[Mapping[str, Safe]]] = {}
    for row in rows:
        shapes.setdefault(tuple(key for key in columns if row.get(key)), []).append(row)
    return Safe(
        "\n\n".join(
            "\n".join(
                [
                    _line([columns[key][0] for key in shape]),
                    _line([columns[key][1] for key in shape]),
                    *(_line([row[key] for key in shape]) for row in members),
                ]
            )
            for shape, members in shapes.items()
            if shape
        )
    )


def _line(cells: Sequence[str]) -> str:
    """Return one line of a table; only a heading can be empty."""
    return "|" + "".join(f" {cell} |" if cell else " |" for cell in cells)


def fold(summary: Safe, body: Safe, *, shown: bool = False) -> Safe:
    """Return a part that can be folded, or nothing when it is empty."""
    opening = "<details open>" if shown else "<details>"
    start = f"{opening}\n<summary>{summary}</summary>"
    return Safe(f"{start}\n\n{body}\n\n</details>") if body else NOTHING


def section(heading: str, body: Safe) -> Safe:
    """Return a part under its heading, or nothing when it is empty."""
    return Safe(f"### {heading}\n\n{body}") if body else NOTHING


def rest(shown: int, number: int, noun: str, more: Safe = NOTHING) -> Safe:
    """Say how many entries a list leaves out, and where the rest is."""
    left = number - shown
    if left <= 0:
        return NOTHING
    word = noun if left == 1 else f"{noun}s"
    said = (
        f"**and {left} more {word}**" if shown else f"**{left} {word}** not listed here"
    )
    return joined([Safe(said), more])


def squares(full: int, square: str) -> Safe:
    """Return a bar of ten squares."""
    return Safe(square * full + "⬜" * (SQUARES - full))

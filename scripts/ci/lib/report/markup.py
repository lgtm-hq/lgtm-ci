# SPDX-License-Identifier: MIT
"""The Markdown pieces every report is made of (#2123).

A text is cleaned once for a report, however often it is laid out again; ``forget``
empties that memory.

Text of a run is untrusted. It becomes ``Safe`` only in the functions here, which
pass it through ``comment_sanitize``; the pieces take nothing else, and mypy
checks that. ``Safe(...)`` elsewhere holds only words of the report itself.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping, Sequence
from functools import lru_cache
from typing import NewType

import comment_sanitize

Safe = NewType("Safe", str)
NOTHING = Safe("")
SQUARES = 10
LEFT, RIGHT, CENTRE = ":--", "--:", ":-:"
_SHORTCODE = re.compile(r":[a-z0-9_+-]+:")
_KEYCAP = "\u20e3"
ADDRESS_LIMIT = 200
# What GitHub changes in a line although it holds no Markdown: a short name of an
# emoji, a formula, a commit, and spaces it drops.
_CHANGED = re.compile(
    r":[\w+-]+:|\$|(?<![^\W_])[0-9a-f]{7,64}(?![^\W_])|^\s|\s$|\s\s", re.IGNORECASE
)


@lru_cache(maxsize=None)
def text(value: str, limit: int = comment_sanitize.MAX_TEXT_CHARS) -> Safe:
    """Return text for a line or a table cell."""
    return Safe(comment_sanitize.cell(value, max_chars=limit))


@lru_cache(maxsize=None)
def summary_text(value: str, limit: int = comment_sanitize.MAX_TEXT_CHARS) -> Safe:
    """Return text for a ``<summary>``, where GitHub reads no Markdown."""
    return Safe(comment_sanitize.html(value, max_chars=limit))


@lru_cache(maxsize=None)
def code(value: str, limit: int = comment_sanitize.MAX_TEXT_CHARS) -> Safe:
    """Return text as code, for a line of its own; it can be copied as it is."""
    return Safe(comment_sanitize.code(value, max_chars=limit))


@lru_cache(maxsize=None)
def cell_code(value: str, limit: int = comment_sanitize.MAX_TEXT_CHARS) -> Safe:
    """Return text as code for a table cell; it can be copied as it is."""
    return Safe(comment_sanitize.cell_code(value, max_chars=limit))


@lru_cache(maxsize=None)
def block(value: str) -> Safe:
    """Return text as a block of code."""
    return Safe(comment_sanitize.fence(value, info="text"))


def forget() -> None:
    """Drop the cleaned texts of a report that is written."""
    for function in (text, summary_text, code, cell_code, block):
        function.cache_clear()


def unchanged(value: str) -> bool:
    """Tell whether a text looks in a line exactly as it is."""
    return summary_text(value) == value and not _CHANGED.search(value)


def bold(value: Safe) -> Safe:
    """Return bold text."""
    return Safe(f"**{value}**")


def joined(parts: Sequence[Safe], between: str = " · ") -> Safe:
    """Join the parts that are there."""
    return Safe(between.join(part for part in parts if part))


def on_server(url: str | None, server: str) -> str:
    """Return an address when it lies on the given server, else nothing.

    Args:
        url: An address from a record, which the tested code may have changed.
        server: The server the report is posted on, such as https://github.com.
            It comes from whoever posts, never from a record.
    """
    safe, base = comment_sanitize.url(url or ""), comment_sanitize.url(server)
    if safe is None or base is None:
        return ""
    base = base.rstrip("/").lower() + "/"
    return safe if safe[: len(base)].lower() == base else ""


def link(label: str, url: str | None, server: str, *, cell: bool = False) -> Safe:
    """Return a link into the server; any other address is shown and not linked.

    A link to an issue, a pull request or a commit would leave a mention there, so
    an address from a record never links to one.
    """
    if not url:
        return NOTHING
    safe = on_server(url, server)
    if safe and comment_sanitize.break_references(safe) == safe:
        return Safe(comment_sanitize.labelled_link(safe, label))
    shown = cell_code if cell else code
    return Safe(f"{label}: {shown(url, ADDRESS_LIMIT)}")


def outside_link(label: str, url: str) -> Safe:
    """Return a link the caller asks for, to any server that is safe to link."""
    safe = comment_sanitize.url(url)
    if safe and comment_sanitize.break_references(safe) != safe:
        safe = None if comment_sanitize.github_host(safe) else safe
    if safe is None:
        return Safe(f"{label}: {code(url, ADDRESS_LIMIT)}")
    return Safe(comment_sanitize.labelled_link(safe, label))


def commit_link(commit: str, url: str | None, server: str) -> Safe:
    """Return a commit, linked when it lies on the server."""
    short, safe = code(commit[:7]), on_server(url, server)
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


def fold(summary: Safe, body: Safe) -> Safe:
    """Return a part that opens on a click, or nothing when it is empty."""
    start = f"<details>\n<summary>{summary}</summary>"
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

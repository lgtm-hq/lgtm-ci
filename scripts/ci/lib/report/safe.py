# SPDX-License-Identifier: MIT
"""Where text stops being plain, and the last look at a whole message (#2209).

``put`` is the only way of a ``Value`` or a word of a topic into Markdown: it knows what
may act at the place where the text will stand. ``inert`` reads a finished message once
more, without knowing how it was made, and tells whether anything in it acts that the
layout does not write itself.
"""

from __future__ import annotations

import re
from enum import Enum, auto

import comment_sanitize

from .markup import ADDRESS_LIMIT, NOTHING, Safe, cell_code, code, summary_text, text
from .message import Value


class At(Enum):
    """Where a text stands; each place gives other characters a meaning."""

    START = auto()  # at the start of a line, where a dash or a number makes a list
    INSIDE = auto()  # after something else on its line
    CELL = auto()  # between the pipes of a table
    FOLD = auto()  # in a <summary>, which is HTML


_BLOCK = re.compile(r"([-+=:])|(\d{1,9})([.)])")
#: The tags the layout and the escaping write; never one with an attribute.
_TAG = re.compile(r"</?(?:details|summary|sub|span)>")
#: An escaped sign, or a span of code, whichever starts first.
_QUIET = re.compile(r"\\[!-/:-@\[-`{-~]|(?<!`)(`+)(?!`).*?(?<!`)\1(?!`)")
_FENCE = re.compile(r"(`{3,})(?:text|diff)?")
_PIPE = re.compile(r"(?<!\\)(?:\\\\)*\|")
_LINK = re.compile(r"(?<!!)\[([^\[\]]*)\]\((https://[^\s()<>]+)\)")
#: How a line of the layout can start; any other line is text and starts a paragraph.
_LAYOUT = re.compile(r"#{2,3} |> |\||</?details>$|<summary>|\*\*(?!\**$)|<sub>")
_LISTS = re.compile(r"\s|[-+*=#>~]|:-|\d{1,9}[.)]|_{2}")
#: A tag, a comment, a mention, an image, a link and an address that still act.
_ACTS = re.compile(
    r"<[A-Za-z/!?]|(?<!\w)@[A-Za-z0-9_]|\](?:\(|\[|:)|(?:https?|ftp)://|\bwww\.",
    re.IGNORECASE,
)

_HTML_ACTS = re.compile(
    r"<|(?<!\w)@[A-Za-z0-9_]|(?:https?|ftp)://|\bwww\.", re.IGNORECASE
)


def put(value: Value | str, at: At) -> Safe:
    """Return a value as Markdown that does nothing but show it.

    Args:
        value: A plain text, or a value that says what it is.
        at: Where it will stand.
    """
    one = value if isinstance(value, Value) else Value(value)
    if at is At.FOLD:
        return summary_text(one.text or one.url)
    if one.url:
        return _link(one, at)
    if one.code or one.diff:
        return _code(one.text, at)
    shown = text(one.text)
    return _started(shown) if at is At.START else shown


def _started(shown: Safe) -> Safe:
    """Escape what would make a block of the line that starts with this text."""
    plain = shown.lstrip()
    if match := _BLOCK.match(plain):
        sign, number, after = match.groups()
        escaped = f"\\{sign}" if sign else f"{number}\\{after}"
        return Safe(escaped + plain[match.end() :])
    return Safe(plain)


def _code(value: str, at: At, limit: int = comment_sanitize.MAX_TEXT_CHARS) -> Safe:
    """Return code; a pipe in it ends the cell of a table, and nothing elsewhere."""
    return cell_code(value, limit) if at is At.CELL else code(value, limit)


def _link(value: Value, at: At) -> Safe:
    """Return a link, or the address as code when it is not safe to link.

    A link to an issue, a pull request or a commit would leave a mention there, with a
    label and without one.
    """
    safe = comment_sanitize.url(value.url)
    if safe and comment_sanitize.github_host(safe):
        safe = safe if comment_sanitize.break_references(safe) == safe else None
    label = put(value.text, at) if value.text else NOTHING
    if safe is None:
        shown = _code(value.url, at, ADDRESS_LIMIT)
        return Safe(f"{label}: {shown}") if label else shown
    if not label:
        return Safe(comment_sanitize.link(safe))
    return Safe(comment_sanitize.labelled_link(safe, label))


def inert(whole: str) -> bool:
    """Tell whether a finished message does nothing but show itself.

    Args:
        whole: The message. Its headings, box, tables, folds and links are known; any
            other tag, link, mention, address, list or open block of code is not ours.
    """
    fence, folds = "", 0
    for line in whole.splitlines():
        if fence:
            fence = "" if line == fence else fence
            continue
        if match := _FENCE.fullmatch(line):
            fence = match[1]
            continue
        folds += line.startswith("<details>") - line.startswith("</details>")
        if folds < 0 or not _LAYOUT.match(line) and _LISTS.match(line):
            return False
        cells = _PIPE.split(line) if line.startswith("|") else [line]
        if any(_acts(cell) for cell in cells):
            return False
    return not fence and not folds


def _acts(part: str) -> bool:
    """Tell whether a line, or a cell of a table, holds more than text."""
    if part.startswith("<summary>"):  # HTML: a bracket or a backtick means nothing
        return bool(_HTML_ACTS.search(_TAG.sub("", part)))
    plain = _TAG.sub("", _QUIET.sub(" ", part))
    for _, address in _LINK.findall(plain):
        if comment_sanitize.url(address) != address:
            return True
    return bool(_ACTS.search(_LINK.sub(r" \1 ", plain)))

# SPDX-License-Identifier: MIT
"""What a tool says about a failure: all of it, without the stack (#2123).

Every line stays as the tool wrote it, with its indentation and the blank lines
between. Only colours are taken out, and what is no message:

- the stack: from its first frame, or the hint how to get one, to the end;
- the excerpt of the source that Jest and Playwright print around the failing line;
- the title of the test that they repeat above the message.

A JUnit file often has a short form in ``message`` and the full text in the element.
``fuller`` takes one of the two and never puts them together.
"""

from __future__ import annotations

import re

from .places import bats_said
from .values import first_words, plain

_STACK = re.compile(
    r"^(?:"
    # JavaScript and Java: at name (place), at place
    r"[ \t]*at (?:async )?(?:new )?\S.* "
    r"\((?:.*:\d+|<anonymous>|native|index \d+)\)(?: \{)?"
    r"|[ \t]*at (?:async )?\S+:\d+(?: \{)?"
    # Java and .NET: at package.Class.method(arguments) in file:line 3
    r"|[ \t]*at [\w.$`<>+/@\[\],]+\(.*\)(?: in .+:line \d+)?"
    r"|[ \t]*❯ .+:\d+:\d+"  # Vitest
    r"|goroutine \d+ \[.*\]:"
    r"|stack backtrace:"
    r"|note: run with .RUST_BACKTRACE=.*"
    r")[ \t]*$",
    re.MULTILINE,
)
#: PHPUnit and RSpec end with the places alone.
_PLACE = re.compile(r"[ \t]*(?:\.?/|[A-Za-z]:[\\/])\S*:\d+(?::in .*)?")
#: Python writes the exception below its stack.
_TRACEBACK = re.compile(
    r"^Traceback \(most recent call last\):\n(?:[ \t].*(?:\n|\Z))*", re.MULTILINE
)
_EXCERPT = re.compile(
    r"(?:^[ \t]*(?:>[ \t]*)?(?:\d+[ \t]*)?\|.*(?:\n|\Z))+", re.MULTILINE
)
_MARKED = re.compile(r"^[ \t]*>[ \t]*\d+[ \t]*\|", re.MULTILINE)
_JEST = re.compile(r"\s*● .*\n")
_PLAYWRIGHT = re.compile(r"\s*(?:\[[^\n]*\] › )?\S+:\d+:\d+ › [^\n]*─{3,}[ \t]*\n")
_NEXT_JEST = re.compile(r"^[ \t]*● ", re.MULTILINE)
_BLANK = re.compile(r"\A(?:[ \t]*\n)+")
#: The class of an error, which only the longer form has.
_KIND = re.compile(r"[\w.$\\]+(?: \[\w+\])?: ")
#: What differs in the message of one failure from run to run: the number of a thread
#: or process, an address in memory, and what a tool put into a temporary folder.
_VARYING = re.compile(
    r"(?<=') \(\d+\)(?= panicked at )|\b0x[0-9a-fA-F]+\b|…/[^\s'\"`<>|:;,)\]]*"
    r"|(?i:\b(?:pid|process|thread)[ =:#]{1,2}\d+\b)"
)
_PYTEST = re.compile(r"^E(?:   (.*))?$", re.MULTILINE)


def whole(text: str) -> str:
    """Return a message as written, up to the stack.

    A text that is nothing but a stack gives its first line. BATS prints what a command
    said, which can look like anything, so of it every line stays.
    """
    said = bats_said(text)
    if said is not None:
        return said
    text = plain(text).replace("\r\n", "\n")
    kept = text
    if title := _JEST.match(kept):
        kept = kept[title.end() :]
        kept = kept[: _start(_NEXT_JEST, kept)]
    elif title := _PLAYWRIGHT.match(kept):
        kept = kept[title.end() :]
    kept = _TRACEBACK.sub("", kept)
    kept = kept[: min(_start(_STACK, kept), _excerpt(kept))]
    kept = _BLANK.sub("", _without_places(kept.rstrip()))
    return kept or first_words(text)


def fuller(message: str, text: str) -> str:
    """Return the short form of a failure, or the full one where that says more.

    Args:
        message: The attribute ``message``.
        text: The text of the element.

    Returns:
        The text up to the stack when it begins with the message and has more lines,
        else the message.
    """
    short, long = whole(message), whole(text)
    begins = _KIND.sub("", long.lstrip(), count=1), long
    same = any(_words(one).startswith(_words(short)) for one in begins)
    return long if same and _lines(long) > _lines(short) else short


def compared(message: str | None) -> str:
    """Return a message as it is compared between jobs, which nobody sees."""
    return _VARYING.sub("~", message or "")


def pytest_said(text: str) -> str:
    """Return what pytest marks as the error in its long text, without the marks."""
    return "\n".join(found or "" for found in _PYTEST.findall(plain(text)))


def _without_places(text: str) -> str:
    """Return a text without the places it ends with; one alone is a message."""
    lines = text.split("\n")
    while len(lines) > 1 and (not lines[-1].strip() or _PLACE.fullmatch(lines[-1])):
        lines.pop()
    return "\n".join(lines)


def _words(text: str) -> str:
    """Return a text with single blanks: XML turns a line break into one."""
    return " ".join(text.split())


def _lines(text: str) -> int:
    """Return how many lines say something."""
    return sum(1 for line in text.splitlines() if line.strip())


def _start(pattern: re.Pattern[str], text: str) -> int:
    """Return where a pattern begins, or the end of the text."""
    found = pattern.search(text)
    return found.start() if found else len(text)


def _excerpt(text: str) -> int:
    """Return where an excerpt of the source begins: one line of it is marked."""
    for found in _EXCERPT.finditer(text):
        if _MARKED.search(found.group()):
            return found.start()
    return len(text)

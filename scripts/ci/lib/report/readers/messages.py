# SPDX-License-Identifier: MIT
"""What a tool says about a failure: all of it, without the stack (#2123).

Every line stays as the tool wrote it, with its indentation and the blank lines
between. A tool that has a field for the message alone is taken at its word:
``as_given`` takes out only colours. Where message and stack share one text, the
reader names the forms of its tool that are no message (``forms.py``).

A JUnit file often has a short form in ``message`` and the full text in the element.
``fuller`` takes one of the two and never puts them together.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from textwrap import dedent

from .forms import PYTHON, Forms, edged, without_stack
from .values import plain

#: The class of an error, which only the longer form has.
_KIND = re.compile(r"\A[\w.$\\]+(?: \[\w+\])?: ")
#: What differs in the message of one failure from run to run: the number of a thread
#: or process, and what a tool put into a temporary folder.
_VARYING = re.compile(
    r"(?<=') \(\d+\)(?= panicked at )|…/[^\s'\"`<>|:;,)\]]*"
    r"|(?i:\bpid[ =:#]{1,2}\d+\b)"
)
#: How Python prints an object or a function: with its address in memory.
_ADDRESS = re.compile(
    r"(<(?:[\w.<>]{1,200} object|function [\w.<>]{1,200}) at )0x[0-9a-fA-F]+(?=>)"
)
_CHAINED = (
    r"During handling of the above exception, another exception occurred:"
    r"|The above exception was the direct cause of the following exception:"
)
_PYTEST = re.compile(rf"^(?:E(?:   (.*))?|({_CHAINED}))$", re.MULTILINE)
#: pytest keeps about 500 characters of a message in the attribute, and says so.
_SHORTENED = re.compile(
    r"\n\[(?:\+\d+ more lines?|truncated); full report in element text\]\s*\Z"
)
_STAGE = re.compile(r'failed on (?:setup|teardown) with "')
_GO_PLACE = re.compile(r"^\s+[^\s:]+\.go:\d+: ")


def as_given(text: str) -> str:
    """Return a message that a tool gives in a field of its own, without colours."""
    return edged(plain(text).replace("\r\n", "\n"))


def together(messages: Iterable[str]) -> str:
    """Return several errors of one test in their order, each once.

    A test can go on after an error, and a tool can repeat that of an earlier attempt.
    """
    return "\n\n".join(dict.fromkeys(filter(None, messages)))


def fuller(message: str, text: str, forms: Forms) -> str:
    """Return the short form of a failure, or the full one where that says more.

    Args:
        message: The attribute ``message``.
        text: The text of the element.
        forms: Those of the tool that wrote the file.

    Returns:
        The text without the stack when it begins with all words of the message and has
        more lines, above the stack or below it, else the message.
    """
    short = as_given(message)
    if not forms.field:
        long, start = without_stack(text, forms), " ".join(short.split())
        for one in (_KIND.sub("", long.lstrip()), long):
            said = f"{' '.join(one.split())} "
            if said.startswith((f"{start} ", f"{start}: ")) and _more(long, short):
                return long
    return _with_breaks(short, plain(text))


def unshortened(message: str, text: str) -> tuple[str, bool]:
    """Return a message that pytest shortened as it was, from the text of the element.

    Args:
        message: The attribute ``message``.
        text: The text of the element, with all errors of a chain.

    Returns:
        The message, and whether a part of it is still missing.
    """
    mark = _SHORTENED.search(message)
    if mark is None:
        return message, False
    stage = _STAGE.match(message)
    start = _solid(message[stage.end() if stage else 0 : mark.start()])
    full = pytest_said(text) or without_stack(text, PYTHON)
    errors = re.split(rf"^(?:{_CHAINED})$", full, flags=re.MULTILINE)
    # Where pytest cut the first line it added three dots.
    for begin in dict.fromkeys((start, start.removesuffix("..."))):
        for error in reversed(errors):
            if _solid(error).startswith(begin):
                # pytest indents an error as deep as the line that raised it.
                error = dedent(error.strip("\n"))
                return (f'{stage.group()}{error}"' if stage else error), False
    return message, True


def compared(message: str | None) -> str:
    """Return a message as it is compared between jobs, which nobody sees."""
    return _VARYING.sub("~", _ADDRESS.sub(r"\1", message or ""))


def pytest_said(text: str) -> str:
    """Return what pytest marks as the error in its long text, without the marks.

    Between two errors stays the line that says how they belong together.
    """
    found = _PYTEST.finditer(plain(text))
    return "\n".join(f"\n{one[2]}\n" if one[2] else one[1] or "" for one in found)


def in_one_line(message: str) -> str:
    """Return the line of a message that says the most, as written.

    That is the first one, unless it ends in a colon: then it only introduces the
    next, as Rust's "thread 'x' panicked at src/lib.rs:3:5:" does. Go's place goes.
    """
    lines = [line for line in message.splitlines() if line.strip()] or [message]
    line = next((one for one in lines if not one.rstrip().endswith(":")), lines[0])
    return _GO_PLACE.sub("", line).strip()


def _with_breaks(message: str, text: str) -> str:
    """Return a message with the line breaks of a text that has all its words in a row.

    XML turns a line break in an attribute into a space.
    """
    words = message.split()
    before, found, _ = f" {' '.join(text.split())} ".partition(f" {' '.join(words)} ")
    if "\n" in message or not words or not found:
        return message
    # The indentation of a line belongs to its first word.
    first = len(before.split())
    places = list(re.finditer(r"(?:^[ \t]+)?\S+", text, re.MULTILINE))
    kept = text[places[first].start() : places[first + len(words) - 1].end()]
    return kept if "\n" in kept else message


def _solid(text: str) -> str:
    """Return a text without white space."""
    return "".join(text.split())


def _more(long: str, short: str) -> bool:
    """Tell whether a text has more lines that say something than another one."""
    one, other = (sum(map(bool, map(str.strip, t.splitlines()))) for t in (long, short))
    return one > other

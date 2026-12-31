# SPDX-License-Identifier: MIT
"""What a tool says about a failure: all of it, without the stack (#2123).

Every line stays as the tool wrote it, with its indentation and the blank lines
between. A tool that has a field for the message alone is taken at its word:
``as_given`` takes out only colours. Where message and stack share one text,
``without_stack`` takes out what has the full form of a tool, and nothing that only
looks a little like it:

- the lines of a stack, which name a file and a line in it. What follows them stays,
  such as the error that caused this one;
- the excerpt of the source that Jest and Playwright print around the failing line;
- the title of the test that they repeat above the message.

A JUnit file often has a short form in ``message`` and the full text in the element.
``fuller`` takes one of the two and never puts them together.
"""

from __future__ import annotations

import re
from textwrap import dedent

from .places import bats_said
from .values import first_words, plain

#: A file with a line, or with line and column. A time such as 09:00 is none.
_AT = r"(?=\S*(?:[/\\]|\.[A-Za-z]))\S*:\d+"
_FRAME = (
    rf"[ \t]*at (?:(?:async )?{_AT}|[^()\n]*\({_AT}\)"
    r"|[^()\n]+\([^()\n]*\) in .+:line \d+|async Promise\.\w+ \(index \d+\))"
    r"(?: \{)?[ \t]*"
)
#: Below a frame with a place some have none.
_NO_PLACE = (
    r"[ \t]*at (?:[^\s()]+\([^()\n]*\)"
    r"|[^()\n]+ \((?:<anonymous>|native|index \d+|eval at .*)\))[ \t]*"
)
_STACKS = re.compile(
    r"^(?:"
    rf"{_FRAME}(?:\n(?:{_FRAME}|{_NO_PLACE})$)*"  # JavaScript, Java and .NET
    r"|[ \t]*❯ (?=.*[/\\.]).+:\d+:\d+[ \t]*"  # Vitest
    # Go: the call, and its place below it
    r"|goroutine \d+ \[.*\]:(?:\n\S.*\n\t\S.*:\d+(?: \+0x[0-9a-f]+)?$)+"
    # Rust: a number and the call, and its place below it
    r"|stack backtrace:\n +0: .*\n +at \S.*:\d+$(?:\n +(?:\d+: |at ).*)*"
    r"|note: (?:run with `RUST_BACKTRACE=1` environment variable to display a"
    r"|Some details are omitted, run with `RUST_BACKTRACE=full` for a verbose)"
    r" backtrace\.?"
    # Python, which writes the exception below its stack
    r"|Traceback \(most recent call last\):(?:\n  File \".*\", line \d+.*"
    r"(?:\n(?:    |  \[Previous line ).*)*)+"
    r")$\n?",
    re.MULTILINE,
)
#: PHPUnit and RSpec end with the places alone.
_PLACE = re.compile(r"[ \t]*(?:\.?/|[A-Za-z]:[\\/])\S*:\d+(?::in .*)?")
_EXCERPT = re.compile(
    r"(?:^[ \t]*(?:>[ \t]*)?(?:\d+[ \t]*)?\|.*(?:\n|\Z))+", re.MULTILINE
)
#: The failing line has a mark, and the line below it points at the column.
_MARKED = re.compile(r"^[ \t]*>[ \t]*\d+[ \t]*\|.*\n[ \t]*\|[ \t]*\^", re.MULTILINE)
_TITLE = re.compile(r"\s*(?:● .*|(?:\[[^\n]*\] › )?\S+:\d+:\d+ › [^\n]*─{3,}[ \t]*)\n")
#: What Playwright writes below the errors of an attempt: files, and the next attempt.
_REST = re.compile(
    r"^[ \t]*(?:Error Context: \S+\.md|(?:Retry|attachment) #\d+.*─{3,})[ \t]*$",
    re.MULTILINE,
)
_BLANK = re.compile(r"\A(?:[ \t]*\n)+")
#: The class of an error, which only the longer form has.
_KIND = re.compile(r"\A[\w.$\\]+(?: \[\w+\])?: ")
#: What differs in the message of one failure from run to run: the number of a thread
#: or process, and what a tool put into a temporary folder.
_VARYING = re.compile(
    r"(?<=') \(\d+\)(?= panicked at )|…/[^\s'\"`<>|:;,)\]]*"
    r"|(?i:\bpid[ =:#]{1,2}\d+\b)"
)
#: How Python prints an object or a function: with its address in memory.
_ADDRESS = re.compile(r"((?: object|<function \S{1,200}) at )0x[0-9a-fA-F]+(?=>)")
_CHAINED = (
    r"During handling of the above exception, another exception occurred:"
    r"|The above exception was the direct cause of the following exception:"
)
_PYTEST = re.compile(rf"^(?:E(?:   (.*))?|({_CHAINED}))$", re.MULTILINE)
#: pytest keeps about 500 characters of a message in the attribute, and says so.
_SHORTENED = re.compile(
    r"(?:\n\[\+\d+ more lines?|\.\.\.\n\[truncated); full report in element text\]\s*\Z"
)
_STAGE = re.compile(r'failed on (?:setup|teardown) with "')
_GO_PLACE = re.compile(r"^\s+[^\s:]+\.go:\d+: ")


def as_given(text: str) -> str:
    """Return a message that a tool gives in a field of its own, without colours."""
    text = bats_said(text) or plain(text).replace("\r\n", "\n")
    return _BLANK.sub("", text.rstrip())


def without_stack(text: str) -> str:
    """Return the message in a text that can hold a stack too.

    A text that is nothing but a stack gives its first line. BATS prints what a command
    said, which can look like anything, so of it every line stays.
    """
    if bats_said(text) is not None:
        return as_given(text)
    text = plain(text).replace("\r\n", "\n")
    title = _TITLE.match(text)
    kept = text[title.end() :] if title else text
    if rest := _REST.search(kept):
        kept = kept[: rest.start()]
    kept = _STACKS.sub("", kept)
    kept = _EXCERPT.sub(_unless_marked, kept)
    return _BLANK.sub("", _without_places(kept.rstrip())) or first_words(text)


def fuller(message: str, text: str) -> str:
    """Return the short form of a failure, or the full one where that says more.

    Args:
        message: The attribute ``message``.
        text: The text of the element.

    Returns:
        The text without the stack when it begins with all words of the message and has
        more lines above the stack, else the message.
    """
    short, long = as_given(message), without_stack(text)
    stack = _STACKS.search(plain(text))
    above = without_stack(plain(text)[: stack.start()]) if stack else long
    if _lines(above) > _lines(short):
        start = " ".join(short.split())
        for one in (_KIND.sub("", long.lstrip()), long):
            if f"{' '.join(one.split())} ".startswith((f"{start} ", f"{start}: ")):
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
    full = pytest_said(text) or without_stack(text)
    errors = re.split(rf"^(?:{_CHAINED})$", full, flags=re.MULTILINE)
    for error in reversed(errors):
        if _solid(error).startswith(start):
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


def _without_places(text: str) -> str:
    """Return a text without the places it ends with; one alone is a message."""
    lines = text.split("\n")
    while len(lines) > 1 and (not lines[-1].strip() or _PLACE.fullmatch(lines[-1])):
        lines.pop()
    return "\n".join(lines)


def _solid(text: str) -> str:
    """Return a text without white space."""
    return "".join(text.split())


def _lines(text: str) -> int:
    """Return how many lines say something."""
    return sum(1 for line in text.splitlines() if line.strip())


def _unless_marked(found: re.Match[str]) -> str:
    """Return a table as it is, and nothing for an excerpt of the source."""
    return "" if _MARKED.search(found.group()) else found.group()

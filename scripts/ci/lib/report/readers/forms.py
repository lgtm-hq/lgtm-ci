# SPDX-License-Identifier: MIT
"""What each tool writes around the message of a failure (#2123).

A tool that writes message and stack into one text has forms of its own for the
stack. The reader knows its tool, so it names the forms that may be taken out. A
text whose tool is not known, or that has no form of its tool, stays as it is:

- the lines of a stack, which name a file and a line in it. What follows them stays,
  such as the error that caused this one;
- the excerpt of the source that JavaScript tools print around the failing line;
- the title of the test that Jest and Playwright repeat above the message;
- the files that Playwright names below it, and a retry that says the same again.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace

from .places import bats_said
from .values import first_words, plain

#: The end of a file of JavaScript or of Node.js itself, with line and column.
_AT = (
    r"(?:\.(?:[cm]?[jt]sx?|vue|svelte|astro)(?:\?[\w=&.-]*)?|\bnode:[\w/.-]+)"
    r":\d+:\d+"
)
_FRAME = (
    rf"[ \t]*at (?:(?:async )?\S*{_AT}"
    # Only in brackets can a path have a space: they say where it ends.
    rf"|[^()\n]*\(.*{_AT}\)"
    r"|async Promise\.\w+ \(index \d+\))(?: \{)?[ \t]*"
)
#: Below a frame with a place some have none.
_NO_PLACE = r"[ \t]*at [^()\n]+ \((?:<anonymous>|native|index \d+)\)[ \t]*"
_JAVASCRIPT = rf"{_FRAME}(?:\n(?:{_FRAME}|{_NO_PLACE})$)*"
_VITEST = rf"[ \t]*❯ .*{_AT}[ \t]*"
_JAVA = r"[ \t]*at [^()\n]+\((?:[^\s():/]+\.\w+:\d+|Native Method|Unknown Source)\)"
_DOTNET = r"[ \t]*at [^()\n]+\([^()\n]*\) in .+:line \d+"
#: The call, and its place below it.
_GO = r"goroutine \d+ \[.*\]:(?:\n\S.*\n\t\S.*:\d+(?: \+0x[0-9a-f]+)?$)+"
#: A number and the call, and its place below it.
_RUST = (
    r"stack backtrace:\n +0: .*\n +at \S.*:\d+$"
    r"(?:\n +\d+: .*$(?:\n +at \S.*:\d+$)?)*"
    r"|note: (?:run with `RUST_BACKTRACE=1` environment variable to display a"
    r"|Some details are omitted, run with `RUST_BACKTRACE=full` for a verbose)"
    r" backtrace\.?"
)
#: The exception stands below its stack.
_PYTHON = (
    r"Traceback \(most recent call last\):(?:\n  File \".*\", line \d+.*"
    r"(?:\n(?:    |  \[Previous line ).*)*)+"
)
_EXCERPT = re.compile(
    r"(?:^[ \t]*(?:(?:>[ \t]*)?\d+[ \t]*\|.*|\|[ \t]*\^.*)(?:\n|\Z))+", re.MULTILINE
)
#: The failing line has a mark, and the line below it points at the column.
_MARKED = re.compile(r"^[ \t]*>[ \t]*\d+[ \t]*\|.*\n[ \t]*\|[ \t]*\^", re.MULTILINE)
_FILES = re.compile(
    r"^(?:    Error Context: .+\.md"
    r"|[ \t]*attachment #\d+: .*─{3}[ \t]*\n"
    r"(?:(?![ \t]*(?:─{3}|attachment #\d)).*\n)*[ \t]*─{3,})[ \t]*$\n?",
    re.MULTILINE,
)
_RETRY = re.compile(r"^([ \t]*Retry #\d+ ─{3,}[ \t]*)$\n?", re.MULTILINE)
#: PHPUnit and RSpec end with the places alone.
_PLACE = re.compile(r"[ \t]*(?:\.?/|[A-Za-z]:[\\/])\S*:\d+(?::in .*)?")
_BLANK = re.compile(r"\A(?:[ \t]*\n)+")


@dataclass(frozen=True, kw_only=True)
class Forms:
    """What a tool writes that is no message; without a form nothing is taken out."""

    stack: re.Pattern[str] | None = None
    title: re.Pattern[str] | None = None
    #: An excerpt of the source, with a mark at the failing line.
    excerpt: bool = False
    #: The files and the retries that Playwright writes below an error.
    footers: bool = False
    #: The text ends with the places alone.
    places: bool = False
    #: BATS says first where, and then prints what a command said.
    bats: bool = False
    #: The tool has a field for the message alone, and the text says no more.
    field: bool = False


def _stack(form: str) -> re.Pattern[str]:
    """Return a pattern for the whole lines of a stack."""
    return re.compile(rf"^(?:{form})$\n?", re.MULTILINE)


UNKNOWN = Forms()
BATS = Forms(bats=True)
DOTNET = Forms(stack=_stack(_DOTNET))
GO = Forms(stack=_stack(_GO))
JAVA = Forms(stack=_stack(_JAVA))
PYTHON = Forms(stack=_stack(_PYTHON))
RUST = Forms(stack=_stack(_RUST))
PLACES = Forms(places=True)
JAVASCRIPT = Forms(stack=_stack(_JAVASCRIPT), excerpt=True)
NODE = replace(JAVASCRIPT, field=True)
VITEST = replace(JAVASCRIPT, stack=_stack(f"{_JAVASCRIPT}|{_VITEST}"))
JEST = replace(JAVASCRIPT, title=re.compile(r"\s*● .*\n[ \t]*\n"))
PLAYWRIGHT = replace(
    JAVASCRIPT,
    title=re.compile(r"\s*(?:\[[^\n]*\] › )?\S+:\d+:\d+ › .*─{3}[ \t]*\n"),
    footers=True,
)


def without_stack(text: str, forms: Forms) -> str:
    """Return the message in a text that can hold a stack too.

    Args:
        text: What the tool wrote.
        forms: Those of the tool.

    Returns:
        Every other line as it is. A text that is nothing else gives its first line.
    """
    if forms.bats and (said := bats_said(text)):
        text = said
    text = plain(text).replace("\r\n", "\n")
    title = forms.title.match(text) if forms.title else None
    kept = text[title.end() :] if title else text
    if forms.footers:
        kept = _once(_FILES.sub("", kept), forms)
    kept = _clean(kept, forms)
    return edged(_without_places(kept) if forms.places else kept) or first_words(text)


def edged(text: str) -> str:
    """Return a text without the blank lines around it."""
    return _BLANK.sub("", text.rstrip())


def _clean(text: str, forms: Forms) -> str:
    """Return a text without stack and excerpt."""
    text = forms.stack.sub("", text) if forms.stack else text
    return _EXCERPT.sub(_unless_marked, text) if forms.excerpt else text


def _once(text: str, forms: Forms) -> str:
    """Return the attempts of a test that do not say the same as an earlier one."""
    first, *rest = _RETRY.split(text)
    said, kept = {edged(_clean(first, forms))}, [first]
    for title, attempt in zip(rest[::2], rest[1::2], strict=True):
        words = edged(_clean(attempt, forms))
        if words not in said:
            said.add(words)
            kept.append(f"{title}\n{attempt}")
    return "".join(kept)


def _without_places(text: str) -> str:
    """Return a text without the places it ends with; one alone is a message."""
    lines = text.rstrip().split("\n")
    while len(lines) > 1 and (not lines[-1].strip() or _PLACE.fullmatch(lines[-1])):
        lines.pop()
    return "\n".join(lines)


def _unless_marked(found: re.Match[str]) -> str:
    """Return a table as it is, and nothing for an excerpt of the source."""
    return "" if _MARKED.search(found.group()) else found.group()

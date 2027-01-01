# SPDX-License-Identifier: MIT
"""What every message of the library is made of (#2209).

A topic decides what is true and fills a ``Message``. It holds plain values and no
Markdown; ``place.py`` turns it into the text of one place, such as a comment or an
error line. So a topic has its words once, and a place has its style once.

Every text here can come from a stranger. The place escapes all of them, also the words
of a topic, so nothing has to be marked as unsafe.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class Word(str, Enum):
    """A text from a closed list; Python 3.10 has no StrEnum."""

    def __str__(self) -> str:
        """Return the text itself."""
        return str(self.value)


class Box(Word):
    """The kind of box around the headline, the strongest first."""

    FAILED = "failed"
    ATTENTION = "attention"
    PASSED = "passed"
    NOTE = "note"


@dataclass(frozen=True)
class Value:
    """A plain text, and what it is: this alone decides how a place shows it.

    ``url`` is an address the topic or the caller knows. An address that is part of
    somebody's text belongs in ``text``, where it is not linked. Without a ``text`` a
    link shows its host.
    """

    text: str
    code: bool = False
    diff: bool = False
    url: str = ""


@dataclass(frozen=True)
class Step:
    """What the reader does next, and what they can copy for it."""

    say: str
    show: Value | None = None


@dataclass(frozen=True)
class Part:
    """Rows under a heading, or behind it in a closed fold.

    Without ``columns`` each row is a label and its value.
    """

    title: str
    rows: tuple[tuple[Value, ...], ...]
    columns: tuple[str, ...] = ()
    fold: bool = False


@dataclass(frozen=True)
class Message:
    """One message for every place.

    Attributes:
        title: The heading, with the icon of the topic.
        box: How good or bad it is.
        result: The result, in a few words.
        said: One sentence that explains it.
        facts: Labels and values, the most important first.
        steps: What to do next.
        parts: More rows. When there is no room the last one gives way first.
    """

    title: str
    box: Box
    result: str
    said: str = ""
    facts: tuple[tuple[str, Value], ...] = ()
    steps: tuple[Step, ...] = ()
    parts: tuple[Part, ...] = ()

# SPDX-License-Identifier: MIT
"""The places a message goes to, each with one style (#2209).

``body`` is the text of the comment and of the page of the run: the same bytes for
both. ``error_line`` is the line GitHub shows on that page, ``log`` what the job log
says; ``send`` writes them all. The test report is laid out with the same functions.

``safe.put`` escapes every text for the spot where it stands in Markdown, and
``log_line`` for the log, where a line break or ``::error::`` in a title would be a
command. A finished body is read once more: when something in it acts, it becomes one
block of code.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TypeVar

import comment_sanitize
import workflow_command

from .markup import (
    LEFT,
    NOTHING,
    Safe,
    block,
    bold,
    fold,
    forget,
    joined,
    pairs,
    rest,
    section,
    tables,
    text,
    visible,
    with_icon,
)
from .message import Box, Message, Part, Step, Value
from .safe import At, inert, put

#: Names the page of the run; its file may have text of earlier steps.
SUMMARY = "GITHUB_STEP_SUMMARY"
LIMIT = 60_000  # bytes; the budget the publishers keep under GitHub's limit
TITLE_LIMIT = 200
FOOTER_LIMIT = 500
LINE_LIMIT = 1_000  # characters of a line in the log, or of an error line
ALERTS = {
    Box.FAILED: "CAUTION",
    Box.ATTENTION: "WARNING",
    Box.PASSED: "TIP",
    Box.NOTE: "NOTE",
}
ICONS = {Box.FAILED: "❌", Box.ATTENTION: "⚠️", Box.PASSED: "✅", Box.NOTE: "ℹ️"}
# Rows of every part, then none of it, and at last of the facts, when a message is too
# long: the first row of each part stays as long as other rows can go.
FEWER = ((50, 10, 1), (0,))
FEWEST = (10, 5, 2)
# Then the most characters of a text, and of a block of code.
SHORTER = ((2_000, 10_000), (500, 2_000), (100, 500))
NAMED = 5  # names of what was shortened
NAME_LIMIT = 40
T = TypeVar("T")


@dataclass(frozen=True)
class Room:
    """How much of a message is shown."""

    facts: int
    rows: tuple[int, ...]
    text: int = comment_sanitize.MAX_TEXT_CHARS
    code: int | None = None


def send(
    message: Message, page: str = "", comment: str = "", *, red: bool, aside: str = ""
) -> None:
    """Write the message to every place of a step.

    Args:
        message: What there is to say.
        page: The file of the page of the run, or "" for none.
        comment: The file a later step posts as the comment, or "". The poster drops
            the line break at the end of it; all other bytes are the same.
        red: Whether the step fails, which gives an error line.
        aside: A sentence about the comment itself, for the page alone.
    """
    whole = body(message)
    _add(comment, whole)
    _add(page, f"{whole}\n{text(aside)}\n" if aside else whole)
    print(log(message), end="")
    if red:
        print(error_line(message))


def send_line(message: Message, page: str = "") -> None:
    """Write a message without news as one line on the page, and into the log."""
    _add(page, one_line(message))
    print(log(message), end="")


def _add(target: str, words: str) -> None:
    """Add to a file, and make its folder; an empty name is no file."""
    if target:
        Path(target).parent.mkdir(parents=True, exist_ok=True)
        with Path(target).open("a", encoding="utf-8") as file:
            file.write(words)


def body(message: Message, limit: int = LIMIT) -> str:
    """Return the message as Markdown, for a comment and for the page of the run.

    Args:
        message: What there is to say.
        limit: Most bytes it may have. When it would be longer, rows give way, then
            words, and the message says so.
    """
    try:
        whole = fitted(
            _rooms(message),
            lambda room: _compose(message, room),
            "",
            limit,
            NAMED,
        )
        return whole if inert(whole) else _as_code(message, limit)
    finally:
        forget()


def _as_code(message: Message, limit: int) -> str:
    """Return the words of the log as one block of code, where nothing can act."""
    said = Safe("**⚠️ This message could not be laid out, so here are its words.**")
    lines = log(message)
    for most in (limit // 5, limit // 20, 0):  # a character has up to four bytes
        shown = block(comment_sanitize.cap(lines, most)) if most else NOTHING
        whole = joined([said, shown], "\n\n") + "\n"
        if len(whole.encode("utf-8")) <= limit:
            break
    return whole


def error_line(message: Message) -> str:
    """Return the workflow command for the result, on one line."""
    said = [f"{message.result}.", message.said]
    if message.steps:
        said.append(_step_line(message.steps[0]))
    data = log_line(" ".join(filter(None, said)))
    title = workflow_command.escape_command_data(log_line(message.title))
    title = title.replace(":", "%3A").replace(",", "%2C")
    return f"::error title={title}::{workflow_command.escape_command_data(data)}"


def log(message: Message) -> str:
    """Return the message for the job log; no line of it can be a command."""
    title = message.title.removeprefix(f"{ICONS[message.box]} ")
    lines = [f"{ICONS[message.box]} {title}: {message.result}"]
    lines += [f"- {message.said}"] if message.said else []
    lines += [f"- {label}: {value.text or value.url}" for label, value in message.facts]
    lines += [f"→ {_step_line(step)}" for step in message.steps]
    return "".join(f"{log_line(line)}\n" for line in lines)


def one_line(message: Message) -> str:
    """Return a message without news as one line: result, sentence and first link."""
    links = [value for _, value in message.facts if value.url][:1]
    parts = [
        bold(put(message.title, At.START)),
        put(f"{ICONS[message.box]} {message.result}", At.INSIDE),
        *([put(message.said, At.INSIDE)] if message.said else []),
        *(put(link, At.INSIDE) for link in links),
    ]
    whole = f"{joined(parts)}\n"
    return whole if inert(whole) else _as_code(message, LIMIT)


def heading(title: str, icon: str, otherwise: str) -> Safe:
    """Return a title as heading; only an icon is added, and only if it has none."""
    name = visible(title) or otherwise
    return Safe(f"## {text(with_icon(name, icon), TITLE_LIMIT)}")


def alert(box: Box, first: str, others: Iterable[str] = ()) -> Safe:
    """Return the coloured box; its first words are bold and have the icon."""
    parts = [bold(Safe(f"{ICONS[box]} {text(first)}")), *map(text, others)]
    return Safe(f"> [!{ALERTS[box]}]\n> {joined(parts)}")


def fitted(
    rooms: Iterable[tuple[str, T]],
    compose: Callable[[T], Sequence[Safe]],
    footer: str,
    limit: int,
    named: int | None = None,
) -> str:
    """Return the parts as one text, shortened step by step until it fits.

    Args:
        rooms: The full room, then less and less; each with the name of what gives way.
        compose: Returns the parts for a room.
        footer: The last line.
        limit: Most bytes, as GitHub counts them. When even the least room is too
            much, whole parts go, from the last to the first. The note about it
            and the footer always stay: 15,000 is enough for them and the box.
        named: Most names of shortened parts, the last ones, or None for all.
    """
    parts: Sequence[Safe] | None = None
    shortened: list[str] = []
    whole = ""
    for name, room in rooms:
        smaller = compose(room)
        if parts is not None and smaller != parts and name not in shortened:
            shortened.append(name)
        parts = smaller
        whole = _whole(parts, _names(shortened, named), footer)
        if len(whole.encode("utf-8")) <= limit:
            return whole
    kept = [part for part in parts or () if part]
    while kept and len(whole.encode("utf-8")) > limit:
        kept.pop()
        whole = _whole(kept, _names([*shortened, "whole parts"], named), footer)
    return whole


def _names(shortened: Sequence[str], named: int | None) -> Sequence[str]:
    """Return the names of what was shortened, or the last ones and how many more."""
    more = len(shortened) - named if named else 0
    return [*shortened[more:], f"{more} more"] if more > 0 else shortened


def _whole(parts: Sequence[Safe], shortened: Sequence[str], footer: str) -> str:
    """Join the parts, the note about what was shortened and the footer."""
    names = ", ".join(shortened)
    note = (
        Safe(f"✂️ **Shortened to fit into a comment:** {names}") if names else NOTHING
    )
    line = text(footer.strip(), FOOTER_LIMIT)
    last = Safe(f"<sub>{line}</sub>") if line else NOTHING
    return joined([*parts, note, last], "\n\n") + "\n"


def _rooms(message: Message) -> Iterator[tuple[str, Room]]:
    """Yield less and less room: rows from the last part to the facts, then words."""
    room = Room(len(message.facts), tuple(len(part.rows) for part in message.parts))
    yield "", room
    last_first = range(len(message.parts) - 1, -1, -1)
    for index, fewer in ((i, n) for most in FEWER for i in last_first for n in most):
        if fewer < room.rows[index]:
            rows = (*room.rows[:index], fewer, *room.rows[index + 1 :])
            room = replace(room, rows=rows)
            yield text(message.parts[index].title, NAME_LIMIT), room
    for fewer in FEWEST:
        if fewer < room.facts:
            room = replace(room, facts=fewer)
            yield "details", room
    for words, code in SHORTER:
        room = replace(room, text=words, code=code)
        yield "long texts", room


def _compose(message: Message, room: Room) -> list[Safe]:
    """Return the parts of a message in their fixed order."""
    facts = message.facts[: room.facts]
    more = rest(len(facts), len(message.facts), "detail") if facts else NOTHING
    said = [_cut(message.said, room)] if message.said else []
    steps = [_step(step, room) for step in message.steps]
    return [
        heading(message.title, "ℹ️", "Result"),
        alert(message.box, _cut(message.result, room), said),
        section("👉 What to do", joined(steps, "\n\n")),
        section("📋 Details", joined([_pairs(facts, _label, room), more], "\n\n")),
        *(
            _part(part, most, room)
            for part, most in zip(message.parts, room.rows, strict=True)
        ),
    ]


def _part(part: Part, most: int, room: Room) -> Safe:
    """Return the rows of a part as a table, under its heading or in a fold."""
    rows = part.rows[:most]
    if part.columns:
        heads = [put(_cut(name, room), At.CELL) for name in part.columns]
        names = {str(index): (head, LEFT) for index, head in enumerate(heads)}
        cells = [
            {str(i): put(_cut(v, room), At.CELL) for i, v in enumerate(row)}
            for row in rows
        ]
        shown = tables(names, cells, one=True)
    else:
        named = [(_cut(row[0], room), row[1]) for row in rows]
        shown = _pairs(named, lambda name: bold(put(name, At.CELL)), room)
    whole = joined([shown, rest(len(rows), len(part.rows), "row")], "\n\n")
    title = _cut(part.title, room)
    if part.fold:
        return fold(put(title, At.FOLD), whole)
    return section(put(title, At.INSIDE), whole)


def _pairs(
    rows: Sequence[tuple[T, Value]], label: Callable[[T], Safe], room: Room
) -> Safe:
    """Return labels and values as a table; one alone stays a line."""
    named = [(label(name), _cut(value, room)) for name, value in rows]
    alone = At.INSIDE if named and named[0][0] else At.START
    at = At.CELL if len(rows) > 1 else alone
    return pairs([(name, put(value, at)) for name, value in named])


def _step(step: Step, room: Room) -> Safe:
    """Return what to do; a block of code has a button to copy it."""
    say = put(_cut(step.say, room), At.START)
    if step.show is None:
        return say
    shown = step.show.text
    if room.code is not None and len(shown) > room.code:
        shown = f"{shown[: room.code]}\n… (shortened)"
    return joined([say, block(shown, "diff" if step.show.diff else "text")], "\n\n")


def _label(name: str) -> Safe:
    """Return the name of a fact in bold, with its icon before it."""
    icon, _, word = with_icon(visible(name), "🏷️").partition(" ")
    word = comment_sanitize.cap(word, TITLE_LIMIT)
    shown = bold(put(word, At.CELL)) if word else NOTHING
    return joined([put(icon, At.CELL), shown], " ")


V = TypeVar("V", str, Value)


def _cut(value: V, room: Room) -> V:
    """Return a text with no more characters than there is room for."""
    if isinstance(value, Value):
        return replace(value, text=comment_sanitize.cap(value.text, room.text))
    shorter: V = comment_sanitize.cap(value, room.text)
    return shorter


def _step_line(step: Step) -> str:
    """Return a step on one line."""
    return f"{step.say} {step.show.text}" if step.show else step.say


def log_line(words: str) -> str:
    """Return words on one line that the runner never takes for a command.

    A command starts its line with ``::``, or stands anywhere in it as ``##[``.
    """
    plain: str = comment_sanitize.cap(visible(words), LINE_LIMIT)
    return plain.replace("##[", "## [")

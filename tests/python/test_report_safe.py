# SPDX-License-Identifier: MIT
"""Random text in every place of a message, read by a Markdown parser (#2209)."""

from __future__ import annotations

import random
import re

import pytest
from assertpy import assert_that
from markdown_it import MarkdownIt
from markdown_it.token import Token
from report_build import LIB

from report import place, safe  # isort: skip
from report.message import Box, Message, Part, Step, Value  # isort: skip

#: What means something to Markdown, HTML, GitHub or the runner, and what is near it.
PIECES = (
    *"\\`*_~|#<>[]()!&$@:;.,-+='\"/ \n\t\r",
    *("---", "===", "1. ", "12) ", "- ", "+ ", "* ", "> ", "# ", "    ", "```", "~~~"),
    *("<details>", "</details>", "<summary>", "<!-- lgtm-ci:x -->", "<img src=x>"),
    *("<b onclick=x>", "[a](https://evil.example)", "![a](https://evil.example/i)"),
    *("[a]: https://evil.example", "https://evil.example/x|y", "www.evil.example"),
    *("@octo-org/team", "a@evil.example", "#12", "octo-org/repo#3", "GH-4", "$x^2$"),
    *("::error::x", "##[error]x", "%0A", "&lt;", "&#64;octo", ":tada:", "| a | b |"),
    *("\u202e", "\u200b", "\x1b[31m", "\ud800", "\u2028", "é", "漢", "🎉", "word", "7"),
)
ADDRESSES = (
    "https://docs.example.org/a_b?c=d&e=(f)",
    "https://github.com/octo-org/repo/issues/1",
    "https://github.com/octo-org/repo",
    "javascript:alert(1)",
    "<details><summary>x</summary> @person [e](https://example.org)|end",
    "https://user@evil.example/|",
)
LINKED = {ADDRESSES[0].replace("(f)", "%28f%29"), ADDRESSES[2]}
TAGS = re.compile(r"(?:</?(?:details|summary|sub|span)>|&#\d+;|[^<])*")
ROUNDS = 40


def _words(rng: random.Random, most: int = 9) -> str:
    """Return a few pieces in a random order."""
    return "".join(rng.choices(PIECES, k=rng.randint(0, most)))


def _value(rng: random.Random) -> Value:
    """Return a random text as text, code, a change or a link."""
    kind = rng.randrange(4)
    url = rng.choice(ADDRESSES) if kind == 3 else ""
    return Value(_words(rng), code=kind == 1, diff=kind == 2, url=url)


def _message(rng: random.Random) -> Message:
    """Return a message with random text wherever it takes one."""
    facts = tuple((_words(rng), _value(rng)) for _ in range(rng.randint(0, 3)))
    steps = tuple(
        Step(
            _words(rng), rng.choice([None, Value(_words(rng), diff=rng.random() < 0.5)])
        )
        for _ in range(rng.randint(0, 3))
    )
    parts = []
    for _ in range(rng.randint(0, 3)):
        wide = rng.random() < 0.5
        rows = tuple((_value(rng), _value(rng)) for _ in range(rng.randint(1, 3)))
        columns = (_words(rng), _words(rng)) if wide else ()
        parts.append(Part(_words(rng), rows, columns, fold=rng.random() < 0.5))
    box = rng.choice(list(Box))
    return Message(
        _words(rng), box, _words(rng), _words(rng), facts, steps, tuple(parts)
    )


def _tokens(whole: str) -> list[Token]:
    """Return what a Markdown parser makes of a message, inner tokens too."""
    parser = MarkdownIt("commonmark").enable(["table", "strikethrough"])
    found = []
    for token in parser.parse(whole):
        found += [token, *(token.children or [])]
    return found


def _harmless(whole: str) -> None:
    """Check that only the layout itself is more than text."""
    tokens = _tokens(whole)
    kinds = [token.type for token in tokens]
    for kind in ("image", "hr", "code_block", "bullet_list_open", "ordered_list_open"):
        assert_that(kinds).described_as(whole).does_not_contain(kind)
    assert_that(kinds.count("blockquote_open")).is_equal_to(1)
    for token in tokens:
        if token.type.startswith("html"):
            assert_that(bool(TAGS.fullmatch(token.content))).described_as(
                token.content
            ).is_true()
        elif token.type == "link_open":
            assert_that(LINKED).contains(str(token.attrs["href"]))
        elif token.type == "text":
            assert_that(token.content).does_not_match(r".*(?<!\w)@[A-Za-z0-9_]")
            assert_that(token.content).does_not_match(r"(?i).*(?:https?://|\bwww\.)")
        elif token.type == "heading_open":
            assert_that(token.markup).is_in("##", "###")


@pytest.mark.parametrize("seed", range(ROUNDS))
def test_random_text_does_nothing_but_show_itself(seed: int) -> None:
    """In every field, as text, code, a change and a link."""
    rng = random.Random(seed)
    for _ in range(20):
        message = _message(rng)
        whole = place.body(message)
        assert_that(whole).described_as(repr(message)).does_not_contain("laid out")
        _harmless(whole)
        for line in [*place.log(message).splitlines(), place.error_line(message)[2:]]:
            assert_that(line.lstrip()).does_not_match(r"^::")
            assert_that(line).does_not_contain("##[")


@pytest.mark.parametrize("seed", range(ROUNDS))
def test_no_message_has_more_bytes_than_there_is_room_for(seed: int) -> None:
    """Whatever is long: one text, a block, a name or the number of rows."""
    rng = random.Random(seed)
    long = rng.choice(["$", "`", "|", "<", "@a", "漢", "🎉", "x", "\n", "[a](", "- "])
    value = Value(long * rng.choice([10, 2_000, 60_000]), code=rng.random() < 0.3)
    few = rng.choice([1, 2, 40])
    message = Message(
        rng.choice(["T", value.text]),
        Box.FAILED,
        rng.choice(["Wrong", value.text]),
        rng.choice(["", value.text]),
        tuple((f"{n} {long}", value) for n in range(few)),
        (Step("Do this:", Value(value.text, diff=True)),) * rng.choice([1, 3]),
        (Part(value.text, ((value, value),) * few, fold=True),) * rng.choice([0, 20]),
    )
    full = place.body(message, 10**9)
    for limit in (60_000, 15_000):
        whole = place.body(message, limit)
        assert_that(len(whole.encode("utf-8"))).is_less_than_or_equal_to(limit)
        assert_that(whole).starts_with("## ").contains("> [!CAUTION]")
        assert_that("Shortened" in whole).is_equal_to(whole != full)
        _harmless(whole)
    small = place.body(message, 5_000).encode("utf-8")
    assert_that(len(small)).is_less_than_or_equal_to(5_000)


@pytest.mark.parametrize(
    ("say", "shown"),
    [
        ("---", "\\---"),
        ("1. Hello", "1\\. Hello"),
        ("12) x", "12\\) x"),
        ("- test", "\\- test"),
        ("+ test", "\\+ test"),
        ("===", "\\==="),
        ("    code", "code"),
        ("1.5 seconds", "1\\.5 seconds"),
        ("Run this job again.", "Run this job again."),
    ],
)
def test_a_step_never_starts_a_list_or_a_rule(say: str, shown: str) -> None:
    """The backslash is not seen."""
    whole = place.body(Message("T", Box.NOTE, "x", steps=(Step(say),)))
    assert_that(whole).ends_with(f"### 👉 What to do\n\n{shown}\n")


@pytest.mark.parametrize("label", ["", "it"])
@pytest.mark.parametrize("url", ADDRESSES)
def test_a_link_is_linked_or_shown_as_code_with_and_without_a_label(
    label: str, url: str
) -> None:
    """Also in a table, where a pipe would end the code."""
    facts = (("Page", Value(label, url=url)), ("Other", Value("x")))
    whole = place.body(Message("T", Box.NOTE, "x", facts=facts))
    row = next(line for line in whole.splitlines() if "**Page**" in line)
    if url in (ADDRESSES[0], ADDRESSES[2]):
        assert_that(row).contains(f"]({url.replace('(f)', '%28f%29')})")
    else:
        assert_that(row).contains(f"`{url.replace('|', chr(92) + '|')}` |")
        assert_that([t.type for t in _tokens(whole)]).does_not_contain("link_open")


@pytest.mark.parametrize(
    "bad",
    [
        "<img src=x>",
        "<details>",
        "</details>",
        "<details open>",
        "<!-- x -->",
        "a @octo b",
        "[a](https://user@evil.example)",
        "[a](javascript:x)",
        "[@octo](https://docs.example.org)",
        "![a](https://evil.example)",
        "[a][b]",
        "[a]: b",
        "https://evil.example",
        "- a",
        "1. a",
        "---",
        "****",
        "# a",
        "    a",
        "```text\nopen",
        "| `a | b` <img> |",
    ],
)
def test_the_last_look_finds_what_a_place_let_through(
    monkeypatch: pytest.MonkeyPatch, bad: str
) -> None:
    """The words then stand in one block of code, and the size still holds."""
    assert_that(safe.inert(f"## T\n\n{bad}\n")).is_false()
    monkeypatch.setattr(place, "heading", lambda *_: place.Safe(bad))
    message = Message("T", Box.FAILED, "Wrong " * 300, steps=(Step("@octo ``` do"),))
    for limit in (60_000, 600, 200):
        whole = place.body(message, limit)
        assert_that(whole).starts_with("**⚠️ This message could not be laid out")
        assert_that(safe.inert(whole)).is_true()
        assert_that(len(whole.encode())).is_less_than_or_equal_to(limit)
    assert_that(place.body(message)).contains("```text\n").contains("Wrong")


def test_the_layout_itself_passes_the_last_look() -> None:
    """A code span may hold anything; an entity is no tag."""
    for good in ("`<img> @a`", "``a ` <b>``", "a &lt;b>", "x@", "**1. a**", "\\- a"):
        assert_that(safe.inert(f"{good}\n")).described_as(good).is_true()


def test_the_package_is_the_one_of_this_checkout() -> None:
    """The import above goes through the helper that sets the path."""
    assert_that(safe.__file__).starts_with(str(LIB))


def test_a_report_names_every_shortened_part_and_a_message_only_some() -> None:
    """The list in a message is bounded: its parts can have any number and name."""
    rooms = [("", 0), *((f"part {n}", n) for n in range(1, 9))]

    def all_of(room: int) -> list[place.Safe]:
        """Return less text for each room."""
        return [place.Safe("x" * (900 - 100 * room))]

    report = place.fitted(rooms, all_of, "", 320)
    assert_that(report).contains(", ".join(f"part {n}" for n in range(1, 8)))
    some = place.fitted(rooms, all_of, "", 320, place.NAMED)
    assert_that(some).contains("part 7, 2 more").does_not_contain("part 2")

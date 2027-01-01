# SPDX-License-Identifier: MIT
"""One structure for every message, and the places it goes to (#2209)."""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest
from assertpy import assert_that
from report_build import LIB as PATH

from report import fields, place  # isort: skip
from report.message import Box, Message, Part, Step, Value  # isort: skip

LIB = PATH / "report"
#: The modules every topic can use.
SHARED = ("fields", "markup", "message", "place", "safe")
HOSTILE = (
    "::error::x",
    "##[error]x",
    "a\n::error::x\r\n::set-output name=a::b",
    "<img src=x onerror=y> <!-- lgtm-ci:mark --> </details>",
    "[a](https://evil.example) ![b](https://evil.example/c.png)",
    "@octo-org/team #1 octo-org/repo#2 **bold** `code` ``` ~~~ | cell |",
    "\u202eright to left\u2066 \u200bhidden \x1b[31mred",
    "$x^2$ %0A::error::x",
    "x" * 5_000,
    "",
    "\ud800",
)


def _all(value: str) -> Message:
    """Return a message with one text in every place that takes one."""
    return Message(
        value,
        Box.FAILED,
        value,
        said=value,
        facts=((value, Value(value)), ("Code", Value(value, code=True))),
        steps=(Step(value), Step(value, Value(value, code=True))),
        parts=(
            Part(value, ((Value(value), Value(value, code=True)),), fold=True),
            Part(value, ((Value(value),),), columns=(value,)),
        ),
    )


@pytest.mark.parametrize("value", HOSTILE)
def test_no_text_acts_as_markdown(value: str) -> None:
    """Outside code nothing of a stranger is a tag, a link, a mention or a heading."""
    whole = place.body(_all(value))
    whole.encode("utf-8")
    outside = re.sub(r"(?ms)^(`{3,})text\n.*?\n\1$", "", whole)
    outside = re.sub(r"(`+)(?!`).*?(?<!`)\1(?!`)", "", outside)
    assert_that(outside).does_not_contain("<img")
    assert_that(outside).does_not_match(r"(?s).*(?<!\\)\]\(https?://")
    assert_that(outside).does_not_contain("<!-- lgtm-ci")
    assert_that(re.findall(r"(?<![\\\w])@\w", outside)).is_empty()
    assert_that(whole).does_not_contain("\u202e").does_not_contain("\x1b")
    headings = [line for line in outside.splitlines() if line.startswith("#")]
    assert_that(len(headings)).is_less_than_or_equal_to(4)
    assert_that(outside.count("<details>")).is_equal_to(outside.count("</details>"))


@pytest.mark.parametrize("value", HOSTILE)
def test_no_text_acts_as_a_command(value: str) -> None:
    """The runner reads ``::`` at the start of a line and ``##[`` anywhere."""
    lines = place.log(_all(value)).splitlines()
    for line in lines:
        assert_that(line.lstrip()).does_not_match(r"^::")
        assert_that(line).does_not_contain("##[")
    error = place.error_line(_all(value))
    assert_that(error.splitlines()).is_length(1)
    head = re.fullmatch(r"::error title=([^:,]*)::(.*)", error)
    assert_that(head).is_not_none()
    assert_that(error).does_not_contain("##[")
    assert_that(error).does_not_match(r"%(?!25|0A|0D|3A|2C)")


def test_a_value_says_what_it_is() -> None:
    """Code, a change and a link are properties, never part of the text."""
    message = Message(
        "Site",
        Box.ATTENTION,
        "2 links are broken",
        facts=(
            ("🌍 Page", Value("the guide", url="https://docs.example.org/a")),
            ("Host", Value("", url="https://docs.example.org/a")),
            ("Issue", Value("it", url="https://github.com/o/r/issues/1")),
            ("Bad", Value("it", url="javascript:x")),
            ("Name", Value("`a` | b", code=True)),
        ),
        steps=(Step("Allow it:", Value("- a\n+ b", diff=True)),),
    )
    whole = place.body(message)
    assert_that(whole).contains("| [the guide](https://docs.example.org/a) |")
    assert_that(whole).contains("| [docs.example.org](https://docs.example.org/a) |")
    assert_that(whole).does_not_contain("](https://github.com")
    assert_that(whole).does_not_contain("](javascript")
    assert_that(whole).contains("```diff\n- a\n+ b\n```")
    assert_that(whole).contains("| 🏷️ **Name** | `` `a` \\| b `` |")


def test_a_part_is_a_table_under_its_heading_or_in_a_closed_fold() -> None:
    """Without columns a row is a label and its value."""
    rows = ((Value("a"), Value("b")), (Value("c"), Value("d")))
    message = Message(
        "Lint",
        Box.NOTE,
        "Done",
        parts=(
            Part("Open", rows, columns=("Tool", "Result")),
            Part("Shut", rows, fold=True),
        ),
    )
    whole = place.body(message)
    assert_that(whole).contains(
        "### Open\n\n| Tool | Result |\n| :-- | :-- |\n| a | b |"
    )
    assert_that(whole).contains("<details>\n<summary>Shut</summary>\n\n| | |")
    assert_that(whole).contains("| **a** | b |")


def test_the_last_part_gives_way_first_and_the_message_says_so() -> None:
    """The result and what to do always stay."""
    rows = tuple((Value(f"name {n}"), Value("y" * 200)) for n in range(200))
    message = Message(
        "Lint",
        Box.FAILED,
        "200 problems",
        facts=tuple((f"Fact {n}", Value("z" * 300)) for n in range(20)),
        steps=(Step("Fix them."),),
        parts=(Part("First", rows), Part("Last", rows, fold=True)),
    )
    whole = place.body(message, 60_000)
    assert_that(len(whole.encode())).is_less_than_or_equal_to(60_000)
    assert_that(whole).contains("**Shortened to fit into a comment:** Last")
    assert_that(whole).contains("name 199").contains("more rows")
    small = place.body(message, 4_000)
    assert_that(len(small.encode())).is_less_than_or_equal_to(4_000)
    assert_that(small).contains("200 problems").contains("Fix them.")
    assert_that(small).contains("Last, First, details")


def test_every_box_has_its_colour_and_icon() -> None:
    """A new kind of box must be known to each place."""
    for box in Box:
        whole = place.body(Message("T", box, "said"))
        assert_that(whole).contains(
            f"> [!{place.ALERTS[box]}]\n> **{place.ICONS[box]} said**"
        )


def test_send_writes_the_same_bytes_to_every_place(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The page and the comment are one text; an error line is for a red step."""
    page, comment = tmp_path / "page", tmp_path / "comment"
    message = Message("T", Box.FAILED, "It is wrong", steps=(Step("Do this."),))
    place.send(message, str(page), str(comment), red=True)
    assert_that(page.read_bytes()).is_equal_to(comment.read_bytes())
    assert_that(page.read_text("utf-8")).is_equal_to(place.body(message))
    said = capsys.readouterr().out
    assert_that(said).ends_with("::error title=T::It is wrong. Do this.\n")
    place.send(message, red=False)
    assert_that(capsys.readouterr().out).does_not_contain("::error")


def test_the_page_alone_gets_an_aside_or_one_line(tmp_path: Path) -> None:
    """The comment stays as it is, and a folder that is missing is made."""
    page, comment = tmp_path / "new/page", tmp_path / "new/comment"
    message = Message("T", Box.PASSED, "It is right")
    whole = place.body(message)
    place.send(message, str(page), str(comment), red=False, aside="Not posted.")
    assert_that(comment.read_text("utf-8")).is_equal_to(whole)
    place.send_line(message, str(page))
    line = place.one_line(message)
    assert_that(page.read_text("utf-8")).is_equal_to(f"{whole}\nNot posted.\n{line}")


def test_fields_of_the_caller_are_facts() -> None:
    """A link shows its host, a GitHub link no mention, a bad line its reason."""
    raw = (
        "Environment: staging\nDocs: https://docs.example.org/x\n"
        "Issue: https://github.com/o/r/issues/1\nbad\n"
    )
    rows, log = fields.read(raw)
    whole = place.body(Message("T", Box.PASSED, "Good", facts=tuple(rows)))
    assert_that(whole).contains("| 🌍 **Environment** | staging |")
    assert_that(whole).contains("[docs.example.org](https://docs.example.org/x)")
    assert_that(whole).contains("`https://github.com/o/r/issues/1`")
    assert_that(whole).contains("**comment-fields line 4**")
    assert_that(log[-1]).starts_with("::warning title=comment-fields::")
    assert_that(fields.read("")).is_equal_to(([], []))
    many, _ = fields.read("bad\n" * 40)
    assert_that(many[-1][1].text).is_equal_to("30 more lines not shown")
    broken, _ = fields.read("a: " + "x" * 9_000)
    assert_that(broken[0][1].text).starts_with("could not be read")


def test_the_shared_modules_know_nothing_about_tests() -> None:
    """They import each other and the libraries of all scripts, nothing else of ours."""
    for name in SHARED:
        tree = ast.parse((LIB / f"{name}.py").read_text("utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.level:
                names = [node.module] if node.module else [a.name for a in node.names]
                assert_that(SHARED).described_as(name).contains(*names)
            elif isinstance(node, ast.ImportFrom | ast.Import):
                words = ast.unparse(node)
                assert_that(words).described_as(name).does_not_match(r"\breport\b")

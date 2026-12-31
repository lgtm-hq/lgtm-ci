# SPDX-License-Identifier: MIT
"""How an untrusted XML report is refused, ``lib/testing/junit_cases.py`` (#1686).

There are two layers: the text check before parsing (strict UTF-8, no NUL byte, no
markup declaration in the prolog) and the handlers of the parser. Each is shown to
refuse hostile input on its own.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from types import ModuleType

import pytest
from assertpy import assert_that

HOSTILE = Path(__file__).resolve().parents[2] / "tests/fixtures/junit/reader"
XML_HEAD = '<?xml version="1.0" encoding="utf-8"?>\n'
OK_CASE = '<testcase classname="t" name="a"/>'
DOCTYPE_SUITE = (
    '<!DOCTYPE x [<!ENTITY e SYSTEM "file:///etc/passwd">]>\n'
    '<testsuite name="s" tests="1"><testcase classname="t" name="&e;"/></testsuite>\n'
)


@pytest.fixture(name="cases", scope="module")
def fixture_cases(load_script: Callable[[str], ModuleType]) -> ModuleType:
    """Load the module that every reader of XML uses."""
    return load_script("scripts/ci/lib/testing/junit_cases.py")


def _suite(cases: str, **totals: int) -> str:
    """Return a one-suite JUnit document holding ``cases``."""
    attrs = "".join(f' {key}="{value}"' for key, value in totals.items())
    return f'{XML_HEAD}<testsuite name="s"{attrs}>{cases}</testsuite>\n'


NOT_UTF8 = {
    "invalid UTF-8 byte": (
        XML_HEAD.encode() + b'<testsuite><testcase name="calf\xe9"/></testsuite>',
        "not UTF-8 (byte",
    ),
    "UTF-16 with a byte-order mark": (
        (XML_HEAD + DOCTYPE_SUITE).encode("utf-16"),
        "NUL byte",
    ),
    "UTF-16 LE without a byte-order mark": (
        DOCTYPE_SUITE.encode("utf-16-le"),
        "NUL byte",
    ),
    "UTF-16 BE without a byte-order mark": (
        DOCTYPE_SUITE.encode("utf-16-be"),
        "NUL byte",
    ),
    "UTF-32 without a byte-order mark": (
        DOCTYPE_SUITE.encode("utf-32-le"),
        "NUL byte",
    ),
}


@pytest.mark.parametrize("label", sorted(NOT_UTF8))
def test_text_that_is_not_utf8_is_refused_before_parsing(
    cases: ModuleType,
    label: str,
) -> None:
    """The first layer alone refuses every non-UTF-8 form, BOM or not."""
    raw, why = NOT_UTF8[label]
    with pytest.raises(cases.Unreadable, match=why.replace("(", r"\(")):
        cases.check_text(raw)


@pytest.mark.parametrize(
    "prolog",
    [
        "<!DOCTYPE t>",
        "  <!doctype t>",
        "<!-- <a --><!DOCTYPE t>",
        "<?pi <b ?><!ENTITY e 'x'>",
        "<?xml-stylesheet href='a'?>\n<!-- c -->\n<!DOCTYPE t>",
    ],
)
def test_prolog_scan_alone_refuses_declarations(cases: ModuleType, prolog: str) -> None:
    """Layer 1 skips comments and processing instructions, then finds the DOCTYPE."""
    raw = (XML_HEAD + prolog + "\n" + _suite(OK_CASE).removeprefix(XML_HEAD)).encode()
    with pytest.raises(cases.Unreadable, match="DOCTYPE or an entity"):
        cases.check_text(raw)


def test_prolog_scan_reads_past_a_byte_order_mark(cases: ModuleType) -> None:
    """A UTF-8 byte-order mark before the declaration does not hide a DOCTYPE."""
    raw = ("\ufeff" + XML_HEAD + "<!DOCTYPE t>\n").encode() + b"<testsuite/>"
    with pytest.raises(cases.Unreadable, match="DOCTYPE or an entity"):
        cases.check_text(raw)


@pytest.mark.parametrize(
    "name",
    [
        "entity-bomb.xml",
        "external-entity.xml",
        "parameter-entity.xml",
        "doctype-after-element-like-comment.xml",
    ],
)
def test_the_parser_refuses_entities_without_the_text_check(
    cases: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    name: str,
) -> None:
    """With the first layer switched off, the handlers still stop the parse."""
    monkeypatch.setattr(target=cases, name="check_text", value=lambda _raw: None)
    parser = cases.safe_parser(start=lambda *_: None, end=lambda *_: None)
    with pytest.raises(cases.Unreadable, match="DOCTYPE or an entity"):
        cases.parse_strict(parser=parser, raw=(HOSTILE / name).read_bytes())


def test_an_undeclared_entity_is_not_well_formed(cases: ModuleType) -> None:
    """Without a DOCTYPE an entity can only be one of XML's own."""
    raw = b'<?xml version="1.0"?><testsuite name="&r;"/>'
    parser = cases.safe_parser(start=lambda *_: None, end=lambda *_: None)
    with pytest.raises(cases.Unreadable, match="not well-formed XML"):
        cases.parse_strict(parser=parser, raw=raw)


def test_a_name_of_the_report_is_made_safe_for_a_reason(cases: ModuleType) -> None:
    """A reason is shown in a comment and a log, so no markup gets into it."""
    assert_that(cases.safe_name("a|b`c\n::error::d")).does_not_match(r"[|`\n]")

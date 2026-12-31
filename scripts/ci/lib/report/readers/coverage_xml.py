# SPDX-License-Identifier: MIT
"""Read coverage reports in XML safely: Cobertura and JaCoCo (#2123).

The safety is that of today's readers (``junit_cases.py``): strict UTF-8, no
entity is declared, expanded or fetched, and any DOCTYPE is refused. Both
formats declare one all the same, so exactly the inert declaration each tool
writes is blanked before the file is parsed. It is never resolved.

A report is read as a stream, because coverage of a large project is large:
``walk`` calls ``visit`` for every element with the names of the elements
around it.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from importlib import import_module
from typing import Any

from .values import Unreadable, xml

#: gcovr names the same DTD by its place in Cobertura's own repository.
GCOVR_DTD = (
    "https://github.com/cobertura/cobertura/blob/"
    "e5eea8679ebce047ec6ccdfdbf6cf2c14b376875/cobertura/src/site/htdocs/xml/"
    "coverage-04.dtd"
)
#: The DTDs Cobertura producers name, shared with today's reader.
_NAMED = sorted({*import_module("cobertura_rates").COBERTURA_DTDS, GCOVR_DTD})
_DTDS = "|".join(map(re.escape, _NAMED))
_SPACE = r"[ \t\r\n]"
COBERTURA = re.compile(
    rf"""<!DOCTYPE{_SPACE}+coverage{_SPACE}+SYSTEM{_SPACE}+(["'])({_DTDS})\1{_SPACE}*>"""
)
JACOCO = re.compile(
    rf"""<!DOCTYPE{_SPACE}+report{_SPACE}+PUBLIC{_SPACE}+"-//JACOCO//DTD Report """
    rf"""1\.[01]//EN"{_SPACE}+"report\.dtd"{_SPACE}*>"""
)
MAX_DEPTH = 64
#: What ``walk`` hands over: the elements from the root down, and the attributes.
Visit = Callable[[list[str], dict[str, str]], None]


def walk(
    raw: bytes,
    doctype: re.Pattern[str],
    visit: Visit,
    leave: Visit,
    text: Callable[[list[str], str], None] | None = None,
) -> None:
    """Parse a report and call ``visit`` at the start of every element.

    Args:
        raw: The content of the file.
        doctype: The one declaration the format's tools write.
        visit: Called with the path of the element and its attributes.
        leave: Called with the path of an element when it ends.
        text: Called with the path of an element and a piece of its text, by a
            reader that needs the text.
    """
    whole_text = xml.decode_strict(raw)
    inert: list[tuple[int, int]] = []

    def declaration(whole: str, at: int) -> int:
        """Accept the format's own DOCTYPE once, and remember where it is."""
        found = doctype.match(whole, at)
        if found is None or inert:
            raise Unreadable("the file declares a DOCTYPE that is not the format's own")
        inert.append(found.span())
        return found.end()

    xml.check_prolog(whole_text, declaration)
    for first, last in inert:
        whole_text = whole_text[:first] + " " * (last - first) + whole_text[last:]
    path: list[str] = []

    def start(name: str, attributes: dict[str, str]) -> None:
        """Hand an element on, with where it is."""
        path.append(name)
        if len(path) > MAX_DEPTH:
            raise Unreadable(f"elements nested deeper than {MAX_DEPTH}")
        visit(path, attributes)

    def end(_name: str) -> None:
        """Leave an element."""
        leave(path, {})
        path.pop()

    parser: Any = xml.safe_parser(start, end)
    if text is not None:
        parser.CharacterDataHandler = lambda piece: text(path, piece)
    xml.parse_strict(parser, whole_text.encode("utf-8"))

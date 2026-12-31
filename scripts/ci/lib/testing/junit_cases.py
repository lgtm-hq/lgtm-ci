#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# For license details, see the repository root LICENSE file.
"""Read one untrusted XML report safely (#1686).

The readers of JUnit and of coverage XML (``scripts/ci/lib/report/readers``) use it:
standard library only, Python 3.10 syntax.

Safety, in two layers. First, before parsing: the file is read only up to a
size limit, must be strict UTF-8 without a NUL byte (so UTF-16 and UTF-32 are
refused, with or without a byte-order mark), may declare no other encoding,
and is refused when its prolog (comments and processing instructions skipped)
holds a markup declaration such as a DOCTYPE or an entity. Second, the parser
is expat itself (what ElementTree uses underneath) with handlers that abort on
any DOCTYPE, entity declaration or external entity reference, parameter
entities off; so no entity is ever declared, expanded or fetched. Nesting
depth and the number of test cases are limited too.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any, NoReturn
from xml.parsers import expat

MAX_FILE_BYTES = 16 * 1024 * 1024
MAX_DEPTH = 32
#: Test cases per artifact (leg), shared across its files.
MAX_CASES = 50_000
_ENCODING_DECL = re.compile(r"""^<\?xml[^>]*\bencoding\s*=\s*["']([^"']*)["']""")
_UTF8_NAMES = {"utf-8", "utf8", "us-ascii", "ascii"}
_UNSAFE_NAME = re.compile(r"[^A-Za-z0-9._/ +@=:<>()-]")
_DECLARED = "the report declares a DOCTYPE or an entity"


class Unreadable(Exception):
    """The report cannot give trustworthy counts.

    ``cause`` is a fixed sentence naming a likely cause (#1853), kept apart so
    the reader's length limit on the message does not cut it.
    """

    def __init__(self, message: str, cause: str = "") -> None:
        super().__init__(message)
        self.cause = cause


def safe_name(text: str) -> str:
    """Return ``text`` fit for a job log line (no newlines, no markup)."""
    return _UNSAFE_NAME.sub("?", text)[:200]


def _refuse(*_args: object) -> NoReturn:
    """Expat handler: abort on any DOCTYPE, entity declaration or reference.

    Raises:
        Unreadable: Always.
    """
    raise Unreadable(_DECLARED)


#: Judges one ``<!`` declaration: returns the position after it or raises.
DeclarationHook = Callable[[str, int], int]


def check_prolog(text: str, declaration: DeclarationHook | None = None) -> None:
    """Raise when the prolog holds a markup declaration (DOCTYPE, ENTITY).

    Whitespace, comments and processing instructions are skipped; the scan
    stops at the first other markup, the root element in a valid report.
    ``declaration(text, pos)``, when given, judges a ``<!`` declaration at
    ``pos`` instead: it returns the position after it or raises (#1692,
    ``cobertura_rates.py`` allows one inert DOCTYPE).
    """
    pos = 0
    while True:
        while pos < len(text) and text[pos] in " \t\r\n":
            pos += 1
        if text.startswith("<?", pos):
            closer = "?>"
        elif text.startswith("<!--", pos):
            closer = "-->"
        elif text.startswith("<!", pos):
            if declaration is None:
                raise Unreadable(_DECLARED)
            pos = declaration(text, pos)
            continue
        else:
            return
        end = text.find(closer, pos + 2)
        if end < 0:
            return  # Unterminated: expat refuses the file as not well-formed.
        pos = end + len(closer)


def decode_strict(raw: bytes) -> str:
    """Return ``raw`` as text; raise unless it is strict UTF-8 without a NUL.

    A leading byte-order mark is dropped; a declared encoding other than
    UTF-8 is refused. Shared with ``cobertura_rates.py`` (#1692).
    """
    nul = raw.find(b"\x00")
    if nul >= 0:
        raise Unreadable(f"not UTF-8 text (a NUL byte at byte {nul})")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as error:
        raise Unreadable(f"not UTF-8 (byte {error.start})") from None
    text = text.removeprefix("\ufeff")
    declared = _ENCODING_DECL.match(text)
    if declared and declared.group(1).strip().lower() not in _UTF8_NAMES:
        raise Unreadable("the report declares an encoding other than UTF-8")
    return text


def check_text(raw: bytes) -> None:
    """Raise unless ``raw`` is strict UTF-8 with a prolog free of declarations."""
    check_prolog(decode_strict(raw))


def safe_parser(
    start: Callable[[str, dict[str, str]], None],
    end: Callable[[str], None],
    doctype: Callable[..., None] | None = None,
) -> Any:
    """Return an expat parser that never declares, expands or fetches an entity.

    Parameter entities are never read; any entity declaration, notation,
    external or skipped entity reference aborts; a DOCTYPE aborts unless
    ``doctype`` (an expat ``StartDoctypeDeclHandler``) accepts it.
    """
    parser = expat.ParserCreate(encoding="UTF-8")
    parser.SetParamEntityParsing(expat.XML_PARAM_ENTITY_PARSING_NEVER)
    # Typed loosely: each handler slot has its own signature, and _refuse
    # takes any arguments because it only ever raises.
    refuse: Any = _refuse
    parser.StartDoctypeDeclHandler = doctype or refuse
    parser.EntityDeclHandler = refuse
    parser.UnparsedEntityDeclHandler = refuse
    parser.NotationDeclHandler = refuse
    parser.ExternalEntityRefHandler = refuse
    parser.SkippedEntityHandler = refuse
    parser.StartElementHandler = start
    parser.EndElementHandler = end
    return parser


def parse_strict(parser: Any, raw: bytes) -> None:
    """Parse ``raw`` whole; a document that is not well-formed is Unreadable."""
    try:
        parser.Parse(raw, True)
    except expat.ExpatError as error:
        raise Unreadable(f"not well-formed XML (line {error.lineno})") from None

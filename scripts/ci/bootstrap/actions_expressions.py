#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# For license details, see the repository root LICENSE file.
"""Find secret reads and status functions in GitHub Actions expressions.

``egress_block_required.py`` must not miss a credential or a status function,
so this module reads expressions the way the runner does rather than with
pattern matching:

- ``${{ ... }}`` ends at the first ``}}`` outside a single-quoted string; a
  doubled ``''`` inside a string is a literal quote (actions/runner
  ``TemplateReader.cs``). ``format('{{"a":"{0}"}}', secrets.X)`` is one
  expression that reads ``secrets.X``.
- Context names and functions are case-insensitive (``ExpressionParser.cs``
  compares them with ``OrdinalIgnoreCase``): ``SECRETS.x`` reads ``secrets.X``
  and ``ALWAYS()`` is ``always()``.

Text the tokenizer cannot read with certainty (an unterminated ``${{`` or
string, a character outside the expression grammar) raises
:class:`ExpressionError`; callers treat that as unknown, never as safe.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

OPEN = "${{"
CLOSE = "}}"
# The functions whose explicit use replaces a job's implicit success() guard
# (actions/runner PipelineTemplateConverter.cs).
STATUS_FUNCTIONS = frozenset({"always", "cancelled", "failure", "success"})

_IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_-]*")
_NUMBER = re.compile(r"-?(?:0x[0-9A-Fa-f]+|[0-9]+(?:\.[0-9]*)?(?:[eE][+-]?[0-9]+)?)")
_OPERATORS = ("==", "!=", "<=", ">=", "&&", "||", "!", "<", ">", "(", ")", "[", "]")
_PUNCTUATION = (".", ",", "*")


class ExpressionError(ValueError):
    """Expression text that cannot be read with certainty."""


@dataclass(frozen=True)
class Token:
    """One expression token.

    Attributes:
        kind: ``identifier``, ``string``, ``number`` or ``symbol``.
        text: The token's text; an identifier keeps its spelling.
    """

    kind: str
    text: str


def _string_end(text: str, start: int) -> int:
    """Return the index after the single-quoted string opening at ``start``.

    Raises:
        ExpressionError: When the string is not terminated.
    """
    index = start + 1
    while index < len(text):
        if text[index] == "'":
            if text.startswith("''", index):
                index += 2
                continue
            return index + 1
        index += 1
    raise ExpressionError(f"unterminated string in {text!r}")


def embedded(text: str) -> list[str]:
    """Return the expressions embedded in a string as ``${{ ... }}``.

    Args:
        text: A workflow string value.

    Returns:
        The text between each ``${{`` and its closing ``}}``.

    Raises:
        ExpressionError: For a ``${{`` without its closing ``}}``.
    """
    found: list[str] = []
    index = text.find(OPEN)
    while index != -1:
        start = cursor = index + len(OPEN)
        while True:
            if cursor >= len(text):
                raise ExpressionError(f"unterminated expression in {text!r}")
            if text[cursor] == "'":
                cursor = _string_end(text, cursor)
            elif text.startswith(CLOSE, cursor):
                break
            else:
                cursor += 1
        found.append(text[start:cursor])
        index = text.find(OPEN, cursor + len(CLOSE))
    return found


def tokens(expression: str) -> list[Token]:
    """Split an expression into tokens.

    Args:
        expression: Expression text without ``${{ }}``.

    Returns:
        The tokens, string literals as one token each.

    Raises:
        ExpressionError: For text outside the expression grammar.
    """
    found: list[Token] = []
    index = 0
    while index < len(expression):
        char = expression[index]
        if char.isspace():
            index += 1
            continue
        if char == "'":
            end = _string_end(expression, index)
            found.append(Token("string", expression[index:end]))
            index = end
            continue
        match = _IDENTIFIER.match(expression, index) or _NUMBER.match(expression, index)
        if match:
            kind = "identifier" if match.re is _IDENTIFIER else "number"
            found.append(Token(kind, match.group()))
            index = match.end()
            continue
        symbols = (*_OPERATORS, *_PUNCTUATION)
        found_symbol = [op for op in symbols if expression.startswith(op, index)]
        symbol = found_symbol[0] if found_symbol else None
        if symbol is None:
            raise ExpressionError(f"unexpected {char!r} in {expression!r}")
        found.append(Token("symbol", symbol))
        index += len(symbol)
    return found


@dataclass(frozen=True)
class SecretReads:
    """The secrets an expression reads.

    Attributes:
        names: Secret names read by ``secrets.NAME``, upper-cased.
        whole: True when the expression can read any secret: ``secrets``
            indexed, filtered, passed to a function or used alone.
    """

    names: frozenset[str]
    whole: bool


def secret_reads(expression: str) -> SecretReads:
    """Return the secrets one expression reads.

    Args:
        expression: Expression text without ``${{ }}``.

    Returns:
        The named secrets and whether the whole context is read.

    Raises:
        ExpressionError: As :func:`tokens` does.
    """
    parts = tokens(expression)
    names: set[str] = set()
    whole = False
    for index, token in enumerate(parts):
        if token.kind != "identifier" or token.text.lower() != "secrets":
            continue
        if index and parts[index - 1].text == ".":
            continue  # A property named secrets, such as inputs.secrets.
        following = parts[index + 1 : index + 3]
        named = len(following) == 2 and following[0].text == "."
        if named and following[1].kind == "identifier":
            names.add(following[1].text.upper())
        else:
            whole = True
    return SecretReads(frozenset(names), whole)


def calls_status_function(condition: Any) -> bool:
    """Tell whether an ``if:`` may replace the implicit ``success()`` guard.

    Args:
        condition: A parsed ``if:`` value: a bare expression, a string with
            ``${{ }}``, a boolean or ``None``.

    Returns:
        True when the condition calls a status function, or cannot be read.
    """
    if condition is None or isinstance(condition, bool):
        return False
    text = str(condition)
    try:
        expressions = embedded(text) if OPEN in text else [text]
        parts = [token for expression in expressions for token in tokens(expression)]
    except ExpressionError:
        return True
    return any(
        token.kind == "identifier"
        and token.text.lower() in STATUS_FUNCTIONS
        and index + 1 < len(parts)
        and parts[index + 1].text == "("
        for index, token in enumerate(parts)
    )


def strings(value: Any) -> Iterator[str]:
    """Yield every string in a parsed YAML value, mapping keys included.

    Args:
        value: A parsed YAML value.

    Yields:
        Each string, as parsed (no reserialization).
    """
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield from strings(key)
            yield from strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from strings(item)


__all__ = [
    "ExpressionError",
    "SecretReads",
    "Token",
    "calls_status_function",
    "embedded",
    "secret_reads",
    "strings",
    "tokens",
]

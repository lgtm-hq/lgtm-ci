# SPDX-License-Identifier: MIT
"""Find explicit shell commands that interpret escapes in CI output."""

from __future__ import annotations

import re
from collections.abc import Iterator

# Keep quotes on arguments so printf can distinguish '$literal' from "$data".
# Match whole words before testing for a comment at the next word boundary.
_TOKEN = re.compile(
    r"(?P<comment>#[^\n]*)"
    r"|(?P<here>(?<!<)<<(?!<)-?[ \t]*(?:'[^'\n]+'|\"[^\"\n]+\"|\\?[\w.-]+))"
    r"|(?P<end>[\n;|&()\x60<>])"
    r"|(?P<word>(?:'[^']*'|\"(?:\\.|[^\"\\])*\"|\\.|[^\s;|&()\x60<>\\'\"])+)"
)
_PREFIX = re.compile(
    r"(?:run:|if|then|else|elif|do|while|until|!|\{|command|builtin|env|exec|"
    r"sudo|time|[A-Za-z_]\w*=.*)"
)
_CONVERSION = re.compile(r"%([-+ #0']*(?:\d+|\*)?(?:\.(?:\d*|\*))?)([%a-zA-Z])")
_EXPANSION = re.compile(r"\$[\w@*#?$!{(-]")


def _after_bodies(text: str, start: int, openers: list[str]) -> int:
    """Skip each heredoc through its delimiter, allowing tabs only for <<-."""
    for opener in openers:
        dash = opener.startswith("<<-")
        word = opener[3 if dash else 2 :].strip().strip("'\"\\")
        tabs = r"\t*" if dash else ""
        end = re.compile(rf"^{tabs}{re.escape(word)}$", re.MULTILINE).search(
            text, start
        )
        # An arithmetic shift may look like an opener but has no delimiter.
        if end:
            start = end.end()
    return start


def _commands(text: str) -> Iterator[tuple[int, list[str]]]:
    """Yield command offsets and raw words outside comments and heredoc bodies."""
    words: list[str] = []
    openers: list[str] = []
    start = cursor = 0
    while match := _TOKEN.search(text, cursor):
        cursor = match.end()
        lexeme = match.group()
        if match.lastgroup == "here":
            openers.append(lexeme)
        elif match.lastgroup == "end":
            if words:
                yield start, words
                words = []
            if lexeme == "\n" and openers:
                cursor = _after_bodies(text=text, start=cursor, openers=openers)
                openers.clear()
        elif match.lastgroup == "word":
            if not words:
                if _PREFIX.fullmatch(lexeme):
                    continue
                start = match.start()
            words.append(lexeme)
    if words:
        yield start, words


def _printf_expands(args: list[str]) -> bool:
    """Pair each argument with its conversion, including repeated formats."""
    if args[:1] == ["-v"]:
        args = args[2:]
    if args[:1] == ["--"]:
        args = args[1:]
    if not args or "%" not in args[0]:
        return False
    conversions: list[str] = []
    for flags, kind in _CONVERSION.findall(args[0]):
        if kind != "%":
            conversions.extend("*" * flags.count("*") + kind)
    if "b" not in conversions:
        return False
    for index, value in enumerate(args[1:]):
        if conversions[index % len(conversions)] == "b":
            unquoted = re.sub(r"'[^']*'|\\.", "", value)
            if _EXPANSION.search(unquoted):
                return True
    return False


def _interprets_escapes(words: list[str]) -> bool:
    """Check the literal command name and its options."""
    command = words[0].strip("'\"").rsplit("/", 1)[-1]
    if command == "printf":
        return _printf_expands(words[1:])
    options = [word.strip("'\"") for word in words[1:]]
    if command == "shopt":
        return "-s" in options and "xpg_echo" in options
    if command == "echo":
        for option in options:
            if not re.fullmatch("-[neE]+", option):
                break
            if "e" in option:
                return True
    return False


def escape_lines(text: str) -> Iterator[int]:
    """Yield original line numbers for commands that enable escape processing.

    Args:
        text: A shell script, installer template or inline block source.

    Yields:
        The first physical line of each offending command.
    """
    for offset, words in _commands(text.replace("\\\n", "  ")):
        if _interprets_escapes(words):
            yield text.count("\n", 0, offset) + 1

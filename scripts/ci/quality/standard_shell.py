# SPDX-License-Identifier: MIT
"""Find explicit shell commands that interpret escapes in CI output."""

from __future__ import annotations

import re
import sys
from collections.abc import Iterator
from pathlib import Path

try:
    from standard_shell_words import (
        _ansi_quote,
        _backtick_end,
        _backtick_offsets,
        _printf_expands,
        _static_word,
        _wrapped_command,
    )
except ImportError:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from standard_shell_words import (
        _ansi_quote,
        _backtick_end,
        _backtick_offsets,
        _printf_expands,
        _static_word,
        _wrapped_command,
    )

try:
    from standard_shell_case import (
        CasePatterns,
        _continuation_scope,
        _continuation_substitution,
        _parenthesis_quote,
    )
except ImportError:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from standard_shell_case import (
        CasePatterns,
        _continuation_scope,
        _continuation_substitution,
        _parenthesis_quote,
    )

# Keep quotes on arguments so printf can distinguish '$literal' from "$data".
# Match whole words before testing for a comment at the next word boundary.
_TOKEN = re.compile(
    r"(?P<comment>#[^\n]*)"
    r"|(?P<here>(?:\d+)?(?<!<)<<(?!<)-?[ \t]*"
    r"(?:'[^']*'|\"(?:\\.|[^\"\\])*\"|\\.|[^\s;|&()`<>\\'\"])+)"
    r"|(?P<redirect>&>>?|(?:\d+|\{[A-Za-z_]\w*\})?"
    r"(?:<<<|>>|<>|>&|<&|>\||[<>])(?!\())"
    r"|(?P<process>[<>]\(|\x60)"
    r"|(?P<end>[\n;|&()<>])"
    r"|(?P<word>(?:'[^']*'|\"(?:\\.|[^\"\\])*\"|\\.|[^\s;|&()\x60<>\\'\"])+)"
)
_PREFIX = re.compile(
    r"(?:run:|if|then|else|elif|do|while|until|!|\{|[A-Za-z_]\w*=[\s\S]*)"
)


def _after_bodies(text: str, start: int, openers: list[str]) -> int:
    """Skip each heredoc through its delimiter, allowing tabs only for <<-."""
    for opener in openers:
        opener = opener.lstrip("0123456789")
        dash = opener.startswith("<<-")
        word = _static_word(opener[3 if dash else 2 :].lstrip(" \t"))
        tabs = r"\t*" if dash else ""
        end = re.compile(rf"^{tabs}{re.escape(word)}$", re.MULTILINE).search(
            text, start
        )
        # An arithmetic shift may look like an opener but has no delimiter.
        if end:
            start = end.end()
            if start < len(text) and text[start] == "\n":
                start += 1
    return start


def _record_substitution(
    substitutions: list[tuple[int, int, str]], body: int, end: int, nested: bool
) -> None:
    """Record only outer substitutions; their bodies are scanned recursively."""
    if body >= 0 and not nested:
        substitutions.append((body, end, ""))


def _word_quote(
    text: str,
    cursor: int,
    quote: str,
    stack: list[tuple[str, int, list[str]]],
    substitutions: list[tuple[int, int, str]],
) -> int:
    """Consume literal ANSI quotes or executable backtick substitutions."""
    if not quote and text.startswith("$'", cursor):
        end: int = _ansi_quote(text, cursor)[1]
        return end
    if text[cursor] == "`" and quote != "'":
        end = _backtick_end(text, cursor)
        if not any(item[1] >= -1 for item in stack):
            escapes = "$`\\" + ('"' if quote == '"' else "")
            substitutions.append((cursor + 1, end, escapes))
        return min(end + 1, len(text))
    return cursor


def _open_substitution(
    text: str, cursor: int, quote: str, stack: list[tuple[str, int, list[str]]]
) -> int:
    """Enter executable code or two inert arithmetic parentheses."""
    if text.startswith("$((", cursor):
        stack.extend(((quote, -4, []), ("", -4, [])))
        return cursor + 3
    stack.append((quote, cursor + 2, []))
    return cursor + 2


def _word(text: str, start: int) -> tuple[int, list[tuple[int, int, str]]]:
    """Scan a word, retaining executable substitutions inside double quotes."""
    array = re.match(r"[A-Za-z_]\w*(?:\[[^\]\n]+\])?\+?=\(", text[start:])
    arithmetic = text.startswith("((", start)
    cursor = start + array.end() if array else start + 2 if arithmetic else start
    quote = ""
    boundary = bool(array)
    # Array (-3) and arithmetic (-4) data keep executable substitutions outermost.
    stack: list[tuple[str, int, list[str]]] = (
        [("", -3, [])] if array else [("", -4, [])] * 2 if arithmetic else []
    )
    substitutions: list[tuple[int, int, str]] = []
    cases = CasePatterns()
    while cursor < len(text):
        char = text[cursor]
        end = (
            _literal_end(
                text,
                cursor,
                boundary,
                stack[-1][2],
                stack[-1][1] == -4,
            )
            if stack and not quote
            else cursor
        )
        if end > cursor:
            boundary = char == "\n"
            cursor = end
            continue
        pattern = (not stack or stack[-1][1] >= -1) and cases.consume(
            text, cursor, len(stack), bool(quote)
        )
        if char == "\\" and quote != "'":
            boundary = False
            cursor += 2
            continue
        end = _word_quote(text, cursor, quote, stack, substitutions)
        if end > cursor:
            cursor, boundary = end, False
            continue
        if char == quote:
            quote = ""
        elif (quote != "'" and text.startswith("$(", cursor)) or (
            not quote and text[cursor : cursor + 2] in ("<(", ">(")
        ):
            cursor = _open_substitution(text, cursor, quote, stack)
            quote = ""
            boundary = True
            continue
        elif not quote and not pattern:
            if char in "'\"":
                quote = char
            elif char == "(" and stack:
                stack.append(("", -4 if stack[-1][1] == -4 else -1, []))
            elif char == ")" and stack:
                quote, body, _ = stack.pop()
                _record_substitution(
                    substitutions, body, cursor, any(item[1] >= -1 for item in stack)
                )
                if body == -3 or (arithmetic and not stack):
                    return cursor + 1, substitutions
                boundary = False
                cursor += 1
                continue
            elif not stack and (char.isspace() or char in ";|&()`<>"):
                break
        boundary = not quote and (char.isspace() or char in ";|&()`<>")
        cursor += 1
    return cursor, substitutions


def _nested_commands(
    text: str, substitutions: list[tuple[int, int, str]]
) -> Iterator[tuple[int, list[str]]]:
    """Restore offsets for commands executed inside word substitutions."""
    for body, end, escapes in substitutions:
        offsets: list[int] = []
        cursor = body
        while cursor < end:
            if (
                text[cursor] == "\\"
                and cursor + 1 < end
                and text[cursor + 1] in escapes
            ):
                cursor += 1
            offsets.append(cursor)
            cursor += 1
        decoded = "".join(text[index] for index in offsets)
        for offset, nested_words in _commands(decoded):
            yield offsets[offset], nested_words


def _command_prefix(words: list[str], lexeme: str) -> bool:
    """Recognize command prefixes, function headers and named coprocesses."""
    return bool(
        (not words and (_PREFIX.fullmatch(lexeme) or lexeme == "time"))
        or (
            lexeme == "{"
            and len(words) in (1, 2)
            and (words[0] == "coproc" or (len(words) == 2 and words[0] == "function"))
            and (words[0] == "coproc" or not any(char in words[-1] for char in "'\"\\"))
        )
    )


def _commands(text: str) -> Iterator[tuple[int, list[str]]]:
    """Yield command offsets and raw words outside comments and heredoc bodies."""
    words: list[str] = []
    openers: list[str] = []
    target = False
    start = cursor = 0
    groups: list[tuple[str, str]] = []
    timing = False
    while match := _TOKEN.search(text, cursor):
        cursor = match.end()
        lexeme = match.group()
        arithmetic = text.startswith("((", match.start())
        if match.lastgroup in ("word", "process") or arithmetic:
            cursor, substitutions = _word(text, match.start())
            lexeme = text[match.start() : cursor]
            yield from _nested_commands(text=text, substitutions=substitutions)
            if arithmetic:
                continue
        if match.lastgroup == "here" and not any(
            item[1] == "arithmetic" for item in groups
        ):
            openers.append(lexeme)
        elif match.lastgroup == "redirect":
            target = True
        elif match.lastgroup == "end":
            target = False
            _parenthesis_quote(
                lexeme, "", groups, text[match.start() - 1 : match.start()] == "("
            )
            timing = False
            if words:
                yield start, words
                words = []
            if lexeme == "\n" and openers:
                cursor = _after_bodies(text=text, start=cursor, openers=openers)
                openers.clear()
        elif match.lastgroup in ("word", "process"):
            if target:
                target = False
                continue
            timing = timing or (not words and lexeme == "time")
            if (timing and lexeme in ("-p", "--")) or _command_prefix(
                words=words, lexeme=lexeme
            ):
                words = []
                continue
            if not words:
                start = match.start()
            timing = False
            words.append(lexeme)
    yield from [(start, words)] if words else []


def _interprets_escapes(words: list[str]) -> bool:
    """Check the literal command name and its options."""
    if words and words[0] == "coproc":
        words = words[1:]
        while words and re.fullmatch(r"[A-Za-z_]\w*=[\s\S]*", words[0]):
            words = words[1:]
    words = _wrapped_command(words)
    if not words:
        return False
    command = _static_word(words[0]).rsplit("/", 1)[-1]
    if command == "printf":
        return bool(_printf_expands(words[1:]))
    options = [_static_word(word) for word in words[1:]]
    if command == "shopt":
        flags = "".join(option[1:] for option in options if option.startswith("-"))
        return "s" in flags and "o" not in flags and "xpg_echo" in options
    if command == "echo":
        for option in options:
            if not re.fullmatch("-[neE]+", option):
                break
            if "e" in option:
                return True
    return False


def _literal_end(
    text: str, cursor: int, boundary: bool, openers: list[str], arithmetic: bool = False
) -> int:
    """Keep comments and heredoc regions out of the continuation quote scan."""
    match = (
        _TOKEN.match(text, cursor)
        if text.startswith("<<", cursor) or (boundary and text[cursor] == "#")
        else None
    )
    if match and (
        match.lastgroup == "here" or (boundary and match.lastgroup == "comment")
    ):
        if match.lastgroup == "here" and not arithmetic:
            openers.append(match.group())
        return match.end()
    if text[cursor] == "\n" and openers:
        end = _after_bodies(text=text, start=cursor + 1, openers=openers)
        openers.clear()
        return end
    return cursor


def escape_lines(text: str) -> Iterator[int]:
    """Yield original line numbers for commands that enable escape processing.

    Args:
        text: A shell script, installer template or inline block source.

    Yields:
        The first physical line of each offending command.
    """
    # Shell removes continuations before tokenizing, even within command names.
    offsets: list[int] = []
    cursor = 0
    quote = ""
    quotes: list[tuple[str, str]] = []
    openers: list[str] = []
    boundary = True
    cases = CasePatterns()
    while cursor < len(text):
        char = text[cursor]
        executable = not quotes or quotes[-1][1] == ")"
        pattern = executable and cases.consume(text, cursor, len(quotes), bool(quote))
        if not quote and text.startswith("$'", cursor):
            _, end = _ansi_quote(text, cursor)
            offsets.extend(range(cursor, end))
            cursor, boundary = end, False
            continue
        end = (
            _literal_end(
                text,
                cursor,
                boundary,
                openers,
                not executable,
            )
            if not quote
            else cursor
        )
        if end > cursor:
            offsets.extend(range(cursor, end))
            boundary = text[cursor] == "\n"
            cursor = end
            continue
        if quote != "'" and char == "\\":
            if text[cursor : cursor + 2] != "\\\n":
                offsets.extend(range(cursor, min(cursor + 2, len(text))))
                boundary = False
            cursor += 2
            continue
        if char == "`" and quote != "'":
            end = min(_backtick_end(text, cursor) + 1, len(text))
            offsets.extend(_backtick_offsets(text=text, cursor=cursor, end=end))
            cursor, boundary = end, False
            continue
        if char == quote:
            quote = ""
        elif quote != "'" and text.startswith("$(", cursor):
            end = _continuation_substitution(text, cursor, quote, quotes)
            offsets.extend(range(cursor, end))
            cursor, quote, boundary = end, "", True
            continue
        elif not quote and char in "'\"":
            quote = char
        elif not quote and not pattern and (quotes or char == "("):
            quote = _continuation_scope(text, cursor, quote, quotes)
        boundary = not quote and (char.isspace() or char in ";|&()`<>")
        offsets.append(cursor)
        cursor += 1
    joined = "".join(text[index] for index in offsets)
    for offset, words in _commands(joined):
        if _interprets_escapes(words):
            yield text.count("\n", 0, offsets[offset]) + 1

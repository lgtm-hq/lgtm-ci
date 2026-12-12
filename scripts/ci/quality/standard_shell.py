# SPDX-License-Identifier: MIT
"""Find explicit shell commands that interpret escapes in CI output."""

from __future__ import annotations

import re
from collections.abc import Iterator

# Keep quotes on arguments so printf can distinguish '$literal' from "$data".
# Match whole words before testing for a comment at the next word boundary.
_TOKEN = re.compile(
    r"(?P<comment>#[^\n]*)"
    r"|(?P<here>(?:\d+)?(?<!<)<<(?!<)-?[ \t]*(?:'[^'\n]+'|\"[^\"\n]+\"|\\?[\w.-]+))"
    r"|(?P<redirect>&>>?|(?:\d+|\{[A-Za-z_]\w*\})?"
    r"(?:<<<|>>|<>|>&|<&|>\||[<>])(?!\())"
    r"|(?P<process>[<>]\(|\x60)"
    r"|(?P<end>[\n;|&()<>])"
    r"|(?P<word>(?:'[^']*'|\"(?:\\.|[^\"\\])*\"|\\.|[^\s;|&()\x60<>\\'\"])+)"
)
_PREFIX = re.compile(
    r"(?:run:|if|then|else|elif|do|while|until|!|\{|command|builtin|exec|"
    r"time|[A-Za-z_]\w*=.*)"
)
_CONVERSION = re.compile(r"%([-+ #0']*(?:\d+|\*)?(?:\.(?:\d*|\*))?)([%a-zA-Z])")
_EXPANSION = re.compile(r"\$[\w@*#?$!{(-]")


def _after_bodies(text: str, start: int, openers: list[str]) -> int:
    """Skip each heredoc through its delimiter, allowing tabs only for <<-."""
    for opener in openers:
        opener = opener.lstrip("0123456789")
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


def _backtick_end(text: str, cursor: int) -> int:
    """Find the closing unescaped backtick, independent of inner quotes."""
    cursor += 1
    while cursor < len(text):
        if text[cursor] == "\\":
            cursor += 2
        elif text[cursor] == "`":
            break
        else:
            cursor += 1
    return cursor


def _record_substitution(
    substitutions: list[tuple[int, int, str]], body: int, end: int, nested: bool
) -> None:
    """Record only outer substitutions; their bodies are scanned recursively."""
    if body >= 0 and not nested:
        substitutions.append((body, end, ""))


def _parenthesis_quote(char: str, quote: str, quotes: list[tuple[str, str]]) -> str:
    """Track grouping parentheses inside executable substitutions."""
    if char == "(":
        quotes.append(("", ")"))
    elif char == ")" and quotes[-1][1] == ")":
        return quotes.pop()[0]
    return quote


def _word(text: str, start: int) -> tuple[int, list[tuple[int, int, str]]]:
    """Scan a word, retaining executable substitutions inside double quotes."""
    cursor = start
    quote = ""
    boundary = False
    stack: list[tuple[str, int, list[str]]] = []
    substitutions: list[tuple[int, int, str]] = []
    while cursor < len(text):
        char = text[cursor]
        end = (
            _literal_end(text, cursor, boundary, stack[-1][2])
            if stack and not quote
            else cursor
        )
        if end > cursor:
            boundary = char == "\n"
            cursor = end
            continue
        if char == "\\" and quote != "'":
            boundary = False
            cursor += 2
            continue
        if char == "`" and quote != "'":
            end = _backtick_end(text, cursor)
            if not stack:
                escapes = "$`\\" + ('"' if quote == '"' else "")
                substitutions.append((cursor + 1, end, escapes))
            cursor = min(end + 1, len(text))
            continue
        if char == quote:
            quote = ""
        elif (quote != "'" and text.startswith("$(", cursor)) or (
            not quote and text[cursor : cursor + 2] in ("<(", ">(")
        ):
            stack.append((quote, cursor + 2, []))
            quote = ""
            boundary = True
            cursor += 2
            continue
        elif not quote:
            if char in "'\"":
                quote = char
            elif char == "(" and stack:
                stack.append(("", -1, []))
            elif char == ")" and stack:
                quote, body, _ = stack.pop()
                _record_substitution(substitutions, body, cursor, bool(stack))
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
    """Recognize command prefixes and an unquoted function NAME brace header."""
    return bool(
        (not words and _PREFIX.fullmatch(lexeme))
        or (
            lexeme == "{"
            and len(words) == 2
            and words[0] == "function"
            and not any(char in words[1] for char in "'\"\\")
        )
    )


def _commands(text: str) -> Iterator[tuple[int, list[str]]]:
    """Yield command offsets and raw words outside comments and heredoc bodies."""
    words: list[str] = []
    openers: list[str] = []
    target = False
    start = cursor = 0
    while match := _TOKEN.search(text, cursor):
        cursor = match.end()
        lexeme = match.group()
        if match.lastgroup in ("word", "process"):
            cursor, substitutions = _word(text, match.start())
            lexeme = text[match.start() : cursor]
            yield from _nested_commands(text=text, substitutions=substitutions)
        if match.lastgroup == "here":
            openers.append(lexeme)
        elif match.lastgroup == "redirect":
            target = True
        elif match.lastgroup == "end":
            target = False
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
            if _command_prefix(words=words, lexeme=lexeme):
                words = []
                continue
            if not words:
                start = match.start()
            words.append(lexeme)
    if words:
        yield start, words


def _expands(value: str) -> bool:
    """Find expansions outside single quotes, respecting escaped dollars."""
    quote = ""
    cursor = 0
    while cursor < len(value):
        char = value[cursor]
        if char == "\\" and quote != "'":
            cursor += 2
            continue
        if char == quote:
            quote = ""
        elif not quote and char in "'\"":
            quote = char
        elif quote != "'" and (char == "`" or _EXPANSION.match(value, cursor)):
            return True
        cursor += 1
    return False


def _static_word(value: str) -> str:
    """Remove shell quoting while preserving literal backslashes in quotes."""
    result: list[str] = []
    quote = ""
    cursor = 0
    while cursor < len(value):
        char = value[cursor]
        if char == "\\" and quote != "'" and cursor + 1 < len(value):
            following = value[cursor + 1]
            if not quote or following in '$`"\\\n':
                result.append(following)
                cursor += 2
                continue
        if char == quote:
            quote = ""
        elif not quote and char in "'\"":
            quote = char
        else:
            result.append(char)
        cursor += 1
    return "".join(result)


def _printf_expands(args: list[str]) -> bool:
    """Pair each argument with its conversion, including repeated formats."""
    if args and _static_word(args[0]) == "-v":
        args = args[2:]
    if args and _static_word(args[0]) == "--":
        args = args[1:]
    if not args or "%" not in args[0]:
        return False
    conversions: list[str] = []
    for flags, kind in _CONVERSION.findall(_static_word(args[0])):
        if kind != "%":
            conversions.extend("*" * flags.count("*") + kind)
    if "b" not in conversions:
        return False
    for index, value in enumerate(args[1:]):
        if conversions[index % len(conversions)] == "b" and _expands(value):
            return True
    return False


def _interprets_escapes(words: list[str]) -> bool:
    """Check the literal command name and its options."""
    words = _wrapped_command(words)
    if not words:
        return False
    command = _static_word(words[0]).rsplit("/", 1)[-1]
    if command == "printf":
        return _printf_expands(words[1:])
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


def _wrapped_command(words: list[str]) -> list[str]:
    """Skip env and sudo options, their operands and unquoted assignments."""
    while words and _static_word(words[0]).rsplit("/", 1)[-1] in ("env", "sudo"):
        wrapper = _static_word(words[0]).rsplit("/", 1)[-1]
        operands = (
            "-u --unset -C --chdir"
            if wrapper == "env"
            else "-u --user -g --group -h --host -p --prompt -C --close-from "
            "-T --command-timeout -r --role -t --type -D --chdir -R --chroot"
        ).split()
        words = words[1:]
        while words:
            option = _static_word(words[0])
            if option == "--":
                words = words[1:]
                break
            if re.fullmatch(r"[A-Za-z_]\w*=.*", words[0]):
                words = words[1:]
            elif option.startswith("-"):
                words = words[2 if option in operands else 1 :]
            else:
                break
        while words and re.fullmatch(r"[A-Za-z_]\w*=.*", words[0]):
            words = words[1:]
    return words


def _literal_end(text: str, cursor: int, boundary: bool, openers: list[str]) -> int:
    """Keep comments and heredoc regions out of the continuation quote scan."""
    match = (
        _TOKEN.match(text, cursor)
        if text.startswith("<<", cursor) or (boundary and text[cursor] == "#")
        else None
    )
    if match and (
        match.lastgroup == "here" or (boundary and match.lastgroup == "comment")
    ):
        if match.lastgroup == "here":
            openers.append(match.group())
        return match.end()
    if text[cursor] == "\n" and openers:
        end = _after_bodies(text=text, start=cursor + 1, openers=openers)
        openers.clear()
        return end
    return cursor


def _backtick_offsets(text: str, cursor: int, end: int) -> Iterator[int]:
    """Copy a backtick body without letting its quotes affect the outer scan."""
    while cursor < end:
        if text[cursor : cursor + 2] == "\\\n":
            cursor += 2
            continue
        yield cursor
        if text[cursor] == "\\" and cursor + 1 < end:
            cursor += 1
            yield cursor
        cursor += 1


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
    while cursor < len(text):
        char = text[cursor]
        end = _literal_end(text, cursor, boundary, openers) if not quote else cursor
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
            cursor = end
            boundary = False
            continue
        if char == quote:
            quote = ""
        elif quote != "'" and text.startswith("$(", cursor):
            quotes.append((quote, ")"))
            quote = ""
            offsets.extend((cursor, cursor + 1))
            cursor += 2
            boundary = True
            continue
        elif not quote and char in "'\"":
            quote = char
        elif not quote and quotes:
            quote = _parenthesis_quote(char, quote, quotes)
        boundary = not quote and (char.isspace() or char in ";|&()`<>")
        offsets.append(cursor)
        cursor += 1
    joined = "".join(text[index] for index in offsets)
    for offset, words in _commands(joined):
        if _interprets_escapes(words):
            yield text.count("\n", 0, offsets[offset]) + 1

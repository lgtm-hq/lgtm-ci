# SPDX-License-Identifier: MIT
"""Normalize shell words and executable wrapper chains."""

import re
from collections.abc import Iterator

_EXPANSION = re.compile(r"\$[\w@*#?$!{(-]")


def _ansi_quote(value: str, cursor: int) -> tuple[str, int]:
    """Decode a Bash ANSI-C quote without evaluating shell source."""
    result: list[str] = []
    cursor += 2
    end = cursor
    while end < len(value) and value[end] != "'":
        end += 2 if value[end] == "\\" else 1
    end = min(end, len(value))
    escapes = {
        "a": "\a",
        "b": "\b",
        "e": "\x1b",
        "E": "\x1b",
        "f": "\f",
        "n": "\n",
        "r": "\r",
        "t": "\t",
        "v": "\v",
        "\\": "\\",
        "'": "'",
        '"': '"',
    }
    while cursor < end:
        char = value[cursor]
        if char == "\\" and cursor + 1 < end:
            following = value[cursor + 1]
            match = re.match(r"[0-7]{1,3}", value[cursor + 1 : end])
            base = 8
            prefix = 1
            if following in "xuU":
                limit = {"x": 2, "u": 4, "U": 8}[following]
                match = re.match(rf"[0-9a-fA-F]{{1,{limit}}}", value[cursor + 2 : end])
                base = 16
                prefix = 2
            if match:
                code = int(match.group(), base)
                char = (
                    chr(code % 256 if base == 8 else code)
                    if code <= 0x10FFFF
                    else "\ufffd"
                )
                cursor += prefix + len(match.group())
                result.append(char)
                continue
            if following == "c" and cursor + 2 < end:
                # Bash controls only the first byte, leaving UTF-8 suffix bytes intact.
                encoded = value[cursor + 2].encode("utf-8", errors="surrogateescape")
                control = 127 if encoded[0] == ord("?") else encoded[0] & 31
                char = (bytes([control]) + encoded[1:]).decode(
                    "utf-8", errors="surrogateescape"
                )
                cursor += 4 if value[cursor + 2 : cursor + 4] == "\\\\" else 3
                result.append(char)
                continue
            char = escapes.get(following, "\\" + following)
            cursor += 1
        result.append(char)
        cursor += 1
    return "".join(result).split("\0", 1)[0], min(end + 1, len(value))


def _static_word(value: str) -> str:
    """Remove shell quoting while preserving literal backslashes in quotes."""
    result: list[str] = []
    quote = ""
    cursor = 0
    while cursor < len(value):
        char = value[cursor]
        if not quote and value.startswith("$'", cursor):
            literal, cursor = _ansi_quote(value, cursor)
            result.append(literal)
            continue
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


def _wrapped_command(words: list[str]) -> list[str]:
    """Skip execution wrappers, their options, operands and assignments."""
    while words and _static_word(words[0]).rsplit("/", 1)[-1] in (
        "env",
        "sudo",
        "command",
        "builtin",
        "exec",
        "time",
    ):
        wrapper = _static_word(words[0]).rsplit("/", 1)[-1]
        words = words[1:]
        if wrapper in ("command", "builtin", "exec", "time"):
            words = _command_options(words, wrapper)
            continue
        operands = (
            "-u --unset -C --chdir"
            if wrapper == "env"
            else "-u --user -g --group -h --host -p --prompt -C --close-from "
            "-T --command-timeout -r --role -t --type -D --chdir -R --chroot"
        ).split()
        while words:
            option = _static_word(words[0])
            if option == "--":
                words = words[1:]
                break
            if re.fullmatch(r"[A-Za-z_]\w*=[\s\S]*", _static_word(words[0])):
                words = words[1:]
            elif option.startswith("-"):
                words = words[2 if option in operands else 1 :]
            else:
                break
        while words and re.fullmatch(r"[A-Za-z_]\w*=[\s\S]*", _static_word(words[0])):
            words = words[1:]
    return words


def _expands(value: str) -> bool:
    """Find expansions outside single quotes, respecting escaped dollars."""
    quote = ""
    cursor = 0
    while cursor < len(value):
        char = value[cursor]
        if not quote and value.startswith("$'", cursor):
            _, cursor = _ansi_quote(value, cursor)
            continue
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


def _command_options(words: list[str], wrapper: str) -> list[str]:
    """Consume command execution flags, excluding command introspection."""
    while words and (option := _static_word(words[0])).startswith("-"):
        words = words[1:]
        if wrapper == "command" and re.fullmatch(r"-[pVv]+", option):
            if "v" in option or "V" in option:
                return []
        elif wrapper == "exec" and re.fullmatch(r"-(?:[cl]+|[cl]*a.*)", option):
            if re.fullmatch(r"-[cl]*a", option):
                words = words[1:]
        elif wrapper == "time" and option == "-p":
            continue
        elif option != "--":
            return []
        if option == "--":
            break
    return words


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


_CONVERSION = re.compile(r"%([-+ #0']*(?:\d+|\*)?(?:\.(?:\d*|\*))?)([%a-zA-Z(])")


def _printf_conversions(format_word: str) -> Iterator[str]:
    """Consume date formats as one operand, ignoring their nested directives."""
    closers: dict[int, int] = {}
    openings: list[int] = []
    for index, char in enumerate(format_word):
        if char == "(":
            openings.append(index)
        elif char == ")" and openings:
            closers[openings.pop()] = index
    cursor = 0
    while match := _CONVERSION.search(format_word, cursor):
        flags, kind = match.groups()
        cursor = match.end()
        if kind == "(":
            end = closers.get(cursor - 1)
            if end is None or format_word[end + 1 : end + 2] != "T":
                # Bash warns, consumes stars, and resumes just after the opening.
                yield from "*" * flags.count("*")
                continue
            cursor = end + 2
            kind = "T"
        if kind != "%":
            yield from "*" * flags.count("*") + kind


def _printf_expands(args: list[str]) -> bool:
    """Pair each argument with its conversion, including repeated formats."""
    while args and _static_word(args[0]).startswith("-v"):
        args = args[2 if _static_word(args[0]) == "-v" else 1 :]
    if args and _static_word(args[0]) == "--":
        args = args[1:]
    if not args or "%" not in _static_word(args[0]):
        return False
    conversions = list(_printf_conversions(_static_word(args[0])))
    if "b" not in conversions:
        return False
    for index, value in enumerate(args[1:]):
        if conversions[index % len(conversions)] == "b" and _expands(value):
            return True
    return False

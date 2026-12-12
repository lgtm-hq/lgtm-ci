# SPDX-License-Identifier: MIT
"""Normalize shell words and executable wrapper chains."""

import re

_EXPANSION = re.compile(r"\$[\w@*#?$!{(-]")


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


def _wrapped_command(words: list[str]) -> list[str]:
    """Skip env and sudo options, their operands and unquoted assignments."""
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
            if re.fullmatch(r"[A-Za-z_]\w*=.*", _static_word(words[0])):
                words = words[1:]
            elif option.startswith("-"):
                words = words[2 if option in operands else 1 :]
            else:
                break
        while words and re.fullmatch(r"[A-Za-z_]\w*=.*", _static_word(words[0])):
            words = words[1:]
    return words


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

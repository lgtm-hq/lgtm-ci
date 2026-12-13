# SPDX-License-Identifier: MIT
"""Track case grammar independently for each executable parenthesis scope."""

import re


class CasePatterns(dict[int, tuple[list[str], bool, int]]):
    """Distinguish case arm parentheses from executable scope delimiters."""

    def consume(self, text: str, cursor: int, depth: int, quoted: bool) -> bool:
        """Return whether the current parenthesis belongs to a case pattern."""
        for level in list(self):
            if level > depth:
                del self[level]
        cases, command, end = self.get(depth, ([], True, 0))
        char = text[cursor]
        pattern = False
        if cursor < end:
            return False
        if quoted or char in "'\"\\":
            if cases and cases[-1] == "subject":
                cases[-1] = "in"
            command = False
        elif char.isspace():
            command = command or char == "\n"
        elif cases and cases[-1] == "pattern" and char in "()":
            pattern = True
            if char == ")":
                cases[-1] = "body"
                command = True
        elif text.startswith((";;", ";&"), cursor) and cases:
            cases[-1] = "pattern"
            end = cursor + (3 if text.startswith(";;&", cursor) else 2)
            command = True
        elif char in ";|&()":
            command = True
        else:
            match = re.match(r"[^\s;|&()<>`'\"\\]+", text[cursor:])
            word = match.group() if match else char
            end = cursor + len(word)
            self._word(cases, word, command)
            command = word in ("then", "else", "elif", "do", "if", "!", "{")
        self[depth] = cases, command, end
        return pattern

    @staticmethod
    def _word(cases: list[str], word: str, command: bool) -> None:
        """Advance reserved words only where the case grammar permits them."""
        if cases and cases[-1] == "subject":
            cases[-1] = "in"
        elif cases and cases[-1] == "in" and word == "in":
            cases[-1] = "pattern"
        elif cases and word == "esac" and (command or cases[-1] == "pattern"):
            cases.pop()
        elif command and word == "case" and (not cases or cases[-1] == "body"):
            cases.append("subject")


def _parenthesis_quote(
    char: str, quote: str, quotes: list[tuple[str, str]], arithmetic: bool
) -> str:
    """Track grouping parentheses inside executable substitutions."""
    if char == "(":
        quotes.append(("", "arithmetic" if arithmetic else ")"))
    elif char == ")" and quotes and quotes[-1][1] in (")", "arithmetic"):
        return quotes.pop()[0]
    return quote


def _continuation_scope(
    text: str, cursor: int, quote: str, scopes: list[tuple[str, str]]
) -> str:
    """Keep inert array/arithmetic groups distinct from executable scopes."""
    if text[cursor] == "(":
        kind = scopes[-1][1] if scopes else ")"
        if text[cursor - 1 : cursor] in ("<", ">"):
            kind = ")"
        elif text.startswith("((", cursor) or text[cursor - 1 : cursor] == "(":
            kind = "arithmetic"
        elif re.search(r"[A-Za-z_]\w*(?:\[[^\]\n]+\])?\+?=$", text[:cursor]):
            kind = "array"
        scopes.append(("", kind))
    elif text[cursor] == ")" and scopes:
        return scopes.pop()[0]
    return quote


def _continuation_substitution(
    text: str, cursor: int, quote: str, scopes: list[tuple[str, str]]
) -> int:
    """Enter command code or both parentheses of arithmetic expansion."""
    arithmetic = text.startswith("$((", cursor)
    scopes.append((quote, "arithmetic" if arithmetic else ")"))
    if arithmetic:
        scopes.append(("", "arithmetic"))
    return cursor + (3 if arithmetic else 2)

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
        parent = scopes[-1][1] if scopes else ")"
        kind = _group_kind(text=text, cursor=cursor, parent=parent)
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


def _group_kind(text: str, cursor: int, parent: str) -> str:
    """Classify grouping without treating arithmetic operators as shell syntax."""
    if parent == "arithmetic":
        return parent
    if text[cursor - 1 : cursor] in ("<", ">"):
        return ")"
    if text.startswith("((", cursor) or text[cursor - 1 : cursor] == "(":
        return "arithmetic"
    if re.search(r"[A-Za-z_]\w*(?:\[[^\]\n]+\])?\+?=$", text[:cursor]):
        return "array"
    return parent


def _record_substitution(
    substitutions: list[tuple[int, int, str]], body: int, end: int, nested: bool
) -> None:
    """Record only outer substitutions; their bodies are scanned recursively."""
    if body >= 0 and not nested:
        substitutions.append((body, end, ""))


def _process_substitution(text: str, cursor: int, quote: str, arithmetic: bool) -> bool:
    """Recognize executable process substitutions outside arithmetic operands."""
    return not quote and not arithmetic and text[cursor : cursor + 2] in ("<(", ">(")


def _open_substitution(
    text: str, cursor: int, quote: str, stack: list[tuple[str, int, list[str]]]
) -> int:
    """Enter executable code or two inert arithmetic parentheses."""
    if text.startswith("$((", cursor):
        stack.extend(((quote, -4, []), ("", -4, [])))
        return cursor + 3
    stack.append((quote, cursor + 2, []))
    return cursor + 2

# SPDX-License-Identifier: MIT
"""The rules for a title, as amannn/action-semantic-pull-request has them (#2209).

The action decides; this is only for a title we want to show as an example. It follows
``src/validatePrTitle.js`` of the pinned commit and the header pattern of
``conventional-changelog-conventionalcommits``, in the same order.
"""

from __future__ import annotations

import difflib
import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass

from .markup import visible

#: What an author means who writes another word than a type.
MEANT = {
    "feature": "feat",
    "bug": "fix",
    "bugfix": "fix",
    "hotfix": "fix",
    "fixes": "fix",
    "fixed": "fix",
    "doc": "docs",
    "documentation": "docs",
    "tests": "test",
    "performance": "perf",
}
NUMBER = re.compile(r"0*([0-9]+)")
HEADER = re.compile(r"(\w*)(?:\((.*)\))?!?: (.*)", re.ASCII)
#: A type, a scope and a subject, also where a space or the case is wrong.
_LOOSE = re.compile(r"\s*(\w+)\s*(?:\(([^()]*)\))?\s*(!?)\s*:\s*(.*)", re.DOTALL)
_PLAIN = re.compile(r"[\w./-]+")


@dataclass(frozen=True)
class Rules:
    """What a project allows.

    Attributes:
        types: The allowed types; each can be a pattern.
        scopes: The allowed scopes, or none for any; each can be a pattern.
        needs_scope: Whether a scope is required.
        limit: Most characters of a title; 0 or nothing for no limit.
    """

    types: tuple[str, ...] = ()
    scopes: tuple[str, ...] = ()
    needs_scope: bool = False
    limit: str = ""

    @property
    def most(self) -> int:
        """Return the limit, or 0 when there is none; zeros before it do not count."""
        known = NUMBER.fullmatch(self.limit)
        # No title has a billion characters, and Python reads only so many digits.
        return int(known[1][:9]) if known else 0

    def allow(self, title: str) -> bool:
        """Tell whether a title keeps every rule."""
        kind, scope, subject = parts(title)
        if not kind or not subject or not _one_of(kind, self.types):
            return False
        if self.needs_scope and not scope:
            return False
        given = [one.strip() for one in scope.split(",")] if scope else []
        if self.scopes and not all(_one_of(one, self.scopes) for one in given):
            return False
        return not self.most or len(title) <= self.most


def parts(title: str) -> tuple[str, str, str]:
    """Return the type, the scope and the subject the action reads, or nothing."""
    match = HEADER.fullmatch(title)
    kind, scope, subject = match.groups() if match else ("", "", "")
    return kind, scope or "", subject


def example(title: str, rules: Rules) -> str:
    """Return a title that keeps every rule, made from this one, or nothing.

    Nothing is made up: what changes is always in the author's own words, and a type or
    a scope is one the project allows.
    """
    match = _LOOSE.fullmatch(title)
    if match:
        word, scope, mark, subject = match.groups()
    else:
        word, _, subject = visible(title).partition(" ")
        scope = mark = ""
        if not _near(word, rules.types):
            word, subject = "", title
    subject = visible(subject)
    for kind in _kinds(word, rules.types):
        for one in _scopes((scope or "").strip(), rules):
            made = f"{kind}{f'({one})' if one else ''}{mark}: {subject}"
            if rules.allow(made):
                return made
    return ""


def _one_of(word: str, allowed: Sequence[str]) -> bool:
    """Tell whether a word is allowed; a pattern Python cannot read allows nothing."""
    for pattern in allowed:
        try:
            if re.fullmatch(f"(?:{pattern})", word, re.ASCII):
                return True
        except re.error:
            continue
    return False


def _kinds(word: str, allowed: Sequence[str]) -> Iterator[str]:
    """Yield the types that can be meant, the most likely first."""
    low = word.lower()
    yield from (_near(word, allowed), MEANT.get(low, low), "fix", *_plain(allowed))


def _scopes(scope: str, rules: Rules) -> Iterator[str]:
    """Yield the scope as it is, a close one, none, and those that are allowed."""
    yield from (scope, _near(scope, rules.scopes), "", *_plain(rules.scopes))


def _near(word: str, allowed: Sequence[str]) -> str:
    """Return the allowed word that is meant, or nothing."""
    low = word.strip().lower()
    plain = {one.lower(): one for one in _plain(allowed)}
    close = difflib.get_close_matches(MEANT.get(low, low), plain, n=1, cutoff=0.75)
    return plain[close[0]] if close else ""


def _plain(allowed: Sequence[str]) -> list[str]:
    """Return the allowed words that are no pattern."""
    return [one for one in allowed if _PLAIN.fullmatch(one)]

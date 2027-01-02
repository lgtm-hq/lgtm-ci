# SPDX-License-Identifier: MIT
"""The title of a pull request: what was found and how it is said (#2209).

``amannn/action-semantic-pull-request`` checks the format and explains itself in one
sentence. ``FOUND`` knows its sentences; a test compares them with its source. Any other
failure is one of the check itself, for example when GitHub did not answer, and says
nothing about the title.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, replace

from .markup import visible, with_icon
from .message import Box, Message, Part, Step, Value
from .title_rules import NUMBER, Rules, example, parts

UNREAD = (
    "The current title could not be read from GitHub, so a change during this check may"
    " be missed."
)
SPECIFICATION = "https://www.conventionalcommits.org/en/v1.0.0/"
_IN = r'found in pull request title "(?P<title>.*)"\.'
_ONE_OF = r"Scope must match one of: .*"
#: The sentences of the action, and which problem each one is.
FOUND = {
    "no-type": re.compile(
        rf"No release type {_IN} Add a prefix .*",
        re.DOTALL,
    ),
    "no-subject": re.compile(rf"No subject {_IN}", re.DOTALL),
    "type": re.compile(
        rf'Unknown release type "(?P<word>.*?)" {_IN}\n\nAvailable types:.*', re.DOTALL
    ),
    "no-scope": re.compile(rf"No scope {_IN}(?: {_ONE_OF})?", re.DOTALL),
    "scope": re.compile(rf'Unknown scopes? "(?P<word>.*?)" {_IN} {_ONE_OF}', re.DOTALL),
}


@dataclass(frozen=True)
class Facts:
    """What the workflow knows after the check of the format.

    Attributes:
        event: The title of the event, an old one when the run is started again.
        before: The title GitHub had before the check, or None when it did not answer.
        now: The title GitHub has after it, or None.
        outcome: How the step with the check ended.
        reason: What that step says about its failure.
        judged: The type, the scope and the subject it found.
        rules: What the project allows.
    """

    event: str
    before: str | None
    now: str | None
    outcome: str
    reason: str = ""
    judged: tuple[str, str, str] = ("", "", "")
    rules: Rules = Rules()


@dataclass(frozen=True)
class Decision:
    """What is true of one title.

    ``title`` is the one the format, the length and the message are about, or None when
    it is not known which one was checked. ``problem`` is a key of ``FOUND``, "changed"
    when the title was edited during the run, "unchecked" when the format was not
    checked, or nothing. ``over`` counts the characters that are too many. ``unread``
    says that GitHub did not answer our own question for the title.
    """

    title: str | None
    problem: str = ""
    word: str = ""
    over: int = 0
    unread: bool = False

    @property
    def passed(self) -> bool:
        """Tell whether nothing is known to be wrong with the title."""
        return not self.problem and not self.over

    @property
    def verified(self) -> bool:
        """Tell whether this is a verdict about a title that is known."""
        return self.problem != "changed" and not (self.passed and self.title is None)


def decide(facts: Facts) -> Decision:
    """Return what is wrong with the title, or that nothing is.

    The action reads the title from GitHub itself. What it says counts only for the
    title it is about. On a failure its sentence has that title. On a success it is the
    title before and after the check, when both are the same to the letter: the outputs
    of the action leave out a "!" and blanks.

    GitHub may not answer our own question. When the action still names the title, its
    verdict counts and the message says so. Without any answer only the format is known,
    for the title can have a "!" that nobody saw: that passes when no length is set, and
    fails closed as "unchecked" when one is, for the length cannot be checked (#2276).
    """
    said = [one for one in (facts.before, facts.now) if one is not None]
    if len({*said}) > 1:
        return Decision(None, "changed")
    found = _right(facts, said) if facts.outcome == "success" else _wrong(facts, said)
    length = len(found.title or "")
    if found.title is None and found.passed:
        kind, scope, subject = facts.judged
        length = len(f"{kind}{f'({scope})' if scope else ''}: {subject}")
    if found.problem == "changed" or not facts.rules.most:
        return found
    over = max(length - facts.rules.most, 0)
    if found.title is None and found.passed and not over:
        return replace(found, problem="unchecked")
    return replace(found, over=over)


def _wrong(facts: Facts, said: Sequence[str]) -> Decision:
    """Return what the action found wrong, and with which title."""
    unread = facts.now is None
    for problem, sentence in FOUND.items():
        if match := sentence.fullmatch(facts.reason):
            known = match.groupdict()
            if {*said} - {known["title"]}:
                return Decision(None, "changed")
            word = known.get("word", "")
            return Decision(known["title"], problem, word, unread=unread)
    return Decision(facts.now, "unchecked", unread=unread)


def _right(facts: Facts, said: Sequence[str]) -> Decision:
    """Return which title the action found right; ``said`` holds one at most."""
    kind, _, subject = facts.judged
    if not kind or not subject:
        return Decision(None, "unchecked", unread=facts.now is None)
    if any(_plain(parts(one)) != _plain(facts.judged) for one in said):
        return Decision(None, "changed")
    before = facts.event if facts.before is None else facts.before
    certain = facts.now is not None and before == facts.now
    return Decision(said[0] if said else None, unread=not certain)


def _plain(found: tuple[str, str, str]) -> tuple[str, ...]:
    """Return the parts of a title without the spaces an output can lose."""
    return tuple(visible(one) for one in found)


def message(
    name: str,
    facts: Facts,
    decision: Decision,
    own: Sequence[tuple[str, Value]] = (),
) -> Message:
    """Return the message about the title.

    Args:
        name: The name of the check, which is the heading.
        facts: What the workflow knows.
        decision: What is true of the title.
        own: Fields of the caller.
    """
    unknown = decision.problem in ("unchecked", "changed")
    results = [_result(facts, decision)] if decision.problem else []
    if decision.over:
        many = f"{decision.over} character{'' if decision.over == 1 else 's'} too long"
        many = many if decision.title is not None or unknown else f"at least {many}"
        # What is known of the title goes before what is not.
        results.insert(0 if unknown else 1, f"The title is {many}")
    box = Box.ATTENTION if unknown and not decision.over else Box.FAILED
    if decision.passed:
        what = "title" if decision.title is not None else "format of the title"
        box, results = Box.PASSED, [f"The {what} is right"]
    return Message(
        with_icon(name or "Pull request title", "📝"),
        box,
        results[0],
        said=" ".join(f"{one}." for one in results[1:]) or _said(facts, decision),
        facts=(*_facts(facts, decision), *own),
        steps=_steps(facts, decision),
        parts=() if decision.passed or unknown else (_built(facts),),
    )


def _unread_length(facts: Facts, decision: Decision) -> bool:
    """Tell whether only the length is unchecked, for GitHub did not give the title."""
    kind, _, subject = facts.judged
    unchecked = decision.problem == "unchecked" and facts.outcome == "success"
    return unchecked and bool(kind and subject)


def _result(facts: Facts, decision: Decision) -> str:
    """Return the problem with the format in a few words."""
    if _unread_length(facts, decision):
        return "The length of the title could not be checked"
    empty = not visible(decision.title or "")
    return {
        "no-type": f"The title {'is empty' if empty else 'does not start with a type'}",
        "no-subject": "The title does not say what changes",
        "type": f"“{decision.word}” is not an allowed type",
        "no-scope": "The title has no scope",
        "scope": f"“{decision.word}” is not an allowed scope",
        "changed": "The title was changed during this check",
        "unchecked": (
            "The format could not be checked"
            if decision.over
            else "The title could not be checked"
        ),
    }[decision.problem]


def _said(facts: Facts, decision: Decision) -> str:
    """Return the sentence beside a single result."""
    if decision.passed:
        return UNREAD if decision.unread else ""
    if _unread_length(facts, decision):
        return "The format of the title is right, but a length limit is set."
    if decision.problem == "changed":
        return "A new run judges the new title."
    if decision.problem == "unchecked":
        return "The check itself failed, so this says nothing about the title."
    if decision.problem:
        return "It needs the form type(scope): what changes."
    return "Its format is right."


def _facts(facts: Facts, decision: Decision) -> list[tuple[str, Value]]:
    """Return the title, and what the problem is about."""
    title, problem, rows = decision.title, decision.problem, []
    if title is not None:
        rows = [("✏️ Title", Value(title or "(empty)", code=bool(title)))]
    if decision.over:
        most = facts.rules.most
        length = f"{most + decision.over} characters, at most {most} are allowed"
        length = length if title is not None else f"at least {length}"
        rows.append(("📏 Length", Value(length)))
    elif facts.rules.limit and not NUMBER.fullmatch(facts.rules.limit):
        rows.append(("⚠️ Length", Value("not checked: max-length is no number")))
    if problem in ("no-type", "type"):
        rows.append(("🔖 Allowed types", Value(", ".join(facts.rules.types))))
    if problem in ("no-scope", "scope") and facts.rules.scopes:
        rows.append(("🔖 Allowed scopes", Value(", ".join(facts.rules.scopes))))
    if problem == "unchecked":
        reason = facts.reason.strip() or "The check gave no reason"
        if _unread_length(facts, decision):
            reason = "GitHub did not return the title, so its length is unknown"
        elif facts.outcome == "success":
            reason = "It is not certain which title was checked"
        rows.append(("🔍 Reason", Value(reason)))
    if decision.unread and not decision.passed:
        rows.append(("🔍 Note", Value(UNREAD)))
    return rows


def _steps(facts: Facts, decision: Decision) -> tuple[Step, ...]:
    """Return what the author does next."""
    if decision.passed:
        return ()
    if decision.problem == "changed":
        return (Step("Wait for the new run. If none starts, run this job again."),)
    if decision.problem == "unchecked":
        again = Step("Run this job again. The log of the job has more.")
        return (Step(_shorter(facts)), again) if decision.over else (again,)
    if not decision.problem:
        return (Step(_shorter(facts)),)
    if right := example(decision.title or "", facts.rules):
        shown = Value(right, code=True)
        return (Step("Change the title, for example to:", shown),)
    form = (
        "type(scope): what changes" if facts.rules.needs_scope else "type: what changes"
    )
    most = f" Use at most {facts.rules.most} characters." if facts.rules.most else ""
    words = f"Change the title to the form “{form}”.{most}"
    return (Step(f"{words} The allowed types and scopes are listed below."),)


def _shorter(facts: Facts) -> str:
    """Return what to do about the length."""
    return f"Shorten the title to {facts.rules.most} characters."


def _built(facts: Facts) -> Part:
    """Return how a title is built."""
    scopes = ", ".join(facts.rules.scopes) or "any word"
    needed = "required" if facts.rules.needs_scope else "optional"
    rows = (
        (Value("Type"), Value(", ".join(facts.rules.types))),
        (Value("Scope"), Value(f"{needed}, in brackets: {scopes}")),
        (Value("!"), Value("before the colon, when the change breaks something")),
        (Value("Rules"), Value("Conventional Commits", url=SPECIFICATION)),
    )
    return Part("How a title is built: type(scope): what changes", rows, fold=True)

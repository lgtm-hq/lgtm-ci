# SPDX-License-Identifier: MIT
"""What is said about the title of a pull request (#2209)."""

from __future__ import annotations

import json
import re
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from assertpy import assert_that
from report_build import LIB

from report import place, pr_title, title_rules  # isort: skip

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github/workflows/reusable-semantic-pr-title.yml"
#: The sentences of the action, copied from its source at the pinned commit.
SOURCE = next((ROOT / "tests/fixtures/semantic-title").glob("*.json"))
WORDS: dict[str, Any] = json.loads(SOURCE.read_text("utf-8"))
SENTENCES: dict[str, list[str]] = WORDS["sentences"]
OTHERS = [
    one for name, some in WORDS.items() if name.startswith("about") for one in some
]
TYPES = ("feat", "fix", "docs", "chore")
AREAS: dict[str, object] = {"scopes": ("ui", "api")}
MUST = AREAS | {"needs_scope": True}


def _said(sentence: str, title: str, word: str = "", **more: Any) -> str:
    """Return a sentence of the action about a title."""
    types = more.get("types", TYPES)
    values = {
        "prTitle": title,
        "word": word,
        "types": "\n".join(f" - {one}" for one in types),
        "scopes": ", ".join(more.get("scopes", ())),
    }
    return re.sub(r"\$\{(\w+)\}", lambda match: values[match[1]], sentence)


def _failed(problem: str, title: str, word: str = "", **more: Any) -> pr_title.Facts:
    """Return the facts after the action found a problem in the present title."""
    has_list = problem == "no-scope" and more.get("scopes")
    sentence = SENTENCES[problem][1 if has_list else 0]
    reason = _said(sentence, title, word, **more)
    rules = title_rules.Rules(**{"types": TYPES} | more)
    return pr_title.Facts("old", title, title, "failure", reason, rules=rules)


def _passed(title: str, now: str | None = None, **more: Any) -> pr_title.Facts:
    """Return the facts after the action found nothing wrong with a title."""
    rules = title_rules.Rules(**{"types": TYPES} | more)
    judged = title_rules.parts(title)
    return pr_title.Facts(
        "old", title, now or title, "success", judged=judged, rules=rules
    )


def _message(facts: pr_title.Facts) -> Any:
    """Return the message about the facts."""
    return pr_title.message("T", facts, pr_title.decide(facts))


START = "does not start with a type"
#: Problem, title, the word it is about, other facts; then the result and a right title.
CASES: list[tuple[str, str, str, dict[str, object], str, str]] = [
    ("no-type", "Add thing", "", {}, START, "fix: Add thing"),
    ("no-type", "Fix login", "", {}, START, "fix: login"),
    ("no-type", "feat:login", "", {}, START, "feat: login"),
    ("no-type", "", "", {}, "The title is empty", ""),
    ("no-type", 'Say "hi". Now', "", {}, START, 'fix: Say "hi". Now'),
    ("type", "Feature(ui)!: x", "Feature", {}, "“Feature” is not", "feat(ui)!: x"),
    ("type", "Docs: x", "Docs", {}, "“Docs” is not an allowed type", "docs: x"),
    ("type", "wip: x", "wip", {}, "“wip” is not an allowed type", "fix: x"),
    ("no-subject", "fix: ", "", {}, "say what", ""),
    ("no-scope", "fix: x", "", {"needs_scope": True}, "has no scope", ""),
    ("no-scope", "fix: x", "", MUST, "has no scope", "fix(ui): x"),
    ("scope", "fix(apis): x", "apis", AREAS, "“apis” is not", "fix(api): x"),
    ("scope", "fix(foo): x", "foo", AREAS, "“foo” is not", "fix: x"),
    ("scope", "fix(foo): x", "foo", MUST, "“foo” is not", "fix(ui): x"),
    # The other rules count too, not only the one the action named first.
    (
        "type",
        "Fix(bad): login",
        "Fix",
        {"scopes": ("api",), "needs_scope": True},
        "“Fix” is not",
        "fix(api): login",
    ),
    ("type", "Fix(ui, foo): x", "Fix", AREAS, "“Fix” is not", "fix: x"),
    (
        "no-type",
        "Add thing",
        "",
        {"types": ("^(feat|fix)$",), "scopes": ("^api-[0-9]+$",), "needs_scope": True},
        START,
        "",
    ),
    ("no-type", "Add thing", "", {"types": ("^(feat|fix)$",)}, START, "fix: Add thing"),
    ("no-type", "Add thing", "", {"types": ("feat|x", "ci")}, START, "ci: Add thing"),
    ("no-type", "Add thing", "", {"types": ("(?<a>fix)",)}, START, ""),
    ("no-type", "Add thing", "", {"limit": "10"}, START, ""),
]


@pytest.mark.parametrize("case", CASES)
def test_the_message_is_about_this_very_title(
    case: tuple[str, str, str, dict[str, object], str, str],
) -> None:
    """It says what is wrong with it, and shows a right one or the rules."""
    problem, title, word, more, result, right = case
    facts = _failed(problem, title, word, **more)
    decision = pr_title.decide(facts)
    assert_that((decision.title, decision.problem)).is_equal_to((title, problem))
    message = _message(facts)
    assert_that(message.result).contains(result)
    step = message.steps[0]
    if right:
        assert_that(step.show.text).is_equal_to(right)
        assert_that(facts.rules.allow(right)).is_true()
        assert_that(place.body(message)).contains(f"```text\n{right}\n```")
    else:
        assert_that(step.show).is_none()
        scoped = "type(scope)" if facts.rules.needs_scope else "type"
        assert_that(step.say).contains(f"“{scoped}: what changes”")
        assert_that(message.parts[0].title).starts_with("How a title is built")


def test_the_sentences_are_those_of_the_pinned_action() -> None:
    """Another commit of the action needs a look at its source."""
    pinned = re.findall(
        r"action-semantic-pull-request@([0-9a-f]{40})", WORKFLOW.read_text("utf-8")
    )
    assert_that(pinned).is_equal_to([SOURCE.stem])
    assert_that(set(SENTENCES)).is_equal_to(set(pr_title.FOUND))
    for problem, sentences in SENTENCES.items():
        for sentence in sentences:
            for title in ("fix: x", 'a "b". c', "", "x\ny"):
                facts = pr_title.Facts(
                    "", None, title, "failure", _said(sentence, title, "w")
                )
                found = pr_title.decide(facts)
                assert_that((found.problem, found.title)).is_equal_to((problem, title))


@pytest.mark.parametrize("outcome", ["failure", "cancelled", "skipped", ""])
@pytest.mark.parametrize(
    "reason",
    [
        "",
        "HttpError: Bad gateway",
        "Could not retrieve pull request title",
        "Too bold a word found in pull request title",
        *OTHERS,
    ],
)
def test_the_title_is_not_blamed_for_what_nobody_knows(
    outcome: str, reason: str
) -> None:
    """GitHub did not answer, the step never ran, or the sentence is a new one."""
    facts = pr_title.Facts("fix: x", "fix: x", "fix: x", outcome, reason)
    decision = pr_title.decide(facts)
    assert_that(decision.passed).is_false()
    assert_that(decision.verified).is_true()
    whole = place.body(_message(facts))
    assert_that(whole).contains("> [!WARNING]")
    assert_that(whole).contains("The title could not be checked")
    assert_that(whole).contains("says nothing about the title")
    assert_that(whole).contains("Run this job again.")
    assert_that(whole).contains(reason[:12] or "The check gave no reason")
    assert_that(whole).does_not_contain("Change the title")


def test_the_length_is_that_of_the_title_the_format_was_checked_of() -> None:
    """On a failure the sentence has it, whatever was there before."""
    old, new = "fix: long subject", "fix: x"
    assert_that(pr_title.decide(_passed(new, limit="6")).passed).is_true()
    assert_that(pr_title.decide(_passed(old, limit="6")).over).is_equal_to(len(old) - 6)
    failed = replace(_failed("no-type", "bad", limit="2"), event=old)
    assert_that(pr_title.decide(failed).over).is_equal_to(1)


@pytest.mark.parametrize(
    "facts",
    [
        _passed("fix: x", now="bad"),
        _passed("fix: x", now="fix(ui): x"),
        _passed("fix: it", now="fix!: it"),
        _passed("fix!: it", now="fix: it", limit="7"),
        _passed("fix: a b", now="fix: a  b"),
        _passed("fix: it", now="fix: it "),
        # It was changed twice: before and after are one title, the check had another.
        replace(_passed("fix: x"), judged=("feat", "", "x")),
        _passed("fix: x", now="fix: other", limit="6"),
        replace(_failed("no-type", "bad"), now="fix: x"),
        replace(_failed("no-type", "bad"), now="worse"),
    ],
)
def test_a_title_that_changes_during_the_run_gets_no_verdict(
    facts: pr_title.Facts,
) -> None:
    """It is neither right nor wrong here, and no title is shown as if it were."""
    decision = pr_title.decide(facts)
    assert_that(decision).is_equal_to(pr_title.Decision(None, "changed"))
    assert_that(decision.passed or decision.verified).is_false()
    whole = place.body(_message(facts))
    assert_that(whole).contains("[!WARNING]").contains("changed during this check")
    assert_that(whole).contains("A new run judges the new title.")
    assert_that(whole).does_not_contain("✏️").does_not_contain("too long")


#: Title of the event, before and after the check; the limit; then the title that is
#: judged, whether the run passes, and whether an earlier comment may go.
UNREAD: list[tuple[str, str | None, str | None, str, str | None, bool, bool]] = [
    # Nobody knows the title, also when that of the event fits: it can have a "!" now.
    ("fix: it", None, None, "", None, True, False),
    ("fix: it", "fix: it", None, "7", "fix: it", True, True),
    ("bad", "fix: it", None, "", "fix: it", True, True),
    ("bad", None, "fix!: it", "8", "fix!: it", True, True),
    ("bad", None, None, "", None, True, False),
    # With a limit, the length of no known title is checked: it fails closed (#2276).
    ("fix: it", None, None, "7", None, False, True),
    ("fix!: it", None, None, "7", None, False, True),
    ("bad and far too long", None, None, "7", None, False, True),
    # Wrong in any case.
    ("fix: it", None, None, "6", None, False, True),
    ("fix: it", "fix: it", None, "6", "fix: it", False, True),
    ("bad", None, None, "6", None, False, True),
]


@pytest.mark.parametrize("case", UNREAD)
def test_no_answer_to_our_own_question_fails_only_a_length_nobody_can_check(
    case: tuple[str, str | None, str | None, str, str | None, bool, bool],
) -> None:
    """The action found the format right; the message says what could not be read."""
    event, before, now, limit, title, passed, verified = case
    known = _passed("fix: it", limit=limit)
    facts = replace(known, event=event, before=before, now=now)
    decision = pr_title.decide(facts)
    assert_that((decision.title, decision.passed)).is_equal_to((title, passed))
    assert_that((decision.unread, decision.verified)).is_equal_to((True, verified))
    whole = place.body(_message(facts))
    assert_that(whole).contains("The current title could not be read from GitHub")
    assert_that("[!TIP]" in whole).is_equal_to(passed)
    assert_that("✏️ **Title**" in whole).is_equal_to(title is not None)
    if title is None:
        said = "The format of the title is right" if passed else "at least 7 characters"
        if not passed and not decision.over:
            said = "The length of the title could not be checked"
        assert_that(whole).contains(said).does_not_contain(f"`{event}`")


def test_one_answer_that_says_otherwise_is_a_change() -> None:
    """The action checked another title than the one GitHub told us."""
    for before, now in (("bad", None), (None, "bad"), (None, "feat: it")):
        facts = replace(_passed("fix: it"), event="fix: it", before=before, now=now)
        assert_that(pr_title.decide(facts).problem).is_equal_to("changed")
    same = replace(_passed("fix: it"), event="fix: it", before=None)
    assert_that(pr_title.decide(same)).is_equal_to(pr_title.Decision("fix: it"))


@pytest.mark.parametrize("before", [None, "bad"])
def test_a_wrong_title_is_wrong_without_our_own_question_too(
    before: str | None,
) -> None:
    """The sentence of the action has it, and the message says what is not certain."""
    failed = replace(_failed("no-type", "bad"), before=before, now=None)
    decision = pr_title.decide(failed)
    assert_that((decision.title, decision.passed)).is_equal_to(("bad", False))
    assert_that(decision.verified).is_true()
    note = "The current title could not be read from GitHub"
    assert_that(place.body(_message(failed))).contains(START, note)
    known = replace(_failed("no-type", "bad"), before=before)
    assert_that(place.body(_message(known))).does_not_contain(note)
    unknown = replace(failed, reason="HttpError: Bad gateway")
    assert_that(place.body(_message(unknown))).contains("could not be checked", note)


@pytest.mark.parametrize("outcome", ["success", "failure", "cancelled", ""])
@pytest.mark.parametrize("reason", ["", "HttpError", "NO-TYPE"])
def test_two_answers_that_differ_are_a_change_whatever_the_action_says(
    outcome: str, reason: str
) -> None:
    """Also when its sentence is about the second one."""
    wrong = _failed("no-type", "bad").reason
    reason = wrong if reason == "NO-TYPE" else reason
    facts = replace(_passed("fix: it"), before="fix: it", outcome=outcome)
    for now in ("fix!: it", "bad"):
        decision = pr_title.decide(replace(facts, now=now, reason=reason))
        assert_that(decision).is_equal_to(pr_title.Decision(None, "changed"))
    one = replace(facts, outcome="failure", before="fix: it", now=None, reason=wrong)
    assert_that(pr_title.decide(one).problem).is_equal_to("changed")


@pytest.mark.parametrize("judged", [("", "", ""), ("fix", "", ""), ("", "", "bad")])
@pytest.mark.parametrize("title", ["bad", "fix: bad"])
def test_a_success_without_type_and_subject_is_none(
    judged: tuple[str, str, str], title: str
) -> None:
    """The action looked at no title, or not at this one."""
    facts = replace(_passed(title), judged=judged)
    decision = pr_title.decide(facts)
    assert_that(decision).is_equal_to(pr_title.Decision(None, "unchecked"))
    assert_that(place.body(_message(facts))).contains("not certain which title")


@pytest.mark.parametrize(
    ("limit", "over"),
    [
        ("", 0),
        ("0", 0),
        ("000", 0),
        ("6", 0),
        ("5", 1),
        ("04", 2),
        ("0000000005", 1),
        ("010", 0),
        ("9" * 5_000, 0),
        ("x", 0),
        ("-1", 0),
        ("٣", 0),
    ],
)
def test_the_length_counts_characters(limit: str, over: int) -> None:
    """An emoji is one; a limit that is no number is named and not used."""
    facts = _passed("fix: 🎉", limit=limit)
    decision = pr_title.decide(facts)
    assert_that(decision.over).is_equal_to(over)
    assert_that(decision.passed).is_equal_to(not over)
    whole = place.body(_message(facts))
    wrong = limit in ("x", "-1", "٣")
    assert_that("max-length is no number" in whole).is_equal_to(wrong)
    if over:
        assert_that(whole).contains(f"6 characters, at most {int(limit)} are allowed")
        assert_that(whole).contains(f"Shorten the title to {int(limit)} characters")
        plural = "" if over == 1 else "s"
        assert_that(whole).contains(f"The title is {over} character{plural} too long")


def test_both_problems_are_said_and_no_example_breaks_the_limit() -> None:
    """The title that is shown must be right in every way."""
    message = _message(_failed("no-type", "x" * 80, limit="72"))
    assert_that(message.result).is_equal_to("The title does not start with a type")
    assert_that(message.said).is_equal_to("The title is 8 characters too long.")
    assert_that(message.steps[0].show).is_none()
    assert_that(message.steps[0].say).contains("Use at most 72 characters.")


def test_a_title_too_long_is_wrong_also_when_its_format_is_unknown() -> None:
    """What is known comes first."""
    facts = pr_title.Facts(
        "", None, "fix: abc", "failure", rules=title_rules.Rules(TYPES, limit="4")
    )
    message = _message(facts)
    assert_that(message.result).is_equal_to("The title is 4 characters too long")
    assert_that(message.said).is_equal_to("The format could not be checked.")
    assert_that(str(message.box)).is_equal_to("failed")
    assert_that(message.steps).is_length(2)


def test_the_package_is_the_one_of_this_checkout() -> None:
    """The import above goes through the helper that sets the path."""
    assert_that(pr_title.__file__).starts_with(str(LIB))

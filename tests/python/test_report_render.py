# SPDX-License-Identifier: MIT
"""The one renderer: every state, the rules on every page and the approved look."""

from __future__ import annotations

import difflib
import re
from dataclasses import replace
from itertools import product
from typing import Any

import pytest
import report_approved
import report_build as sample
from assertpy import assert_that
from report import (
    declare,
    measured,
    model,
    render,
    tested,
    view,
)
from report.table import Job
from report_rules import faults, strange_numbers, tables

APPROVED = sample.ROOT / "tests" / "fixtures" / "reports" / "approved"
Options = view.Options
HOME = "https://github.com/example/project"


def shown(*records: Any, overall: Job | None = None, **options: Any) -> str:
    """Return the report of records."""
    text: str = render.render(view.line_up(records), Options(**options), overall)
    return text


def lines(report: str) -> list[str]:
    """Return the lines without the addresses of links."""
    return re.sub(r"\]\([^)]*\)", "]()", report).splitlines()


# --- the approved examples ----------------------------------------------------

FAILURES = report_approved.FAILURES
FIRST, SECOND = (f"{file}::{name}" for file, name, _ in FAILURES)
#: The five jobs failed; the message is that of the first one.
FROM = "Message from Python 3.11"
FOLD = ["<details>", "<summary>⏭️ Skipped tests (413)</summary>"]
SHORT = (
    "assertpy.AssertionFailure: Expected <{'cb1e7283…'}> to be equal to "
    "<{'802555b6…'}>, but was not."
)
#: Every line that differs from the approved example, and why.
DIFFERENCES: dict[int, tuple[list[str], list[str]]] = {
    # The id is there to paste, the message is whole as the tool wrote it, the
    # placeholder is a real list, and the tested merge commit is in a fold.
    1: (
        [SHORT, SHORT, f"{FOLD[0]}{FOLD[1]}", "Every skipped test with its reason."],
        [
            f"`{FIRST}`",
            report_approved.MESSAGE,
            f"`{SECOND}`",
            report_approved.MESSAGE,
            *FOLD,
            "| Reason | Named tests |",
            "| :-- | --: |",
            "| Skipped: ffprobe not installed | 1 |",
            "Skipped: ffprobe not installed (1)",
            f"- `{report_approved.SKIPPED_FILE}::{report_approved.SKIPPED_NAME}`",
            "**and 412 more skipped tests** · [job log]()",
            "</details>",
            "<details>",
            "<summary>🔎 Details</summary>",
            "🔀 **Tested merge commit** [`7b05ac3`]()",
        ],
    ),
    2: ([], []),
    # The place stands below the name: side by side they are wider than the page.
    # Ids, messages, the job each is from and the commit are added.
    3: (
        [
            "| Test | Where |",
            *(f"| **{name}** | `{file}:{line}` |" for file, name, line in FAILURES),
        ],
        [
            "| Test and place |",
            "| :-- |",
            *(f"| **{name}**<br>`{file}:{line}` |" for file, name, line in FAILURES),
            "<details>",
            "<summary>Test ids and what each error says</summary>",
            f"**1.** `{FIRST}`",
            "```text",
            report_approved.MESSAGE,
            "```",
            FROM,
            f"**2.** `{SECOND}`",
            "```text",
            report_approved.MESSAGE,
            "```",
            FROM,
            "</details>",
            "### 📋 Run details",
            "| | |",
            "| 🐍 **Runner** | pytest · uv |",
            "| 🔖 **Commit** | [`8c03896`]() |",
            "📄 [Workflow run]()",
        ],
    ),
    # A record always names the tool; one fact alone needs no table.
    4: ([], ["⚙️ **Runner** vitest"]),
    # The record names the tools; no field holds a link to a step.
    5: (
        ["📄 [Job log at the failed step]()"],
        [
            "| 🐍 **Runner** | pytest · Python 3.13 · uv |",
            "📄 [Job log]()",
        ],
    ),
}


@pytest.mark.parametrize("number", DIFFERENCES)
def test_the_approved_examples_come_out_of_records(number: int) -> None:
    """Every difference to the look the maintainer approved is listed above."""
    entries, options, overall = report_approved.approved()[number]
    old = lines((APPROVED / f"{number}.txt").read_text(encoding="utf-8"))
    new = lines(render.render(entries, options, overall, repository=HOME))
    changes = [line for line in difflib.ndiff(old, new) if line[0] in "+-"]
    removed = [line[2:] for line in changes if line[0] == "-" and line[2:]]
    added = [line[2:] for line in changes if line[0] == "+" and line[2:]]
    assert_that((sorted(removed), sorted(added))).is_equal_to(
        tuple(map(sorted, DIFFERENCES[number]))
    )


# --- every state ---------------------------------------------------------------


@pytest.mark.parametrize("number", DIFFERENCES)
def test_the_rules_hold_for_the_approved_examples(number: int) -> None:
    """No gap, no empty cell, sums that fit, and no number of its own."""
    entries, options, overall = report_approved.approved()[number]
    report = render.render(entries, options, overall, repository=HOME)
    records = [entry.record for entry in entries]
    assert_that(faults(report)).is_empty()
    own = strange_numbers(report.replace("**Build** | 1648", ""), records, len(entries))
    assert_that(own).is_empty()


def test_a_message_of_several_jobs_names_the_one_it_is_from() -> None:
    """The rule finds a report that claims a message for all of them."""
    entries, options, overall = report_approved.approved()[3]
    report = render.render(entries, options, overall, repository=HOME)
    assert_that(report.count(FROM)).is_equal_to(2)
    assert_that(faults(report.replace(FROM, "The message"))).is_length(2)


def test_a_table_names_the_job_of_an_error_too() -> None:
    """A test that passed on a retry in two of three jobs, and one in a single job."""
    test = tested.Test(id="t", message="boom 0x1", attempts=2)
    alone = tested.Test(id="u", message="bang", attempts=2)
    jobs = []
    for name, tests in (("3.12", [test]), ("3.13", [test, alone]), ("3.14", [])):
        named = tested.Named(tests=tuple(tests), omitted=0) if tests else None
        counted = replace(sample.counted(3, flaky=len(tests)), flaky=named)
        jobs.append(sample.leg(name, ("3.12", "3.13", "3.14"), counted))
    report = render.render(view.line_up(jobs))
    assert_that(faults(report)).is_empty()
    assert_that(report).contains("`boom 0x1`<br>Message from ", "| `bang` |")
    broken = re.sub(r"<br>Message from [^|]*", " ", report)
    assert_that(faults(broken)).is_length(1)


def retried(*runs: tuple[str, int, int | None]) -> list[Any]:
    """Return jobs in which one test passed on a retry: job, line and attempts."""
    names = tuple(name for name, *_ in runs)
    jobs = []
    for name, line, attempts in runs:
        test = tested.Test(id="t", name="t", file="a.py", line=line, attempts=attempts)
        named = tested.Named(tests=(test,), omitted=0)
        counted = replace(sample.counted(1, flaky=1), flaky=named)
        jobs.append(sample.leg(name, names, counted))
    return jobs


@pytest.mark.parametrize(
    ("runs", "place", "attempts"),
    [
        ((("east", 3, 2), ("west", 3, 2)), "`a.py:3`", "2"),
        ((("east", 3, 2), ("west", 3, 3)), "`a.py:3`", "2 on east, 3 on west"),
        ((("west", 3, 3), ("east", 3, 2)), "`a.py:3`", "3 on west, 2 on east"),
        (
            (("east", 3, 2), ("west", 3, None)),
            "`a.py:3`",
            "2 on east, not known on west",
        ),
        ((("a", 3, 2), ("b", 3, 4), ("c", 3, 3), ("d", 3, 2)), "`a.py:3`", "2 to 4"),
        (
            (("a", 3, 2), ("b", 3, 4), ("c", 3, None), ("d", 3, 2)),
            "`a.py:3`",
            "2 to 4, where known",
        ),
        ((("east", 3, 2), ("west", 4, 2)), "`a.py:3` on east<br>`a.py:4` on west", "2"),
        (
            (("a", 1, 2), ("b", 2, 2), ("c", 3, 2), ("d", 4, 2)),
            "`a.py:1` on a<br>`a.py:2` on b<br>`a.py:3` on c<br>and 1 more place",
            "2",
        ),
    ],
)
def test_a_value_of_one_job_is_not_said_of_another(
    runs: tuple[tuple[str, int, int | None], ...], place: str, attempts: str
) -> None:
    """What was not compared is shown once only when it is equal in all jobs."""
    report = render.render(view.line_up(retried(*runs)))
    assert_that(faults(report)).is_empty()
    (row,) = [line for line in report.splitlines() if line.startswith("| **t** |")]
    kind = " on " if " on " in row else " in "
    assert_that(row.replace(kind, " on ")).is_equal_to(
        f"| **t** | {place} | {attempts} |"
    )


def test_a_row_has_a_name_only_when_all_its_jobs_have_it() -> None:
    """Suite "account" with "login" and the test "account login" share one id."""
    jobs = []
    for job, name in (("east", "login"), ("west", "account login")):
        test = tested.Test(id="account login", name=name, file="a.js", attempts=2)
        named = tested.Named(tests=(test,), omitted=0)
        counted = replace(sample.counted(1, flaky=1), flaky=named)
        jobs.append(sample.leg(job, ("east", "west"), counted))
    report = render.render(view.line_up(jobs))
    assert_that(faults(report)).is_empty()
    assert_that(report).contains("| `account login` | `a.js` |")


def all_tests() -> dict[str, Any]:
    """Return tests in every state, named and unnamed."""
    return {
        "passed": sample.counted(3, 0, 1),
        "failed": sample.failing("a", "b"),
        "unnamed": sample.counted(3, 2),
        "mixed": sample.counted(
            2, 1, other=1, flaky=1, unexpected_passes=1, expected_failures=1
        ),
        "blocks": sample.flaky_rule(sample.counted(2, flaky=1), "fail"),
        "skipped": sample.counted(skipped=3),
        "none-found": sample.without_counts("none-found", None),
        "missing": sample.without_counts("missing"),
        "partial": sample.without_counts("partial"),
        "unreadable": sample.without_counts("unreadable"),
        "error": replace(
            sample.without_counts("none-found", None),
            errors=tested.Errors(
                tests=(tested.Entry(id="a.py"),), omitted=2, counted=0
            ),
        ),
    }


def all_coverage() -> dict[str, Any]:
    """Return coverage in every state."""
    lines_only = measured.Metric(covered=1, total=3)
    percent = measured.Metric(percent="41.119")
    empty = measured.Coverage(state=declare.CoverageState.NOTHING_TO_MEASURE)
    gone = measured.Coverage(state=declare.CoverageState.MISSING, reason="why")
    return {
        "off": sample.NO_COVERAGE,
        "met": sample.coverage("33.3", lines=lines_only),
        "missed": sample.coverage("33.4", lines=lines_only, branches=percent),
        "percent": sample.coverage(branches=percent),
        "empty": empty,
        "missing": gone.judged({declare.MetricName.LINES: "80"}),
    }


@pytest.mark.parametrize("name", all_tests())
def test_every_combination_keeps_the_rules(name: str) -> None:
    """Alone and among several jobs, whatever is known about them."""
    tests = all_tests()[name]
    for (kind, coverage), job in product(all_coverage().items(), (None, *Job)):
        one = sample.record(tests, coverage=coverage)
        ended = {"job": job} if job else {}
        pair = [
            sample.leg("1", ("1", "2", "3"), tests, coverage=coverage),
            sample.leg("2", ("1", "2", "3"), sample.counted(1)),
        ]
        alone = render.render(view.line_up([one], ended))
        among = render.render(view.line_up(pair, {"1": job} if job else {}))
        case = f"{name}, {kind}, {job}"
        assert_that(faults(alone)).described_as(f"{case}: {alone}").is_empty()
        assert_that(faults(among)).described_as(f"{case}: {among}").is_empty()


# --- the caller's options ------------------------------------------------------


@pytest.mark.parametrize(
    ("title", "wanted"),
    [
        ("Python Tests", "## 🧪 Python Tests"),
        ("🧪 Test Report", "## 🧪 Test Report"),
        ("⚙️ Build", "## ⚙️ Build"),
        (":snake: Python", "## :snake: Python"),
        ("1️⃣ First", "## 1️⃣ First"),
        ("1. First", "## 🧪 1. First"),
        ("  a \n ## b ", "## 🧪 a \\#\\# b"),
        ("", "## 🧪 Tests"),
        ("\u200b", "## 🧪 Tests"),
    ],
)
def test_the_title_is_the_callers(title: str, wanted: str) -> None:
    """No word is added, and an icon only when there is none."""
    report = shown(sample.record(), title=title)
    assert_that(report.partition("\n")[0]).is_equal_to(wanted)


def test_the_callers_fields_come_first_in_the_run_details() -> None:
    """A wrong line is a note there, as in every other comment."""
    raw = "Environment: staging\nno colon\nURL: https://a.example.com\n🚀 Ship: a|b"
    report = shown(sample.record(), comment_fields=raw)
    head, rows = next(t for t in tables(report) if t[0] == ["", ""])
    assert_that(head).is_length(2)
    assert_that(rows[:5]).is_equal_to(
        [
            ["🌍 **Environment**", "staging"],
            ["⚠️ **`comment-fields` line 2**", "no colon found"],
            ["🏷️ **URL**", "[a.example.com](https://a.example.com)"],
            ["🚀 **Ship**", "a\\|b"],
            ["⚙️ **Runner**", "sample"],
        ]
    )


def test_skipped_tests_are_listed_only_when_asked_for() -> None:
    """comment-extras adds a part; an unknown word is named, not ignored."""
    one = tested.Named(tests=(tested.Test(id="a", reason="slow"),), omitted=1)
    record = sample.record(replace(sample.counted(1, 0, 2), skipped=one))
    assert_that(shown(record)).does_not_contain("Skipped tests")
    report = shown(record, comment_extras="Skipped, slowest\nslowest")
    assert_that(report).contains("Skipped tests (2)").contains("| slow | 1 |")
    assert_that(report).contains("**and 1 more skipped test**")
    assert_that(report).contains("`slowest` is not one of: skipped")
    assert_that(report.count("slowest")).is_equal_to(1)


def test_skipped_tests_are_grouped_by_reason() -> None:
    """The most frequent reason comes first, and every test has its reason."""
    reasons = ["old", "slow", "slow", None, "slow"]
    tests = tuple(
        tested.Test(id=f"t{n}", reason=reason, file="f.py", line=n + 1)
        for n, reason in enumerate(reasons)
    )
    named = tested.Named(tests=tests, omitted=0)
    record = sample.record(replace(sample.counted(1, 0, 5), skipped=named))
    report = shown(record, comment_extras="skipped")
    rows = next(rows for head, rows in tables(report) if head[0] == "Reason")
    assert_that(rows).is_equal_to(
        [["slow", "3"], ["old", "1"], ["The tool gave no reason", "1"]]
    )
    group = "<summary>slow (3)</summary>\n\n- `t1` · `f.py:2`\n- `t2` · `f.py:3`\n"
    assert_that(report).contains(group)
    assert_that(faults(report)).is_empty()


def test_two_sources_that_differ_are_shown() -> None:
    """The report does not choose between them in silence."""
    claims = (
        model.Claim(source="junit.xml", value="2"),
        model.Claim(source="terminal", value="3"),
    )
    note = model.Disagreement(about="tests.counts.failed", claims=claims)
    report = shown(sample.record(disagreements=(note,)))
    assert_that(report).contains("Values that differ between two sources (1)")
    assert_that(report).contains("| `tests.counts.failed` | `terminal` | `3` |")


def test_the_footer_is_the_last_line() -> None:
    """It is the caller's text and cannot act."""
    report = shown(sample.record(), footer="by @team")
    assert_that(report).ends_with("\n\n<sub>by @&#8203;team</sub>\n")


def test_the_history_line_is_the_result_in_words() -> None:
    """The poster shows it for an earlier run and escapes it there."""
    entries = view.line_up([sample.record(sample.failing("a"))])
    assert_that(render.history_line(entries)).is_equal_to("❌ 1 test failed")

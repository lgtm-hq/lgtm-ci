# SPDX-License-Identifier: MIT
"""The tests and the coverage in a report: numbers, bars and named tests (#2123)."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest
import report_build as sample
from assertpy import assert_that
from report import declare, measured, model, show_coverage, show_tests, tested, view
from report_rules import tables

HOME = "https://ci.example.com/o/r"


def shown(*records: Any, most: int = 10) -> str:
    """Return the results, the failures, the folded lists and the coverage."""
    jobs = view.View(view.line_up(records), repository=HOME)
    room = view.Room(failed=most)
    parts = [
        show_tests.results(jobs, room),
        show_tests.failed(jobs, room),
        *show_tests.folded(jobs, room, ["flaky"]),
        show_coverage.coverage(jobs, room),
    ]
    return "\n\n".join(part for part in parts if part) + "\n"


@pytest.mark.parametrize(
    ("covered", "total", "full", "words"),
    [
        (9999, 10000, 9, "99.99%"),
        (999_999, 1_000_000, 9, "99.99%"),
        (10, 10, 10, "100.00%"),
        (899, 1000, 8, "89.90%"),
        (9, 10, 9, "90.00%"),
        (1, 1000, 0, "0.10%"),
        (0, 7, 0, "0.00%"),
    ],
)
def test_a_bar_never_says_more_than_its_number(
    covered: int, total: int, full: int, words: str
) -> None:
    """The last square is full only when everything is covered."""
    metric = measured.Metric(covered=covered, total=total)
    report = shown(sample.record(coverage=sample.coverage(lines=metric)))
    row = f"| **Lines** | **{words}** | {'🟦' * full}{'⬜' * (10 - full)} |"
    assert_that(report).contains(row)


def test_a_percentage_without_counts_has_no_covered_column() -> None:
    """What the file does not hold leaves no column and no gap."""
    metric = measured.Metric(percent="99.999")
    report = shown(sample.record(coverage=sample.coverage(lines=metric)))
    assert_that(report).contains("| Metric | Coverage | |\n")
    assert_that(report).contains(f"| **99.99%** | {'🟦' * 9}⬜ |")


def test_only_a_threshold_colours_a_bar() -> None:
    """Every verdict that can stand beside a figure has its colour and words."""
    half = measured.Metric(covered=1, total=2)
    colours = {
        minimum: next(iter(tables_of(sample.coverage(minimum, lines=half))))
        for minimum in ("50", "50.01")
    }
    assert_that(colours["50"]["Threshold"]).is_equal_to("✅ met (50%)")
    assert_that(colours["50"][""]).starts_with("🟩")
    assert_that(colours["50.01"]["Threshold"]).is_equal_to("❌ missed (50.01%)")
    assert_that(colours["50.01"][""]).starts_with("🟥")
    assert_that(set(show_coverage.JUDGED)).is_equal_to(
        {declare.Verdict.MET, declare.Verdict.MISSED}
    )


def tables_of(coverage: Any) -> list[dict[str, str]]:
    """Return the rows of the coverage table by heading."""
    report = shown(sample.record(coverage=coverage))
    head, rows = next(t for t in tables(report) if t[0][0] == "Metric")
    return [dict(zip(head, row, strict=True)) for row in rows]


def test_a_sum_of_test_times_is_not_called_a_duration() -> None:
    """Parallel tests take less time than their sum."""
    timing = model.Timing(duration_ms=5200, measures=declare.Clock.SUM_OF_TESTS)
    report = shown(sample.record(timing=timing))
    assert_that(report).contains("⏱️ Sum of test times").contains("| 5.2 s |")
    assert_that(report).does_not_contain("⏱️ Duration")


def test_a_long_list_ends_with_a_true_count_and_a_link() -> None:
    """Shown, listed and only counted tests add up to the number that failed."""
    tests = sample.failing(*(f"t{n}" for n in range(12)))
    tests = replace(
        tests,
        counts=replace(tests.counts, failed=20),
        failed=replace(tests.failed, omitted=8),
    )
    run = model.Run(id=7, attempt=1, job_url="https://ci.example.com/o/r/job/1")
    report = shown(sample.record(tests, run=run), most=3)
    assert_that(report).contains("### ❌ Failed tests (20)").contains("<b>3. t2</b>")
    assert_that(report).does_not_contain("<b>4. t3</b>")
    rest = "**and 17 more failed tests** · [job log](https://ci.example.com/o/r/job/1)"
    assert_that(report).contains(rest)


def test_failed_tests_without_names_are_still_counted() -> None:
    """A tool that names nothing leaves no empty section."""
    report = shown(sample.record(sample.counted(1, 2)))
    assert_that(report).contains("**2 failed tests** not listed here\n")


def test_an_id_that_had_to_change_in_the_line_can_be_copied_below_it() -> None:
    """The line cannot act; the code below it is the exact id."""
    name = "test_url[@team-https://x.example/#1]"
    report = shown(sample.record(sample.failing(name)))
    assert_that(report).contains(f"\n`{name}`\n")


@pytest.mark.parametrize(
    ("name", "shown_as"),
    [
        (" :tada: ", "`  :tada:  `"),  # Markdown takes one space off each end
        ("a :tada: b", "`a :tada: b`"),
        (sample.COMMIT, f"`{sample.COMMIT}`"),
    ],
)
def test_an_id_that_github_changes_is_shown_in_code(name: str, shown_as: str) -> None:
    """Also where the line holds the same characters."""
    report = shown(sample.record(sample.failing(name)))
    assert_that(report).contains(f"\n{shown_as}\n")
    test = tested.Test(id="the id", name=name, file="f.py")
    listed = tested.Named(tests=(test,), omitted=0)
    tests = replace(sample.counted(1, flaky=1), flaky=listed)
    assert_that(shown(sample.record(tests))).contains("| `the id` | `f.py` |")


def test_a_cut_text_is_named() -> None:
    """A reader learns that an id cannot be pasted."""
    test = tested.Test(id="a" * 2000, message="boom", cut=("id",))
    tests = replace(sample.counted(1, 1), failed=tested.Named(tests=(test,), omitted=0))
    assert_that(shown(sample.record(tests))).contains("✂️ Not complete here: id")


def test_failures_of_several_jobs_are_named_once_with_their_jobs() -> None:
    """The same failure is one entry; another message is another entry."""
    members = ("1", "2", "3")
    jobs = [
        sample.leg("1", members, sample.failing("a", "b")),
        sample.leg("2", members, sample.failing("a", "b", message="bang")),
        sample.leg("3", members, sample.failing("a", "b")),
    ]
    report = shown(*jobs)
    assert_that(report).contains("### ❌ Failed tests (4)")
    assert_that(report).contains("| `a` | 1, 3 |").contains("| `a` | 2 |")
    assert_that(report.count("**1.** `a`")).is_equal_to(1)


def test_a_job_that_names_fewer_tests_than_failed_is_mentioned() -> None:
    """The number in the heading does not claim to be all."""
    members = ("1", "2")
    jobs = [
        sample.leg("1", members, sample.failing("a")),
        sample.leg("2", members, sample.counted(1, 3)),
    ]
    report = shown(*jobs)
    assert_that(report).contains("Failed tests (at least 3)")
    assert_that(report).contains("**Not named in the record:** 2 (3 more)")


def test_every_fold_is_closed_until_a_reader_opens_it() -> None:
    """The heading of a fold names what is inside, also for what blocks."""
    flaky = tested.Named(tests=(tested.Test(id="a", attempts=3),), omitted=0)
    tests = replace(sample.counted(1, flaky=1), flaky=flaky)
    heading = "<summary>🔁 Tests that passed on a retry (1)</summary>"
    red = shown(sample.record(sample.flaky_rule(tests, "fail")))
    green = shown(sample.record(sample.flaky_rule(tests, "pass")))
    assert_that(red).contains(f"<details>\n{heading}")
    assert_that(green).contains(f"<details>\n{heading}")


@pytest.mark.parametrize(
    ("length", "row"),
    [
        (20, "| **{name}** | `{file}:7` |"),
        (60, "| **{name}**<br>`{file}:7` |"),
    ],
)
def test_a_long_name_has_its_place_below_it(length: int, row: str) -> None:
    """GitHub cannot wrap either, and nobody should have to scroll a table."""
    name, file = "t" * length, "f" * length
    test = tested.Test(id="a", name=name, file=file, line=7)
    listed = tested.Named(tests=(test,), omitted=0)
    tests = replace(sample.counted(1, flaky=1), flaky=listed)
    wanted = row.format(name=name, file=file)
    assert_that(shown(sample.record(tests))).contains(wanted)


def test_a_bar_stays_on_one_line_beside_the_names_of_jobs() -> None:
    """A bar in two lines would read as less than it is."""
    half = sample.coverage(lines=measured.Metric(covered=1, total=2))
    alone = shown(sample.record(coverage=half))
    among = shown(sample.leg("1", ("1", "2"), coverage=half))
    line = "🟦" * 5 + "⬜" * 5
    assert_that(alone).contains(f"| {line} |")
    assert_that(among).contains(f"| {'&#8288;'.join(line)} |")


@pytest.mark.parametrize("several", [False, True])
def test_tests_that_are_only_counted_have_their_fold(several: bool) -> None:
    """A tool that names no flaky test leaves its number and where to look."""
    tests = sample.counted(1, flaky=3)
    place = [sample.leg(name, ("1", "2"), tests) for name in "12"]
    report = shown(*(place if several else [sample.record(tests)]))
    number = "at least 3" if several else "3"
    rest = "**Not named in the record:** 1 (3 more), 2 (3 more)"
    words = rest if several else "**3 tests** not listed here"
    heading = f"<summary>🔁 Tests that passed on a retry ({number})</summary>"
    assert_that(report).contains(f"{heading}\n\n{words}")


def test_the_jobs_are_named_unless_all_failures_are_everywhere() -> None:
    """A failure that is cut or not named may belong to one job alone."""
    names = ("1", "2")
    same, other = sample.failing("a"), sample.failing("a", "b")
    cut = shown(sample.leg("1", names, same), sample.leg("2", names, other), most=1)
    assert_that(cut).contains("| Test | Jobs |", "| `a` | in every job |")
    uncounted = replace(
        same,
        counts=replace(same.counts, failed=2),
        failed=replace(same.failed, omitted=1),
    )
    unnamed = shown(*(sample.leg(n, names, uncounted) for n in names))
    assert_that(unnamed).contains("| Test | Jobs |", "| `a` | in every job |")
    everywhere = shown(*(sample.leg(n, names, same) for n in names))
    assert_that(everywhere).contains("(1, in every job)", "| Test |\n")

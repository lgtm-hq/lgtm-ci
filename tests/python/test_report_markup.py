# SPDX-License-Identifier: MIT
"""The Markdown pieces of a report and the jobs it is about (#2123)."""

from __future__ import annotations

import pytest
import report_build as sample
from assertpy import assert_that
from report import declare, markup, measured, model, view
from report.markup import Safe
from report.table import Job

COLUMNS = {"a": ("A", ":--"), "b": ("", ":--"), "c": ("C", "--:")}


def cells(**row: str) -> dict[str, Safe]:
    """Return a row of a table."""
    return {key: Safe(value) for key, value in row.items()}


def test_a_column_that_no_row_fills_disappears() -> None:
    """A 0 is a value; an absent or empty cell is none."""
    rows = [cells(a="0", b="", c="1"), cells(a="2", c="3")]
    wanted = "| A | C |\n| :-- | --: |\n| 0 | 1 |\n| 2 | 3 |"
    assert_that(markup.tables(COLUMNS, rows)).is_equal_to(wanted)
    assert_that(markup.tables(COLUMNS, [{}])).is_equal_to("")


def test_rows_that_fill_other_columns_get_their_own_table() -> None:
    """No cell is empty, and no value is lost."""
    rows = [cells(a="1", b="2"), cells(a="3"), cells(a="4", b="5")]
    wanted = "| A | |\n| :-- | :-- |\n| 1 | 2 |\n| 4 | 5 |\n\n| A |\n| :-- |\n| 3 |"
    assert_that(markup.tables(COLUMNS, rows)).is_equal_to(wanted)


def test_the_rows_of_jobs_stay_in_one_table() -> None:
    """An empty cell says that a job has nothing there: no 0 and no "n/a"."""
    rows = [cells(a="1", c="0"), cells(a="2")]
    wanted = "| A | C |\n| :-- | --: |\n| 1 | 0 |\n| 2 | |"
    assert_that(markup.tables(COLUMNS, rows, one=True)).is_equal_to(wanted)


def test_long_names_are_cut_in_the_middle_and_stay_apart() -> None:
    """A matrix often differs only at the start or at the end."""
    long = [f"ubuntu-24.04-with-everything-{n}-installed-chromium" for n in (1, 2)]
    jobs = view.View(view.line_up([], dict.fromkeys(["short", *long], Job.SUCCESS)))
    labels = [jobs.label(name) for name in ("short", *long)]
    cut = "ubuntu-24.04-wit…talled-chromium"
    assert_that(labels).is_equal_to(["short", cut, f"{cut} (2)"])
    assert_that(len(cut)).is_equal_to(view.NAME_ROOM)


@pytest.mark.parametrize(
    ("shown", "number", "words"),
    [
        (3, 3, ""),
        (3, 4, "**and 1 more test**"),
        (3, 9, "**and 6 more tests**"),
        (0, 1, "**1 test** not listed here"),
        (0, 2, "**2 tests** not listed here"),
    ],
)
def test_what_a_list_leaves_out_is_counted(shown: int, number: int, words: str) -> None:
    """The count is the true rest."""
    assert_that(markup.rest(shown, number, "test")).is_equal_to(words)


def test_an_empty_part_has_no_heading_and_no_fold() -> None:
    """Nothing is announced that is not there."""
    assert_that(markup.section("A", markup.NOTHING)).is_equal_to("")
    assert_that(markup.fold(Safe("A"), markup.NOTHING)).is_equal_to("")


@pytest.mark.parametrize(
    ("label", "wanted"),
    [
        ("Tests", "🧪 Tests"),
        ("🧪 Tests", "🧪 Tests"),
        ("⚙️ Build", "⚙️ Build"),
        (":snake: Python", ":snake: Python"),
        ("1️⃣ First", "1️⃣ First"),
        ("1. First", "🧪 1. First"),
    ],
)
def test_an_icon_is_added_only_when_there_is_none(label: str, wanted: str) -> None:
    """A title never gets two icons."""
    assert_that(markup.with_icon(label, "🧪")).is_equal_to(wanted)


@pytest.mark.parametrize(
    ("key", "runtime", "name", "wanted"),
    [
        ("python-version", "Python", "3.12", "Python 3.12"),
        ("node-version", "Node.js", "22", "Node.js 22"),
        ("django-version", "Python", "5.2", "5.2"),
        ("python-version", "Python", "python3.12", "python3.12"),
        ("os", "Python", "macos", "macos"),
        (None, "Python", "a", "a"),
    ],
)
def test_a_version_gets_only_its_own_name(
    key: str | None, runtime: str, name: str, wanted: str
) -> None:
    """A version of a library is never shown as one of the language."""
    leg = model.Leg(
        leg_id=name, key=key, group=declare.Group.MATRIX, members=(name, "z")
    )
    job = sample.record(runtime=measured.Tool(name=runtime), leg=leg)
    jobs = view.View(view.line_up([job]))
    assert_that(jobs.label(name)).is_equal_to(wanted)


def test_shards_are_merged_before_they_are_shown() -> None:
    """Rows of shards would hide that they are parts of one run."""
    shard = sample.leg("1", ("1", "2"), group="shards")
    with pytest.raises(ValueError, match="merge the shards first"):
        view.line_up([shard])
    with pytest.raises(ValueError, match="no job to report on"):
        view.line_up([])


def test_every_expected_job_has_its_place() -> None:
    """A job without a record stays, in the order of the matrix."""
    members = ("a", "b", "c")
    records = [sample.leg("c", members), sample.leg("a", members)]
    jobs = view.line_up(records, {"b": Job.CANCELLED, "c": Job.SUCCESS})
    found = [(job.name, job.record is not None, job.job) for job in jobs]
    assert_that(found).is_equal_to(
        [("a", True, None), ("b", False, Job.CANCELLED), ("c", True, Job.SUCCESS)]
    )


@pytest.mark.parametrize(
    ("places", "ended", "names"),
    [
        (("a", "b"), {"a": Job.SUCCESS, "c": Job.FAILURE}, ["a", "c", "b"]),
        (("a",), {"b": Job.FAILURE}, ["b", "a"]),
        (("a",), {"a": Job.FAILURE}, ["a"]),
        (("a",), {}, ["a"]),
    ],
)
def test_no_job_the_caller_knows_is_left_out(
    places: tuple[str, ...], ended: dict[str, Job], names: list[str]
) -> None:
    """Merged runs of shards know nothing of each other; GitHub knows them all."""
    records = [sample.record(leg=model.Leg(leg_id=name)) for name in places]
    jobs = view.line_up(records, ended)
    assert_that([job.name for job in jobs]).is_equal_to(names)
    assert_that([job.job for job in jobs]).is_equal_to([*map(ended.get, names)])


def test_a_record_without_a_name_belongs_to_the_only_job() -> None:
    """Which of several jobs it is would be a guess."""
    (job,) = view.line_up([sample.record()], {"tests": Job.FAILURE})
    assert_that(job.job).is_equal_to(Job.FAILURE)
    with pytest.raises(ValueError, match="fits none of several jobs"):
        view.line_up([sample.record()], {"a": Job.FAILURE, "b": Job.SUCCESS})


@pytest.mark.parametrize(
    ("value", "same"),
    [
        ("tests/test_a.py::test_b[1-x]", True),
        ("adds two numbers", True),
        ("a :tada: b", False),
        ("run::tada::fast", False),
        ("costs $5 or $6", False),
        ("0123456789abcdef0123456789abcdef01234567", False),
        ("fix 0123abc", False),
        ("defaced", False),
        ("@team", False),
        ("a#1", False),
        ("www.example.com", False),
        ("two  spaces", False),
        (" a", False),
    ],
)
def test_text_that_github_changes_in_a_line_is_known(value: str, same: bool) -> None:
    """An emoji, a formula, a commit or a mention would hide the exact id."""
    assert_that(markup.unchanged(value)).is_equal_to(same)


def test_jobs_are_known_even_when_no_record_arrived() -> None:
    """How a job ended is enough for a row."""
    jobs = view.line_up([], {"a": Job.FAILURE, "b": Job.SKIPPED})
    assert_that([(job.name, job.record) for job in jobs]).is_equal_to(
        [("a", None), ("b", None)]
    )


@pytest.mark.parametrize(
    ("value", "seen"),
    [
        ("a", True),
        ("\u00e9", True),
        ("\x1b[31mred\x1b[0m", True),
        ("\x1b[31m\x1b[0m", False),
        (" \u200b\t", False),
        ("", False),
        (None, False),
    ],
)
def test_text_that_nobody_sees_is_known(value: str | None, seen: bool) -> None:
    """It would leave an empty cell."""
    assert_that(markup.shows(value)).is_equal_to(seen)


def test_a_job_whose_name_nobody_sees_still_has_one() -> None:
    """Two such jobs, and two that only look alike, stay apart."""
    names = ["\u200b", " \u2066", "a\u200b", " a ", "a (2)", "job 1"]
    jobs = view.View(view.line_up([], dict.fromkeys(names, Job.SUCCESS)))
    labels = [jobs.label(name) for name in names]
    assert_that(labels).is_equal_to(
        ["job 1", "job 2", "a", "a (2)", "a (2) (2)", "job 1 (2)"]
    )

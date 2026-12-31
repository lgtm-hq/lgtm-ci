# SPDX-License-Identifier: MIT
"""The written report counts every test and shows every job (#2123).

The records come from generators, so no case is chosen by hand. What must be read
in the text is worked out in ``report_text_laws``.
"""

from __future__ import annotations

from itertools import product
from typing import Any

import pytest
import report_build as sample
from assertpy import assert_that
from report import model, render, view
from report.table import Job
from report_laws import all_coverage, all_tests
from report_rules import faults
from report_text_laws import (
    KINDS,
    SHAPES,
    Told,
    job,
    shaped,
    wrong_addresses,
    wrong_text,
)

NAMES = ("a1", "b2", "c3")
WORDS = (None, *(str(word) for word in Job))


def written(told: Told, limit: int = render.LIMIT) -> str:
    """Return the report of what the caller hands over."""
    ended = {name: Job(word) for name, word in told.ended.items()}
    overall = Job(told.overall) if told.overall else None
    options = view.Options(comment_extras="skipped", max_failed_tests=1)
    entries = view.line_up(told.records, ended)
    text: str = render.render(entries, options, overall, limit=limit)
    return text


def check(cases: list[Told], limit: int = render.LIMIT) -> None:
    """Fail with the number of wrong reports and the first of them."""
    wrong = []
    for told in cases:
        report = written(told, limit)
        whole = "✂️ **Shortened" not in report
        found = [*wrong_text(told, report, whole=whole), *faults(report, limit)]
        wrong += [f"{why}\n{report}" for why in found]
    assert_that(wrong[:2]).described_as(f"{len(wrong)} wrong").is_empty()


def hand_overs(tests: list[Any]) -> list[Told]:
    """Return every way to hand over these jobs and one that did not report."""
    named = [job(name, own, NAMES) for name, own in zip(NAMES, tests, strict=False)]
    merged = [job(name, own) for name, own in zip(NAMES, tests, strict=False)]
    ends = dict.fromkeys(NAMES, "failure")
    return [
        Told(named),
        Told(named, overall="failure"),
        Told(merged),
        Told(merged, ends),
        Told(merged, {NAMES[2]: "failure"}),
        Told(named, ends | {"not in the matrix": "success"}),
    ]


@pytest.mark.parametrize("kind", KINDS)
def test_a_count_never_comes_from_the_length_of_a_list(kind: str) -> None:
    """One to three jobs that name all, some or none of the tests they count."""
    cases = [Told([job("a1", shaped(kind, shape))]) for shape in SHAPES]
    for shapes in product(SHAPES, repeat=2):
        cases += hand_overs([shaped(kind, shape) for shape in shapes])
    for shapes in product(SHAPES[1:], repeat=3):
        tests = [shaped(kind, shape) for shape in shapes]
        cases.append(
            Told([job(n, t, NAMES) for n, t in zip(NAMES, tests, strict=True)])
        )
    check(cases)


@pytest.mark.parametrize("word", WORDS)
def test_every_job_the_caller_knows_is_in_the_report(word: str | None) -> None:
    """Every state of a job, beside one without a record and one that passed."""
    coverage = all_coverage()
    some = [coverage[name] for name in ("not-requested", "missed", "unreadable")]
    good = sample.counted(31, 0, 11)
    cases = []
    for tests, measured in product(all_tests().values(), some):
        if tests.state == "not-a-test-job" and measured is some[0]:
            continue
        records = [job("a1", tests, coverage=measured), job("b2", good)]
        ends = {"b2": "success", "c3": "failure"} | ({"a1": word} if word else {})
        cases += [Told(records, ends), Told(records[:1], {"a1": word} if word else {})]
        cases.append(Told([job("a1", tests, NAMES, coverage=measured)], {}, word))
    check(cases)


@pytest.mark.parametrize("limit", [4_000, 1_500])
def test_a_shortened_report_counts_as_well(limit: int) -> None:
    """What gives way is the lists, never a number."""
    cases = [
        told
        for kind in KINDS
        for shapes in product(SHAPES[1:], repeat=2)
        for told in hand_overs([shaped(kind, shape) for shape in shapes])[:4:3]
    ]
    check(cases, limit)


# Names of a repository that hold the words of our own labels.
REPOSITORIES = (
    "job/workflow",
    "workflow-engine/job-log",
    "Job/log.job.log",
    "coverage/report",
    "test-report/files",
    "hosted-report/more-tests",
    "commit/attempt",
    "a/b",
)
KINDS_OF_FILES = ("report", "coverage", "files", "job", "workflow-log", "log-of-job")


@pytest.mark.parametrize("name", REPOSITORIES)
def test_no_word_of_ours_changes_an_address(name: str) -> None:
    """Each link leads to the address of the record, letter by letter."""
    home = f"https://git.example.com/{name}"
    paths = ("job log", "actions/workflow run/job (1)", "x/report/coverage")
    cases = []
    for path, count in product((None, *paths), (0, len(KINDS_OF_FILES))):
        files = tuple(
            model.Artifact(kind=kind, url=f"{home}/{kind}/{index}?workflow=job&log")
            for index, kind in enumerate(KINDS_OF_FILES[:count])
        )
        run = model.Run(
            id=7,
            attempt=2,
            server_url="https://git.example.com",
            repository=name,
            job_url=f"{home}/{path.replace(' ', '-')}" if path else None,
            head_commit=sample.COMMIT,
        )
        # Four failures of which one is shown: the link stands below the list too.
        more = {"run": run, "artifacts": files}
        tests = shaped("failed", (4, "a"))
        cases += [
            Told([sample.record(tests, **more)]),
            Told([job(leg, tests, ("a1", "b2"), **more) for leg in ("a1", "b2")]),
        ]
    wrong = []
    for told in cases:
        entries = view.line_up(told.records)
        report = render.render(entries, repository=home)
        wrong += [*wrong_addresses(told, report), *faults(report)]
    assert_that(wrong[:4]).described_as(f"{len(wrong)} wrong").is_empty()

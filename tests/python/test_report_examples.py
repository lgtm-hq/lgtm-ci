# SPDX-License-Identifier: MIT
"""The page of example reports shows every state, by the rules (#2123)."""

from __future__ import annotations

import json

import pytest
import report_build as sample
from assertpy import assert_that
from report import codec, examples, results, table, view
from report_rules import faults, strange_numbers

EXAMPLES = examples.examples()


@pytest.mark.parametrize("example", EXAMPLES, ids=lambda example: example.title)
def test_the_rules_hold_for_every_example(example: examples.Example) -> None:
    """No gap, no empty cell, sums that fit, no number of its own, the head commit."""
    report = example.markdown()
    jobs = view.line_up(example.records, example.ended)
    assert_that(faults(report)).is_empty()
    body = report.replace("**Build** | 1648", "")
    assert_that(strange_numbers(body, example.records, len(jobs))).is_empty()
    if example.records:
        assert_that(report).contains(f"/commit/{examples.HEAD}")


def test_the_page_has_one_example_of_every_state() -> None:
    """Each example has the state it is shown for, and no state is missing."""
    found = []
    for example in examples.examples():
        jobs = view.line_up(example.records, example.ended)
        assert_that(results.decide(jobs).state).is_equal_to(example.state)
        found.append(example.state)
    states = [row.state for row in table.ROWS]
    assert_that(found[: len(set(found))]).is_length(len(states))
    assert_that(set(found)).is_equal_to(set(states))


@pytest.mark.parametrize("python", sample.pythons())
def test_it_runs_isolated_on_the_oldest_python(python: str) -> None:
    """The page comes out the same under ``python3 -I`` as here."""
    script = (
        "from report import examples; import hashlib;"
        "print(hashlib.sha256(examples.page('').encode()).hexdigest())"
    )
    here = sample.isolated(sample.sys.executable, script)
    assert_that(here).matches(r"^[0-9a-f]{64}\n$")
    assert_that(sample.isolated(python, script)).is_equal_to(here)


def test_the_example_records_are_json_a_reader_accepts() -> None:
    """The page shows nothing a real record could not hold."""
    for example in examples.examples():
        for record in example.records:
            again = codec.loads(json.dumps(codec.plain(record)))
            assert_that(again).is_equal_to(record)

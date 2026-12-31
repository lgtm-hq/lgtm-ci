# SPDX-License-Identifier: MIT
"""What all readers of test results share: counting, names, times, JSON (#2123)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import pytest
import report_samples as samples
from assertpy import assert_that
from report import declare
from report.readers import gather, values

PASSED, FAILED = gather.Outcome.PASSED, gather.Outcome.FAILED


def _found(*outcomes: Any, gap: str = "", **about: Any) -> Any:
    """Return what a file with these outcomes holds."""
    found = gather.Found(gap=gap, about=gather.About(**about))
    for index, outcome in enumerate(outcomes):
        found.add(outcome, id=f"t{index}", message=f"m{index}")
    return found


def _report(files: list[Any]) -> Any:
    """Return what these files say together."""
    return gather.report(files)


def test_lists_are_cut_at_the_limit_and_the_rest_is_counted() -> None:
    """50 failed and 1,000 skipped tests are named; every one is counted."""
    skipped = gather.Outcome.SKIPPED
    tests = _report([_found(*[FAILED] * 60, *[skipped] * 1100)]).tests
    assert_that((len(tests.failed.tests), tests.failed.omitted)).is_equal_to((50, 10))
    assert_that((len(tests.skipped.tests), tests.skipped.omitted)).is_equal_to(
        (1000, 100)
    )


def test_a_kind_that_did_not_happen_is_absent() -> None:
    """No list is empty, and only a file that marks retries can say 0 flaky."""
    tests = _report([_found(PASSED)]).tests
    assert_that(tests.counts.flaky).is_none()
    assert_that(tests.failed or tests.skipped or tests.errors).is_none()
    marked = _report([_found(PASSED, retries=True)]).tests
    assert_that(marked.counts.flaky).is_zero()


def test_attempts_are_settled_by_the_last_one() -> None:
    """Failed then passed is flaky; a failure is never hidden by a skip."""
    cases = _found(FAILED, PASSED, FAILED, gather.Outcome.SKIPPED).cases
    flaky = gather.settle(cases[:2])
    assert_that((flaky.outcome, flaky.test.id)).is_equal_to(
        (gather.Outcome.FLAKY, "t0")
    )
    assert_that(flaky.test.attempts).is_equal_to(2)
    assert_that(gather.settle(cases[:3]).outcome).is_equal_to(FAILED)
    assert_that(gather.settle(cases[2:]).outcome).is_equal_to(FAILED)
    assert_that(gather.settle(cases[:1])).is_same_as(cases[0])


def test_a_text_that_does_not_fit_is_cut_and_said_to_be() -> None:
    """Long texts and half characters are changed, and ``cut`` names the field."""
    found: Any = gather.Found()
    found.add(FAILED, id="x" * 3000, message="\ud800 broken\nmore", variant="v" * 300)
    test = found.cases[0].test
    assert_that(test.cut).is_equal_to(("id", "message", "variant"))
    assert_that((len(test.id), len(test.variant))).is_equal_to((2000, 200))
    assert_that(test.message).is_equal_to("\ufffd broken\nmore")


def test_impossible_lines_and_empty_texts_are_absent() -> None:
    """Nothing is written as 0 or as an empty text."""
    found = gather.Found()
    found.add(FAILED, id="", line=0, attempts=0, message=" \n ", file="")
    test = found.cases[0].test
    assert_that(test.id).is_equal_to(gather.NAMELESS)
    assert_that([test.line, test.attempts, test.message, test.file]).is_equal_to(
        [None] * 4
    )


def test_several_files_are_added_and_their_time_is_a_sum() -> None:
    """One file per class: counts and times are added, a missing time is missing."""

    def part(start: str, seconds: str | None) -> Any:
        """Return a file with one passed test and a time."""
        number = None if seconds is None else Decimal(seconds)
        return _found(PASSED, timing=values.timing(seconds=number, started=start))

    late, early = "2026-12-30T10:00:00Z", "2026-12-30T09:00:00Z"
    got = _report([part(late, "1.5"), part(early, "0.25")])
    assert_that(got.tests.counts.passed).is_equal_to(2)
    assert_that(got.timing.started).is_equal_to(early)
    assert_that(got.timing.duration_ms).is_equal_to(1750)
    assert_that(got.timing.measures).is_equal_to(declare.Clock.SUM_OF_TESTS)
    assert_that(_report([part(late, "1"), part(early, None)]).timing).is_none()


def test_a_gap_makes_the_results_partial() -> None:
    """The reason names each gap, and what was counted stays."""
    tests = _report([_found(PASSED, gap="a stopped"), _found(FAILED)]).tests
    assert_that(tests.state).is_equal_to(declare.TestsState.PARTIAL)
    assert_that(tests.reason).is_equal_to("a stopped")
    assert_that(tests.counts.failed).is_equal_to(1)


@pytest.mark.parametrize(
    ("written", "expected"),
    [
        ("2026-12-30T08:36:03.8062971234+01:00", "2026-12-30T07:36:03.806297Z"),
        ("2026-12-30T00:10:00-0130", "2026-12-30T01:40:00Z"),
        ("2026-12-30T07:35:36Z", "2026-12-30T07:35:36Z"),
        ("2026-12-30T07:35:36", None),
        ("2026-12-30T07:35:36+99:99", None),
        ("2026-12-30T07:35:36+01:75", None),
        ("0001-01-01T00:00:00Z", None),
        ("2026-02-30T07:35:36Z", None),
        ("Wed, 30 Dec 2026 08:23:00 GMT", None),
        ("", None),
    ],
)
def test_times_become_utc_or_stay_unknown(written: str, expected: str | None) -> None:
    """A time without a zone is not guessed; decimals are cut to six."""
    assert_that(values.utc(written)).is_equal_to(expected)


def test_a_duration_is_rounded_and_keeps_the_tools_digits() -> None:
    """0 is no measurement, and nothing impossible is kept."""
    timing: Any = values.timing(seconds=Decimal("0.0296"), reported="0.0296")
    assert_that((timing.duration_ms, timing.reported)).is_equal_to((30, "0.0296"))
    for seconds in ("0", "-1", "9999999999"):
        assert_that(values.timing(seconds=Decimal(seconds), reported="x")).is_none()


@pytest.mark.parametrize(
    ("path", "root", "expected"),
    [
        ("/work/tests/a.py", "/work", "tests/a.py"),
        ("/work/tests/a.py", "/work/", "tests/a.py"),
        ("/workshop/a.py", "/work", "/workshop/a.py"),
        ("./spec/a.rb", None, "spec/a.rb"),
        ("C:\\repo\\tests\\a.cs", "C:\\repo", "tests/a.cs"),
        ("", "/work", ""),
    ],
)
def test_paths_below_the_workspace_become_relative(
    path: str, root: str | None, expected: str
) -> None:
    """Any other path stays as the tool wrote it."""
    assert_that(values.inside(path, root)).is_equal_to(expected)


@pytest.mark.parametrize(
    ("raw", "reason"),
    [
        (b"[]", "not a JSON object"),
        (b"{", "not readable JSON"),
        (b'{"a": 1, "a": 2}', "repeats a key"),
        (b'{"a": NaN}', "NaN is not JSON"),
        (b'{"a": ' + b"[" * 200_000, "not readable JSON"),
        (b'{"a": "\xff"}', "not UTF-8"),
        (b'{"a": "\x00"}', "a NUL byte"),
    ],
)
def test_bad_json_is_refused_with_the_reason(raw: bytes, reason: str) -> None:
    """Nothing is read from a file that is not exactly JSON."""
    with pytest.raises(values.Unreadable) as caught:
        values.load(raw)
    assert_that(str(caught.value)).contains(reason)


def test_a_value_of_another_kind_is_refused() -> None:
    """True is no number, and no number may take forever to work with."""
    item = values.load(b'{"n": true, "big": 1e999999999, "text": 1, "list": [1]}')
    for call in (
        lambda: values.may(item, "n", int),
        lambda: values.may(item, "big", Decimal),
        lambda: values.may(item, "text", str),
        lambda: values.objects(item, "list"),
        lambda: values.need(item, "absent", str),
    ):
        assert_that(call).raises(values.Unreadable).when_called_with()


def test_every_format_refuses_an_empty_file() -> None:
    """An empty file is no run without tests."""
    for form in samples.readers.Format:
        tests = samples.text(str(form), "").tests
        assert_that(tests.state).described_as(str(form)).is_equal_to(
            declare.TestsState.UNREADABLE
        )

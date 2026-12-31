# SPDX-License-Identifier: MIT
"""What of a record may leave its job, by the caller's choice (#2123)."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from .declare import MAX_LISTED, bounded
from .given import Given, Misuse
from .model import Record
from .readers.messages import in_one_line
from .tested import NAMED, Test

WITHHELD = (
    "The names and messages of the tests were not kept, because upload-report is "
    "false. The report of each test job, on the page of this run, has them"
)
#: How many tests of each list travel with a record, by ``DETAILS``: as many as a
#: comment shows, or none.
KEPT: dict[str, dict[str, int]] = {
    "comment": {
        "failed": 10,
        "errors": 10,
        "flaky": MAX_LISTED,
        "expected_failures": MAX_LISTED,
        "unexpected_passes": MAX_LISTED,
    },
    "none": {},
}
#: The lists a comment shows as a table, with one line of each message.
TABLES = ("flaky", "expected_failures", "unexpected_passes")


def reduced(given: Given, whole: Record) -> Record:
    """Return the record as it may leave the job.

    A caller who uploads no report does not want its texts in an artifact either. The
    page of the job is made of the whole record.
    """
    level = given.text("DETAILS")
    if not level:
        return whole
    if level not in KEPT:
        raise Misuse(f"DETAILS must be one of {', '.join(KEPT)}")
    lists: dict[str, Any] = {}
    for name in (*NAMED, "errors"):
        if (one := getattr(whole.tests, name)) is not None:
            most = KEPT[level].get(name, 0)
            tests = one.tests[:most]
            if name in TABLES:
                tests = tuple(map(_as_shown, tests))
            lists[name] = replace(one, tests=tests, omitted=one.number - len(tests))
    tests, gone = whole.tests, any(one.number for one in lists.values())
    if gone and level == "none":
        why = "; ".join(filter(None, [tests.reason, WITHHELD]))
        lists["reason"] = bounded(why)[0]
    sent = tuple(one for one in whole.artifacts if one.url)
    return replace(whole, tests=replace(tests, **lists), artifacts=sent)


def _as_shown(test: Test) -> Test:
    """Return a test with the one line of its message that a table shows."""
    line = in_one_line(test.message or "")
    if line == (test.message or ""):
        return test
    cut = dict.fromkeys((*test.cut, "message"))
    return replace(test, message=line or None, cut=tuple(cut))

# SPDX-License-Identifier: MIT
"""What of a record may leave its job, by the caller's choice (#2123)."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from .declare import MAX_LISTED, bounded
from .given import Given, Misuse
from .model import Record
from .readers.messages import in_one_line
from .show_tests import place_of, short_name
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
            tests = tuple(_as_shown(test, name in TABLES) for test in tests)
            lists[name] = replace(one, tests=tests, omitted=one.number - len(tests))
    tests, gone = whole.tests, any(one.number for one in lists.values())
    if gone and level == "none":
        why = "; ".join(filter(None, [tests.reason, WITHHELD]))
        lists["reason"] = bounded(why)[0]
    sent = tuple(one for one in whole.artifacts if one.url)
    return replace(whole, tests=replace(tests, **lists), artifacts=sent)


def _as_shown(test: Any, table: bool) -> Any:
    """Return a test or an error with the fields a comment can show for its list.

    A table has one line of the message, and either the id or place and name. The id
    may hold the suite, so where the name is shown the id is made of the other two.
    """
    seen: dict[str, Any] = {}
    if isinstance(test, Test):
        seen = {"suite": None, "variant": None}
        if table and (name := short_name(test)):
            seen["id"] = bounded(f"{place_of(test)} › {name}")[0]
        elif table:
            seen["name"] = None
    cut = set(test.cut)
    if table and test.message:
        seen["message"] = in_one_line(test.message)
        cut |= {"message"} if seen["message"] != test.message else set()
    left = {name for name in cut | set(test.hidden) if seen.get(name, name)}
    return replace(
        test,
        **seen,
        cut=tuple(sorted(cut & left)),
        hidden=tuple(name for name in test.hidden if name in left),
    )

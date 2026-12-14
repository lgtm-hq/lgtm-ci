#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# For license details, see the repository root LICENSE file.
"""One JUnit ``<testcase>`` and what its children can mean (#1686, #1853).

Loaded by ``junit_cases.py`` (``python3 -I``) through the ``sys.path`` fallback
of its importers: standard library only, Python 3.10 syntax.

pytest also counts a ``pytest.skip()`` raised in fixture teardown as a test of
its own in ``tests``, but writes it as one more ``<skipped type="pytest.skip">``
inside the test's own case, as its last child. Unlike a teardown expected
failure (#1832) the report is refused, because the slack would equal the
number of skipped tests, however many there are: the reader cannot tell a
report missing that many passing tests from this one. It only names the cause
(``teardown_skip_cause``) so the author can find it (#1853).
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

#: Outcome ranks; the highest seen in one test case wins.
PASSED, SKIPPED, XFAILED, FAILED = 0, 1, 2, 3
#: Test ids named in a reason; the others are counted ("and N more").
MAX_NAMED_IDS = 5
#: Characters of one id kept in a reason (cut).
MAX_ID_CHARS = 60


@dataclass
class Case:
    """One ``<testcase>``: id, outcome rank, reason and the child kinds seen."""

    case_id: str
    rank: int = PASSED
    reason: str = ""
    kinds: set[str] = field(default_factory=set)
    #: pytest's teardown error of the test case just before it.
    teardown: bool = False
    #: ``type`` of the last child when it is ``<skipped>``, else "": a last
    #: ``pytest.xfail`` may be pytest's teardown expected failure and a last
    #: ``pytest.skip`` a skip raised in teardown; ``tests`` counts either as
    #: one more test.
    last_type: str = ""
    #: How many failure, error and skipped children the case holds.
    elements: int = 0

    @property
    def last_xfail(self) -> bool:
        """Whether the last child is ``<skipped type="pytest.xfail">``."""
        return self.last_type == "pytest.xfail"

    @property
    def last_skip(self) -> bool:
        """Whether the last child is ``<skipped type="pytest.skip">``."""
        return self.last_type == "pytest.skip"

    @property
    def teardown_xfail(self) -> bool:
        """Whether the last child can only be a teardown expected failure.

        pytest writes a passing call's teardown expected failure exactly like
        a plain expected failure, so one child says nothing. After an earlier
        outcome it can only come from teardown.
        """
        return self.last_xfail and self.elements > 1

    @property
    def teardown_skip(self) -> bool:
        """Whether the last child can only be a skip raised in teardown.

        As for ``teardown_xfail``: one child is a plain skip, a
        ``pytest.skip`` after an earlier outcome can only come from teardown.
        """
        return self.last_skip and self.elements > 1


def teardown_skip_cause(
    cases: Sequence[Case],
    extra: int,
    shown: Callable[[str], str],
) -> str:
    """Return how a teardown ``pytest.skip()`` explains ``extra`` tests, or "".

    Args:
        cases: The suite's own test cases, pairs merged.
        extra: Tests the suite declares beyond the cases it holds.
        shown: Makes a test id fit for a job log line.

    Returns:
        A sentence naming the cause, up to ``MAX_NAMED_IDS`` ids and the fix,
        when some case ends in a ``pytest.skip`` that follows another outcome
        or the excess fits all final skips, alone or with final xfails; else "".
    """
    if extra <= 0:
        return ""
    ending = [case for case in cases if case.last_skip]
    # A passing call can leave a single outcome for either teardown event.
    # Count both kinds when they explain the entire excess, but name only skips.
    possible_xfails = sum(case.last_xfail for case in cases)
    all_skips = extra in (len(ending), len(ending) + possible_xfails)
    named = ending if all_skips else [c for c in ending if c.teardown_skip]
    if not named:
        return ""
    ids = [shown(case.case_id)[:MAX_ID_CHARS] or "(no id)" for case in named]
    listed = ", ".join(ids[:MAX_NAMED_IDS])
    if len(ids) > MAX_NAMED_IDS:
        listed += f" and {len(ids) - MAX_NAMED_IDS} more"
    # Fewer named cases than extra tests: a plain skip looks the same as a
    # skip in teardown after a passing call, so more cases may be concerned.
    least = " (at least)" if extra > len(named) else ""
    return (
        "Likely cause: a pytest.skip() raised in fixture teardown (after a yield)"
        " makes pytest count a test twice, so tests counts one more test than"
        f" the report holds. Test cases concerned{least}: {listed}."
        " Move the skip out of teardown, to the test or to fixture setup"
    )

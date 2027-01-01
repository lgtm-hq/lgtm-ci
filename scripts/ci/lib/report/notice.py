# SPDX-License-Identifier: MIT
"""What a comment on a pull request says when its report is gone or settled (#2241).

Such a comment is never deleted and never left with a result that no longer holds: its
text is replaced. Only what is known is said. A report that could not be read is no sign
that all is well.
"""

from __future__ import annotations

from .failed_check import FAILED, NO_REPORT, PASSED, UNREAD, with_verdict
from .markup import with_icon
from .message import Box, Message, Word


class State(Word):
    """What is known about the report of this run."""

    PASSED = "passed"
    NO_PREVIEW = "no preview"
    UNSAFE_PREVIEW = "preview not linked"
    NO_REPORT = "no report"
    UNREAD_REPORT = "report not read"


#: The box, the result and the sentence beside it.
SAID = {
    State.PASSED: (
        Box.PASSED,
        "The check passes now",
        "What an earlier run found is settled.",
    ),
    State.NO_PREVIEW: (Box.NOTE, "No preview was published for this run", ""),
    State.UNSAFE_PREVIEW: (
        Box.ATTENTION,
        "The preview of this run is not linked",
        "Its address is not a plain https:// address.",
    ),
    State.NO_REPORT: (Box.NOTE, NO_REPORT, ""),
    State.UNREAD_REPORT: (Box.ATTENTION, *UNREAD),
}


def message(state: State, name: str) -> Message:
    """Return the message that takes the place of a report.

    Args:
        state: What is known about the report.
        name: What the report is called, which is the heading. A check that passes says
            so there, as its failure does. A long name is shortened before that word.
    """
    box, result, said = SAID[state]
    if state is State.PASSED:
        name = with_icon(with_verdict(name, PASSED), "✅")
    elif name.endswith(FAILED):
        name = with_verdict(name.removesuffix(FAILED), FAILED)
    return Message(name, box, result, said=said)

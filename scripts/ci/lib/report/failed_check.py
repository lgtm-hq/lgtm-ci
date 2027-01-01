# SPDX-License-Identifier: MIT
"""Find out whether a comment still shows the failure of one check (#2241).

It reads nothing but the text it is given, so the script that posts can ask it too.
"""

from __future__ import annotations

import hashlib
import re

import comment_sanitize

from .markup import text, visible, with_icon

LIMIT = 200  # characters of a heading, as in ``place.heading``
FAILED, PASSED = " Failed", " Passed"
#: What a notice says when the report of a run is not there to be posted.
UNREAD = ("We couldn't download this run's report", "Check the run log for details.")
NO_REPORT = "No report was published for this run"
_BOXES = (
    f"\n\n> [!WARNING]\n> **⚠️ {text(UNREAD[0])}** · {text(UNREAD[1])}",
    f"\n\n> [!NOTE]\n> **ℹ️ {text(NO_REPORT)}**",
)
_STAMP = re.compile(r"<!-- lgtm-ci:history:latest .* -->")
_ARCHIVE = re.compile(
    r"\n\n---\n\n<details><summary>🕘 Previous runs \(\d+\)</summary>\n\n"
    r"<!-- lgtm-ci:history:start -->(?:\n.*)?$",
    re.DOTALL,
)


def with_verdict(name: str, verdict: str) -> str:
    """Return a title in which a long name is shortened, and never its verdict.

    Then it has a digest of the whole name, so two that begin alike stay apart.
    """
    name, room = visible(name), LIMIT - len(f"ℹ️ {verdict}")
    if len(name) > room:
        digest = f" {hashlib.sha256(name.encode()).hexdigest()[:8]}"
        name = comment_sanitize.cap(name, room - len(digest)) + digest
    return f"{name}{verdict}"


def shows_failure(body: str, marker: str, name: str) -> bool:
    """Tell whether the current result of a comment is that this check failed.

    Only its first line that is not blank counts, after the marker and the stamp. What a
    report quotes further down is an example, and what stands under "Previous runs" is
    over. Anything else is the result of another check or settled already.

    Args:
        body: The whole comment.
        marker: The marker of the check, which the first line has to hold as the poster
            reads it: up to the line feed, without one carriage return.
        name: The name of the check, as in the heading of its failure.
    """
    first, *lines = (line.removesuffix("\r") for line in body.split("\n"))
    if first != f"<!-- lgtm-ci:{marker} -->":
        return False
    if lines and _STAMP.fullmatch(lines[0]):
        del lines[0]
    current = _ARCHIVE.sub("", "\n".join(lines)).rstrip()
    heading = next((one for one in current.split("\n") if one.strip()), "").rstrip()
    plain = comment_sanitize.MODES["report-text"](name)
    if heading == comment_sanitize.report(f"## {plain}{FAILED}").strip():
        return True
    # A notice has an icon, which can be part of another name: its box has to be there.
    title = text(with_icon(visible(with_verdict(name, FAILED)), "ℹ️"), LIMIT)
    return heading == f"## {title}" and current.endswith(_BOXES)

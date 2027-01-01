# SPDX-License-Identifier: MIT
"""The caller's own fields as facts of a message (#1677, #2209).

They are part of the message, so the comment and the page of the run both have them.
"""

from __future__ import annotations

import comment_fields_parse as given

from .message import Value


def read(raw: str) -> tuple[list[tuple[str, Value]], list[str]]:
    """Return the fields as labels and values, and what the job log says about them.

    A line that is wrong becomes a note in its place. Nothing here can fail a job.
    """
    parsed = given.parse(raw)
    rows: list[tuple[str, Value]] = []
    if parsed.problem:
        reason = given.INPUT_REASONS[parsed.problem]
        rows.append((f"⚠️ {given.NAME}", Value(f"could not be read: {reason}")))
    notes = 0
    for item in parsed.items:
        if isinstance(item, given.Field):
            icon = "🌍" if item.label.casefold() == "environment" else "🏷️"
            shown = Value("", url=item.value) if item.link else Value(item.value)
            if item.github:  # a link would leave a mention there
                shown = Value(item.value, code=True)
            rows.append((f"{icon} {item.label}", shown))
        elif (notes := notes + 1) <= given.MAX_NOTES:
            rows.append((f"⚠️ {given.NAME} line {item.line}", Value(item.reason)))
    if notes > given.MAX_NOTES:
        held = f"{notes - given.MAX_NOTES} more lines not shown"
        rows.append((f"⚠️ {given.NAME}", Value(held)))
    return rows, given.log_lines(parsed)

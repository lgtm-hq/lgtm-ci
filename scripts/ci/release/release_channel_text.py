# SPDX-License-Identifier: MIT
"""Make untrusted text safe to log and to render as Markdown (#1937).

A rejected input or a transport error reaches the job log, an annotation, the
step summary and, through a notifier, an issue. The runner acts on ``::`` at
the start of a line and on ``##[`` anywhere in one; Markdown acts on brackets,
bare URLs and ``@`` mentions.
"""

from __future__ import annotations

import re

_MAX_QUOTED = 80


def plain(value: object) -> str:
    """Return ``value`` on one line, with every active character replaced."""
    return re.sub(r"[^A-Za-z0-9_ .,:()/-]", "?", f"{value}")


def quoted(value: str) -> str:
    """Return the start of a rejected value as a Markdown code span."""
    text = re.sub(r"[^A-Za-z0-9_ .,:()/@+={}~-]", "?", value[:_MAX_QUOTED])
    return f"`{text}`" if text.strip() else "an empty value"


def log_lines(text: str) -> str:
    """Return a multi-line text in which the runner finds no command."""
    return "\n".join(f"| {plain(line)}" for line in text.splitlines())

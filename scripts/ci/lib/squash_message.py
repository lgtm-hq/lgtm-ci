# SPDX-License-Identifier: MIT
"""Compose the message a squash merge of a pull request will produce (#1797).

The pure part of ``scripts/ci/actions/compose_squash_message.py``: given the pull
request, its commits and the two squash settings it returns the message GitHub's
merge button would commit. What each setting combination composes is documented in
``docs/reusable-workflows.md`` ("Squash commit message check"); merge commits
(more than one parent) never count and never contribute. Standard library only.
"""

from __future__ import annotations

import re
from typing import Any

TITLE_SETTINGS = ("PR_TITLE", "COMMIT_OR_PR_TITLE")
MESSAGE_SETTINGS = ("PR_BODY", "COMMIT_MESSAGES", "BLANK")
WRAP_WIDTH = 72


def split_commit_message(message: str) -> tuple[str, str]:
    """Split a commit message into its title and its body.

    Args:
        message: The full commit message.

    Returns:
        The first line, and the rest with surrounding blank lines removed.
    """
    text = message.replace("\r\n", "\n").strip("\n")
    title, _, rest = text.partition("\n")
    return title.strip(), rest.strip("\n")


def wrap_words(line: str, width: int) -> list[str]:
    """Re-flow one line at spaces, never breaking a word.

    Args:
        line: A line longer than ``width``.
        width: The column to wrap at.

    Returns:
        The wrapped lines; a word longer than ``width`` stays on its own line.
    """
    out: list[str] = []
    current = ""
    for word in line.split():
        if not current:
            current = word
        elif len(current) + 1 + len(word) <= width:
            current += " " + word
        else:
            out.append(current)
            current = word
    if current:
        out.append(current)
    return out or [""]


def wrap_pr_body(body: str, width: int = WRAP_WIDTH) -> str:
    """Wrap a pull request body the way GitHub wraps a ``PR_BODY`` squash body.

    GitHub re-flows the prose of the description at about 72 columns; fenced code
    and HTML lines are left as they are, so a long URL or a Renovate debug comment
    stays long. This is an approximation of that renderer, checked against real
    squash commits for the line lengths commitlint rules read, not byte for byte.

    Args:
        body: The pull request body (any line endings, may be empty).
        width: The column to wrap at.

    Returns:
        The body with prose lines wrapped.
    """
    out: list[str] = []
    fence = ""
    for raw in body.replace("\r\n", "\n").split("\n"):
        line = raw.rstrip()
        marker = re.match(r"^ {0,3}(`{3,}|~{3,})", line)
        if fence:
            out.append(line)
            ticks = marker.group(1) if marker else ""
            if ticks[:1] == fence[:1] and len(ticks) >= len(fence):
                fence = ""
        elif marker:
            fence = marker.group(1)
            out.append(line)
        elif len(line) <= width or re.match(r"^ {0,3}<", line):
            out.append(line)
        else:
            out.extend(wrap_words(line.strip(), width))
    return "\n".join(out).strip("\n")


def commit_entry(commit: dict[str, Any]) -> str:
    """Render one commit the way a ``COMMIT_MESSAGES`` squash body lists it.

    Args:
        commit: One item of the pull request's commit list.

    Returns:
        ``* <title>``, then a blank line and the unindented body when it has one.
    """
    title, body = split_commit_message(commit["commit"]["message"])
    return f"* {title}\n\n{body}" if body else f"* {title}"


def fallback_reason(title_setting: str, message_setting: str) -> str:
    """Say why the settings were not enough, naming the one that is missing.

    Args:
        title_setting: The resolved title setting, empty when nothing gave it.
        message_setting: The resolved message setting, empty when nothing gave it.

    Returns:
        A sentence for the log and the ``reason`` output.
    """
    names = {
        "squash-merge-commit-title": title_setting,
        "squash-merge-commit-message": message_setting,
    }
    missing = [name for name, value in names.items() if not value]
    why = (
        f"the API did not return {' and '.join(missing)} (the squash settings need "
        f"push access) and no input gave {'it' if len(missing) == 1 else 'them'}"
    )
    given = [f"{name} {value}" for name, value in names.items() if value]
    if given:
        why += f"; the {given[0]} that was given is not used on its own"
    return why


def single_commit_message(
    pr: dict[str, Any],
    commits: list[dict[str, Any]],
    message_setting: str = "",
) -> str:
    """Compose what a one-commit squash uses when the title setting is unknown.

    With ``COMMIT_OR_PR_TITLE`` a pull request of exactly one commit is squashed
    under that commit's title, not the PR title, so the title-only fallback lints
    this message as well. The body follows ``message_setting`` when it is known,
    else it is the commit's own body (``COMMIT_MESSAGES``).

    Args:
        pr: The pull request (``number``, ``title``, ``body``).
        commits: Its commits; merge commits are ignored.
        message_setting: ``PR_BODY``, ``COMMIT_MESSAGES`` or ``BLANK``; empty when
            not known.

    Returns:
        The message, or an empty string unless the pull request has exactly one
        commit that is not a merge commit.
    """
    real = [c for c in commits if len(c.get("parents") or []) < 2]
    if len(real) != 1:
        return ""
    return compose(pr, real, "COMMIT_OR_PR_TITLE", message_setting or "COMMIT_MESSAGES")


def compose(
    pr: dict[str, Any],
    commits: list[dict[str, Any]],
    title_setting: str,
    message_setting: str,
) -> str:
    """Compose the squash message for the given settings.

    Args:
        pr: The pull request (``number``, ``title``, ``body``).
        commits: Its commits; merge commits are ignored.
        title_setting: ``PR_TITLE`` or ``COMMIT_OR_PR_TITLE``.
        message_setting: ``PR_BODY``, ``COMMIT_MESSAGES`` or ``BLANK``.

    Returns:
        The full message: title, and the body after a blank line when not empty.
    """
    real = [c for c in commits if len(c.get("parents") or []) < 2]
    single = len(real) == 1
    title = (pr.get("title") or "").strip()
    commit_body = ""
    if single:
        commit_title, commit_body = split_commit_message(real[0]["commit"]["message"])
        if title_setting == "COMMIT_OR_PR_TITLE":
            title = commit_title
    body = ""
    if message_setting == "PR_BODY":
        body = wrap_pr_body(pr.get("body") or "")
    elif message_setting == "COMMIT_MESSAGES":
        if single and title_setting == "COMMIT_OR_PR_TITLE":
            body = commit_body
        else:
            body = "\n\n".join(commit_entry(c) for c in real)
    message = f"{title} (#{pr['number']})"
    if body.strip():
        message += "\n\n" + body.strip("\n")
    return message + "\n"

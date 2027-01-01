#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Judge the title of a pull request and say so on the page, in the log and in a file.

Usage: python3 -I pr_title.py [read]

With ``read`` it only puts the title into its output ``title``, as JSON, for the
comparison after the check.

The steps before it normalised the lists and checked the format; this one knows the
length, decides and writes one message (#2209). It exits 1 when the title is wrong or
could not be checked. All values come from the environment:

    CHECK_NAME        name of the check, the heading of the message
    TITLE             the title of the event
    TITLE_BEFORE      the output of ``read``, or nothing
    PULL_REQUEST      its number, to read the title GitHub has now
    GH_TOKEN          the token for that
    FORMAT_OUTCOME    outcome of the step that checks the format
    FORMAT_ERROR      its error message, or nothing
    FORMAT_TYPE, FORMAT_SCOPE, FORMAT_SUBJECT   the parts of the title it checked
    ALLOWED_TYPES, ALLOWED_SCOPES   one on each line
    REQUIRE_SCOPE     "true" when a scope is required
    MAX_LENGTH        most characters, or 0 or nothing for no limit
    COMMENT_FIELDS    fields of the caller (docs/comment-fields.md)
    MESSAGE_FILE      where the text for the comment goes

The output ``passed`` is true or false, or empty when the title was changed during the
run or is not known. The output ``title`` is the title it is about, as JSON, and only
when GitHub still had it after the check; without it no comment is written, and the
poster compares it once more (#2241). Standard library only.
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.request
from http.client import HTTPException
from importlib import import_module
from pathlib import Path
from typing import Any

LIB = Path(__file__).resolve().parents[1] / "lib"
if str(LIB) not in sys.path:  # python3 -I leaves it off
    sys.path.insert(0, str(LIB))

fields: Any = import_module("report.fields")
github_host: Any = import_module("github_host")
place: Any = import_module("report.place")
pr_title: Any = import_module("report.pr_title")
title_rules: Any = import_module("report.title_rules")
#: For one answer of GitHub; there is one more try.
SECONDS = 10


def main() -> int:
    """Write the message to every place; exit 1 unless the title is right."""
    env = os.environ
    facts = pr_title.Facts(
        event=env.get("TITLE", ""),
        before=_title(env.get("TITLE_BEFORE", "")),
        now=_present(),
        outcome=env.get("FORMAT_OUTCOME", ""),
        reason=env.get("FORMAT_ERROR", ""),
        judged=tuple(
            env.get(f"FORMAT_{part}", "") for part in ("TYPE", "SCOPE", "SUBJECT")
        ),
        rules=title_rules.Rules(
            types=_lines("ALLOWED_TYPES"),
            scopes=_lines("ALLOWED_SCOPES"),
            needs_scope=env.get("REQUIRE_SCOPE") == "true",
            limit=env.get("MAX_LENGTH", ""),
        ),
    )
    own, notes = fields.read(env.get("COMMENT_FIELDS", ""))
    decision = pr_title.decide(facts)
    if output := env.get("GITHUB_OUTPUT"):
        with Path(output).open("a", encoding="utf-8") as file:
            passed = str(decision.passed).lower() if decision.verified else ""
            file.write(f"passed={passed}\n")
            if decision.verified and facts.now is not None:
                file.write(f"title={json.dumps(facts.now)}\n")
    message = pr_title.message(env.get("CHECK_NAME", ""), facts, decision, own)
    page, comment = env.get(place.SUMMARY, ""), env.get("MESSAGE_FILE", "")
    place.send(message, page, comment, red=not decision.passed)
    print("".join(f"{note}\n" for note in notes), end="")
    return 0 if decision.passed else 1


def _present() -> str | None:
    """Return the title GitHub has now, or None when it does not say.

    It is asked without ``gh``, which a runner of its own need not have. The address is
    that of the server of the run, and the token is not handed on to another one.
    """
    env = os.environ
    where = f"repos/{env.get('GITHUB_REPOSITORY')}/pulls/{env.get('PULL_REQUEST')}"
    for wait in (1, 0):
        try:
            request = urllib.request.Request(
                f"{github_host.api_url()}/{where}",
                headers={
                    "Accept": "application/vnd.github+json",
                    "User-Agent": "title",
                },
            )
            request.add_unredirected_header(
                "Authorization", f"Bearer {env.get('GH_TOKEN', '')}"
            )
            opener = urllib.request.build_opener()
            with opener.open(request, timeout=SECONDS) as answer:
                title = json.load(answer)["title"]
            return title if isinstance(title, str) else None
        except (OSError, ValueError, LookupError, TypeError, HTTPException):
            time.sleep(wait)
    return None


def _title(said: str) -> str | None:
    """Return a title from its JSON, which keeps blanks and line breaks."""
    title = json.loads(said or "null")
    return title if isinstance(title, str) else None


def read() -> int:
    """Put the title before the check into the output ``title``, when GitHub says it."""
    title = _present()
    if title is not None and (output := os.environ.get("GITHUB_OUTPUT")):
        with Path(output).open("a", encoding="utf-8") as file:
            file.write(f"title={json.dumps(title)}\n")
    return 0


def _lines(name: str) -> tuple[str, ...]:
    """Return the lines of a variable that hold something."""
    lines = os.environ.get(name, "").splitlines()
    return tuple(line.strip() for line in lines if line.strip())


if __name__ == "__main__":
    sys.exit(read() if sys.argv[1:] == ["read"] else main())

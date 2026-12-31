# SPDX-License-Identifier: MIT
"""Whether a file was written by this run or lay there before it (#2123)."""

from __future__ import annotations

import os
import re
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

from .given import Given, Misuse

JOB = "job"  # as STARTED_AT
SECOND = 10**9
HEAD = 65_536
_SECONDS = re.compile(r"([0-9]{1,11})(?:\.([0-9]{1,9}))?")
_CREATED = re.compile(rb'"created":\s*([0-9]{9,11}(?:\.[0-9]{1,9})?)')
_STAMP = re.compile(rb'<testsuite\b[^>]*?\stimestamp="([^"]{10,40})"')


def moment_of(given: Given) -> int | None:
    """Return ``STARTED_AT`` in nanoseconds, or None when it is not set."""
    text = given.text("STARTED_AT")
    match = _SECONDS.fullmatch(text)
    if text and match is None:
        raise Misuse("STARTED_AT must be seconds since 1970, or 'job'")
    return (
        int(match[1]) * SECOND + int((match[2] or "").ljust(9, "0")) if match else None
    )


def tick(folder: Path) -> str:
    """Return a time that every file written from now on has, and none from before.

    The clock of a file system can be coarse: some know only whole seconds, and a file
    from just before would then look like one of this run. So this waits until a file
    in ``folder`` gets a later time than one it just wrote, mostly a few milliseconds.
    """
    with tempfile.NamedTemporaryFile(dir=folder, prefix=".lgtm-ci-") as probe:
        path = Path(probe.name)
        os.utime(path)
        before = now = path.stat().st_mtime_ns
        while now <= before:
            time.sleep(0.002)
            os.utime(path)
            now = path.stat().st_mtime_ns
    return f"{now // SECOND}.{now % SECOND:09}"


def job_began(given: Given) -> int | None:
    """Return when the job began: the runner writes the event's file before any step."""
    path = Path(given.text("GITHUB_EVENT_PATH"))  # not set, it would be this folder
    try:
        return path.stat().st_mtime_ns if path.is_file() else None
    except OSError:
        return None


def too_old(given: Given, path: Path, written: int, since: int) -> str:
    """Say why a file is not of this run, or return an empty text."""
    old = "is older than this run"
    if given.text("STARTED_AT") == JOB and (made := _made(path)) is not None:
        return old if made < since // SECOND else ""  # some name whole seconds only
    if written < since:
        return old
    whole = "." not in given.text("STARTED_AT") and given.text("STARTED_AT") != JOB
    if whole and written // SECOND == since // SECOND:
        # A caller's own start in whole seconds: both can be true.
        return (
            "was written in the second in which the tests began, so nobody can tell "
            "whether it is of this run. Use the output started-at of the command start"
        )
    return ""


def _made(path: Path) -> float | None:
    """Return when a report says that it was made, or None.

    A file that came with the checkout is new on the disk, whatever run it is from.
    pytest's JSON says ``created``, and a JUnit suite has a ``timestamp``. One without
    a zone may be local or UTC; the later one counts, so that no file of this run is
    refused for it.
    """
    with path.open("rb") as stream:
        head = stream.read(HEAD)
    if head.lstrip().startswith(b"{"):
        match = _CREATED.search(head)
        return float(match[1]) if match else None
    match = _STAMP.search(head)
    try:
        text = match[1].decode("ascii").replace("Z", "+00:00") if match else ""
        found = datetime.fromisoformat(text)
        if found.tzinfo:
            return found.timestamp()
        both = (found, found.replace(tzinfo=timezone.utc))
        return max(one.timestamp() for one in both)
    except (ValueError, OverflowError, OSError):
        return None

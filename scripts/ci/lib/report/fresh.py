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
_MEASURED = re.compile(rb'\s*\{\s*"meta":\s*\{[^{}]*?"timestamp":\s*"([^"]{10,40})"')
_COBERTURA = re.compile(rb'<coverage\b[^>]*?\stimestamp="([0-9]{12,13})"')


def moment_of(given: Given) -> int | None:
    """Return ``STARTED_AT`` in nanoseconds, or None when it is not set."""
    text = given.text("STARTED_AT")
    match = _SECONDS.fullmatch(text)
    if text and match is None:
        raise Misuse("STARTED_AT must be seconds since 1970, or 'job'")
    return _nanoseconds(text)[0] if match else None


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
    """Return when the job began: when the runner made the folder of the event's file.

    It does so before the first step, in a temporary folder that it cleared for the job.
    The file itself is no clock: the runner writes it again before every step (runner
    v2.339.1, ``ExecutionContext.WriteWebhookPayload``). That leaves the folder's time.
    It holds unless somebody writes into that folder, which belongs to the runner, or
    a runner of one's own could not clear it: it says so in its log and goes on.
    """
    path = Path(given.text("GITHUB_EVENT_PATH"))  # not set, it would be this folder
    try:
        return path.parent.stat().st_mtime_ns if path.is_file() else None
    except OSError:
        return None


def too_old(given: Given, path: Path, written: int, since: int) -> str:
    """Say why a file is not of this run, or return an empty text."""
    old = "is older than this run"
    if written < since:
        return old
    by_job = given.text("STARTED_AT") == JOB
    made, exact = _made(path) if by_job else (written, "." in given.text("STARTED_AT"))
    if made is None or (exact and made >= since) or made // SECOND > since // SECOND:
        return ""
    if exact or made // SECOND < since // SECOND:
        return old
    # One of the two times is in whole seconds: both can be true.
    return (
        "was written in the second in which the tests began, so nobody can tell "
        "whether it is of this run. Use the output started-at of the command start"
    )


def _made(path: Path) -> tuple[int | None, bool]:
    """Return when a report says that it was made, and whether it names a fraction.

    A file that came with the checkout is new on the disk, whatever run it is from.
    pytest's JSON says ``created``; a JUnit suite, the JSON of coverage.py and Cobertura
    have a ``timestamp``. A date without a zone may be local or UTC, as from tests in a
    container; the later one counts, so that no file of this run is refused for it. The
    runners of GitHub run in UTC, so there it is exact. Of Cobertura only milliseconds
    count, as coverage.py writes them: seconds can be a date that the build was given.
    """
    with path.open("rb") as stream:
        head = stream.read(HEAD)
    if head.lstrip().startswith(b"{"):
        match = _MEASURED.match(head)
        created = None if match else _CREATED.search(head)
        if match is None:
            return _nanoseconds(created[1].decode()) if created else (None, True)
    elif cobertura := _COBERTURA.search(head):
        return int(cobertura[1]) * SECOND // 1000, True
    else:
        match = _STAMP.search(head)
    try:
        text = match[1].decode("ascii").replace("Z", "+00:00") if match else ""
        found = datetime.fromisoformat(text)
        both = [found] if found.tzinfo else [found, found.replace(tzinfo=timezone.utc)]
        seconds = max(int(one.timestamp()) for one in both)
        return seconds * SECOND + found.microsecond * 1000, "." in text
    except (ValueError, OverflowError, OSError):
        return None, True


def _nanoseconds(text: str) -> tuple[int, bool]:
    """Return a number of seconds as it is written, and whether it has a fraction."""
    whole, _, part = text.partition(".")
    return int(whole) * SECOND + int(part.ljust(9, "0")), bool(part)

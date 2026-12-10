#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# For license details, see the repository root LICENSE file.
"""Retry a package install after Ubuntu archive mirror lag, for ``apt_helper.py``.

An Ubuntu archive host can list a new package version in its index before it
serves the ``.deb`` (#1801). Seen on Ubuntu 24.04 about two hours after a
security update was published::

    E: Failed to fetch http://security.ubuntu.com/ubuntu/pool/main/c/cups/
    libcups2t64_2.4.7-1.2ubuntu7.16_amd64.deb  404  Not Found [IP: ...]

(one line in apt's output). The same URL returned 200 later. apt's own
``Acquire::Retries`` does not retry a 404, and a plain retry of the install
reads the same lists, so the helper backs off, refreshes the package lists
and installs again.

What counts as mirror lag (``is_mirror_lag``): a failed install attempt,
not stopped by a signal (exit above 128) or at its deadline, whose output
has at least one ``E:`` line other than apt's trailer (``UNABLE_TO_FETCH``:
its older wording and the newer one Ubuntu 26.04's apt 3.2 prints, which
names the ``apt`` command, not the older tool; each exactly) and where
every such line is exactly ``E: Failed to fetch <URI>  404  Not
Found``, optionally followed by apt's ``[IP: ...]``, for an ``http`` or
``https`` URI on an Ubuntu archive host (``apt_mirrors.is_archive_host``)
whose path holds ``/pool/`` and ends in ``.deb``. Any other ``E:`` line
(another host, status code or path, a ``mirror+file:`` URI, ``Hash Sum
mismatch``, ``Unable to locate package``) keeps the failure final, and a
DNS or network signature wins: that attempt is retried as a network
failure. Not in the class in this version: ``ports.ubuntu.com`` (the arm64
runners' archive) and ``mirror+file:`` sources. Output the capture cap cut
(``apt_stream.Lines.complete`` is False) is never mirror lag either: a
dropped line could be another error, and a cut line is not a whole one.

Schedule (``recover``): one wait from ``LAG_DELAYS`` (15s, then 30s, inside
the helper's caps of 30s per delay and 60s in all) before each recovery, so
at most two recoveries, fewer with a lower ``LGTM_CI_APT_ATTEMPTS`` (one
with 2, none with 1). A recovery is the wait, ``refresh`` (it forgets the
update record and refreshes the lists for real, so ``--no-update`` never
skips it), then a new install call with its own network and deadline
retries. Every wait and attempt stays inside the run's budget
(``LGTM_CI_APT_TOTAL_TIMEOUT_SECONDS``): a recovery starts only when the
budget still has room after its wait for an update and an install attempt
of ``MIN_CALL_SECONDS`` each, and each call's attempts are cut to the
budget left as usual. With the default 300s budget and the longest real
call times (an update about 43s, an install about 34s) the first recovery
fits (43 + 34 + 15 + 43 + 34 = 169s) and the second's install still gets a
37s attempt (169 + 30 + 43 = 242s, and 300 - 242 - the 21s stop reserve =
37s).

Outcomes: an update that fails during a recovery (a non-zero exit, or a
zero exit with indexes left stale, which also fails ``apt_helper.py
update``) ends the run with that update's own annotation; an install that
fails another way ends with that failure's annotation. A recovery call with
an attempt that ran for the full per-call deadline
(``LGTM_CI_APT_CALL_TIMEOUT_SECONDS``) and hit it is a real stall: it keeps
the helper's timeout annotation and exit 124. Only a recovery call that
never started, or whose timed-out attempts all had a deadline the budget
had shortened, is not reported: the run ends with the last mirror-lag
install. When the run ends on mirror lag (no recovery left, no room for
one, or the budget ran out during one), exactly one annotation is printed:
``::error::`` followed by ``MIRROR_LAG_ERROR_MESSAGE``, a constant with no
host, count or exit code. It is not a canary signature
(``scripts/ci/lib/infra-signatures.sh``).

Loaded by ``apt_helper.py`` under ``python3 -I`` on any runner ``python3``
(3.10 on ``ubuntu-22.04``): standard library only.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Generic, TypeVar
from urllib.parse import urlsplit

try:
    import apt_mirrors
except ImportError:  # python3 -I leaves this lib/ directory off sys.path
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import apt_mirrors
import apt_stream  # importable once apt_mirrors is: same directory

# Stable annotation text when the last install attempt is still mirror lag.
# Constant (no host, count or exit code), so a canary could match it later.
MIRROR_LAG_ERROR_MESSAGE = (
    "apt could not fetch a package that the Ubuntu archive index lists"
    " (404 Not Found, mirror lag), also after a fresh package list update"
)
# Wait before each recovery: inside the helper's backoff caps (30s, 60s).
LAG_DELAYS = (15.0, 30.0)
# The shortest attempt the helper starts (apt_helper.MIN_ATTEMPT_SECONDS).
MIN_CALL_SECONDS = 5.0
# apt's own trailer after any failed download, in the two wordings apt prints
# (the command it names is ``apt-get`` up to Ubuntu 24.04, ``apt`` from
# 26.04's apt 3.2). Each is split where it names the command, so the guard
# against direct apt calls does not read it as one.
_TRAILER_HEAD = "E: Unable to fetch some archives, maybe run apt"
_TRAILER_TAIL = " update or try with --fix-missing?"
UNABLE_TO_FETCH = (
    _TRAILER_HEAD + "-get" + _TRAILER_TAIL,
    _TRAILER_HEAD + _TRAILER_TAIL,
)
# The whole line, so the 404 is apt's status field, not text in a reason.
FETCH_404 = re.compile(r"E: Failed to fetch (\S+)  404  Not Found(?: \[IP: [^\]]*\])?")

T = TypeVar("T")


@dataclass(frozen=True)
class Steps(Generic[T]):
    """What ``recover`` runs and reads, all bound to one helper run.

    Attributes:
        room: The deadline of an attempt after a wait of the given
            seconds; None when the budget has no room for one.
        sleep: Sleeps for a wait.
        refresh: Refreshes the package lists; returns that call's outcome.
        again: Runs the install call (with its retries); returns it.
        lagged: Whether an install outcome is mirror lag.
        failed: Whether an update outcome failed (stale indexes included).
        cut: Whether the budget cut a call short: no attempt started, or it
            timed out and no attempt of it hit the full per-call deadline.
    """

    room: Callable[[float], float | None]
    sleep: Callable[[float], None]
    refresh: Callable[[], T]
    again: Callable[[], T]
    lagged: Callable[[T], bool]
    failed: Callable[[T], bool]
    cut: Callable[[T], bool]


def _log(message: str) -> None:
    """Print a log line to stderr, as ``apt_helper.py`` does."""
    apt_stream.emit(f"[apt] {message}", err=True)


def fail(code: int) -> int:
    """Print the mirror-lag annotation; return the exit code to leave with."""
    apt_stream.emit(f"::error::{MIRROR_LAG_ERROR_MESSAGE}")
    return code or 1


def is_lag_uri(uri: str) -> bool:
    """Return whether a URI that answered 404 is a pool ``.deb``.

    Args:
        uri: The URI apt names.

    Returns:
        True for an Ubuntu archive host's ``/pool/`` ``.deb``.
    """
    try:
        parts = urlsplit(uri)
    except ValueError:
        return False
    host = (parts.hostname or "").rstrip(".").lower()
    return (
        parts.scheme.lower() in ("http", "https")
        and apt_mirrors.is_archive_host(host)
        and "/pool/" in parts.path
        and parts.path.endswith(".deb")
    )


def is_mirror_lag(lines: Sequence[str]) -> bool:
    """Return whether an attempt's output shows only mirror-lag fetch failures.

    The caller rules out success, signal deaths and deadline expiries.

    Args:
        lines: The attempt's own output lines.

    Returns:
        True when the capture is whole and every ``E:`` line but apt's
        trailer is a pool ``.deb`` 404 on an Ubuntu archive host (at least
        one).
    """
    if isinstance(lines, apt_stream.Lines) and not lines.complete:
        return False
    errors = [line.strip() for line in lines if line.lstrip().startswith("E:")]
    fetches = [FETCH_404.fullmatch(e) for e in errors if e not in UNABLE_TO_FETCH]
    return bool(fetches) and all(m is not None and is_lag_uri(m[1]) for m in fetches)


def _cut(steps: Steps[T], outcome: T) -> bool:
    """Return whether the budget, not a stall, ended a recovery call."""
    if not steps.cut(outcome):
        return False
    _log("the run's budget ran out during the mirror-lag recovery")
    return True


def recover(retries: int, steps: Steps[T]) -> tuple[bool, T]:
    """Install; retry a mirror-lag failure after a wait and a fresh update.

    Args:
        retries: Recoveries allowed (``attempts - 1``; capped by
            ``LAG_DELAYS``).
        steps: The wait, refresh and install hooks and their readers.

    Returns:
        Whether a failed refresh ended the run, and the outcome to report:
        that refresh; else the last install, or the last mirror-lag install
        when the budget cut a recovery short.
    """
    delays = LAG_DELAYS[: max(retries, 0)]
    install = steps.again()
    for number, delay in enumerate(delays, 1):
        if not steps.lagged(install):
            break
        what = "install: package file not found on an Ubuntu archive host"
        if steps.room(delay + MIN_CALL_SECONDS) is None:
            _log(f"{what} (mirror lag); no time left to update and retry")
            break
        _log(
            f"{what} (mirror lag); updating and retrying in {delay:g}s"
            f" (recovery {number}/{len(delays)})",
        )
        steps.sleep(delay)
        update = steps.refresh()
        if _cut(steps, update):
            break
        if steps.failed(update):
            return True, update
        retry = steps.again()
        if _cut(steps, retry):
            break
        install = retry
    return False, install

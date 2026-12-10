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
not stopped by a signal (exit above 128) or at its deadline, whose
output has at least one ``E: Failed to fetch <URI>  404  Not Found`` line and
where every ``E: Failed to fetch`` line is one: an ``http`` or ``https`` URI
on an Ubuntu archive host (``apt_mirrors.is_archive_host``) whose path holds
``/pool/`` and ends in ``.deb``. Any other host, status code or path, a
``mirror+file:`` URI, or another fetch failure next to it stays final.
``Hash Sum mismatch`` and ``File has unexpected size`` are not in the class.
A DNS or network signature wins: that attempt is retried as a network
failure.

Schedule (``recover``): one wait from ``LAG_DELAYS`` (15s, then 30s, inside
the helper's caps of 30s per delay and 60s in all) before each recovery, at
most ``attempts - 1`` recoveries (``LGTM_CI_APT_ATTEMPTS``, so 2 by default
and none with 1). A recovery is the wait, ``refresh`` (it forgets the update
record and refreshes the lists for real, so ``--no-update`` never skips
it), then a new install call with its own network and deadline retries.
Every wait and attempt stays inside the run's budget
(``LGTM_CI_APT_TOTAL_TIMEOUT_SECONDS``): a recovery starts only when the
budget still has room for an attempt after the wait, and each call's
attempts are cut to the budget left as usual. With the default 300s budget
and the longest real call times (an update about 43s, an install about
34s) the first recovery fits (43 + 34 + 15 + 43 + 34 = 169s) and the
second's install still gets a 37s attempt (169 + 30 + 43 = 242s, and 300 -
242 - the 21s stop reserve = 37s); when no room is left the run stops with
the mirror-lag annotation.

Outcomes: a failed refresh ends the run with the update's own annotation; an
install that fails another way ends with that failure's annotation. When
the last install attempt is still mirror lag (no recovery left, or no room
in the budget), exactly one annotation is printed: ``::error::`` followed by
``MIRROR_LAG_ERROR_MESSAGE``, a constant with no host, count or exit code.
It is not a canary signature (``scripts/ci/lib/infra-signatures.sh``).

Loaded by ``apt_helper.py`` under ``python3 -I`` on any runner ``python3``
(3.10 on ``ubuntu-22.04``): standard library only.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Generic, Protocol, TypeVar
from urllib.parse import urlsplit

try:
    import apt_mirrors
except ImportError:  # python3 -I leaves this lib/ directory off sys.path
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import apt_mirrors

# Stable annotation text when the last install attempt is still mirror lag.
# Constant (no host, count or exit code), so a canary could match it later.
MIRROR_LAG_ERROR_MESSAGE = (
    "apt could not fetch a package that the Ubuntu archive index lists"
    " (404 Not Found, mirror lag), also after a fresh package list update"
)
# Wait before each recovery: inside the helper's backoff caps (30s, 60s).
LAG_DELAYS = (15.0, 30.0)
# Matched as apt prints (``apt_stream``), so a capped capture keeps the line.
MARKS = ("Failed to fetch",)

FETCH = re.compile(r"E: Failed to fetch (\S+)(.*)")
NOT_FOUND = re.compile(r"\s404\s+Not Found\b")


class _Lagged(Protocol):  # pylint: disable=too-few-public-methods
    """An apt call outcome as ``recover`` reads it."""

    returncode: int
    mirror_lag: bool


T = TypeVar("T", bound=_Lagged)


@dataclass(frozen=True)
class Steps(Generic[T]):
    """What ``recover`` runs, all bound to one helper run.

    Attributes:
        room: The deadline of an attempt after a wait of the given
            seconds; None when the budget has no room for one.
        sleep: Sleeps for a wait.
        refresh: Refreshes the package lists; returns that call's outcome.
        again: Runs the install call (with its retries); returns it.
        log: Writes a log line.
    """

    room: Callable[[float], float | None]
    sleep: Callable[[float], None]
    refresh: Callable[[], T]
    again: Callable[[], T]
    log: Callable[[str], None]


def is_lag_fetch(uri: str, rest: str) -> bool:
    """Return whether one ``E: Failed to fetch`` line is a pool ``.deb`` 404.

    Args:
        uri: The URI apt names.
        rest: The rest of the line after the URI.

    Returns:
        True for a 404 on an Ubuntu archive host's ``/pool/`` ``.deb``.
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
        and NOT_FOUND.search(rest) is not None
    )


def is_mirror_lag(lines: Sequence[str]) -> bool:
    """Return whether an attempt's output shows only mirror-lag fetch failures.

    The caller rules out success, signal deaths and deadline expiries.

    Args:
        lines: The attempt's own output lines.

    Returns:
        True when there is at least one ``E: Failed to fetch`` line and every
        one is a pool ``.deb`` 404 on an Ubuntu archive host.
    """
    fetches = [FETCH.match(line.strip()) for line in lines]
    found = [match for match in fetches if match is not None]
    return bool(found) and all(is_lag_fetch(m.group(1), m.group(2)) for m in found)


def recover(retries: int, steps: Steps[T]) -> tuple[bool, T]:
    """Install; retry a mirror-lag failure after a wait and a fresh update.

    Args:
        retries: Recoveries allowed (``attempts - 1``; capped by
            ``LAG_DELAYS``).
        steps: The wait, refresh, install and log hooks.

    Returns:
        Whether a refresh ended the run (it failed), and the outcome of
        the call that ended it.
    """
    delays = LAG_DELAYS[: max(retries, 0)]
    install = steps.again()
    for number, delay in enumerate(delays, 1):
        if not install.mirror_lag:
            break
        what = "install: package file not found on an Ubuntu archive host"
        if steps.room(delay) is None:
            steps.log(f"{what} (mirror lag); no time left to update and retry")
            break
        steps.log(
            f"{what} (mirror lag); updating and retrying in {delay:g}s"
            f" (recovery {number}/{len(delays)})",
        )
        steps.sleep(delay)
        update = steps.refresh()
        if update.returncode != 0:
            return True, update
        install = steps.again()
    return False, install

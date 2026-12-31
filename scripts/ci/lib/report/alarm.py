# SPDX-License-Identifier: MIT
"""A time limit for a command; a step of a composite action cannot have one (#2123)."""

from __future__ import annotations

import signal
from collections.abc import Iterator
from contextlib import contextmanager


@contextmanager
def limited(seconds: int) -> Iterator[None]:
    """Stop a command that hangs, so that it cannot hold the job for hours.

    Windows has no such signal; only the time limit of the job holds there.
    """
    if not hasattr(signal, "SIGALRM"):
        yield
        return

    def stop(*_: object) -> None:
        """End what hangs; a reader that is stopped gets a little time to say so."""
        signal.alarm(max(1, seconds // 8))
        raise TimeoutError(None, f"it took longer than {seconds} seconds")

    before = signal.signal(signal.SIGALRM, stop)
    signal.alarm(seconds)
    try:
        yield
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, before)

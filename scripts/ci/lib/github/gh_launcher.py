# SPDX-License-Identifier: MIT
"""Start gh from Python through ``run-gh``, for the server of the run (#2183)."""

from __future__ import annotations

import errno
import os
import shutil
from pathlib import Path

RUN_GH = str(Path(__file__).resolve().parent / "run-gh")


def launcher() -> str:
    """Return the first word of a command that starts ``gh``.

    Raises:
        FileNotFoundError: When there is no ``gh``, as if it were started itself. It
            tells callers that no request was sent; ``run-gh`` can only exit with 127.
    """
    if shutil.which("gh") is None:
        raise FileNotFoundError(errno.ENOENT, os.strerror(errno.ENOENT), "gh")
    return RUN_GH

# SPDX-License-Identifier: MIT
"""``again``: whether a job that runs again may replace what has its name (#2123).

The upload's ``overwrite`` deletes whatever has the name. After "Re-run all jobs" GitHub
has removed every artifact of the run itself, so what is there then is of this attempt:
another call's with the same name. Replacing it would hide that call, and its result is
lost without a word. So only a result of an earlier attempt is replaced. In every other
case, also when nobody can tell, both stay, and the job that collects them says so.
"""

from __future__ import annotations

import re
from pathlib import Path

from .codec import RecordError, loads
from .given import Given

#: What the download action would read as a glob; a backslash takes the meaning away.
SPECIAL = re.compile(r"[\[\]{}()!+@,#]")


def outputs(given: Given) -> dict[str, str]:
    """Return the outputs of the step before the download, or of the one after it.

    With ``BEFORE``, the folder with what has the name now, it is ``overwrite``. Without
    it ``pattern``: ``RESULT_NAME`` as the download action takes it literally.
    """
    if not given.text("BEFORE"):
        name = given.need("RESULT_NAME", "the name of the artifact")
        return {"pattern": SPECIAL.sub(r"\\\g<0>", name)}
    try:
        path = Path(given.text("BEFORE")) / "results.v2.json"
        run = loads(path.read_bytes()).run
    except (OSError, RecordError):
        run = None
    now = given.whole("GITHUB_RUN_ATTEMPT", 10**6) or 1
    return {"overwrite": str(run is not None and run.attempt < now).lower()}

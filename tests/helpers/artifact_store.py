# SPDX-License-Identifier: MIT
"""The artifacts of one workflow run, as GitHub really keeps them (#2123).

Seen in real runs: a second upload of a name is accepted without ``overwrite``, both are
in the list of the run, and a download by name takes one of them without a word. Ids do
not rise with time. ``overwrite`` deletes one artifact with the name, the one with the
highest id. "Re-run all jobs" removes every artifact; "Re-run failed jobs" removes none.

``install`` puts a ``gh`` on the path that answers the two requests of
``wait-for-artifacts.sh`` from a store, and a ``sleep`` that does not wait.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

GH = """#!/usr/bin/env python3
import json, sys, zipfile
from pathlib import Path

there = json.loads(Path(__file__).with_name("artifacts.json").read_text("utf-8"))
address = next(one for one in sys.argv if one.startswith("repos/"))
if "/runs/" in address:
    if there is None:
        sys.exit("gh: Resource not accessible by integration (HTTP 403)")
    # Two pages: what is on the second one counts too.
    pages = [there[:1], there[1:]]
    total = {"total_count": len(there)}
    print(json.dumps([total | {"artifacts": page} for page in pages]))
else:
    number = int(address.split("/artifacts/")[1].split("/")[0])
    folder = Path(next(one["path"] for one in there if one["id"] == number))
    with zipfile.ZipFile(sys.stdout.buffer, "w") as archive:
        for path in sorted(folder.rglob("*")):
            if path.is_file():
                archive.write(path, path.relative_to(folder))
"""


class Store(dict[str, Path]):
    """What a download by name takes, and beside it what nobody sees."""

    def __init__(self) -> None:
        super().__init__()
        self.hidden: dict[str, list[Path]] = {}
        #: False: the token of the job may not list the artifacts.
        self.listable = True
        #: Every upload of the run, by its ID.
        self.sent: dict[str, Path] = {}

    def upload(self, name: str, folder: Path, *, overwrite: bool) -> None:
        """Take an artifact; with ``overwrite`` one that has its name goes first."""
        self.sent[str(len(self.sent) + 1)] = folder
        if overwrite and name in self:
            others = self.hidden.get(name)
            if others:
                self[name] = others.pop()
            else:
                del self[name]
        if name in self:
            self.hidden.setdefault(name, []).append(folder)
        else:
            self[name] = folder

    def clear(self) -> None:
        """Remove everything, as "Re-run all jobs" does."""
        super().clear()
        self.hidden.clear()

    def named(self, name: str) -> int:
        """Return how many artifacts have a name."""
        return int(name in self) + len(self.hidden.get(name, []))

    def install(self, place: Path) -> str:
        """Write the commands for this store and return the path with them."""
        place.mkdir(parents=True, exist_ok=True)
        every = list(self.items())
        every += [(name, one) for name, more in self.hidden.items() for one in more]
        # Its first upload has the higher id, as in the run where this was seen.
        listed = [
            {"id": 900 - number, "name": name, "path": str(path), "expired": False}
            for number, (name, path) in enumerate(every)
        ]
        shown = listed if self.listable else None
        (place / "artifacts.json").write_text(json.dumps(shown), encoding="utf-8")
        for name, text in (("gh", GH), ("sleep", "#!/bin/sh\n")):
            (place / name).write_text(text, encoding="utf-8")
            (place / name).chmod(0o755)
        return str(place) + os.pathsep

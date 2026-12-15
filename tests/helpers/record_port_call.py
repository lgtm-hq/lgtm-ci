#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Stand in for gh and curl, appending one complete call to their shared log."""

import json
import sys
from pathlib import Path

if __name__ == "__main__":
    tool = Path(sys.argv[0])
    call = [[tool.name, *sys.argv[1:]], sys.stdin.buffer.read().hex()]
    with (tool.parent.parent / "calls").open("a", encoding="utf-8") as log:
        print(json.dumps(call), file=log)

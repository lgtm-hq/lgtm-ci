# SPDX-License-Identifier: MIT
"""Mirror original.sh with optional, independently selectable regressions."""

import os
import subprocess
import sys
from pathlib import Path

from port_helper import read_greeting

if "GH_TOKEN" in os.environ or "GITHUB_TOKEN" in os.environ:
    sys.exit(9)
argument, *changes = sys.argv[1:]
label = os.environ["LABEL"]
message = Path("message.txt")
print(
    read_greeting(message),
    argument,
    end="!" if "stdout" in changes else "\n",
)
print("changed" if "stderr" in changes else Path.cwd(), file=sys.stderr)
with message.open("a", encoding="utf-8") as stream:
    print("changed" if "file" in changes else label, file=stream)
if "extra" in changes:
    Path("extra.bin").write_bytes(b"\xff")
if "delete" in changes:
    message.unlink()
for key, value in (
    ("GITHUB_OUTPUT", f"result={label}"),
    ("GITHUB_STEP_SUMMARY", argument),
):
    with Path(os.environ[key]).open("a", encoding="utf-8") as stream:
        print("changed" if key in changes else value, file=stream)

calls = [
    (["gh", "api", "changed" if "gh" in changes else argument], None),
    (["curl", "-K", "-"], b"changed" if "curl" in changes else f"{label}\n".encode()),
]
if "order" in changes:
    calls.reverse()
for command, data in calls:
    subprocess.run(command, input=data, check=True)
sys.exit(1 if "exit_code" in changes else 0)

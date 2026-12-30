#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Make the real runner result files under ``tests/fixtures/runners`` again (#2123).

Usage: regenerate_runner_fixtures.py [--tool NAME ...] [--check] [--container]
    [--work DIR] [--root DIR]

Every ``<tool>/project`` holds a tiny sample project and ``runner.json``:

``needs``    commands a local run needs; when one is missing, or with
             ``--container``, the tool runs in ``image`` instead (one container
             at a time, 2 GB)
``image``    the container image, from the tool's official registry
``setup``    shell command that installs the pinned tool into the work folder
``versions`` shell command that prints the tool versions used
``cases``    state name -> shell command; it writes its result files to ``$OUT``

Each case becomes ``<tool>/<state>/``: the files the tool wrote, its terminal
output (``terminal.txt``) and ``run.json`` (versions, command, exit code). The
work folder, the home folder, the user and the host name are replaced by
neutral ones. ``expected.json``, the truth written by hand, is never touched.

Files are compared by meaning: times, durations, dates and the order of the
lines are left out. A file whose meaning is unchanged keeps its bytes; any
other is rewritten and named with the lines that changed. ``--check`` writes
nothing and exits 1 on a change.
"""

from __future__ import annotations

import argparse
import difflib
import getpass
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
FIXTURES = Path("tests/fixtures/runners")
TRUTH = "expected.json"
#: A result file larger than this is refused: the collection stays small.
MAX_BYTES = 100_000
#: How much of a changed line the report shows.
WIDTH = 160
#: User and host names that are left as they are.
GENERIC = {"root", "runner", "host", "localhost"}
#: Values that differ between two runs of the same tests: dates and times in
#: the forms the tools write, durations, process and run ids, the machine type.
VOLATILE = (
    re.compile(r"(Duration +)\S+ \([^)]*\)"),
    re.compile(r"(\bduration_ms:? )[\d.]+"),
    re.compile(r"\b\d+\.\d+ \(\d+\.\d+\) seconds"),
    re.compile(
        r"\d{4}-\d\d-\d\d[T ]\d\d[:-]\d\d[:-]\d\d(?:[.,_]\d+)?(?:Z|[+-]\d\d:?\d\d)?"
    ),
    re.compile(
        r"(\"(?:[A-Za-z_]*(?:time|duration|elapsed|timestamp)(?:_?ms)?"
        r"|start|stop|end|created)\"\s*:\s*)\"?[-+0-9.eE]+\"?",
        re.IGNORECASE,
    ),
    re.compile(r"(\b(?:time|timestamp|duration|elapsed)=)\"[^\"]*\""),
    re.compile(r"\b\d\d:\d\d:\d\d\b|\d{13,}(?:\.\d+)?"),
    re.compile(r"\b\d+(?:\.\d+)?\s?(?:ns|µs|us|ms|s|sec|seconds?)\b"),
    re.compile(r"\(node:\d+\)|\(\d{4,}\)"),
    re.compile(r"\b[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\b"),
    re.compile(r"(\bid=)\"[^\"]*-[0-9a-f]{8}\""),
    re.compile(r"\b(?:arm64|aarch64|amd64|x86_64|x64)\b"),
)
#: A duration some runs print and others leave out, once it is masked.
OPTIONAL = " (~)"


def scrub(text: str, work: Path) -> str:
    """Replace the work folder, home folder, user and host name by neutral ones."""
    home = Path.home()
    host = socket.gethostname()
    pairs = [
        (str(work.resolve()), "/work"),
        (str(work), "/work"),
        (str(home.resolve()), "/home/runner"),
        (str(home), "/home/runner"),
        (host, "host"),
        (host.split(".")[0], "host"),
        (getpass.getuser(), "runner"),
    ]
    for private, neutral in pairs:
        # A name every machine has is not private, and is part of other words.
        if len(private) > 2 and private not in GENERIC:
            text = text.replace(private, neutral)
    return text


def meaning(text: str) -> list[str]:
    """Return the lines of a result file without times, durations and dates."""
    for pattern in VOLATILE:
        text = pattern.sub(
            lambda match: (match.group(1) if match.re.groups else "") + "~", text
        )
    return text.replace(OPTIONAL, "").splitlines()


def changes(old: str | None, new: str | None) -> list[str]:
    """Say what changed in meaning between two versions of one file."""
    if old is None:
        return ["new file"]
    if new is None:
        return ["no longer written"]
    before, after = meaning(old), meaning(new)
    if sorted(before) == sorted(after):
        # The same lines in another order: tests that ran in another order.
        return []
    diff = difflib.unified_diff(before, after, lineterm="", n=0)
    lines = [
        line for line in diff if line[:1] in "+-" and line[:3] not in ("+++", "---")
    ]
    return [_focus(lines, index) for index in range(len(lines))]


def _focus(lines: list[str], index: int) -> str:
    """Cut a long changed line down to the place where it differs from its pair."""
    line = lines[index]
    pair = lines[index + 1 : index + 2] if line[0] == "-" else lines[:index][-1:]
    both = zip(line[1:], "".join(pair)[1:], strict=False)
    same = next((at for at, (ours, theirs) in enumerate(both) if ours != theirs), 0)
    start = max(same - 40, 0) if len(line) > WIDTH else 0
    return line[0] + ("…" if start else "") + line[1 + start : 1 + start + WIDTH]


def shell(manifest: dict[str, Any], cases: list[str]) -> str:
    """Build the one shell script that sets a tool up and runs its cases."""
    lines = [
        "export CI=true NO_COLOR=1",
        "mkdir -p out",
        f"{{ {manifest['setup']} ; }} >out/setup.log 2>&1 || exit 90",
        f"{{ {manifest['versions']} ; }} >out/versions.txt 2>&1",
    ]
    for case in cases:
        lines += [
            f'export OUT="$PWD/out/{case}" && mkdir -p "$OUT"',
            f"( {manifest.get('each', ':')} ; {manifest['cases'][case]} )"
            ' >"$OUT/terminal.txt" 2>&1',
            'echo $? >"$OUT/exit-code"',
        ]
    return "\n".join(lines)


def run(manifest: dict[str, Any], work: Path, script: str, container: bool) -> None:
    """Run the script in the work folder, locally or in the tool's container."""
    command = ["sh", "-c", script]
    if container or any(shutil.which(need) is None for need in manifest["needs"]):
        # Root inside the container, so that a setup may install packages; the
        # files go back to the caller before the container ends.
        script += f"\nchown -R {os.getuid()}:{os.getgid()} /work"
        command = [
            *("docker", "run", "--rm", "--memory", "2g", "--hostname", "host"),
            *("--volume", f"{work}:/work", "--workdir", "/work", "--entrypoint", "sh"),
            *(manifest["image"], "-c", script),
        ]
    done = subprocess.run(command, cwd=work, check=False)
    if done.returncode != 0:
        log = work / "out" / "setup.log"
        detail = (
            log.read_text(encoding="utf-8", errors="replace") if log.exists() else ""
        )
        raise RuntimeError(f"setup failed ({done.returncode}):\n{detail[-2000:]}")


def collect(case_dir: Path, work: Path, versions: str, command: str) -> dict[str, str]:
    """Return the scrubbed files of one case, ``run.json`` included."""
    exit_code = int((case_dir / "exit-code").read_text(encoding="utf-8"))
    record = {"versions": versions, "command": command, "exit_code": exit_code}
    files = {"run.json": json.dumps(record, indent=2) + "\n"}
    for path in sorted(case_dir.rglob("*")):
        if not path.is_file() or path.name == "exit-code":
            continue
        name = path.relative_to(case_dir).as_posix()
        if path.stat().st_size > MAX_BYTES:
            raise RuntimeError(f"{name} is larger than {MAX_BYTES} bytes")
        files[name] = scrub(path.read_text(encoding="utf-8"), work)
    return files


def update(target: Path, files: dict[str, str], check: bool) -> list[str]:
    """Compare one case with the checked-in files and rewrite what changed."""
    known = {
        path.relative_to(target).as_posix(): path.read_text(encoding="utf-8")
        for path in sorted(target.rglob("*"))
        if path.is_file() and path.name != TRUTH
    }
    report = []
    for name in sorted({*known, *files}):
        changed = changes(known.get(name), files.get(name))
        if not changed:
            continue
        report += [
            f"{target.name}/{name}:",
            *(f"    {line}" for line in changed[:20]),
        ]
        if check:
            continue
        if name in files:
            (target / name).parent.mkdir(parents=True, exist_ok=True)
            (target / name).write_text(files[name], encoding="utf-8")
        else:
            (target / name).unlink()
    return report


def regenerate(
    tool: Path, parent: Path | None, container: bool, check: bool
) -> list[str]:
    """Run one tool's cases and return what changed in meaning."""
    manifest = json.loads(
        (tool / "project" / "runner.json").read_text(encoding="utf-8")
    )
    cases = sorted(manifest["cases"])
    with tempfile.TemporaryDirectory(dir=parent, prefix="runner-fixtures-") as temp:
        work = Path(temp).resolve() / "work"
        shutil.copytree(tool / "project", work)
        run(manifest, work, shell(manifest, cases), container)
        versions = scrub(
            (work / "out" / "versions.txt").read_text(encoding="utf-8"), work
        )
        report = []
        for case in cases:
            files = collect(
                work / "out" / case, work, versions.strip(), manifest["cases"][case]
            )
            report += update(tool / case, files, check)
    return [
        f"{tool.name}/{line}" if not line.startswith(" ") else line for line in report
    ]


def main(argv: list[str] | None = None) -> int:
    """Regenerate the chosen tools and report every change in meaning."""
    parser = argparse.ArgumentParser(description=__doc__.partition("\n")[0])
    parser.add_argument("--tool", action="append", help="only this tool (repeatable)")
    parser.add_argument("--check", action="store_true", help="write nothing")
    parser.add_argument("--container", action="store_true", help="never run locally")
    parser.add_argument("--work", type=Path, help="parent of the temporary work folder")
    parser.add_argument("--root", type=Path, default=ROOT, help="repository root")
    args = parser.parse_args(argv)
    tools = sorted(
        path.parent.parent
        for path in (args.root / FIXTURES).glob("*/project/runner.json")
    )
    report = []
    for tool in tools:
        if args.tool and tool.name not in args.tool:
            continue
        print(f"== {tool.name}", flush=True)
        report += regenerate(tool, args.work, args.container, args.check)
    print("\n".join(report) if report else "No result file changed in meaning.")
    return 1 if report and args.check else 0


if __name__ == "__main__":
    sys.exit(main())

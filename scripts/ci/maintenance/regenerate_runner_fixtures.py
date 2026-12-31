#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Make the real runner result files under ``tests/fixtures/runners`` again (#2123).

Usage: regenerate_runner_fixtures.py [--tool NAME ...] [--check] [--work DIR]
    [--root DIR]

Every ``<tool>/project`` holds a tiny sample project and ``runner.json``:

``image``    the container image, pinned by digest, from the tool's official
             registry; a tool always runs in it, one at a time, with 2 GB
``setup``    shell command that installs the pinned tool
``versions`` shell command that prints the tool versions used
``each``     shell command that runs before every case (optional)
``cases``    state name -> shell command; it writes its result files to ``$OUT``

Each case becomes ``<tool>/<state>/``: the files the tool wrote, its terminal
output (``terminal.txt``) and ``run.json`` (versions, command, exit code and the
SHA-256 of every other file). The container knows the work folder as ``/work``
and itself as ``host``, so no name or path of the machine gets into a file.
``expected.json``, the truth written by hand, is never touched.

Files are compared by meaning, without times, durations and dates. JSON and XML
are compared as trees: children may come in any order, each with its own
content. In a stream of JSON events the order counts for each test, in any
other text the order of the lines. A time that is missing or empty is not a
time. A file whose meaning is unchanged keeps its bytes; any other is rewritten
and named with what changed. ``--check`` writes nothing and exits 1 on a change.
"""

from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any
from xml.parsers import expat

ROOT = Path(__file__).resolve().parents[3]
FIXTURES = Path("tests/fixtures/runners")
TRUTH = "expected.json"
RECORD = "run.json"
#: A result file larger than this is refused: the collection stays small.
MAX_BYTES = 100_000
#: How much of a changed line the report shows.
SETUP_FAILED = 90  # The exit code of our own script, not one of Docker's.
WIDTH = 160
#: JSON keys and XML attributes whose number is a time or a duration.
TIMED = re.compile(
    r"[a-z_]*(?:time|timestamp|duration|elapsed)(?:_?ms)?"
    r"|start|startAt|stop|end|created",
    re.IGNORECASE,
)
NUMBER = re.compile(r"[-+]?\d+(?:\.\d+)?(?:e[-+]?\d+)?", re.IGNORECASE)
#: Text that differs between two runs of the same tests: dates and times in the
#: forms the tools write, durations, process and run ids, the machine type.
VOLATILE = (
    re.compile(r"(Duration +)\S+ \([^)]*\)"),
    re.compile(r"(\bduration_ms:? )[\d.]+"),
    re.compile(r"\b\d+\.\d+ \(\d+\.\d+\) seconds"),
    re.compile(
        r"\d{4}-\d\d-\d\d[T ]\d\d[:-]\d\d[:-]\d\d(?:[.,_]\d+)?(?:Z|[+-]\d\d:?\d\d)?"
    ),
    re.compile(r"\b\d\d:\d\d:\d\d\b|(?<![0-9a-f])\d{13,}(?:\.\d+)?(?![0-9a-f])"),
    re.compile(r"\b\d+(?:\.\d+)?\s?(?:ns|µs|us|ms|s|sec|seconds?)\b"),
    # Minitest's speed, and the clock Dart's test runner puts before each line.
    re.compile(r"\b\d+(?:\.\d+)? (?:runs|assertions)/s"),
    re.compile(r"^\d\d:\d\d(?= \+\d)", re.MULTILINE),
    re.compile(r"\(node:\d+\)|\(\d{4,}\)"),
    re.compile(r"\b[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\b"),
    re.compile(r"(\bhost-)[0-9a-f]{1,8}\b"),
    re.compile(r"\b(?:arm64|aarch64|amd64|x86_64|x64)\b"),
)
#: Jest prints the duration of a test only from 1 ms on.
OPTIONAL = " (~)"


def mask(text: str) -> str:
    """Replace what differs between two runs of the same tests by ``~``."""
    for pattern in VOLATILE:
        text = pattern.sub(
            lambda match: (match.group(1) if match.re.groups else "") + "~", text
        )
    return text


def comparable(value: Any, key: str = "") -> Any:
    """Mask a parsed value and put the objects of a list into a fixed order."""
    if isinstance(value, dict):
        return {name: comparable(item, name) for name, item in value.items()}
    if isinstance(value, list):
        items = [comparable(item) for item in value]
        # A bare number or name means its position too, so that order stays.
        if all(isinstance(item, dict) for item in items):
            items.sort(key=lambda item: json.dumps(item, sort_keys=True))
        return items
    if value is None or isinstance(value, bool):
        return value
    if TIMED.fullmatch(key) and NUMBER.fullmatch(str(value)):
        return "~"
    return mask(value) if isinstance(value, str) else value


def xml_tree(text: str) -> dict[str, Any]:
    """Return an XML file as nested objects: name, attributes, text, children."""
    stack: list[dict[str, Any]] = [{"text": "", "children": []}]

    def start(name: str, attributes: dict[str, str]) -> None:
        """Open an element inside the one that is open now."""
        node = {"name": name, "attributes": attributes, "text": "", "children": []}
        stack[-1]["children"].append(node)
        stack.append(node)

    def end(_name: str) -> None:
        """Close the element; the space that only lays the file out goes."""
        node = stack.pop()
        node["text"] = node["text"].strip()

    def data(part: str) -> None:
        """Add text to the element that is open now."""
        stack[-1]["text"] += part

    parser = expat.ParserCreate()
    parser.StartElementHandler = start
    parser.EndElementHandler = end
    parser.CharacterDataHandler = data
    parser.CommentHandler = lambda note: stack[-1]["children"].append({"note": note})
    parser.Parse(text, True)
    return stack[0]


def json_tree(text: str) -> Any:
    """Return a JSON file, or the events of a stream in their order for each test."""
    try:
        return comparable(json.loads(text))
    except json.JSONDecodeError:
        tests: dict[str, list[Any]] = {}
        for event in map(json.loads, text.splitlines()):
            test = f"{event.get('Package')} {event.get('Test')}"
            tests.setdefault(test, []).append(comparable(event))
        return tests


def meaning(name: str, text: str) -> list[str]:
    """Return a result file as lines that are equal when two files mean the same."""
    try:
        if name.endswith(".xml"):
            tree = comparable(xml_tree(text))
        elif name.endswith(".json"):
            tree = json_tree(text)
        else:
            return mask(text).replace(OPTIONAL, "").splitlines()
    except (ValueError, expat.ExpatError):
        # Not what its name says: compare it as it is.
        return text.splitlines()
    return json.dumps(tree, indent=1, sort_keys=True, ensure_ascii=False).splitlines()


def changes(name: str, old: str | None, new: str | None) -> list[str]:
    """Say what changed in meaning between two versions of one file."""
    if old is None:
        return ["new file"]
    if new is None:
        return ["no longer written"]
    before, after = meaning(name, old), meaning(name, new)
    diff = list(difflib.unified_diff(before, after, lineterm="", n=0))[2:]
    lines = [line for line in diff if line[0] in "+-"]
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
        # Root inside the container, so that a setup may install packages; the
        # files go back to the caller also when the setup fails.
        f"trap 'chown -R {os.getuid()}:{os.getgid()} /work' EXIT",
        "export CI=true NO_COLOR=1",
        "mkdir -p out",
        f"{{ {manifest['setup']} ; }} >out/setup.log 2>&1 || exit {SETUP_FAILED}",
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


def run(image: str, work: Path, script: str) -> None:
    """Run the script in the tool's container, with the work folder as ``/work``."""
    command = [
        *("docker", "run", "--rm", "--memory", "2g", "--hostname", "host"),
        *("--volume", f"{work}:/work", "--workdir", "/work", "--entrypoint", "sh"),
        *(image, "-c", script),
    ]
    done = subprocess.run(command, check=False)
    if done.returncode not in (0, SETUP_FAILED):
        # Docker has printed why: no daemon, no such image, no credentials.
        raise RuntimeError(f"Docker could not run {image} (exit {done.returncode})")
    if done.returncode != 0:
        log = work / "out" / "setup.log"
        detail = (
            log.read_text(encoding="utf-8", errors="replace") if log.exists() else ""
        )
        raise RuntimeError(f"the setup failed:\n{detail[-2000:]}")


def read(folder: Path, leave_out: str) -> dict[str, str]:
    """Return the files below a folder by name, line ends as they are."""
    files = {}
    for path in sorted(folder.rglob("*")):
        if not path.is_file() or path.name == leave_out:
            continue
        name = path.relative_to(folder).as_posix()
        if path.stat().st_size > MAX_BYTES:
            raise RuntimeError(f"{name} is larger than {MAX_BYTES} bytes")
        files[name] = path.read_bytes().decode("utf-8")
    return files


def update(
    target: Path, files: dict[str, str], record: dict[str, Any], check: bool
) -> list[str]:
    """Compare one case with the checked-in files and rewrite what changed."""
    known = read(target, TRUTH)

    def keep(name: str, text: str) -> str:
        """Return the checked-in text when the new one means the same."""
        return text if changes(name, known.get(name), text) else known[name]

    files = {name: keep(name, text) for name, text in files.items()}
    sums = {
        name: hashlib.sha256(text.encode()).hexdigest() for name, text in files.items()
    }
    files[RECORD] = keep(RECORD, json.dumps({**record, "files": sums}, indent=2) + "\n")
    report = []
    for name in sorted({*known, *files}):
        changed = changes(name, known.get(name), files.get(name))
        if not changed:
            continue
        report += [
            f"{target.parent.name}/{target.name}/{name}:",
            *(f"    {line}" for line in changed[:20]),
        ]
        if check:
            continue
        if name in files:
            (target / name).parent.mkdir(parents=True, exist_ok=True)
            (target / name).write_bytes(files[name].encode())
        else:
            (target / name).unlink()
    return report


def regenerate(tool: Path, parent: Path | None, check: bool) -> list[str]:
    """Run one tool's cases and return what changed in meaning."""
    manifest = json.loads(
        (tool / "project" / "runner.json").read_text(encoding="utf-8")
    )
    cases = sorted(manifest["cases"])
    with tempfile.TemporaryDirectory(dir=parent, prefix="runner-fixtures-") as temp:
        work = Path(temp).resolve() / "work"
        shutil.copytree(tool / "project", work)
        run(manifest["image"], work, shell(manifest, cases))
        versions = (work / "out" / "versions.txt").read_text(encoding="utf-8")
        report = []
        for case in cases:
            out = work / "out" / case
            record = {
                "versions": versions.strip(),
                "command": manifest["cases"][case],
                "exit_code": int((out / "exit-code").read_text(encoding="utf-8")),
            }
            report += update(tool / case, read(out, "exit-code"), record, check)
    return report


def main(argv: list[str] | None = None) -> int:
    """Regenerate the chosen tools and report every change in meaning."""
    parser = argparse.ArgumentParser(description=__doc__.partition("\n")[0])
    parser.add_argument("--tool", action="append", help="only this tool (repeatable)")
    parser.add_argument("--check", action="store_true", help="write nothing")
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
        report += regenerate(tool, args.work, args.check)
    print("\n".join(report) if report else "No result file changed in meaning.")
    return 1 if report and args.check else 0


if __name__ == "__main__":
    sys.exit(main())

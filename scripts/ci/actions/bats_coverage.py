#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# For license details, see the repository root LICENSE file.
"""Run one coverage job's BATS files in several kcov processes at once (#1431).

``bats --jobs`` inside one kcov process hangs, so a coverage job used one core of
its machine. Several kcov processes do not: each runs its own bats over its own
part of the files, and ``merge-cobertura.py`` joins their reports, as for shards.

**How many.** ``--processes 0`` starts one per usable core, never more than there
are files. ``1`` is one kcov writing straight to the coverage directory.

**Which files.** The longest first, each to the process with the least work, by the
``--durations`` file, else by the number of tests in a file.

**What each process owns.** A coverage directory, a report directory, ``TMPDIR``
and ``HOME``. The home links to every entry of the real one, so installed tools
and caches are found; ``.gitconfig`` is a copy, because ``git config --global``
from two processes would fight over its lock. The working directory is shared.

**What comes out** has the form one process gives: ``cov.xml`` with kcov's source
folder, ``report.tap`` with one plan and continuous numbers, and the file list
rewritten to the order of those numbers, which ``bats-durations.py`` relies on.
The console stream keeps each result line together with its diagnostics; its
numbers start again for every process.

SIGTERM and SIGINT stop every process and what it started. kcov's memory grows with
the tests it runs, so more processes for the same files need little more of it.
"""

from __future__ import annotations

import argparse
import contextlib
import importlib
import json
import math
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from types import FrameType
from typing import IO, NoReturn

sys.path.insert(0, str(Path(__file__).resolve().parent))
allocate = importlib.import_module("bats_sharding").allocate
collector = importlib.import_module("bats-durations")
results = importlib.import_module("bats_coverage_join")

# #856: a nested shell traces the unexpanded PS4 assignment and kcov's parser
# reports its literal ${LINENO}. Cosmetic; only this exact line is dropped.
KCOV_NOISE = b"kcov: error: ${LINENO} is not an integer"
# How kcov makes every shell below it trace into its own descriptor.
KCOV_TRACE = ("KCOV_BASH_XTRACEFD", "BASH_XTRACEFD", "BASH_ENV")
# Between SIGTERM and SIGKILL; below the 30 seconds timeout(1) grants us.
STOP_SECONDS = 20.0
# How often to look whether a process has ended.
LOOK_SECONDS = 0.2
_BLOCK_START = re.compile(rb"(?:(?:not )?ok \d+|1\.\.\d+\s*$)")
_TEST = re.compile(r"^\s*@test\s", re.MULTILINE)


class Stopped(Exception):
    """The job was told to stop.

    Attributes:
        signum: The signal that arrived.
    """

    def __init__(self, signum: int) -> None:
        super().__init__(signum)
        self.signum = signum


@dataclass(frozen=True)
class Part:
    """One process's share of the run.

    Attributes:
        files: Test files in the order bats gets them.
        coverage: kcov's output directory.
        report: Where bats writes ``report.tap``; None when it writes none.
        env: The environment of the process.
    """

    files: list[str]
    coverage: Path
    report: Path | None
    env: dict[str, str]


class Console:  # pylint: disable=too-few-public-methods
    """Write whole blocks to the job log and the TAP file, one thread at a time."""

    def __init__(self, tap: IO[bytes]) -> None:
        self._lock = threading.Lock()
        self._outputs = (sys.stdout.buffer, tap)

    def write(self, block: bytes) -> None:
        """Append ``block`` to both outputs."""
        with self._lock:
            for output in self._outputs:
                output.write(block)
                output.flush()


def process_count(requested: int, files: int) -> int:
    """Return how many processes to start for ``files`` test files.

    Args:
        requested: The caller's number; 0 follows the usable cores.
        files: Number of test files.

    Returns:
        At least 1, at most one per file.
    """
    if not requested:
        if hasattr(os, "sched_getaffinity"):
            requested = len(os.sched_getaffinity(0))
        else:
            requested = os.cpu_count() or 1
    return max(1, min(requested, files))


def file_costs(files: list[str], durations: str) -> dict[str, int]:
    """Return what each file is expected to cost, in one unit for all of them.

    Args:
        files: Test files as bats gets them.
        durations: The record of seconds per file, relative to the checkout.

    Returns:
        Recorded milliseconds of the files that have them, or the number of
        tests of every file when no usable record exists.
    """
    recorded = {}
    root = Path(os.environ.get("GITHUB_WORKSPACE") or ".").resolve()
    with contextlib.suppress(
        OSError, ValueError, LookupError, TypeError, AttributeError
    ):
        record = json.loads((root / durations).read_text(encoding="utf-8"))["durations"]
        prefix = Path.cwd().resolve().relative_to(root).as_posix()
        for file in files:
            seconds = record.get(collector.repo_path(path=file, prefix=prefix))
            if isinstance(seconds, int | float) and 0 <= seconds < math.inf:
                recorded[file] = round(seconds * 1000)
    if any(recorded.values()):
        return recorded
    return {
        file: 1 + len(_TEST.findall(Path(file).read_text("utf-8", errors="replace")))
        for file in files
    }


def split(files: list[str], count: int, durations: str) -> list[list[str]]:
    """Spread the files over ``count`` processes, the longest first.

    Args:
        files: Test files as bats gets them.
        count: Number of processes.
        durations: See ``file_costs``.

    Returns:
        One non-empty list per process, each in the order of ``files``.
    """
    if count == 1:
        return [files]
    costs = file_costs(files=files, durations=durations)
    owners = allocate(files=files, recorded=costs, total=count)
    parts: list[list[str]] = [[] for _ in range(count)]
    for file, owner in zip(files, owners, strict=True):
        parts[owner].append(file)
    return [part for part in parts if part]


def private_home(target: Path) -> Path:
    """Create a home that links to the real one's entries, ``.gitconfig`` copied."""
    target.mkdir()
    real = Path(os.environ.get("HOME", ""))
    if real.is_absolute() and real.is_dir():
        for entry in real.iterdir():
            if entry.name == ".gitconfig" and entry.is_file():
                shutil.copy(src=entry, dst=target / entry.name)
            else:
                (target / entry.name).symlink_to(entry)
    return target


def private_part(files: list[str], root: Path, reports: bool) -> Part:
    """Give one of several processes its own folders below ``root``."""
    folders = {name: root / name for name in ("cov", "tmp", "tap")}
    for folder in folders.values():
        folder.mkdir(parents=True)
    home = private_home(root / "home")
    return Part(
        files=files,
        coverage=folders["cov"],
        report=folders["tap"] if reports else None,
        env={**os.environ, "HOME": str(home), "TMPDIR": str(folders["tmp"])},
    )


def command(part: Part, kcov_args: list[str], bats_args: list[str]) -> list[str]:
    """Return the kcov command line of one process."""
    report = ["--report-formatter", "tap", "--output", str(part.report)]
    return [
        *("kcov", *kcov_args, str(part.coverage)),
        *("bats", *bats_args, *(report if part.report else []), *part.files),
    ]


def copy_output(stream: IO[bytes], console: Console, whole_blocks: bool) -> None:
    """Copy one process's output until it ends.

    Args:
        stream: The process's output.
        console: Where it goes.
        whole_blocks: Keep a result line together with its diagnostics.
    """
    block = b""
    for line in stream:
        if line.rstrip(b"\n") == KCOV_NOISE:
            continue
        if not line.endswith(b"\n"):
            line += b"\n"
        if block and (not whole_blocks or _BLOCK_START.match(line)):
            console.write(block)
            block = b""
        if whole_blocks:
            block += line
        else:
            console.write(line)
    if block:
        console.write(block)


def signal_group(process: subprocess.Popen[bytes], signum: int) -> None:
    """Signal a process and everything it started, also after its own end."""
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(process.pid, signum)


def stop(processes: Sequence[subprocess.Popen[bytes]]) -> None:
    """End every process group: SIGTERM, then SIGKILL after ``STOP_SECONDS``."""
    for process in processes:
        signal_group(process=process, signum=signal.SIGTERM)
    deadline = time.monotonic() + STOP_SECONDS
    for process in processes:
        with contextlib.suppress(subprocess.TimeoutExpired):
            process.wait(timeout=max(0.0, deadline - time.monotonic()))
        signal_group(process=process, signum=signal.SIGKILL)
        process.wait()


def finish(process: subprocess.Popen[bytes]) -> int:
    """Wait for one process and return its exit status, as a shell counts it.

    A kcov that a signal ends leaves bats running, which would hold the output
    open until the time limit, so its group ends with it.
    """
    status = process.wait()
    if status >= 0:
        return status
    signal_group(process=process, signum=signal.SIGKILL)
    hint = " (out of memory?)" if status == -signal.SIGKILL else ""
    print(f"coverage process {process.pid} ended by signal {-status}{hint}", flush=True)
    return 128 - status


def wait_for_all(processes: Sequence[subprocess.Popen[bytes]]) -> int:
    """Wait for every process; one that a signal ended stops the others at once.

    Returns:
        0 when all passed, else the highest exit status or that of the killed one.
    """
    running = list(processes)
    highest = 0
    while running:
        ended = [process for process in running if process.poll() is not None]
        running = [process for process in running if process not in ended]
        for process in ended:
            status = finish(process)
            if process.returncode < 0:
                stop(running)
                return status
            highest = max(highest, status)
        if running:
            time.sleep(LOOK_SECONDS)
    return highest


def on_signal(signum: int, _frame: FrameType | None) -> NoReturn:
    """Leave the wait in ``run_parts``; a second signal changes nothing."""
    for name in (signal.SIGTERM, signal.SIGINT):
        signal.signal(name, signal.SIG_IGN)
    raise Stopped(signum)


def run_parts(commands: list[tuple[list[str], dict[str, str]]], tap: Path) -> int:
    """Run every command at the same time and wait for all of them.

    Args:
        commands: Command line and environment of each process.
        tap: File that gets the console output.

    Returns:
        0 when all passed, else the highest exit status.

    Raises:
        Stopped: SIGTERM or SIGINT arrived; every process has ended.
    """
    processes: list[subprocess.Popen[bytes]] = []
    readers: list[threading.Thread] = []
    with tap.open("wb") as handle:
        console = Console(handle)
        try:
            for argv, env in commands:
                process = subprocess.Popen(  # pylint: disable=consider-using-with
                    argv,
                    env=env,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    start_new_session=True,
                )
                processes.append(process)
                reader = threading.Thread(
                    target=copy_output,
                    args=(process.stdout, console, len(commands) > 1),
                    daemon=True,
                )
                reader.start()
                readers.append(reader)
            status = wait_for_all(processes)
            for reader in readers:
                reader.join()
        except Stopped:
            stop(processes)
            for reader in readers:
                reader.join(timeout=1.0)
            raise
    return status


def run(args: argparse.Namespace, scratch: Path) -> int:
    """Run the files in as many processes as asked and leave one set of results."""
    file_list, coverage = Path(args.files), Path(args.coverage_dir)
    report = Path(args.report_dir) if args.report_dir else None
    files = collector.read_file_list(file_list)
    count = process_count(args.processes, len(files))
    slices = split(files=files, count=count, durations=args.durations)
    if len(slices) == 1:
        env = {**os.environ}
        parts = [Part(files=files, coverage=coverage, report=report, env=env)]
    else:
        parts = [
            private_part(files=part, root=scratch / str(index), reports=bool(report))
            for index, part in enumerate(slices)
        ]
        ordered = [file for part in parts for file in part.files]
        file_list.write_text("".join(f"{file}\n" for file in ordered), "utf-8")
    sizes = [len(part.files) for part in parts]
    print(f"coverage-processes {len(parts)} files={sizes}", flush=True)
    commands = [
        (command(part, args.kcov_arg, args.bats_arg), part.env) for part in parts
    ]
    try:
        status = run_parts(commands=commands, tap=Path(args.tap_file))
    finally:
        # Also after a time limit: the counts of what ran are worth having.
        if len(parts) > 1 and report:
            results.save_tap_report(
                reports=[part.report for part in parts],
                target=report,
            )
    if len(parts) > 1:
        merged = results.merge_reports(
            folders=[part.coverage for part in parts],
            target=coverage / "cov.xml",
        )
        return status or int(not merged)
    return status


def main(argv: list[str] | None = None) -> int:
    """Parse the arguments and run; see the module's text."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").partition("\n")[0])
    parser.add_argument("--files", required=True, help="List of test files.")
    parser.add_argument("--coverage-dir", required=True, help="Absolute directory.")
    parser.add_argument("--tap-file", required=True, help="Console output.")
    parser.add_argument("--report-dir", default="", help="For bats' report.tap.")
    parser.add_argument("--durations", default="", help="Seconds per file.")
    parser.add_argument("--processes", type=int, default=0, help="0: one per core.")
    parser.add_argument("--kcov-arg", action="append", default=[])
    parser.add_argument("--bats-arg", action="append", default=[])
    args = parser.parse_args(argv)
    if KCOV_TRACE[0] in os.environ:
        # Below another kcov: Popen closes its descriptor, and bats would then hang
        # on the trace of its own output.
        for name in KCOV_TRACE:
            os.environ.pop(name, None)
    for signum in (signal.SIGTERM, signal.SIGINT):
        signal.signal(signum, on_signal)
    try:
        with tempfile.TemporaryDirectory(
            prefix="cov-", ignore_cleanup_errors=True
        ) as scratch:
            return run(args=args, scratch=Path(scratch))
    except Stopped as stopped:
        return 128 + stopped.signum


if __name__ == "__main__":
    sys.exit(main())

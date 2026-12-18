#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Plan duration-based coverage once, then verify each leg's BATS discovery.

Only setup reads the reviewed snapshot. Its output is either "hash" or a
list of owners in sorted repository path order, bound to the discovered
paths and shard count. A leg cannot change strategies on a local error.
"""

from __future__ import annotations

import hashlib
import importlib
import json
import math
import os
import posixpath
import re
import statistics
import subprocess
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
collector = importlib.import_module("bats-durations")

# Stay below the Linux per-environment-string limit, including the key.
MAX_PLAN = 96 * 1024
MAX_SNAPSHOT = 2 * 1024 * 1024
SHA = re.compile("[0-9a-f]{40}")


def _unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """Reject duplicate keys instead of silently choosing a measurement."""
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate key")
    return result


def merge_parent() -> str:
    """Return the first parent of the checked-out PR merge commit.

    pull_request.base.sha is the default-branch commit the PR was opened
    against and does not move when the default branch does. The merge commit
    GitHub builds (github.sha) has the current default-branch tip as its first
    parent, and the depth-2 checkout fetches only that parent, so a stale
    base.sha is not in the clone and the plan fell back to hash (#1943).
    """
    merge = os.environ.get("GITHUB_SHA", "")
    line = subprocess.run(
        ["git", "rev-list", "--parents", "-n", "1", "HEAD"],
        check=True,
        capture_output=True,
        timeout=10,
    ).stdout.decode("ascii", errors="replace")
    commits = line.split()
    if len(commits) != 3 or commits[0] != merge or not SHA.fullmatch(commits[1]):
        raise ValueError("HEAD is not this event's PR merge commit")
    return commits[1]


def read_snapshot() -> dict[str, Any]:
    """Read only the caller's pinned default-branch blob, never the PR copy."""
    revision = os.environ.get("SNAPSHOT_SHA", "")
    prefix = os.environ["ARTIFACT_PREFIX"]
    if not SHA.fullmatch(revision) or not re.fullmatch(r"[A-Za-z0-9_.]+", prefix):
        raise ValueError("no trusted snapshot source")
    if os.environ.get("SNAPSHOT_FROM_MERGE_PARENT") == "true":
        revision = merge_parent()
    blob = f"{revision}:.github/{prefix}-bats-durations.json"

    def git_object(option: str) -> bytes:
        """Read a local Git object by immutable name without checkout filters."""
        return subprocess.run(
            ["git", "cat-file", option, blob],
            check=True,
            capture_output=True,
            timeout=10,
        ).stdout

    if int(git_object("-s")) > MAX_SNAPSHOT:
        raise ValueError("snapshot too large")
    doc = json.loads(git_object("blob"), object_pairs_hook=_unique)
    if not isinstance(doc, dict):
        raise ValueError("expected a snapshot object")
    return doc


def _integer(value: object) -> bool:
    """Reject JSON booleans, which Python otherwise treats as integers."""
    return isinstance(value, int) and not isinstance(value, bool)


def weights(doc: dict[str, Any]) -> dict[str, int]:
    """Check the reviewed run identity and convert seconds to whole milliseconds."""
    expected = {
        "repository": os.environ["GITHUB_REPOSITORY"],
        "branch": os.environ["DEFAULT_BRANCH"],
        "workflow": os.environ["GITHUB_WORKFLOW_REF"].split("@", 1)[0],
        "artifact": f"{os.environ['ARTIFACT_PREFIX']}-bats-durations",
        "event": "push",
        "conclusion": "success",
    }
    if any(not value or doc.get(key) != value for key, value in expected.items()):
        raise ValueError("snapshot provenance mismatch")
    if not _integer(doc.get("schema_version")) or doc["schema_version"] != 1:
        raise ValueError("unknown schema")
    for key in ("run_id", "run_attempt"):
        if not _integer(doc.get(key)) or doc[key] <= 0:
            raise ValueError("invalid run identity")
    if not isinstance(doc.get("sha"), str) or not SHA.fullmatch(doc["sha"]):
        raise ValueError("invalid commit")
    durations = doc.get("durations")
    if not isinstance(durations, dict):
        raise ValueError("invalid durations")
    result = {}
    for path, seconds in durations.items():
        if (
            not path.endswith(".bats")
            or path.startswith(("/", "../"))
            or path != posixpath.normpath(path)
            or "\0" in path
        ):
            raise ValueError("invalid test path")
        if (
            isinstance(seconds, bool)
            or not isinstance(seconds, int | float)
            or not math.isfinite(seconds)
            or seconds < 0
        ):
            raise ValueError("invalid duration entry")
        result[path] = round(seconds * 1000)
    return result


def allocate(files: list[str], recorded: dict[str, int], total: int) -> list[int]:
    """Return owners in input order, using only timings of still-present files."""
    known = [recorded[path] for path in files if path in recorded]
    if not any(known):
        raise ValueError("no usable durations")
    median = statistics.median(known)
    costs = [recorded.get(path, median) for path in files]
    loads = [0.0] * total
    owners = [0] * len(files)
    for index in sorted(range(len(files)), key=lambda i: (-costs[i], files[i])):
        # min returns the first index on a tie.
        owner = min(range(total), key=loads.__getitem__)
        loads[owner] += costs[index]
        owners[index] = owner
    return owners


def _digest(files: list[str]) -> str:
    """Bind the owner vector to exactly this ordered discovery."""
    return hashlib.sha256(json.dumps(files).encode()).hexdigest()


def plan(total: int) -> str:
    """Resolve the entire matrix or preserve the original cksum partition."""
    try:
        doc = read_snapshot()
        recorded = weights(doc)
        prefix = os.environ["WORKING_DIRECTORY"]
        files = sorted(
            collector.expected_files(
                test_root=Path(prefix),
                prefix=prefix,
                test_path=os.environ["TEST_PATH"],
            ),
        )
        owners = allocate(files=files, recorded=recorded, total=total)
        value = json.dumps([total, _digest(files), owners], separators=(",", ":"))
        if len(value) > MAX_PLAN:
            raise ValueError("plan too large")
    except (
        OSError,
        ValueError,
        OverflowError,
        RecursionError,
        subprocess.SubprocessError,
        collector.DurationsError,
    ):
        print("::notice::No usable BATS duration snapshot. All shards use hash.")
        return "hash"
    print(
        f"BATS duration plan from run {doc['run_id']} attempt {doc['run_attempt']} "
        f"at {doc['sha']}, {len(files)} files",
    )
    return value


def select(files: list[str], value: str, index: int, total: int) -> list[str]:
    """Verify local discovery and retain the original argv order and spelling."""
    prefix = os.environ["WORKING_DIRECTORY"]
    paths = [collector.repo_path(path=path, prefix=prefix) for path in files]
    count, digest, owners = json.loads(value)
    ordered = sorted(paths)
    if (
        count != total
        or digest != _digest(ordered)
        or not isinstance(owners, list)
        or len(owners) != len(files)
        or any(not _integer(owner) or not 0 <= owner < total for owner in owners)
    ):
        raise ValueError("BATS discovery or shard plan changed after setup")
    by_path = dict(zip(ordered, owners, strict=True))
    return [
        file for file, path in zip(files, paths, strict=True) if by_path[path] == index
    ]


def main(command: str) -> int:
    """Validate the choice on both paths and pass only the setup plan to legs."""
    if command == "select":
        selected = select(
            files=[line.removesuffix("\n") for line in sys.stdin],
            value=os.environ["SHARD_PLAN"],
            index=int(os.environ["SHARD_INDEX"]),
            total=int(os.environ["SHARD_TOTAL"]),
        )
        for path in selected:
            print(path)
        return 0
    strategy = os.environ["SHARD_STRATEGY"]
    if strategy not in ("hash", "duration"):
        print("::error::shard-strategy must be hash or duration")
        return 1
    if command == "plan":
        value = (
            "hash" if strategy == "hash" else plan(total=int(os.environ["SHARD_TOTAL"]))
        )
        with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as output:
            print(f"plan={value}", file=output)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))

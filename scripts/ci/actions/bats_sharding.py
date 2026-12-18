#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Plan duration-based coverage once, then verify each leg's BATS discovery.

Only setup reads the reviewed snapshot. Its output is either "hash" or a
list of owners in sorted repository path order, bound to the discovered
paths and shard count. A leg cannot change strategies on a local error.

``snapshot-ref`` picks the default-branch commit the snapshot is read from,
from the event payload alone, and the workflow fetches exactly that commit
into its own sparse checkout (``SNAPSHOT_DIR``). The plan never depends on
which parents the repository checkout happens to hold (#1949). A missing or
mismatched snapshot checkout fails the step; a snapshot that is absent or
unusable at that commit falls back to hash with a visible warning.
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
BRANCH = re.compile(r"[A-Za-z0-9._/-]+")


class SnapshotUnavailable(RuntimeError):
    """The snapshot commit should be present but cannot be read: fail loudly."""


class NoSnapshot(ValueError):
    """The snapshot commit holds no durations file: warn and use hash."""


def _event() -> dict[str, Any]:
    """Load the triggering event payload."""
    with Path(os.environ["GITHUB_EVENT_PATH"]).open(encoding="utf-8") as handle:
        event = json.load(handle)
    if not isinstance(event, dict):
        raise ValueError("event payload is not an object")
    return event


def snapshot_ref() -> tuple[str, str]:
    """Return the default-branch commit or ref to read the snapshot from.

    Returns:
        (ref, reason): a commit SHA when the event names a default-branch
        commit, otherwise refs/heads/<default branch>, resolved once by the
        snapshot checkout. Never the PR head or a non-default branch.
    """
    event = _event()
    default = (event.get("repository") or {}).get("default_branch", "")
    if not isinstance(default, str) or not BRANCH.fullmatch(default):
        raise ValueError("event payload has no default branch")
    default_ref = f"refs/heads/{default}"
    name = os.environ.get("GITHUB_EVENT_NAME", "")
    candidates: list[tuple[bool, object, str]] = []
    if name == "push":
        candidates.append(
            (
                os.environ.get("GITHUB_REF") == default_ref,
                os.environ.get("GITHUB_SHA"),
                "the pushed default-branch commit",
            ),
        )
    elif name in ("pull_request", "pull_request_target"):
        base = (event.get("pull_request") or {}).get("base") or {}
        candidates.append(
            (
                base.get("ref") == default,
                base.get("sha"),
                "the pull request's default-branch base",
            ),
        )
    elif name == "merge_group":
        group = event.get("merge_group") or {}
        candidates.append(
            (
                group.get("base_ref") == default_ref,
                group.get("base_sha"),
                "the merge queue's default-branch base",
            ),
        )
    for applies, sha, reason in candidates:
        if not applies:
            continue
        if not isinstance(sha, str) or not SHA.fullmatch(sha):
            raise ValueError(f"event payload has no valid commit for {reason}")
        return sha, reason
    return (
        default_ref,
        f"the {default} tip ({name or 'this'} event names no {default} commit)",
    )


def _git(directory: str, *args: str) -> subprocess.CompletedProcess[bytes]:
    """Run Git in the snapshot checkout without raising on a non-zero exit."""
    return subprocess.run(
        ["git", "-C", directory, *args],
        check=False,
        capture_output=True,
        timeout=10,
    )


def _unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """Reject duplicate keys instead of silently choosing a measurement."""
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate key")
    return result


def read_snapshot() -> dict[str, Any]:
    """Read only the pinned default-branch blob from the snapshot checkout.

    Raises:
        SnapshotUnavailable: The snapshot checkout is missing, unreadable or
            not at the commit snapshot-ref chose.
        NoSnapshot: That commit has no durations file.
        ValueError: The prefix is invalid or the blob is too large or not an
            object.
    """
    prefix = os.environ["ARTIFACT_PREFIX"]
    if not re.fullmatch(r"[A-Za-z0-9_.]+", prefix):
        raise ValueError("invalid artifact prefix")
    directory = os.environ.get("SNAPSHOT_DIR", "")
    if not directory:
        raise SnapshotUnavailable(
            "SNAPSHOT_DIR is not set; the snapshot was not fetched"
        )
    head = _git(directory, "rev-parse", "--verify", "HEAD^{commit}")
    revision = head.stdout.decode("ascii", errors="replace").strip()
    if head.returncode != 0 or not SHA.fullmatch(revision):
        raise SnapshotUnavailable(f"cannot read the snapshot checkout in {directory}")
    expected = os.environ.get("SNAPSHOT_REF", "")
    if SHA.fullmatch(expected) and expected != revision:
        raise SnapshotUnavailable(
            f"snapshot checkout is at {revision}, not the chosen {expected}",
        )
    path = f".github/{prefix}-bats-durations.json"
    blob = f"{revision}:{path}"
    size = _git(directory, "cat-file", "-s", blob)
    if size.returncode != 0:
        raise NoSnapshot(f"no {path} at {revision}")
    if int(size.stdout) > MAX_SNAPSHOT:
        raise ValueError("snapshot too large")
    data = _git(directory, "cat-file", "blob", blob)
    if data.returncode != 0:
        raise SnapshotUnavailable(f"cannot read {path} at {revision}")
    doc = json.loads(data.stdout, object_pairs_hook=_unique)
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
    ) as err:
        print(
            "::warning title=BATS duration plan unavailable::"
            f"{type(err).__name__}: {err}. All shards use hash sharding, which"
            " is unbalanced and can hit the coverage timeout.",
        )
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
    if command == "snapshot-ref":
        ref, reason = snapshot_ref()
        print(f"BATS duration snapshot: {ref} ({reason})")
        with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as output:
            print(f"ref={ref}", file=output)
        return 0
    strategy = os.environ["SHARD_STRATEGY"]
    if strategy not in ("hash", "duration"):
        print("::error::shard-strategy must be hash or duration")
        return 1
    if command == "plan":
        try:
            value = (
                "hash"
                if strategy == "hash"
                else plan(total=int(os.environ["SHARD_TOTAL"]))
            )
        except SnapshotUnavailable as err:
            print(f"::error title=BATS duration snapshot unavailable::{err}")
            return 1
        with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as output:
            print(f"plan={value}", file=output)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))

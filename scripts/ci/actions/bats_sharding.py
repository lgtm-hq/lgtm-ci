#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Plan duration-based coverage once, then verify each leg's BATS discovery.

Only setup reads the reviewed snapshot. Its output is either "hash" or a
list of owners in sorted repository path order, bound to the discovered
paths and shard count. A leg cannot change strategies on a local error.

``snapshot-ref`` picks where the snapshot is read from: the pushed commit
on a push to the default branch, otherwise the default branch's current tip
(``refs/heads/<default>``). A pull request's ``base.sha`` and a queued merge
group's ``base_sha`` are not used: the first stays at the commit the PR was
opened against, and the second can be the previous queue entry. The workflow
fetches exactly that commit or ref into its own sparse checkout
(``SNAPSHOT_DIR``), so the plan never depends on which parents the
repository checkout holds (#1949). A missing or mismatched snapshot checkout,
or a malformed event, fails the step; a snapshot that is absent or unusable
at that commit falls back to hash with a visible warning.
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
# git check-ref-format: no control characters, space, ~ ^ : ? * [ or \\.
REF_FORBIDDEN = re.compile(r"[\x00-\x20\x7f~^:?*\[\\]")


class SnapshotUnavailable(RuntimeError):
    """The snapshot commit should be present but cannot be read: fail loudly."""


class NoSnapshot(ValueError):
    """No usable snapshot checkout or file (fetch failed, first run): warn, use hash."""


def valid_branch(name: object) -> bool:
    """Return whether ``name`` is a branch name git check-ref-format accepts.

    Args:
        name: Candidate branch name, without ``refs/heads/``.

    Returns:
        True for names such as ``main``, ``release/1.x`` or ``dev+next``.
    """
    if not isinstance(name, str) or name in ("", "@", "HEAD"):
        return False
    broken = (
        REF_FORBIDDEN.search(name),
        any(token in name for token in ("..", "@{", "//")),
        name.startswith(("-", "/")),
        name.endswith(("/", ".")),
    )
    if any(broken):
        return False
    return all(
        part and not part.startswith(".") and not part.endswith(".lock")
        for part in name.split("/")
    )


def _event() -> dict[str, Any]:
    """Load the triggering event payload."""
    with Path(os.environ["GITHUB_EVENT_PATH"]).open(encoding="utf-8") as handle:
        event = json.load(handle)
    if not isinstance(event, dict):
        raise ValueError("event payload is not an object")
    return event


def snapshot_ref() -> tuple[str, str]:
    """Return the commit or ref to read the snapshot from.

    Returns:
        (ref, reason): the pushed SHA on a push to the default branch,
        otherwise refs/heads/<default branch>, resolved once by the snapshot
        checkout. Never the PR head, a stale PR base or a queue commit.

    Raises:
        ValueError: The event names no valid default branch, or a push to it
            no valid commit.
    """
    event = _event()
    repository = event.get("repository")
    default = (
        repository.get("default_branch", "") if isinstance(repository, dict) else ""
    )
    if not valid_branch(default):
        raise ValueError(f"event payload has no valid default branch: {default!r}")
    default_ref = f"refs/heads/{default}"
    name = os.environ.get("GITHUB_EVENT_NAME", "")
    if name == "push" and os.environ.get("GITHUB_REF") == default_ref:
        sha = os.environ.get("GITHUB_SHA", "")
        if not SHA.fullmatch(sha):
            raise ValueError(f"push to {default} has no valid GITHUB_SHA: {sha!r}")
        return sha, f"the pushed {default} commit"
    stale_base = "pull_request.base.sha stays at the commit the PR was opened against"
    reasons = {
        "pull_request": stale_base,
        "pull_request_target": stale_base,
        "merge_group": "a queued entry's base_sha can be the previous queue commit",
    }
    why = reasons.get(name, f"{name or 'this'} event names no current {default} commit")
    return default_ref, f"the current {default} tip ({why})"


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
        SnapshotUnavailable: The checkout is not at the commit snapshot-ref
            chose, or SNAPSHOT_REF is neither a SHA nor the default branch.
        NoSnapshot: No snapshot checkout (the fetch failed), an unreadable
            one, or no durations file at that commit.
        ValueError: The prefix is invalid or the blob is too large or not an
            object.
    """
    prefix = os.environ["ARTIFACT_PREFIX"]
    if not re.fullmatch(r"[A-Za-z0-9_.]+", prefix):
        raise ValueError("invalid artifact prefix")
    directory = os.environ.get("SNAPSHOT_DIR", "")
    if not directory:
        raise NoSnapshot("SNAPSHOT_DIR is not set; the snapshot was not fetched")
    # git -C walks up to an enclosing repository when the directory is not one
    # itself (a failed fetch leaves it empty or absent): only a checkout whose
    # top level is the directory counts, never the PR's own checkout around it.
    top = _git(directory, "rev-parse", "--show-toplevel")
    toplevel = top.stdout.decode("utf-8", errors="replace").strip()
    if top.returncode != 0 or Path(toplevel).resolve() != Path(directory).resolve():
        raise NoSnapshot(f"no snapshot checkout in {directory} (the fetch failed)")
    head = _git(directory, "rev-parse", "--verify", "HEAD^{commit}")
    revision = head.stdout.decode("ascii", errors="replace").strip()
    if head.returncode != 0 or not SHA.fullmatch(revision):
        raise NoSnapshot(f"cannot read the snapshot checkout in {directory}")
    expected = os.environ.get("SNAPSHOT_REF", "")
    default = os.environ.get("DEFAULT_BRANCH", "")
    if SHA.fullmatch(expected):
        if expected != revision:
            raise SnapshotUnavailable(
                f"snapshot checkout is at {revision}, not the chosen {expected}",
            )
    elif not (valid_branch(default) and expected == f"refs/heads/{default}"):
        raise SnapshotUnavailable(
            f"SNAPSHOT_REF {expected!r} is neither a commit SHA nor"
            f" refs/heads/{default or '<default branch>'}",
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
        raise NoSnapshot(f"cannot read {path} at {revision}")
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


def snapshot_ref_command() -> int:
    """Write the chosen snapshot ref; annotate and fail on a malformed event."""
    try:
        ref, reason = snapshot_ref()
    except (OSError, ValueError, KeyError, AttributeError, TypeError) as err:
        print(f"::error title=BATS duration snapshot ref::{type(err).__name__}: {err}")
        return 1
    if not os.environ.get("GITHUB_OUTPUT"):
        print("::error title=BATS duration snapshot ref::GITHUB_OUTPUT is not set")
        return 1
    print(f"BATS duration snapshot: {ref} ({reason})")
    with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as output:
        print(f"ref={ref}", file=output)
    return 0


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
        return snapshot_ref_command()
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

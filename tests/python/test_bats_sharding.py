# SPDX-License-Identifier: MIT
"""Duration planning, snapshot trust and coverage equivalence."""

from __future__ import annotations

import json
import subprocess
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from assertpy import assert_that

SNAPSHOT = Path(__file__).resolve().parents[2] / ".github/shell-bats-durations.json"


@pytest.fixture(name="mod")
def fixture_mod(load_script: Callable[[str], ModuleType]) -> ModuleType:
    """Load the allocator by path."""
    return load_script("scripts/ci/actions/bats_sharding.py")


@pytest.fixture(name="snapshot")
def fixture_snapshot(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> dict[str, Any]:
    """Model the caller's reviewed map and current, different discovery."""
    doc: dict[str, Any] = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    doc["durations"] = {"pkg/tests/a.bats": 2, "pkg/tests/b.bats": 6, "gone.bats": 40}
    monkeypatch.chdir(tmp_path)
    root = tmp_path / "pkg/tests"
    root.mkdir(parents=True)
    for name in ("a.bats", "b.bats", "new file.bats", "helper.sh"):
        (root / name).touch()
    (root / "link.bats").symlink_to(root / "a.bats")
    for name, value in {
        "GITHUB_REPOSITORY": "lgtm-hq/lgtm-ci",
        "DEFAULT_BRANCH": "main",
        "GITHUB_WORKFLOW_REF": "lgtm-hq/lgtm-ci/.github/workflows/ci.yml@main",
        "ARTIFACT_PREFIX": "shell",
        "SNAPSHOT_SHA": "a" * 40,
        "WORKING_DIRECTORY": "pkg",
        "TEST_PATH": "tests",
        "GITHUB_OUTPUT": "output",
        "SHARD_TOTAL": "2",
        "SHARD_STRATEGY": "duration",
    }.items():
        monkeypatch.setenv(name, value)
    return doc


def test_ties_and_median_exclude_deleted_paths(mod: ModuleType) -> None:
    """At cost 4 the unknown file goes before c. Deleted files cannot skew it."""
    files = ["a", "b", "c", "d", "new"]
    costs = {"a": 6, "b": 6, "c": 2, "d": 2, "deleted": 100}
    owners = mod.allocate(files=files, recorded=costs, total=2)
    assert_that(owners).is_equal_to([0, 1, 1, 1, 0])
    reverse = mod.allocate(files=files[::-1], recorded=costs, total=2)
    assert_that(reverse[::-1]).is_equal_to(owners)
    # Median 2.5 gives a different partition from rounding either way
    # or letting the removed file push the median up to 3.
    mixed = mod.allocate(
        files=["a", "b", "c", "d", "new"],
        recorded={"a": 4, "b": 3, "c": 2, "d": 1, "gone": 100},
        total=2,
    )
    assert_that(mixed).is_equal_to([0, 1, 0, 1, 1])


def test_plan_binds_all_legs_to_one_discovery(
    mod: ModuleType,
    snapshot: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Use only the immutable base blob, preserving original argv on retries."""
    calls = []

    def git(args: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[bytes]:
        """Simulate Git replying with the pinned blob."""
        calls.append(args)
        data = json.dumps(snapshot).encode()
        output = str(len(data)).encode() if args[2] == "-s" else data
        return subprocess.CompletedProcess(args, 0, stdout=output)

    monkeypatch.setattr(subprocess, "run", git)
    assert_that(mod.main("plan")).is_zero()
    value = Path("output").read_text(encoding="utf-8").strip().removeprefix("plan=")
    blob = "a" * 40 + ":.github/shell-bats-durations.json"
    assert_that(calls).is_equal_to(
        [["git", "cat-file", opt, blob] for opt in ("-s", "blob")]
    )
    paths = ["./tests/new file.bats", "./tests/a.bats", "./tests/b.bats"]
    groups = [mod.select(files=paths, value=value, index=i, total=2) for i in range(2)]
    assert_that(groups).is_equal_to([[paths[2]], paths[:2]])
    snapshot.clear()
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT", "2")
    assert_that(mod.select(files=paths, value=value, index=1, total=2)).is_equal_to(
        groups[1]
    )
    assert_that(calls).is_length(2)
    for altered, count in [(paths[:-1], 2), (paths, 3)]:
        assert_that(mod.select).raises(ValueError).when_called_with(
            files=altered,
            value=value,
            index=0,
            total=count,
        )


@pytest.mark.parametrize(
    ("field", "bad"),
    [
        ("event", "pull_request"),
        ("conclusion", "failure"),
        ("branch", "topic"),
        ("workflow", "other"),
        ("repository", "other/repo"),
        ("artifact", "other-bats-durations"),
        ("run_id", True),
        ("run_attempt", 0),
        ("sha", "bad"),
        ("schema_version", True),
        ("durations", None),
        ("durations", {}),
        ("durations", {"gone.bats": 1}),
        ("durations", {"pkg/tests/a.bats": 0}),
    ],
)
def test_unusable_snapshot_falls_back_once(
    mod: ModuleType,
    snapshot: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    field: str,
    bad: Any,
) -> None:
    """Setup outputs a single hash sentinel, including for no usable overlap."""
    snapshot[field] = bad
    monkeypatch.setattr(mod, "read_snapshot", lambda: snapshot)
    assert_that(mod.main("plan")).is_zero()
    assert_that(Path("output").read_text(encoding="utf-8")).is_equal_to("plan=hash\n")


@pytest.mark.parametrize(
    "bad", [True, -1, "2", None, float("inf"), float("nan"), 10**400]
)
def test_one_bad_weight_rejects_all(
    mod: ModuleType,
    snapshot: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    bad: object,
) -> None:
    """A corrupt entry invalidates the snapshot even alongside valid data."""
    snapshot["durations"]["pkg/tests/a.bats"] = bad
    monkeypatch.setattr(mod, "read_snapshot", lambda: snapshot)
    assert_that(mod.plan(total=2)).is_equal_to("hash")


@pytest.mark.parametrize("data", [b"{}", b"{", b"[]", b'{"a":1,"a":2}', b"x" * 32])
@pytest.mark.usefixtures("snapshot")
def test_bad_blob_falls_back(
    mod: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    data: bytes,
) -> None:
    """Refuse non-object, truncated, duplicate-key and oversized input."""
    monkeypatch.setattr(mod, "MAX_SNAPSHOT", 24)
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda args, **_kw: subprocess.CompletedProcess(
            args,
            0,
            stdout=str(len(data)).encode() if args[2] == "-s" else data,
        ),
    )
    assert_that(mod.plan(total=2)).is_equal_to("hash")


@pytest.mark.usefixtures("snapshot")
def test_no_base_and_explicit_hash(
    mod: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Hash never consults history. Missing trust falls back. Typos fail."""
    monkeypatch.setenv("SNAPSHOT_SHA", "")
    assert_that(mod.plan(total=2)).is_equal_to("hash")
    monkeypatch.setattr(mod, "read_snapshot", lambda: pytest.fail("unexpected read"))
    monkeypatch.setenv("SHARD_STRATEGY", "hash")
    assert_that(mod.main("plan")).is_zero()
    assert_that(Path("output").read_text(encoding="utf-8")).is_equal_to("plan=hash\n")
    monkeypatch.setenv("SHARD_STRATEGY", "typo")
    assert_that(mod.main("validate")).is_equal_to(1)
    assert_that(mod.main("plan")).is_equal_to(1)


def test_four_hash_and_eight_duration_shards_merge_identically(
    mod: ModuleType,
    load_script: Callable[[str], ModuleType],
    tmp_path: Path,
) -> None:
    """Partition the same files twice and compare every merged Cobertura hit."""
    merge = load_script("scripts/ci/actions/merge-cobertura.py")
    timings = json.loads(SNAPSHOT.read_text(encoding="utf-8"))["durations"]
    files = sorted(timings)[:24]
    old = [
        int(subprocess.check_output(["cksum"], input=name.encode()).split()[0]) % 4
        for name in files
    ]
    new = mod.allocate(files=files, recorded=timings, total=8)
    reports = []
    for index, name in enumerate(files):
        report = tmp_path / f"{index}.xml"
        merge.write_cobertura(
            merged={"shared.sh": {1: index, 2: 0}, name: {index + 1: index % 2}},
            output_path=report,
        )
        reports.append(report)

    def combine(owners: list[int], count: int) -> dict[str, dict[int, int]]:
        """Build each shard report, then run the production union over them."""
        shards = []
        seen = []
        for shard in range(count):
            subset = [p for p, i in zip(reports, owners, strict=True) if i == shard]
            seen.extend(subset)
            if subset:
                path = tmp_path / f"shard-{count}-{shard}.xml"
                merge.write_cobertura(
                    merged=merge.merge_line_hits(subset), output_path=path
                )
                shards.append(path)
        assert_that(sorted(seen)).is_equal_to(sorted(reports))
        hits: dict[str, dict[int, int]] = merge.merge_line_hits(shards)
        return hits

    baseline = combine(owners=old, count=4)
    assert_that(baseline).is_length(len(files) + 1)
    assert_that(combine(owners=new, count=8)).is_equal_to(baseline)


MERGE = "c" * 40
TIP = "b" * 40
HEAD = "d" * 40


def stub_git(
    snapshot: dict[str, Any],
    rev_list: str,
    calls: list[list[str]],
) -> Callable[..., subprocess.CompletedProcess[bytes]]:
    """Answer rev-list with ``rev_list`` and cat-file with the snapshot blob."""

    def git(args: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[bytes]:
        """Simulate the depth-2 PR merge checkout."""
        calls.append(args)
        if args[1] == "rev-list":
            return subprocess.CompletedProcess(args, 0, stdout=rev_list.encode())
        data = json.dumps(snapshot).encode()
        output = str(len(data)).encode() if args[2] == "-s" else data
        return subprocess.CompletedProcess(args, 0, stdout=output)

    return git


def test_pr_reads_the_merge_commits_first_parent(
    mod: ModuleType,
    snapshot: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A PR whose base.sha went stale still gets a duration plan from the tip."""
    calls: list[list[str]] = []
    monkeypatch.setenv("SNAPSHOT_FROM_MERGE_PARENT", "true")
    monkeypatch.setenv("GITHUB_SHA", MERGE)
    monkeypatch.setattr(
        subprocess,
        "run",
        stub_git(snapshot=snapshot, rev_list=f"{MERGE} {TIP} {HEAD}\n", calls=calls),
    )

    assert_that(mod.plan(total=2)).is_not_equal_to("hash")
    blob = f"{TIP}:.github/shell-bats-durations.json"
    assert_that(calls[1:]).is_equal_to(
        [["git", "cat-file", opt, blob] for opt in ("-s", "blob")],
    )


@pytest.mark.parametrize(
    "rev_list",
    [
        f"{'e' * 40} {TIP} {HEAD}\n",
        f"{MERGE} {TIP}\n",
        f"{MERGE} {TIP} {HEAD} {'f' * 40}\n",
        f"{MERGE} not-a-sha {HEAD}\n",
    ],
)
def test_pr_without_this_events_merge_commit_falls_back(
    mod: ModuleType,
    snapshot: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    rev_list: str,
) -> None:
    """Another commit, a non-merge or an octopus HEAD never names a snapshot."""
    calls: list[list[str]] = []
    monkeypatch.setenv("SNAPSHOT_FROM_MERGE_PARENT", "true")
    monkeypatch.setenv("GITHUB_SHA", MERGE)
    monkeypatch.setattr(
        subprocess,
        "run",
        stub_git(snapshot=snapshot, rev_list=rev_list, calls=calls),
    )

    assert_that(mod.plan(total=2)).is_equal_to("hash")
    assert_that([args[1] for args in calls]).is_equal_to(["rev-list"])


def test_merge_parent_still_needs_a_gated_snapshot_sha(
    mod: ModuleType,
    snapshot: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A fork or non-default-base PR (empty SNAPSHOT_SHA) never reads Git."""
    calls: list[list[str]] = []
    monkeypatch.setenv("SNAPSHOT_FROM_MERGE_PARENT", "true")
    monkeypatch.setenv("SNAPSHOT_SHA", "")
    monkeypatch.setenv("GITHUB_SHA", MERGE)
    monkeypatch.setattr(
        subprocess,
        "run",
        stub_git(snapshot=snapshot, rev_list=f"{MERGE} {TIP} {HEAD}\n", calls=calls),
    )

    assert_that(mod.plan(total=2)).is_equal_to("hash")
    assert_that(calls).is_empty()

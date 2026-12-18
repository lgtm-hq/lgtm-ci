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
BASE = "a" * 40
SNAP_DIR = "snap"
BLOB = f"{BASE}:.github/shell-bats-durations.json"
TOPLEVEL = ["git", "-C", SNAP_DIR, "rev-parse", "--show-toplevel"]
REV_PARSE = ["git", "-C", SNAP_DIR, "rev-parse", "--verify", "HEAD^{commit}"]


def git_stub(  # pylint: disable=too-many-arguments  # One knob per Git reply.
    data: bytes,
    *,
    calls: list[list[str]] | None = None,
    head: str = BASE,
    head_rc: int = 0,
    size_rc: int = 0,
    blob_rc: int = 0,
    snapshot_at: str | None = None,
    toplevel: str | None = None,
) -> Callable[..., subprocess.CompletedProcess[bytes]]:
    """Answer the snapshot checkout's rev-parse and cat-file calls.

    With ``snapshot_at``, only that commit holds the durations file; any other
    revision answers like Git for a missing path (exit 128).
    """

    def git(args: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[bytes]:
        """Simulate Git in the sparse snapshot checkout."""
        if calls is not None:
            calls.append(args)
        if args[3:5] == ["rev-parse", "--show-toplevel"]:
            top = toplevel if toplevel is not None else str(Path(args[2]).resolve())
            return subprocess.CompletedProcess(args, 0, stdout=f"{top}\n".encode())
        if args[3] == "rev-parse":
            return subprocess.CompletedProcess(
                args, head_rc, stdout=f"{head}\n".encode()
            )
        if snapshot_at is not None and not args[5].startswith(f"{snapshot_at}:"):
            return subprocess.CompletedProcess(args, 128, stdout=b"")
        if args[4] == "-s":
            return subprocess.CompletedProcess(
                args, size_rc, stdout=str(len(data)).encode()
            )
        return subprocess.CompletedProcess(args, blob_rc, stdout=data)

    return git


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
        "SNAPSHOT_DIR": SNAP_DIR,
        "SNAPSHOT_REF": BASE,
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
    """Use only the snapshot checkout's pinned blob, preserving argv on retries."""
    calls: list[list[str]] = []
    monkeypatch.setattr(
        subprocess, "run", git_stub(data=json.dumps(snapshot).encode(), calls=calls)
    )
    assert_that(mod.main("plan")).is_zero()
    value = Path("output").read_text(encoding="utf-8").strip().removeprefix("plan=")
    assert_that(calls).is_equal_to(
        [TOPLEVEL, REV_PARSE]
        + [["git", "-C", SNAP_DIR, "cat-file", opt, BLOB] for opt in ("-s", "blob")]
    )
    paths = ["./tests/new file.bats", "./tests/a.bats", "./tests/b.bats"]
    groups = [mod.select(files=paths, value=value, index=i, total=2) for i in range(2)]
    assert_that(groups).is_equal_to([[paths[2]], paths[:2]])
    snapshot.clear()
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT", "2")
    assert_that(mod.select(files=paths, value=value, index=1, total=2)).is_equal_to(
        groups[1]
    )
    assert_that(calls).is_length(4)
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
    monkeypatch.setattr(subprocess, "run", git_stub(data=data))
    assert_that(mod.plan(total=2)).is_equal_to("hash")


@pytest.mark.usefixtures("snapshot")
def test_no_base_and_explicit_hash(
    mod: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Hash never consults history. No snapshot checkout falls back. Typos fail."""
    monkeypatch.setenv("SNAPSHOT_DIR", "")
    assert_that(mod.main("plan")).is_zero()
    assert_that(Path("output").read_text(encoding="utf-8")).is_equal_to("plan=hash\n")
    Path("output").unlink()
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


# --- #1949: the snapshot commit comes from the event, fetched on its own


def write_event(
    monkeypatch: pytest.MonkeyPatch, name: str, payload: dict[str, Any]
) -> None:
    """Point the GitHub event variables at ``payload``."""
    event = {"repository": {"default_branch": "main"}} | payload
    Path("event.json").write_text(json.dumps(event), encoding="utf-8")
    monkeypatch.setenv("GITHUB_EVENT_PATH", "event.json")
    monkeypatch.setenv("GITHUB_EVENT_NAME", name)


PR_HEAD = "f" * 40
STALE_BASE = "2" * 40
TIP = "c" * 40
MAIN = "refs/heads/main"


def pr_payload(base_ref: str = "main", fork: bool = False) -> dict[str, Any]:
    """A pull request event whose base.sha is stale."""
    return {
        "pull_request": {
            "base": {"ref": base_ref, "sha": STALE_BASE},
            "head": {"sha": PR_HEAD, "repo": {"fork": fork}},
        },
    }


@pytest.mark.parametrize(
    ("name", "payload", "env", "expected"),
    [
        ("push", {}, {"GITHUB_REF": MAIN, "GITHUB_SHA": "1" * 40}, "1" * 40),
        ("push", {}, {"GITHUB_REF": "refs/heads/topic", "GITHUB_SHA": "1" * 40}, MAIN),
        ("pull_request", pr_payload(), {}, MAIN),
        ("pull_request", pr_payload(fork=True), {}, MAIN),
        ("pull_request", pr_payload(base_ref="release/1.x"), {}, MAIN),
        ("pull_request_target", pr_payload(), {}, MAIN),
        (
            "merge_group",
            {"merge_group": {"base_ref": MAIN, "base_sha": "6" * 40}},
            {},
            MAIN,
        ),
        (
            "merge_group",
            {"merge_group": {"base_ref": "refs/heads/next", "base_sha": "7" * 40}},
            {},
            MAIN,
        ),
        ("workflow_dispatch", {}, {"GITHUB_REF": MAIN, "GITHUB_SHA": "8" * 40}, MAIN),
        ("schedule", {}, {}, MAIN),
    ],
)
def test_snapshot_ref_follows_the_event(  # pylint: disable=too-many-arguments,too-many-positional-arguments
    mod: ModuleType,
    snapshot: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    name: str,
    payload: dict[str, Any],
    env: dict[str, str],
    expected: str,
) -> None:
    """Only a default-branch push pins a SHA; everything else reads the tip."""
    del snapshot
    write_event(monkeypatch, name, payload)
    for key, value in env.items():
        monkeypatch.setenv(key, value)

    assert_that(mod.main("snapshot-ref")).is_zero()

    out = Path("output").read_text(encoding="utf-8")
    assert_that(out).is_equal_to(f"ref={expected}\n")
    assert_that(out).does_not_contain(PR_HEAD)
    assert_that(out).does_not_contain(STALE_BASE)


def test_a_default_branch_such_as_dev_plus_next_is_accepted(
    mod: ModuleType,
    snapshot: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Branch names follow git's ref rules, not a narrow character class."""
    del snapshot
    write_event(
        monkeypatch, "pull_request", {"repository": {"default_branch": "dev+next"}}
    )

    assert_that(mod.main("snapshot-ref")).is_zero()

    assert_that(Path("output").read_text(encoding="utf-8")).is_equal_to(
        "ref=refs/heads/dev+next\n",
    )


@pytest.mark.parametrize(
    ("name", "payload", "env", "reason"),
    [
        (
            "push",
            {"repository": {"default_branch": "bad branch"}},
            {},
            "no valid default branch",
        ),
        (
            "push",
            {"repository": {"default_branch": "a..b"}},
            {},
            "no valid default branch",
        ),
        (
            "push",
            {"repository": {"default_branch": "x.lock"}},
            {},
            "no valid default branch",
        ),
        ("push", {"repository": {}}, {}, "no valid default branch"),
        ("push", {"repository": "x"}, {}, "no valid default branch"),
        ("push", {"repository": ["x"]}, {}, "no valid default branch"),
        (
            "push",
            {"repository": {"default_branch": "HEAD"}},
            {},
            "no valid default branch",
        ),
        (
            "push",
            {},
            {"GITHUB_REF": MAIN, "GITHUB_SHA": "not-a-sha"},
            "no valid GITHUB_SHA",
        ),
    ],
)
def test_snapshot_ref_rejects_a_malformed_event_with_an_annotation(  # pylint: disable=too-many-arguments,too-many-positional-arguments
    mod: ModuleType,
    snapshot: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    name: str,
    payload: dict[str, Any],
    env: dict[str, str],
    reason: str,
) -> None:
    """A bad default branch or push commit is a ::error, never a traceback."""
    del snapshot
    write_event(monkeypatch, name, payload)
    for key, value in env.items():
        monkeypatch.setenv(key, value)

    assert_that(mod.main("snapshot-ref")).is_equal_to(1)

    out = capsys.readouterr().out
    assert_that(out).starts_with("::error title=BATS duration snapshot ref::")
    assert_that(out).contains(reason)
    assert_that(Path("output").exists()).is_false()


def test_missing_github_output_is_an_annotation(
    mod: ModuleType,
    snapshot: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """snapshot-ref without GITHUB_OUTPUT fails with ::error, not a KeyError."""
    del snapshot
    write_event(monkeypatch, "pull_request", pr_payload())
    monkeypatch.delenv("GITHUB_OUTPUT")

    assert_that(mod.main("snapshot-ref")).is_equal_to(1)

    assert_that(capsys.readouterr().out).contains("GITHUB_OUTPUT is not set")


def test_unreadable_event_payload_is_an_annotation(
    mod: ModuleType,
    snapshot: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A missing or non-JSON event file fails with ::error."""
    del snapshot
    Path("event.json").write_text("not json", encoding="utf-8")
    monkeypatch.setenv("GITHUB_EVENT_PATH", "event.json")
    monkeypatch.setenv("GITHUB_EVENT_NAME", "push")

    assert_that(mod.main("snapshot-ref")).is_equal_to(1)

    assert_that(capsys.readouterr().out).starts_with(
        "::error title=BATS duration snapshot ref::"
    )


def test_pr_opened_before_the_snapshot_existed_gets_the_duration_plan(
    mod: ModuleType,
    snapshot: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Only the current tip holds the snapshot; the PR's stale base does not."""
    data = json.dumps(snapshot).encode()
    write_event(monkeypatch, "pull_request", pr_payload())
    assert_that(mod.main("snapshot-ref")).is_zero()
    ref = Path("output").read_text(encoding="utf-8").removeprefix("ref=").strip()
    Path("output").unlink()

    # Planning at the stale base would find no snapshot there.
    monkeypatch.setenv("SNAPSHOT_REF", STALE_BASE)
    monkeypatch.setattr(
        subprocess, "run", git_stub(data=data, head=STALE_BASE, snapshot_at=TIP)
    )
    assert_that(mod.plan(total=2)).is_equal_to("hash")
    assert_that(capsys.readouterr().out).contains(
        f"no .github/shell-bats-durations.json at {STALE_BASE}"
    )

    # The ref snapshot-ref chose checks out the tip, which has it.
    monkeypatch.setenv("SNAPSHOT_REF", ref)
    monkeypatch.setattr(
        subprocess, "run", git_stub(data=data, head=TIP, snapshot_at=TIP)
    )
    assert_that(mod.main("plan")).is_zero()
    assert_that(Path("output").read_text(encoding="utf-8")).starts_with("plan=[2,")
    assert_that(capsys.readouterr().out).contains("BATS duration plan from run")


@pytest.mark.parametrize(
    ("stub", "env", "reason"),
    [
        ({"head": "b" * 40}, {}, "not the chosen"),
        ({}, {"SNAPSHOT_REF": ""}, "is neither a commit SHA nor refs/heads/main"),
        ({}, {"SNAPSHOT_REF": "refs/heads/topic"}, "is neither a commit SHA nor"),
        ({}, {"SNAPSHOT_REF": "main"}, "is neither a commit SHA nor"),
        (
            {},
            {"SNAPSHOT_REF": MAIN, "DEFAULT_BRANCH": "a..b"},
            "is neither a commit SHA nor",
        ),
    ],
)
def test_unreadable_snapshot_checkout_fails_loudly(  # pylint: disable=too-many-arguments,too-many-positional-arguments
    mod: ModuleType,
    snapshot: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    stub: dict[str, Any],
    env: dict[str, str],
    reason: str,
) -> None:
    """A checkout at the wrong commit or a bad ref is an error, not a hash plan."""
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(
        subprocess, "run", git_stub(data=json.dumps(snapshot).encode(), **stub)
    )

    assert_that(mod.main("plan")).is_equal_to(1)

    out = capsys.readouterr().out
    assert_that(out).starts_with("::error title=BATS duration snapshot unavailable::")
    assert_that(out).contains(reason)
    assert_that(Path("output").exists()).is_false()


def test_tip_ref_accepts_whatever_commit_was_fetched(
    mod: ModuleType,
    snapshot: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """refs/heads/<default> is resolved once by the checkout; no SHA to compare."""
    monkeypatch.setenv("SNAPSHOT_REF", MAIN)
    monkeypatch.setattr(
        subprocess, "run", git_stub(data=json.dumps(snapshot).encode(), head=TIP)
    )

    assert_that(mod.plan(total=2)).is_not_equal_to("hash")


@pytest.mark.parametrize(
    ("stub", "field", "bad", "reason"),
    [
        ({"size_rc": 128}, None, None, "no .github/shell-bats-durations.json at"),
        ({}, "repository", "other/repo", "snapshot provenance mismatch"),
        ({"head_rc": 128}, None, None, "cannot read the snapshot checkout"),
        ({"head": "not-a-sha"}, None, None, "cannot read the snapshot checkout"),
        ({"blob_rc": 128}, None, None, "cannot read .github/shell-bats-durations.json"),
    ],
)
def test_missing_or_foreign_snapshot_warns_visibly(  # pylint: disable=too-many-arguments,too-many-positional-arguments
    mod: ModuleType,
    snapshot: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    stub: dict[str, Any],
    field: str | None,
    bad: object,
    reason: str,
) -> None:
    """A first run, a copied snapshot or an unreadable checkout uses hash, visibly."""
    if field is not None:
        snapshot[field] = bad
    monkeypatch.setattr(
        subprocess, "run", git_stub(data=json.dumps(snapshot).encode(), **stub)
    )

    assert_that(mod.main("plan")).is_zero()

    assert_that(Path("output").read_text(encoding="utf-8")).is_equal_to("plan=hash\n")
    out = capsys.readouterr().out
    assert_that(out).starts_with("::warning title=BATS duration plan unavailable::")
    assert_that(out).contains(reason)
    assert_that(out).does_not_contain("::notice::")


@pytest.mark.parametrize(
    ("env", "toplevel", "reason"),
    [
        ({"SNAPSHOT_DIR": ""}, None, "SNAPSHOT_DIR is not set"),
        ({}, "/somewhere/else", "no snapshot checkout in snap (the fetch failed)"),
    ],
)
def test_failed_fetch_falls_back_to_hash_with_a_warning(  # pylint: disable=too-many-arguments,too-many-positional-arguments
    mod: ModuleType,
    snapshot: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    env: dict[str, str],
    toplevel: str | None,
    reason: str,
) -> None:
    """A failed fetch never fails setup, and the PR's own checkout is never read."""
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    calls: list[list[str]] = []
    monkeypatch.setattr(
        subprocess,
        "run",
        git_stub(data=json.dumps(snapshot).encode(), calls=calls, toplevel=toplevel),
    )

    assert_that(mod.main("plan")).is_zero()

    assert_that(Path("output").read_text(encoding="utf-8")).is_equal_to("plan=hash\n")
    out = capsys.readouterr().out
    assert_that(out).starts_with("::warning title=BATS duration plan unavailable::")
    assert_that(out).contains(reason)
    assert_that([args[3:5] for args in calls]).does_not_contain(["cat-file", "-s"])


def test_an_empty_snapshot_dir_inside_a_checkout_is_not_that_checkout(
    mod: ModuleType,
    snapshot: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Real Git: an empty .lgtm-ci-bats-snapshot inside a repository falls back."""
    del snapshot
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / ".lgtm-ci-bats-snapshot").mkdir()
    monkeypatch.setenv("SNAPSHOT_DIR", ".lgtm-ci-bats-snapshot")
    monkeypatch.setenv("SNAPSHOT_REF", "refs/heads/main")

    assert_that(mod.plan(total=2)).is_equal_to("hash")

    assert_that(capsys.readouterr().out).contains(
        "no snapshot checkout in .lgtm-ci-bats-snapshot"
    )


def test_head_is_not_a_branch_name(mod: ModuleType) -> None:
    """HEAD is a symbolic ref, never a default branch."""
    assert_that(mod.valid_branch("HEAD")).is_false()
    assert_that(mod.valid_branch("HEAD-next")).is_true()

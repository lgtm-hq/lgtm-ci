# SPDX-License-Identifier: MIT
"""A record cannot send a reader anywhere else (#2123).

The code under test may have changed the record. Links lead only into the
repository the report is posted in, which the poster names, or to a report the caller
hosts.
"""

from __future__ import annotations

from typing import Any

import pytest
import report_build as sample
from assertpy import assert_that
from report import declare, model, render, view
from report_rules import faults

SERVER = "https://git.example.com"
HOME = f"{SERVER}/o/r"


def shown(*records: Any, repository: str = HOME, **options: Any) -> str:
    """Return the report of records as posted in a repository."""
    entries = view.line_up(records)
    text: str = render.render(entries, view.Options(**options), repository=repository)
    return text


@pytest.mark.parametrize(
    ("url", "linked"),
    [
        ("https://git.example.com/o/r/actions/runs/1/artifacts/2", True),
        ("https://GIT.example.com/o/r/actions/runs/1", True),
        ("https://git.example.com/O/R/actions/runs/1", True),
        ("https://git.example.com/o/r/a..b/...", True),
        ("https://git.example.com/o/evil/actions/runs/1", False),
        ("https://git.example.com/o/r-evil/actions/runs/1", False),
        ("https://git.example.com/evil/r", False),
        ("https://git.example.com/o/r/../../evil/x", False),
        ("https://git.example.com/o/r/%2e%2E/.%2e/evil/x", False),
        ("https://git.example.com/o/r/..", False),
        ("https://git.example.com/o/r/..?a", False),
        ("https://git.example.com/o/r/issues/1", False),
        ("https://git.example.com/o/r/pull/1#issuecomment-1", False),
        ("https://git.example.com.evil.example/o/r", False),
        ("https://git.example.com:8443/o/r", False),
        ("https://git.example.com@evil.example/", False),
        ("https://evil.example/https://git.example.com/", False),
        ("https://github.com/o/r/actions/runs/1", False),
        ("http://git.example.com/o/r", False),
    ],
)
def test_only_the_repository_of_the_poster_is_linked(url: str, linked: bool) -> None:
    """Anything else is shown as it is, alone and in a table of jobs."""
    artifact = model.Artifact(kind="report", url=url)
    run = model.Run(id=1, attempt=1, job_url=url, server_url="https://evil.example")
    more = {"run": run, "artifacts": (artifact,)}
    alone = shown(sample.record(**more))
    place = model.Leg(leg_id="1", group=declare.Group.MATRIX, members=("1", "2"))
    among = shown(sample.record(leg=place, **more))
    for report, label in ((alone, "Test report"), (alone, "Job log"), (among, "log")):
        assert_that(f"[{label}]({url})" in report).is_equal_to(linked)
        assert_that(f"{label}: `{url}`" in report).is_equal_to(not linked)
        assert_that(faults(report)).is_empty()
    # Its row stays narrow; the details show the address.
    row = next(line for line in among.splitlines() if line.startswith("| **1** |"))
    assert_that("http" in row).is_equal_to(linked)


@pytest.mark.parametrize(
    "repository",
    ["", SERVER, f"{SERVER}/o", f"{SERVER}/o/other", f"{HOME}/tree/main", "o/r"],
)
def test_a_record_does_not_name_the_repository_itself(repository: str) -> None:
    """Its own address counts for nothing, and neither does none."""
    run = model.Run(
        id=1,
        attempt=1,
        server_url=SERVER,
        repository="o/r",
        head_commit=sample.COMMIT,
    )
    raw = "no colon"
    report = shown(sample.record(run=run), repository=repository, comment_fields=raw)
    assert_that(report).contains("| `0123456` |").does_not_contain("](")
    linked = shown(sample.record(run=run), comment_fields=raw)
    assert_that(linked).contains(f"[`0123456`]({SERVER}/o/r/commit/{sample.COMMIT})")
    assert_that(linked).contains(f"([job log]({SERVER}/o/r/actions/runs/1/attempts/1))")


@pytest.mark.parametrize(
    ("url", "words"),
    [
        ("https://reports.example/pull/1/", "[Hosted report]({})"),
        ("https://github.com/o/r/pull/1", "Hosted report: `{}`"),
        ("javascript:alert(1)", "Hosted report: `{}`"),
    ],
)
def test_a_hosted_report_is_a_link_the_caller_gives(url: str, words: str) -> None:
    """It is an option and may lie anywhere."""
    report = shown(sample.record(), report_url=url)
    assert_that(report).contains(f"🌐 {words.format(url)}")
    assert_that(faults(report)).is_empty()


def test_files_of_one_kind_are_told_apart() -> None:
    """The same address is one link; other files have their name beside it."""
    kinds = [("trace", "a", 1), ("trace", "b|", 2), ("trace", "c", 2), ("log", None, 3)]
    files = tuple(
        model.Artifact(kind=kind, name=name, url=f"{HOME}/{n}")
        for kind, name, n in kinds
    )
    assert_that(shown(sample.record(artifacts=files))).contains(
        f"📦 [Trace]({HOME}/1) · 📦 [Trace]({HOME}/2) (b\\|) · 📦 [Log]({HOME}/3)"
    )


def test_the_files_of_shards_have_short_names() -> None:
    """Each says which shard it is from, the first one too; one alone needs no name."""
    files = tuple(
        model.Artifact(
            kind="coverage", name=f"long-marker-shard-{n}", url=f"{HOME}/{n}"
        )
        for n in (0, 11)
    )
    assert_that(shown(sample.record(artifacts=files))).contains(
        f"📈 [Coverage report]({HOME}/0) (shard 0) · "
        f"📈 [Coverage report]({HOME}/11) (shard 11)"
    )
    alone = shown(sample.record(artifacts=files[:1]))
    assert_that(alone).contains(f"[Coverage report]({HOME}/0)")
    assert_that(alone).does_not_contain("(shard")


def test_all_files_of_a_job_are_found_in_the_details() -> None:
    """Its row has room for the log and two of them."""
    files = tuple(model.Artifact(kind=f"k{n}", url=f"{HOME}/{n}") for n in range(12))
    place = model.Leg(leg_id="1", group=declare.Group.MATRIX, members=("1", "2"))
    run = model.Run(id=1, attempt=1, job_url=f"{HOME}/job")
    report = shown(sample.record(leg=place, run=run, artifacts=files))
    log = f"[log]({HOME}/job) · [k0]({HOME}/0) · [k1]({HOME}/1)"
    assert_that(report).contains(f"{log} |\n")
    assert_that(report).contains(f"⚙️ **1** {log} · [k2]({HOME}/2)")
    assert_that(report).contains(f"[k8]({HOME}/8) · **and 3 more files**")

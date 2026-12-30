# SPDX-License-Identifier: MIT
"""Real coverage files on their way from the workers to the job that joins them (#2123).

A worker wrote its file in its own workspace, and another job on another runner
joins the files of all workers. These helpers take that way through the same
functions the commands use, so that a test sees what a report would show.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import report_build as build
from report import evidence, publish, write
from report.given import Given

RUNNERS = build.ROOT / "tests" / "fixtures" / "runners"
#: Where the collected files were made: the workspace of their container.
MADE_IN = "/work"


@dataclass(frozen=True)
class Shard:
    """The coverage file of one worker, and the workspace as its tool saw it."""

    raw: bytes
    name: str = "coverage.xml"
    workspace: str = MADE_IN


def real(case: str) -> bytes:
    """Return one real file of the collection, as its tool wrote it."""
    raw: bytes = (RUNNERS / case).read_bytes()
    return raw


def shard(case: str, workspace: str = MADE_IN) -> Shard:
    """Return a real file of the collection as the file of one worker."""
    return Shard(real(case), Path(case).name, workspace)


def one_job(folder: Path, files: list[Shard], **env: str) -> Any:
    """Return the coverage of a job that is no shard and hands in these files."""
    for index, file in enumerate(files, 1):
        (folder / f"{index}-{file.name}").write_bytes(file.raw)
    given = Given(
        {
            "GITHUB_WORKSPACE": str(folder),
            "TESTS_ROOT": files[0].workspace,
            "COVERAGE": "true",
            "STARTED_AT": "1",
            "COVERAGE_FILES": f"*-{files[0].name}",
            **env,
        }
    )
    return evidence.coverage(given, write.raw_files(given))


def collected(folder: Path, shards: list[Shard], **env: str) -> Any:
    """Return the record of all shards, as the job that joins them writes it.

    Args:
        folder: An empty folder of the test.
        shards: The file of each worker.
        env: What the workflow gives the joining job: its thresholds, and
            ``TESTS_ROOT`` when a test says where that job has its workspace.

    Returns:
        The record of the whole run.
    """
    members = tuple(str(index) for index in range(1, len(shards) + 1))
    call = {"REPORT_CALL": "sample", "SHARD_TOTAL": str(len(shards))}
    arrived = publish.Arrived()
    for index, file in zip(members, shards, strict=True):
        root = folder / f"worker {index}"
        root.mkdir()
        (root / file.name).write_bytes(file.raw)
        given = Given(
            {
                **call,
                "SHARD_INDEX": index,
                "GITHUB_WORKSPACE": str(root),
                "TESTS_ROOT": file.workspace,
                "COVERAGE": "true",
                "STARTED_AT": "1",
                "COVERAGE_FILES": file.name,
            }
        )
        covered = write.raw_files(given)
        raws = write.raw_coverage(given, covered)
        found = replace(evidence.coverage(given, covered), raw_files=write.named(raws))
        arrived.records[index] = build.leg(
            index, members, group="shards", coverage=found
        )
        arrived.folders[index] = folder / "arrived" / index
        (arrived.folders[index] / publish.RAW).mkdir(parents=True)
        for name, raw in raws.items():
            (arrived.folders[index] / publish.RAW / name).write_bytes(raw)
    given = Given(
        {**call, "COVERAGE": "true", "GITHUB_WORKSPACE": str(folder / "joins"), **env}
    )
    return publish.whole(given, arrived, build.record())

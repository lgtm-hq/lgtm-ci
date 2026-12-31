# SPDX-License-Identifier: MIT
"""A matrix some of whose jobs are shards of one run: a row for each run (#2123).

The suites and browsers of a Playwright matrix are runs of their own. The shards of
one of them are parts of one run, so their counts are added, as the shell shards are.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from dataclasses import replace

from . import write
from .declare import Group, TestsState, bounded
from .given import Given, Misuse
from .merge import MergeError, shards
from .model import Leg, Record
from .table import Job
from .tested import Tests

WORST = (Job.FAILURE, Job.TIMED_OUT, Job.CANCELLED, Job.SKIPPED, Job.SUCCESS)


def together(
    given: Given, jobs: Leg, records: Mapping[str, Record], ended: Mapping[str, Job]
) -> tuple[tuple[str, ...], dict[str, Record], dict[str, Job]]:
    """Add the shards of each run up to one record.

    Args:
        given: The environment; ``SHARD_KEY`` names the key that numbers the shards.
        jobs: All jobs of the matrix.
        records: The records that arrived, by the name of their job.
        ended: How each job ended, by its name, where the workflow knows.

    Returns:
        The names of the runs in the order of the matrix, the record of each run of
        which any shard reported, and how each run ended: as the worst of its jobs.
    """
    telling, parts = _shards_of(given)
    order = tuple(parts)
    found = {}
    for name in order:
        leg = Leg(
            leg_id=name,
            key=telling,
            group=Group.MATRIX,
            group_name=jobs.group_name,
            members=order,
        )
        own = {
            part: records[job] for part, job in parts[name].items() if job in records
        }
        if own:
            added = _added(own, tuple(parts[name]), jobs)
            if len(parts[name]) > 1:
                added = write.with_merged(given, added)
            found[name] = replace(added, leg=leg)
    return (
        order,
        found,
        {name: job for name in order if (job := _worst(parts[name].values(), ended))},
    )


def _worst(jobs: Collection[str], ended: Mapping[str, Job]) -> Job | None:
    """Return the worst end of some jobs; success only when all of them say so."""
    known = [ended[name] for name in jobs if name in ended]
    worst = min(known, key=WORST.index, default=None)
    return None if worst is Job.SUCCESS and len(known) < len(jobs) else worst


def _shards_of(given: Given) -> tuple[str, dict[str, dict[str, str]]]:
    """Return the keys that tell the runs apart, and the job of each shard by run.

    The runs are in the order of the matrix.
    """
    keys = [part.strip() for part in given.text("MATRIX_KEY").split(",")]
    shard = given.need("SHARD_KEY", "the key of the matrix that numbers the shards")
    if shard not in keys or len(keys) < 2:
        raise Misuse("SHARD_KEY must be one of several keys in MATRIX_KEY")
    place = keys.index(shard)
    names, _ = given.matrix(", ".join(keys))
    others = [key for key in keys if key != shard]
    runs, telling = given.matrix(", ".join(others))
    parts: dict[str, dict[str, str]] = {name: {} for name in runs.values()}
    for row, job in names.items():
        parts[runs[row[:place] + row[place + 1 :]]][row[place]] = job
    return telling, parts


def _added(own: Mapping[str, Record], members: tuple[str, ...], jobs: Leg) -> Record:
    """Return the one record of the shards of a run."""
    if len(members) == 1:
        return next(iter(own.values()))
    parts = [
        replace(
            record,
            leg=Leg(
                leg_id=f"shard {part}",
                group=Group.SHARDS,
                group_name=jobs.group_name,
                members=tuple(f"shard {member}" for member in members),
            ),
        )
        for part, record in own.items()
    ]
    try:
        return shards(parts)
    except MergeError as error:
        reason = bounded(f"The shards do not fit together: {error}")[0]
        return replace(
            parts[0], tests=Tests(state=TestsState.UNREADABLE, reason=reason)
        )

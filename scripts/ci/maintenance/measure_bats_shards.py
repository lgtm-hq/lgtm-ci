#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Measure ten successful ci.yml PR runs without dispatching any work (#1429)."""

from __future__ import annotations

import argparse
import importlib
import json
import re
import statistics
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

LIB = Path(__file__).resolve().parents[1] / "lib"
sys.path[:0] = [str(LIB), str(LIB / "github")]
metrics = importlib.import_module("actions_metrics")

# pylint: disable-next=wrong-import-position
from gh_launcher import launcher  # noqa: E402

API = "repos/lgtm-hq/lgtm-ci/actions"
STEP = "Run BATS tests with coverage"
SETUP = "shell-tests / Coverage shard matrix"
SHARD = re.compile(r"shell-tests / 🐚 Shell Tests \(shard ([0-7])/8\)")
PLAN = re.compile(
    r"^\S+Z BATS duration plan from run (\d+ attempt \d+ at [0-9a-f]{40}), "
    r"[1-9]\d* files\r?$",
    re.MULTILINE,
)
ROLLOUT = metrics.stamp("2026-12-15T09:00:03Z")


@dataclass(frozen=True)
class Sample:
    """One PR's elapsed seconds, total job seconds and ordered coverage steps."""

    source: str
    elapsed: int
    job_seconds: int
    shards: tuple[int, ...]

    @property
    def spread(self) -> float:
        """Return the slowest step's percentage over the fastest."""
        return 100 * (max(self.shards) - min(self.shards)) / min(self.shards)


def get(path: str) -> str:
    """Read one API response, keeping raw setup logs off the terminal."""
    return subprocess.check_output(
        [
            launcher(),
            "api",
            "--method",
            "GET",
            "--allow-escape-sequences",
            f"{API}/{path}",
        ],
        timeout=30,
    ).decode("utf-8")


def source(setup: dict[str, Any], created_at: str) -> str:
    """Require positive plan evidence after rollout, even on a green run."""
    steps = [s for s in setup["steps"] if s["name"] == "Plan coverage shards"]
    if metrics.stamp(created_at) < ROLLOUT:
        if steps:
            raise ValueError("pre-rollout run used the experimental planner")
        return "legacy hash"
    if len(steps) != 1 or steps[0]["conclusion"] != "success":
        raise ValueError("missing successful plan step")
    log = get(f"jobs/{int(setup['id'])}/logs")
    plans = [match.group(1) for match in PLAN.finditer(log)]
    if len(plans) != 1 or "All shards use hash" in log:
        raise ValueError("hash fallback or no unique duration plan")
    return plans[0]


def coverage_steps(jobs: list[dict[str, Any]]) -> tuple[int, ...]:
    """Accept exactly one successful, timed step for each of the eight indices."""
    times = {}
    for job in jobs:
        match = SHARD.fullmatch(job["name"])
        if not match:
            continue
        index = int(match[1])
        steps = [step for step in job["steps"] if step["name"] == STEP]
        if index in times or len(steps) != 1 or steps[0]["conclusion"] != "success":
            raise ValueError("duplicate shard or missing successful coverage step")
        step = steps[0]
        delta = metrics.stamp(step["completed_at"]) - metrics.stamp(step["started_at"])
        times[index] = int(delta.total_seconds())
    if len(times) != 8 or min(times.values()) <= 0:
        raise ValueError("need eight positive coverage times")
    return tuple(times[i] for i in range(8))


def measure(run_id: int) -> Sample:
    """Read first-attempt timings, refusing incomplete job pages or unknown time."""
    run = json.loads(get(f"runs/{run_id}"))
    if (
        run["id"] != run_id
        or run["path"] != ".github/workflows/ci.yml"
        or run["event"] != "pull_request"
        or run["conclusion"] != "success"
        or run["run_attempt"] != 1
    ):
        raise ValueError("expected a successful first-attempt ci.yml pull request")
    data = json.loads(get(f"runs/{run_id}/attempts/1/jobs?per_page=100"))
    jobs = data["jobs"]
    if len(jobs) != data["total_count"] or len({j["id"] for j in jobs}) != len(jobs):
        raise ValueError("incomplete or duplicate job page")
    end = metrics.stamp(run["updated_at"])
    elapsed = int((end - metrics.stamp(run["run_started_at"])).total_seconds())
    active = [j for j in jobs if j["conclusion"] != "skipped"]
    total = 0
    for job in active:
        if (job["run_id"], job["run_attempt"]) != (run_id, 1):
            raise ValueError("job belongs to a different run or attempt")
        usage = metrics.job_metrics(job, private=False, end=end)
        if (
            job["conclusion"] != "success"
            or not (job.get("runner_name") or "").startswith("GitHub Actions ")
            or metrics.runner_kind(job)[0] != "linux"
            or not usage["timed_jobs"]
        ):
            raise ValueError("expected timed, successful hosted Linux jobs")
        total += int(usage["wall_seconds"])
    setup = [j for j in active if j["name"] == SETUP]
    if len(setup) != 1 or elapsed <= 0:
        raise ValueError("missing unique matrix setup or invalid run interval")
    return Sample(
        source(setup[0], run["created_at"]), elapsed, total, coverage_steps(active)
    )


def main(argv: list[str]) -> int:
    """Print per-run evidence and summarize only a complete, comparable cohort."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runs", type=int, nargs=10, metavar="RUN_ID")
    args = parser.parse_args(argv)
    if len(set(args.runs)) != 10:
        parser.error("supply ten distinct run IDs")
    samples: list[Sample] = []
    for run_id in args.runs:
        try:
            row = measure(run_id)
            if samples and row.source != samples[0].source:
                raise ValueError("mixed strategies or snapshot identities")
        except (
            KeyError,
            TypeError,
            ValueError,
            OSError,
            subprocess.SubprocessError,
        ) as exc:
            print(f"Cannot measure {run_id}: {exc}", file=sys.stderr)
            return 1
        samples.append(row)
        print(run_id, row.elapsed, row.job_seconds, *row.shards, f"{row.spread:.2f}%")
    print(f"Source: {samples[0].source}")
    print(f"Median PR seconds: {statistics.median(s.elapsed for s in samples)}")
    print(f"Total job-minutes: {sum(s.job_seconds for s in samples) / 60:.2f}")
    print(f"Median spread: {statistics.median(s.spread for s in samples):.2f}%")
    print(f"Below 15%: {sum(s.spread < 15 for s in samples)}/10")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

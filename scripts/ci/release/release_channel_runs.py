# SPDX-License-Identifier: MIT
"""Find release runs that have not finished yet (#1937).

Publishing may wait at an approval gate, which shows as a ``waiting`` run.
While such a run exists for the version under audit, its channels are expected
to lag. A run for another version says nothing: a release nobody ever approves
stays ``waiting`` and would otherwise silence every later audit.
"""

from __future__ import annotations

import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any, NamedTuple

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

# pylint: disable=wrong-import-position
from release_channel_config import Config  # noqa: E402
from release_channel_http import (  # noqa: E402
    GITHUB_API,
    Fetcher,
    fetch_object,
    github_host,
    rows,
)
from release_channel_versions import same_version  # noqa: E402

_UNFINISHED = frozenset(
    {"queued", "in_progress", "waiting", "pending", "requested", "action_required"},
)
_PAGE_SIZE = 100
#: Newest entries read of one listing: GitHub itself ends some at 1,000.
_MAX_PAGES = 10


class InFlight(NamedTuple):
    """Unfinished release runs of one version."""

    running: bool
    npm_run_urls: tuple[str, ...] = ()


def _unfinished(row: dict[str, Any]) -> bool:
    """Return whether a run or job has not completed."""
    return row.get("status") in _UNFINISHED


def _listing(fetcher: Fetcher, url: str, key: str) -> Iterator[dict[str, Any]]:
    """Yield the entries of a paged GitHub listing, newest pages first."""
    for page in range(1, _MAX_PAGES + 1):
        payload = fetch_object(
            fetcher,
            f"{url}?per_page={_PAGE_SIZE}&page={page}",
        )
        yield from rows(payload, key)
        if len(payload[key]) < _PAGE_SIZE:
            return


def in_flight(
    config: Config,
    expected: str,
    fetcher: Fetcher,
    *,
    npm_behind: bool,
) -> InFlight:
    """Look for unfinished runs of the release workflow for ``expected``.

    Args:
        config: The run's configuration.
        expected: Version under audit; a run matches by its tag.
        fetcher: Reader to use.
        npm_behind: Whether an npm package is behind. If so, and an npm job
            prefix is configured, runs whose npm job is unfinished are named.

    Returns:
        Whether a run is unfinished, and the runs held up at their npm job.

    Raises:
        NotFound: When the workflow does not exist.
        Unreachable: When GitHub gives no usable answer.
    """
    if not config.release_workflow:
        return InFlight(running=False)
    actions = f"{GITHUB_API}/repos/{config.repository}/actions"
    workflow_runs = f"{actions}/workflows/{config.release_workflow}/runs"
    runs = [
        run
        for run in _listing(fetcher, workflow_runs, "workflow_runs")
        if _unfinished(run) and same_version(str(run.get("head_branch")), expected)
    ]
    npm_runs: list[str] = []
    if npm_behind and config.npm_job_prefix:
        for run in runs:
            run_id = run.get("id")
            if not isinstance(run_id, int):
                continue
            if any(
                _unfinished(job)
                and str(job.get("name"))
                .strip()
                .lower()
                .startswith(config.npm_job_prefix)
                for job in _listing(fetcher, f"{actions}/runs/{run_id}/jobs", "jobs")
            ):
                npm_runs.append(
                    f"{github_host.url()}/{config.repository}/actions/runs/{run_id}",
                )
    return InFlight(running=bool(runs), npm_run_urls=tuple(npm_runs))

# SPDX-License-Identifier: MIT
"""Resolve notification status and workflow metadata from GitHub Actions."""

from collections.abc import Mapping
from dataclasses import dataclass

_STYLES = {
    "success": ("#2da44e", "✅"),
    "failure": ("#cf222e", "❌"),
    "cancelled": ("#d4a72c", "🚫"),
}


def style(status: str) -> tuple[str, str]:
    """Return the Slack hex color and title emoji for a supported status."""
    if status not in _STYLES:
        raise ValueError(
            f"invalid status '{status}' (expected success, failure, or cancelled)"
        )
    return _STYLES[status]


@dataclass(frozen=True)
class Context:
    """Workflow metadata shared by both webhook formats."""

    repo: str
    run_url: str
    ref: str
    actor: str
    workflow: str
    sha: str


def from_env(env: Mapping[str, str]) -> Context:
    """Build the run link and prefer the short ref when GitHub supplies it."""
    repo = env.get("GITHUB_REPOSITORY")
    run_id = env.get("GITHUB_RUN_ID")
    if not repo or not run_id:
        raise ValueError(
            "GITHUB_REPOSITORY and GITHUB_RUN_ID are required to build the run URL"
        )
    server = env.get("GITHUB_SERVER_URL") or "https://github.com"
    return Context(
        repo=repo,
        run_url=f"{server}/{repo}/actions/runs/{run_id}",
        ref=env.get("GITHUB_REF_NAME") or env.get("GITHUB_REF", ""),
        actor=env.get("GITHUB_ACTOR", ""),
        workflow=env.get("GITHUB_WORKFLOW", ""),
        sha=env.get("GITHUB_SHA", ""),
    )

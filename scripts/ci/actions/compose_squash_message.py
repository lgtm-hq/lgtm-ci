#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Compose the message a squash merge of a pull request will produce (#1797).

``reusable-semantic-pr-title.yml`` lints that message with the repository's own
commitlint configuration, so a title or body that only fails after the merge is
caught on the pull request. This script builds the message from the pull request
and the repository's squash settings, the way GitHub's merge button does.

The settings are ``squash_merge_commit_title`` and ``squash_merge_commit_message``
from ``GET /repos/{owner}/{repo}``, or the inputs that override them. What each
combination composes is in ``lib/squash_message.py`` and documented in
``docs/reusable-workflows.md`` ("Squash commit message check"). GitHub returns the
settings only to a caller with push access; a token that cannot see them gets the
title-only fallback (``mode=title-only``): the pull request title plus `` (#N)``.

Environment:
    GITHUB_TOKEN             token for the API reads (pull-requests: read)
    GITHUB_REPOSITORY        ``owner/name``
    GITHUB_API_URL           API base (default ``https://api.github.com``)
    PR_NUMBER                pull request number
    TITLE_SETTING_INPUT      optional override of ``squash_merge_commit_title``
    MESSAGE_SETTING_INPUT    optional override of ``squash_merge_commit_message``
    MESSAGE_FILE             where the composed message is written
    EFFECTIVE_ENDPOINTS      the egress allow-list the job runs with (optional)
    BASE_ENDPOINTS           the ``github-minimal`` preset (optional)
    PACKAGES_ENDPOINTS       the ``github-packages`` preset (optional)
    GITHUB_OUTPUT            step outputs: ``mode``, ``title-setting``,
                             ``message-setting``, ``reason``

When the allow-list lacks the hosts ``github-packages`` adds to ``github-minimal``
(the image pull would be blocked) nothing is composed: ``mode=skipped`` and a
warning name the fix, so a caller that has not widened its egress is not broken.

Exit codes:
    0 - a message was written, or the check was skipped (read ``mode``)
    1 - the pull request or its commits could not be read, or an input is invalid
"""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

LIB_DIR = str(Path(__file__).resolve().parents[1] / "lib")
if LIB_DIR not in sys.path:  # python3 -I leaves scripts/ci/lib off sys.path
    sys.path.insert(0, LIB_DIR)

# pylint: disable=wrong-import-position
from squash_message import MESSAGE_SETTINGS, TITLE_SETTINGS, compose  # noqa: E402

MAX_COMMIT_PAGES = 3  # GitHub lists at most 250 commits of a pull request

Fetch = Callable[[str], Any]


class ComposeError(Exception):
    """A pull request input could not be read or is invalid."""


def log_line(text: str) -> None:
    """Print one log line that no workflow command can start.

    Args:
        text: Text that may come from the pull request.
    """
    for line in str(text).splitlines() or [""]:
        print(f"    {line}")


def make_fetcher(api_url: str, token: str) -> Fetch:
    """Build a function that reads one API path as JSON.

    Args:
        api_url: API base URL.
        token: Token sent as a bearer credential; empty sends none.

    Returns:
        A function taking a path (``/repos/o/r``) and returning decoded JSON.
    """

    def fetch(path: str) -> Any:
        """Read one API path.

        Args:
            path: Path below the API base, with its query string.

        Returns:
            The decoded JSON document.

        Raises:
            ComposeError: The request failed or the answer is not JSON.
        """
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "lgtm-ci-squash-message",
        }
        if token:
            headers["Authorization"] = f"Bearer {token}"
        request = urllib.request.Request(api_url.rstrip("/") + path, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=30) as response:  # nosec B310
                return json.load(response)
        except (urllib.error.URLError, ValueError, OSError) as exc:
            raise ComposeError(f"GET {path} failed: {exc}") from exc

    return fetch


def resolve_setting(
    name: str,
    override: str,
    api_value: Any,
    allowed: tuple[str, ...],
) -> str:
    """Pick one setting: the override, else the API value, else nothing.

    Args:
        name: Setting name for the error text.
        override: Value from the input; empty means not given.
        api_value: Value from the repository document, or ``None`` when absent.
        allowed: The values GitHub defines.

    Returns:
        The setting, or an empty string when neither source has it.

    Raises:
        ComposeError: A given value is not one GitHub defines.
    """
    value = override.strip() or (api_value if isinstance(api_value, str) else "")
    if value and value not in allowed:
        raise ComposeError(f"{name} {value!r} is not one of {', '.join(allowed)}")
    return value


def list_commits(fetch: Fetch, repo: str, number: str) -> list[dict[str, Any]]:
    """Read the commits of a pull request, page by page.

    Args:
        fetch: The API reader.
        repo: ``owner/name``.
        number: Pull request number.

    Returns:
        The commits in order.
    """
    commits: list[dict[str, Any]] = []
    for page in range(1, MAX_COMMIT_PAGES + 1):
        batch = fetch(f"/repos/{repo}/pulls/{number}/commits?per_page=100&page={page}")
        commits.extend(batch)
        if len(batch) < 100:
            break
    return commits


def write_outputs(path: str, values: dict[str, str]) -> None:
    """Append single-line step outputs.

    Args:
        path: ``GITHUB_OUTPUT`` file; empty writes nothing.
        values: Output names and one-line values.
    """
    if not path:
        return
    with open(path, "a", encoding="utf-8") as handle:
        for key, value in values.items():
            handle.write(f"{key}={' '.join(str(value).split())}\n")


def missing_endpoints(env: dict[str, str]) -> list[str]:
    """List the image hosts the job's egress allow-list lacks.

    The hosts the lintro image pull needs are the ones ``github-packages`` adds to
    ``github-minimal``. Without ``PACKAGES_ENDPOINTS`` nothing is known about them,
    so nothing is reported missing.

    Args:
        env: The environment: ``EFFECTIVE_ENDPOINTS`` (the allow-list given to
            harden-runner), ``BASE_ENDPOINTS`` and ``PACKAGES_ENDPOINTS``.

    Returns:
        The required hosts absent from the allow-list, sorted.
    """
    required = set(env.get("PACKAGES_ENDPOINTS", "").split()) - set(
        env.get("BASE_ENDPOINTS", "").split()
    )
    return sorted(required - set(env.get("EFFECTIVE_ENDPOINTS", "").split()))


def skip_for_egress(env: dict[str, str]) -> dict[str, str]:
    """Warn and name the outputs of a skip when the image hosts are not allowed.

    Args:
        env: The environment (see ``missing_endpoints``).

    Returns:
        The step outputs of the skip, or an empty dict when the check can run.
    """
    missing = missing_endpoints(env)
    if not missing:
        return {}
    hosts = " ".join(missing)
    why = (
        f"the egress allow-list lacks {hosts}, which pulling the lintro "
        "image needs; set egress-preset: github-packages (or add the "
        "hosts) to check the squash message"
    )
    print(f"::warning title=squash message not checked::{why}")
    return {"mode": "skipped", "reason": why}


def read_settings(env: dict[str, str], fetch: Fetch) -> tuple[str, str]:
    """Resolve both squash settings from the inputs and the repository API.

    Args:
        env: The environment: ``TITLE_SETTING_INPUT`` and ``MESSAGE_SETTING_INPUT``.
        fetch: The API reader.

    Returns:
        The title and message settings; either is empty when nothing gave it.

    Raises:
        ComposeError: A given value is not one GitHub defines.
    """
    try:
        repo_doc = fetch(f"/repos/{env['GITHUB_REPOSITORY']}")
    except ComposeError as exc:
        print(f"::warning title=squash settings unreadable::{exc}")
        repo_doc = {}
    title = resolve_setting(
        "squash-merge-commit-title",
        env.get("TITLE_SETTING_INPUT", ""),
        repo_doc.get("squash_merge_commit_title"),
        TITLE_SETTINGS,
    )
    message = resolve_setting(
        "squash-merge-commit-message",
        env.get("MESSAGE_SETTING_INPUT", ""),
        repo_doc.get("squash_merge_commit_message"),
        MESSAGE_SETTINGS,
    )
    return title, message


def run(env: dict[str, str], fetch: Fetch) -> int:
    """Compose the message, write it and report how it was composed.

    Args:
        env: The environment (see the module docstring).
        fetch: The API reader.

    Returns:
        The process exit code.
    """
    repo, number = env["GITHUB_REPOSITORY"], env["PR_NUMBER"]
    gate = skip_for_egress(env)
    if gate:
        write_outputs(env.get("GITHUB_OUTPUT", ""), gate)
        return 0
    pr = fetch(f"/repos/{repo}/pulls/{number}")
    title_setting, message_setting = read_settings(env, fetch)
    outputs = {"title-setting": title_setting, "message-setting": message_setting}
    if title_setting and message_setting:
        by_commit = title_setting == "COMMIT_OR_PR_TITLE"
        by_commit = by_commit or message_setting == "COMMIT_MESSAGES"
        commits = list_commits(fetch, repo, number) if by_commit else []
        message = compose(pr, commits, title_setting, message_setting)
        outputs.update(mode="full", reason=f"{title_setting} + {message_setting}")
        print(f"Composed the squash message from {title_setting} + {message_setting}:")
    else:
        message = compose(pr, [], "PR_TITLE", "BLANK")
        why = (
            "the API did not return the squash merge settings (they need push access) "
            "and no input gave them"
        )
        outputs.update(mode="title-only", reason=why)
        notice = "::notice title=squash message: title only::"
        print(f"{notice}{why}; validating the PR title alone")
    Path(env["MESSAGE_FILE"]).write_text(message, encoding="utf-8")
    log_line(message.rstrip("\n"))
    write_outputs(env.get("GITHUB_OUTPUT", ""), outputs)
    return 0


def main() -> int:
    """Run from the process environment.

    Returns:
        The process exit code.
    """
    env = dict(os.environ)
    for key in ("GITHUB_REPOSITORY", "PR_NUMBER", "MESSAGE_FILE"):
        if not env.get(key):
            print(f"::error::{key} is required")
            return 1
    fetch = make_fetcher(
        env.get("GITHUB_API_URL", "https://api.github.com"), env.get("GITHUB_TOKEN", "")
    )
    try:
        return run(env, fetch)
    except ComposeError as exc:
        print(f"::error title=squash message not composed::{exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())

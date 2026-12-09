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
    EXTRA_MESSAGE_FILE       where the single commit's message is written in the
                             title-only fallback (default: ``MESSAGE_FILE`` with
                             ``.commit`` appended)
    WORKSPACE                the repository checkout (default ``GITHUB_WORKSPACE``,
                             else the current directory)
    EFFECTIVE_ENDPOINTS      the egress allow-list the job runs with (optional)
    BASE_ENDPOINTS           the ``github-minimal`` preset (optional)
    PACKAGES_ENDPOINTS       the ``github-packages`` preset (optional)
    GITHUB_OUTPUT            step outputs: ``mode``, ``title-setting``,
                             ``message-setting``, ``reason``, ``extra-message-file``

The checks run in this order, and the first that applies ends the run with
``mode=skipped``: the repository has no commitlint config (a notice, as lintro does
without one; nothing else is worth saying), then the allow-list lacks the hosts
``github-packages`` adds to ``github-minimal`` (the image pull would be blocked: a
warning names the fix, so a caller that pins ``egress-preset: github-minimal`` keeps
its narrower allow-list and is not broken; ``github-packages`` is the default).

In the title-only fallback a pull request of exactly one commit is also composed as
that commit's message (``extra-message-file``), because ``COMMIT_OR_PR_TITLE`` squashes
it under the commit's title.

Exit codes:
    0 - a message was written, or the check was skipped (read ``mode``)
    1 - the pull request or its commits could not be read, or an input is invalid
"""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

LIB_DIR = str(Path(__file__).resolve().parents[1] / "lib")
if LIB_DIR not in sys.path:  # python3 -I leaves scripts/ci/lib off sys.path
    sys.path.insert(0, LIB_DIR)

# pylint: disable=wrong-import-position
from squash_gate import has_commitlint_config, missing_endpoints  # noqa: E402
from squash_message import (  # noqa: E402
    MESSAGE_SETTINGS,
    TITLE_SETTINGS,
    compose,
    fallback_reason,
    single_commit_message,
)

TITLE_ONLY_NOTICE = "::notice title=squash message: title only::"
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

    Raises:
        ComposeError: The API base is not an ``http`` or ``https`` URL.
    """
    if urllib.parse.urlsplit(api_url).scheme not in ("http", "https"):
        raise ComposeError(f"GITHUB_API_URL {api_url!r} is not an http(s) URL")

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
            # The rule flags any non-literal URL because urlopen also opens file: and
            # ftp: URLs. Here the base was checked to be http(s) in make_fetcher and
            # the path is built from the repository and PR number, so it cannot leave
            # that scheme: a false positive, suppressed for this rule only.
            # nosemgrep: dynamic-urllib-use-detected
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


def skip_without_config(env: dict[str, str]) -> dict[str, str]:
    """Say so and name the outputs of a skip when the repository has no config.

    Without a commitlint config lintro skips its commitlint check too, so this is
    a notice and nothing else: no egress warning, no API read.

    Args:
        env: The environment: ``WORKSPACE`` or ``GITHUB_WORKSPACE``.

    Returns:
        The step outputs of the skip, or an empty dict when a config exists.
    """
    workspace = env.get("WORKSPACE") or env.get("GITHUB_WORKSPACE") or "."
    if has_commitlint_config(Path(workspace)):
        return {}
    why = "no commitlint config in the repository"
    print(f"::notice title=squash message not checked::{why}; skipping, as lintro does")
    return {"mode": "skipped", "reason": why}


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
        "image needs; use egress-preset: github-packages (the default of "
        "this workflow) or add the hosts with allowed-endpoints-mode: "
        "append to check the squash message"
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


def fallback_commit_message(
    env: dict[str, str], fetch: Fetch, pr: dict[str, Any], message_setting: str
) -> str:
    """Compose the one commit's message for the title-only fallback.

    Args:
        env: The environment: ``GITHUB_REPOSITORY`` and ``PR_NUMBER``.
        fetch: The API reader.
        pr: The pull request document.
        message_setting: The resolved message setting; empty when unknown.

    Returns:
        The message, or an empty string for any other number of commits or when the
        commit list cannot be read (the PR title is still checked).
    """
    try:
        commits = list_commits(fetch, env["GITHUB_REPOSITORY"], env["PR_NUMBER"])
    except ComposeError as exc:
        why = f"{exc}; checking the PR title only"
        print(f"::warning title=squash commits unreadable::{why}")
        return ""
    message: str = single_commit_message(pr, commits, message_setting)
    return message


def write_extra(env: dict[str, str], message: str, extra: str) -> str:
    """Write the single commit's message when it differs from the main one.

    Args:
        env: The environment: ``EXTRA_MESSAGE_FILE`` and ``MESSAGE_FILE``.
        message: The main message, already written.
        extra: The single commit's message, empty when there is none.

    Returns:
        The file written, or an empty string when there is nothing to add.
    """
    if not extra or extra == message:
        return ""
    path = env.get("EXTRA_MESSAGE_FILE") or f"{env['MESSAGE_FILE']}.commit"
    Path(path).write_text(extra, encoding="utf-8")
    print(
        "A one-commit squash can use the commit's title, so its message is "
        "validated too (COMMIT_OR_PR_TITLE):"
    )
    log_line(extra.rstrip("\n"))
    return path


def run(env: dict[str, str], fetch: Fetch) -> int:
    """Compose the message, write it and report how it was composed.

    Args:
        env: The environment (see the module docstring).
        fetch: The API reader.

    Returns:
        The process exit code.
    """
    repo, number = env["GITHUB_REPOSITORY"], env["PR_NUMBER"]
    gate = skip_without_config(env) or skip_for_egress(env)
    if gate:
        write_outputs(env.get("GITHUB_OUTPUT", ""), gate)
        return 0
    pr = fetch(f"/repos/{repo}/pulls/{number}")
    title_setting, message_setting = read_settings(env, fetch)
    outputs = {"title-setting": title_setting, "message-setting": message_setting}
    extra = ""
    if title_setting and message_setting:
        by_commit = title_setting == "COMMIT_OR_PR_TITLE"
        by_commit = by_commit or message_setting == "COMMIT_MESSAGES"
        commits = list_commits(fetch, repo, number) if by_commit else []
        message = compose(pr, commits, title_setting, message_setting)
        outputs.update(mode="full", reason=f"{title_setting} + {message_setting}")
        print(f"Composed the squash message from {title_setting} + {message_setting}:")
    else:
        message = compose(pr, [], "PR_TITLE", "BLANK")
        why = fallback_reason(title_setting, message_setting)
        outputs.update(mode="title-only", reason=why)
        print(f"{TITLE_ONLY_NOTICE}{why}; validating the PR title alone")
        if title_setting != "PR_TITLE":
            extra = fallback_commit_message(env, fetch, pr, message_setting)
    Path(env["MESSAGE_FILE"]).write_text(message, encoding="utf-8")
    log_line(message.rstrip("\n"))
    outputs["extra-message-file"] = write_extra(env, message, extra)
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
    try:
        fetch = make_fetcher(
            env.get("GITHUB_API_URL", "https://api.github.com"),
            env.get("GITHUB_TOKEN", ""),
        )
        return run(env, fetch)
    except ComposeError as exc:
        print(f"::error title=squash message not composed::{exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())

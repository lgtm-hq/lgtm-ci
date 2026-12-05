#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Surface a private audit warning without authenticating its claimed agent state.

Called from a trusted workflow_run companion. Only GitHub API metadata and
annotations are read. The existing marker-owned publisher performs writes.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "lib"))
# Standalone renderer imports the shared sanitizer from pinned tooling.
import comment_sanitize  # noqa: E402  # pylint: disable=wrong-import-position

ANNOTATION_TITLE = "private repository egress audit"
MARKER = "<!-- lgtm-ci:private-egress-audit -->"
PUBLISHER = Path(__file__).with_name("post-pr-comment.sh")


def api(endpoint: str, *, paged: bool = False) -> Any:
    """Read JSON from GitHub with fixed argument boundaries.

    Args:
        endpoint: Validated repository API path.
        paged: Return every page as an outer list.

    Returns:
        The parsed API response.

    Raises:
        RuntimeError: When the API cannot be read or returns invalid JSON.
    """
    arguments = ["gh", "api", endpoint]
    if paged:
        arguments.extend(["--paginate", "--slurp"])
    result = subprocess.run(
        arguments,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    if result.returncode:
        raise RuntimeError("GitHub metadata could not be read; no notice was posted")
    try:
        return json.loads(result.stdout)
    except ValueError as error:
        raise RuntimeError(
            "GitHub returned invalid JSON; no notice was posted",
        ) from error


def positive_id(value: Any) -> int:
    """Validate an identifier before using it in an API path.

    Args:
        value: An API or event identifier.

    Returns:
        The positive integer identifier.

    Raises:
        ValueError: When the identifier is not a positive integer.
    """
    if not isinstance(value, int) or isinstance(value, bool) or value < 1:
        raise ValueError("GitHub identifier must be a positive integer")
    return value


def has_fallback(repo: str, run_id: int, attempt: int) -> bool:
    """Look for a workflow-reported audit warning on the completed attempt only.

    Any workflow step can emit this warning; it is not authenticated evidence
    that the guard or StepSecurity produced it. The notice states this limit.

    Args:
        repo: Validated destination repository.
        run_id: Workflow run identifier.
        attempt: Completed run attempt.

    Returns:
        Whether any job carries the audit-warning annotation.
    """
    pages = api(
        f"repos/{repo}/actions/runs/{run_id}/attempts/{attempt}/jobs?per_page=100",
        paged=True,
    )
    for page in pages:
        for job in page["jobs"]:
            # Actions job IDs and Checks IDs are different API identifiers.
            # Take only the numeric ID, never a request URL, from this record.
            check_url = job["check_run_url"]
            api_url = os.environ.get("GITHUB_API_URL", "https://api.github.com").rstrip("/")
            match = re.fullmatch(
                re.escape(f"{api_url}/repos/{repo}/check-runs/") + r"([1-9][0-9]*)",
                check_url,
            )
            if not match:
                raise ValueError("Job check does not belong to the destination")
            check_id = int(match[1])
            for annotation_page in api(
                f"repos/{repo}/check-runs/{check_id}/annotations?per_page=100",
                paged=True,
            ):
                if any(
                    a.get("title") == ANNOTATION_TITLE
                    for a in annotation_page
                    if a.get("annotation_level") == "warning"
                ):
                    return True
    return False


def current_pr(repo: str, number: int, head: str) -> bool:
    """Check the live destination and head immediately before a comment write.

    Args:
        repo: Validated destination repository.
        number: Pull request number.
        head: Completed workflow head SHA.

    Returns:
        Whether the PR is still open, private, and at that head.
    """
    pr = api(f"repos/{repo}/pulls/{positive_id(number)}")
    base = pr["base"]["repo"]
    return (
        pr["state"] == "open"
        and base["full_name"] == repo
        and base["private"] is True
        and pr["head"]["sha"] == head
    )


def candidates(repo: str, event: dict[str, Any]) -> tuple[list[int], str, int, int]:
    """Resolve eligible PRs from fresh API data, never from PR-controlled files.

    Args:
        repo: Destination repository from the workflow environment.
        event: Trusted workflow_run event payload.

    Returns:
        PR numbers, the observed head, originating run identifier and attempt.

    Raises:
        ValueError: When repository or workflow identity is malformed.
    """
    repo_pattern = r"[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9_.-]+"
    if not re.fullmatch(repo_pattern, repo) or repo.split("/")[-1] in {".", ".."}:
        raise ValueError("Invalid repository identity")
    if event["repository"]["full_name"] != repo:
        raise ValueError("Event repository does not match the destination")
    if event["repository"]["private"] is not True:
        return [], "", 0, 0
    run_id = positive_id(event["workflow_run"]["id"])
    attempt = positive_id(event["workflow_run"]["run_attempt"])
    run = api(f"repos/{repo}/actions/runs/{run_id}/attempts/{attempt}")
    if run["id"] != run_id or run["repository"]["full_name"] != repo:
        raise ValueError("Workflow run does not belong to the destination")
    if positive_id(run["run_attempt"]) != attempt:
        raise ValueError("Workflow run attempt does not match the event")
    head = run["head_sha"]
    if not re.fullmatch(r"[a-f0-9]{40}", head):
        raise ValueError("Invalid workflow head")
    if run["status"] != "completed" or run["repository"]["private"] is not True:
        return [], head, run_id, attempt
    self_ref = os.environ.get("GITHUB_WORKFLOW_REF", "")
    prefix = f"{repo}/"
    if not self_ref.startswith(prefix) or "@" not in self_ref:
        raise ValueError("Cannot identify the trusted notice workflow")
    if run["path"] == self_ref[len(prefix) :].split("@", maxsplit=1)[0]:
        return [], head, run_id, attempt
    if not has_fallback(repo, run_id, attempt):
        return [], head, run_id, attempt
    numbers = {
        positive_id(pr["number"])
        for page in api(f"repos/{repo}/commits/{head}/pulls?per_page=100", paged=True)
        for pr in page
    }
    return (
        [n for n in sorted(numbers) if current_pr(repo, n, head)],
        head,
        run_id,
        attempt,
    )


def body(repo: str, head: str, run_id: int, attempt: int) -> str:
    """Build a static notice with validated run and commit references.

    Args:
        repo: Validated destination repository.
        head: Validated head SHA.
        run_id: Completed run identifier.
        attempt: Completed run attempt.

    Returns:
        A PR comment describing the observed limitation and opt-out.

    Raises:
        ValueError: When the configured GitHub server URL is unsafe.
    """
    server = os.environ.get("GITHUB_SERVER_URL", "https://github.com").rstrip("/")
    parsed = urlsplit(server)
    if (
        parsed.scheme != "https"
        or not parsed.netloc
        or parsed.username
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("Invalid GitHub server URL")
    if any(c.isspace() or c in "<>()[ ]" for c in server):
        raise ValueError("Invalid GitHub server URL characters")
    run_id = positive_id(run_id)
    attempt = positive_id(attempt)
    run_url = f"{server}/{repo}/actions/runs/{run_id}/attempts/{attempt}"
    run_link = comment_sanitize.labelled_link(run_url, "workflow run")
    head = comment_sanitize.cell_code(head)
    return (
        "## Network enforcement notice\n\n"
        "The completed workflow emitted a `private repository egress audit` "
        "warning. This can indicate a StepSecurity subscription limitation "
        "when a private repository requests **block** mode.\n\n"
        "**If the reported fallback occurred, outbound connections were "
        "logged, not blocked.**\n\n"
        "This notice reports an **unverified workflow annotation**. Any workflow "
        "step can emit it; this companion cannot independently confirm its "
        "source, the subscription state, or whether audit logging remained "
        "healthy. Check the linked run and StepSecurity output to confirm.\n\n"
        f"Observed on commit `{head}`: {run_link}.\n\n"
        "To suppress future PR notices, set `post-comment: false` on the "
        "private-egress-notice companion. "
        "This changes notification only."
    )


def publish(repo: str, number: int, head: str, text: str) -> None:
    """Use the existing publisher to update only its own marker-owned comment.

    Args:
        repo: Validated destination repository.
        number: Verified PR number.
        head: Observed workflow head, checked again before the write.
        text: Static notice body.

    Raises:
        RuntimeError: When the existing comment publisher fails.
    """
    if not current_pr(repo, number, head):
        return
    env = os.environ.copy()
    env.update(
        STEP="post",
        PR_NUMBER=str(number),
        MARKER=MARKER,
        MODE="upsert",
        BODY_FROM_INPUT=text,
        BODY_FILE_GIVEN="false",
        HISTORY="false",
        DELETE_ON_EMPTY="false",
        EVENT_NAME="workflow_run",
        FILE_PROVIDED="false",
        BODY_SNAPSHOT_STATE="",
    )
    result = subprocess.run(["bash", str(PUBLISHER)], env=env, timeout=120, check=False)
    if result.returncode:
        raise RuntimeError("The marker-owned PR notice could not be posted")


def main() -> int:
    """Process the completed private run and post an annotation-based advisory.

    Returns:
        Zero after processing, or one for malformed metadata.
    """
    try:
        if os.environ.get("GITHUB_EVENT_NAME") != "workflow_run":
            raise ValueError("Only trusted workflow_run events are supported")
        repo = os.environ["GITHUB_REPOSITORY"]
        event = json.loads(
            Path(os.environ["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8"),
        )
        numbers, head, run_id, attempt = candidates(repo, event)
        if not numbers:
            print("No current private PR has a matching workflow audit warning.")
            return 0
        text = body(repo, head, run_id, attempt)
        for number in numbers:
            publish(repo, number, head, text)
        return 0
    except (
        KeyError,
        ValueError,
        RuntimeError,
        OSError,
        TypeError,
        AttributeError,
        subprocess.SubprocessError,
    ) as error:
        print(f"::error::Private egress notice failed: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

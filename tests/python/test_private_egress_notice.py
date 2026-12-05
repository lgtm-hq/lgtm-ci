# SPDX-License-Identifier: MIT
"""Private egress notices use API evidence, current PR heads and owned comments."""

from __future__ import annotations

import json
import subprocess
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from assertpy import assert_that

REPO = "owner/project"
HEAD = "a" * 40


@pytest.fixture(name="notice")
def notice_module(
    load_script: Callable[[str], ModuleType],
    monkeypatch: pytest.MonkeyPatch,
) -> ModuleType:
    """Load the handler with a trusted companion identity and inert credentials."""
    monkeypatch.setenv(
        "GITHUB_WORKFLOW_REF",
        f"{REPO}/.github/workflows/egress-notice.yml@refs/heads/main",
    )
    monkeypatch.setenv("GH_TOKEN", "not-a-live-token")
    monkeypatch.setenv("GITHUB_SERVER_URL", "https://github.com")
    monkeypatch.setenv("GITHUB_API_URL", "https://api.github.com")
    return load_script("scripts/ci/actions/private_egress_notice.py")


@pytest.fixture(name="metadata")
def notice_metadata(
    notice: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
) -> dict[str, Any]:
    """Provide independent API records and record every read without network I/O."""
    state: dict[str, Any] = {
        "event": {
            "repository": {"full_name": REPO, "private": True},
            "workflow_run": {"id": 42, "run_attempt": 2},
        },
        "run": {
            "id": 42,
            "repository": {"full_name": REPO, "private": True},
            "head_sha": HEAD,
            "status": "completed",
            "run_attempt": 2,
            "path": ".github/workflows/ci.yml",
        },
        "pr": {
            "state": "open",
            "base": {"repo": {"full_name": REPO, "private": True}},
            "head": {"sha": HEAD},
        },
        "annotations": [
            {"title": "private repository egress audit", "annotation_level": "warning"}
        ],
        "job": {
            "id": 7,
            "check_run_url": f"https://api.github.com/repos/{REPO}/check-runs/91",
        },
        "calls": [],
    }

    def read(endpoint: str, *, paged: bool = False) -> Any:
        """Return API-shaped responses, rejecting any unexpected request."""
        state["calls"].append((endpoint, paged))
        if endpoint == f"repos/{REPO}/actions/runs/42":
            return state.get("latest_run", state["run"])
        if endpoint == f"repos/{REPO}/actions/runs/42/attempts/2":
            return state["run"]
        if endpoint == f"repos/{REPO}/actions/runs/42/attempts/2/jobs?per_page=100":
            return [{"jobs": [state["job"]]}]
        if endpoint == f"repos/{REPO}/check-runs/91/annotations?per_page=100":
            return [state["annotations"]]
        if endpoint == f"repos/{REPO}/commits/{HEAD}/pulls?per_page=100":
            return [[{"number": 5}]]
        if endpoint == f"repos/{REPO}/pulls/5":
            return state["pr"]
        raise AssertionError(f"Unexpected API read: {endpoint}")

    monkeypatch.setattr(notice, "api", read)
    return state


def test_current_private_head_receives_a_notice_candidate(
    notice: ModuleType, metadata: dict[str, Any]
) -> None:
    """Only the completed attempt's matching warning produces a PR candidate."""
    assert_that(notice.candidates(REPO, metadata["event"])).is_equal_to(
        ([5], HEAD, 42, 2),
    )
    assert_that(metadata["calls"]).contains(
        (f"repos/{REPO}/actions/runs/42/attempts/2/jobs?per_page=100", True)
    )
    assert_that(metadata["calls"]).contains(
        (f"repos/{REPO}/check-runs/91/annotations?per_page=100", True)
    )


def test_rerun_cannot_replace_the_completed_event_attempt(
    notice: ModuleType, metadata: dict[str, Any]
) -> None:
    """A newer in-progress attempt cannot hide the completed attempt's warning."""
    metadata["latest_run"] = dict(metadata["run"], run_attempt=3, status="in_progress")
    assert_that(notice.candidates(REPO, metadata["event"])).is_equal_to(
        ([5], HEAD, 42, 2),
    )
    assert_that(metadata["calls"]).does_not_contain(
        (f"repos/{REPO}/actions/runs/42", False),
    )


@pytest.mark.parametrize("attempt", [0, -1, True, "2", None])
def test_invalid_event_attempt_is_rejected_before_api_reads(
    notice: ModuleType, metadata: dict[str, Any], attempt: Any
) -> None:
    """Malformed attempts cannot select a different run's evidence."""
    metadata["event"]["workflow_run"]["run_attempt"] = attempt
    with pytest.raises(ValueError, match="positive integer"):
        notice.candidates(REPO, metadata["event"])
    assert_that(metadata["calls"]).is_empty()


def test_api_attempt_must_match_the_event(
    notice: ModuleType,
    metadata: dict[str, Any],
) -> None:
    """Mismatched API metadata cannot authorize a notice for another attempt."""
    metadata["run"]["run_attempt"] = 3
    with pytest.raises(ValueError, match="attempt does not match"):
        notice.candidates(REPO, metadata["event"])
    assert_that(metadata["calls"]).is_length(1)


@pytest.mark.parametrize(
    "check_url",
    [
        "https://untrusted.test/repos/owner/project/check-runs/91",
        "https://api.github.com/repos/other/project/check-runs/91",
        "https://api.github.com/repos/owner/project/check-runs/91?extra=1",
        "https://api.github.com/repos/owner/project/check-runs/0",
    ],
)
def test_job_check_must_belong_to_destination(
    notice: ModuleType,
    metadata: dict[str, Any],
    check_url: str,
) -> None:
    """An API link cannot redirect annotation reads to another check or host."""
    metadata["job"]["check_run_url"] = check_url
    with pytest.raises(ValueError, match="Job check"):
        notice.candidates(REPO, metadata["event"])


@pytest.mark.parametrize("visibility", [False, None, "true"])
def test_nonprivate_events_do_not_read_or_post(
    notice: ModuleType,
    metadata: dict[str, Any],
    visibility: Any,
) -> None:
    """A string or missing private flag cannot authorize private-repository behavior."""
    metadata["event"]["repository"]["private"] = visibility
    assert_that(notice.candidates(REPO, metadata["event"])[0]).is_empty()
    assert_that(metadata["calls"]).is_empty()


@pytest.mark.parametrize("kind", ["head", "closed", "destination", "visibility"])
def test_stale_or_wrong_destination_prs_are_ignored(
    notice: ModuleType,
    metadata: dict[str, Any],
    kind: str,
) -> None:
    """An old run cannot comment on a new head, closed PR or another destination."""
    if kind == "head":
        metadata["pr"]["head"]["sha"] = "b" * 40
    elif kind == "closed":
        metadata["pr"]["state"] = "closed"
    elif kind == "destination":
        metadata["pr"]["base"]["repo"]["full_name"] = "other/project"
    else:
        metadata["pr"]["base"]["repo"]["private"] = False
    assert_that(notice.candidates(REPO, metadata["event"])[0]).is_empty()


@pytest.mark.parametrize(
    "title,level",
    [("unrelated warning", "warning"), ("private repository egress audit", "failure")],
)
def test_other_annotations_cannot_trigger_the_notice(
    notice: ModuleType,
    metadata: dict[str, Any],
    title: str,
    level: str,
) -> None:
    """A warning must identify the known guard result, not a generic failure."""
    metadata["annotations"] = [{"title": title, "annotation_level": level}]
    assert_that(notice.candidates(REPO, metadata["event"])[0]).is_empty()
    assert_that(any("/pulls" in call[0] for call in metadata["calls"])).is_false()


def test_forged_warning_is_reported_as_unverified_workflow_evidence(
    notice: ModuleType,
    metadata: dict[str, Any],
) -> None:
    """An exact-title warning cannot become an authenticated agent-state claim."""
    metadata["annotations"] = [
        {
            "title": "private repository egress audit",
            "annotation_level": "warning",
            "message": "anything from a PR-controlled step",
        },
    ]
    numbers, head, run_id, attempt = notice.candidates(REPO, metadata["event"])
    assert_that(numbers).is_equal_to([5])
    text = notice.body(REPO, head, run_id, attempt)
    assert_that(text).contains(
        "unverified workflow annotation",
        "Any workflow step can emit it",
        "cannot independently confirm",
        "If the reported fallback occurred",
        "/actions/runs/42/attempts/2",
    )
    assert_that(text).does_not_contain(
        "StepSecurity reported that",
        "The agent ran in **audit mode**",
    )


def test_notice_workflow_cannot_trigger_itself(
    notice: ModuleType, metadata: dict[str, Any]
) -> None:
    """The companion's own fallback warning never creates a notification loop."""
    metadata["run"]["path"] = ".github/workflows/egress-notice.yml"
    assert_that(notice.candidates(REPO, metadata["event"])[0]).is_empty()
    assert_that(metadata["calls"]).is_length(1)


@pytest.mark.parametrize(
    "repo",
    ["../project", "owner/..", "owner/a/b", "owner/project?x=1"],
)
def test_invalid_destination_is_rejected_before_api_reads(
    notice: ModuleType,
    metadata: dict[str, Any],
    repo: str,
) -> None:
    """Repository validation keeps untrusted strings out of API paths."""
    with pytest.raises(ValueError, match="Invalid repository"):
        notice.candidates(repo, metadata["event"])
    assert_that(metadata["calls"]).is_empty()


@pytest.mark.parametrize("identifier", [0, -1, True, "42"])
def test_invalid_identifiers_are_rejected(notice: ModuleType, identifier: Any) -> None:
    """Only positive JSON integers can become run, job or PR identifiers."""
    with pytest.raises(ValueError, match="positive integer"):
        notice.positive_id(identifier)


def test_publish_rechecks_head_and_uses_existing_owned_comment_publisher(
    notice: ModuleType,
    metadata: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The write is delegated to the established ownership/deduplication contract."""
    calls: list[Any] = []

    def run(arguments: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        """Record fixed argv and the small set of explicit publisher inputs."""
        env = kwargs["env"]
        fields = ["MODE", "MARKER", "PR_NUMBER", "BODY_FROM_INPUT"]
        calls.append((arguments, {k: env[k] for k in fields}))
        return subprocess.CompletedProcess(args=arguments, returncode=0)

    monkeypatch.setattr(notice.subprocess, "run", run)
    text = notice.body(REPO, HEAD, 42, 2)
    notice.publish(REPO, 5, HEAD, text)
    assert_that(metadata["calls"][-1][0]).is_equal_to(f"repos/{REPO}/pulls/5")
    assert_that(calls[0][0]).is_equal_to(["bash", str(notice.PUBLISHER)])
    assert_that(calls[0][1]).contains_entry(
        MODE="upsert",
        PR_NUMBER="5",
        MARKER=notice.MARKER,
    )
    assert_that(text).contains("post-comment: false", "logged, not blocked", HEAD)
    assert_that(text).contains(f"https://github.com/{REPO}/actions/runs/42/attempts/2")


def test_publish_skips_a_head_that_moved_after_collection(
    notice: ModuleType,
    metadata: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A final metadata check prevents a stale candidate from writing."""
    metadata["pr"]["head"]["sha"] = "b" * 40

    def unexpected(*_args: Any, **_kwargs: Any) -> None:
        """Reject every attempted write."""
        raise AssertionError("Unexpected publisher invocation")

    monkeypatch.setattr(notice.subprocess, "run", unexpected)
    notice.publish(REPO, 5, HEAD, "notice")


@pytest.mark.parametrize(
    "server",
    ["http://example.test", "https://user@example.test", "https://example.test/#x"],
)
def test_notice_links_require_a_safe_github_server(
    notice: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    server: str,
) -> None:
    """Invalid configured URLs cannot inject links or markup into the comment."""
    monkeypatch.setenv("GITHUB_SERVER_URL", server)
    with pytest.raises(ValueError, match="Invalid GitHub server"):
        notice.body(REPO, HEAD, 42, 2)


def test_api_keeps_pagination_in_fixed_arguments(
    notice: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The API reader parses every page without shell expansion or code execution."""
    calls: list[list[str]] = []

    def run(arguments: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        """Return a JSON page without invoking GitHub."""
        calls.append(arguments)
        return subprocess.CompletedProcess(
            args=arguments,
            returncode=0,
            stdout=json.dumps([[]]),
        )

    monkeypatch.setattr(notice.subprocess, "run", run)
    assert_that(notice.api("repos/owner/project/issues", paged=True)).is_equal_to([[]])
    assert_that(calls[0]).is_equal_to(
        ["gh", "api", "repos/owner/project/issues", "--paginate", "--slurp"]
    )


def test_notice_body_cannot_emit_raw_metadata_markup(notice: ModuleType) -> None:
    """The renderer escapes metadata even if called outside candidate validation."""
    text = notice.body(REPO, "<script>alert(1)</script>", 42, 2)
    assert_that(text).does_not_contain("<script>", "</script>")


@pytest.mark.parametrize("failure", ["http", "json"])
def test_api_errors_do_not_become_notice_evidence(
    notice: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    failure: str,
) -> None:
    """An unavailable or malformed API response cannot authorize a comment."""

    def run(arguments: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        """Return an HTTP failure or malformed response without network I/O."""
        return subprocess.CompletedProcess(
            args=arguments,
            returncode=1 if failure == "http" else 0,
            stdout="not JSON",
        )

    monkeypatch.setattr(notice.subprocess, "run", run)
    with pytest.raises(RuntimeError, match="no notice was posted"):
        notice.api("repos/owner/project/actions/runs/42")


@pytest.mark.parametrize("event_name", ["workflow_run", "pull_request"])
def test_main_only_posts_for_trusted_completed_run_events(
    notice: ModuleType,
    metadata: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    event_name: str,
) -> None:
    """The executable entry point rejects PR execution and publishes valid evidence."""
    path = tmp_path / "event.json"
    path.write_text(json.dumps(metadata["event"]), encoding="utf-8")
    monkeypatch.setenv("GITHUB_EVENT_NAME", event_name)
    monkeypatch.setenv("GITHUB_REPOSITORY", REPO)
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(path))
    writes: list[tuple[Any, ...]] = []

    def publish(*args: Any) -> None:
        """Record a publication without calling GitHub."""
        writes.append(args)

    monkeypatch.setattr(notice, "publish", publish)
    assert_that(notice.main()).is_equal_to(0 if event_name == "workflow_run" else 1)
    assert_that(writes).is_length(1 if event_name == "workflow_run" else 0)


def test_main_no_notice_without_fallback(
    notice: ModuleType,
    metadata: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """An ordinary completed run exits cleanly without a comment."""
    path = tmp_path / "event.json"
    path.write_text(json.dumps(metadata["event"]), encoding="utf-8")
    metadata["annotations"] = []
    monkeypatch.setenv("GITHUB_EVENT_NAME", "workflow_run")
    monkeypatch.setenv("GITHUB_REPOSITORY", REPO)
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(path))
    assert_that(notice.main()).is_equal_to(0)


@pytest.mark.usefixtures("metadata")
def test_publisher_failure_is_reported(
    notice: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A failed comment write must be visible to the companion's operator."""

    def run(arguments: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        """Return a failed publisher without calling GitHub."""
        return subprocess.CompletedProcess(args=arguments, returncode=1)

    monkeypatch.setattr(notice.subprocess, "run", run)
    with pytest.raises(RuntimeError, match="could not be posted"):
        notice.publish(REPO, 5, HEAD, "notice")

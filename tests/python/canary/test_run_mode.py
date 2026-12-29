# SPDX-License-Identifier: MIT
"""When the external consumer canary has work to do (#1339)."""

from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from assertpy import assert_that

REPO = "example/repo"
HEAD = "a" * 40
PULL = f"repos/{REPO}/pulls/42"
FORCE = "needs-external-canary"
RUNS = (
    f"repos/{REPO}/actions/workflows/external-consumer-canary.yml/runs"
    f"?head_sha={HEAD}&event=pull_request&status=success&per_page=100"
)
ANNOTATIONS = f"repos/{REPO}/check-runs/555/annotations?per_page=50&page=1"
JOBS = f"repos/{REPO}/actions/runs/77/jobs?filter=latest"
ADDED = "2026-01-01T10:00:00Z"
BEFORE, AFTER = "2026-01-01T09:59:59Z", "2026-01-01T10:20:00Z"


@pytest.fixture(name="mode", scope="module")
def fixture_mode(load_script: Callable[[str], ModuleType]) -> ModuleType:
    """Load the decision script."""
    return load_script("scripts/ci/canary/run_mode.py")


def env(**changes: str) -> dict[str, str]:
    """Environment of a push to a pull request without labels."""
    return {
        "GITHUB_REPOSITORY": REPO,
        "GITHUB_RUN_ID": "900",
        "EVENT_NAME": "pull_request",
        "EVENT_ACTION": "synchronize",
        "EVENT_LABEL": "",
        "HEAD_SHA": HEAD,
        "PR_NUMBER": "42",
        "PR_LABELS": "",
        "VERSION_PR": "false",
    } | changes


def files(*names: str) -> list[dict[str, str]]:
    """One page of a pull request's changed files."""
    return [{"filename": name} for name in names]


def replies(**changes: Any) -> dict[str, Any]:
    """API replies for an open documentation pull request."""
    found = {PULL: {"state": "open"}, f"{PULL}/files?per_page=100&page=1": files("a")}
    return found | changes


def waited() -> dict[str, Any]:
    """Replies where a canary passed in full while the label run was waiting."""
    return replies() | {
        f"repos/{REPO}/actions/runs/900": {"id": 900, "created_at": ADDED},
        RUNS: {"workflow_runs": [{"id": 77, "updated_at": AFTER}]},
        JOBS: {
            "jobs": [
                {"name": "Decide canary run", "conclusion": "success"},
                {
                    "name": "🐤 External Consumer Canary",
                    "conclusion": "success",
                    "completed_at": AFTER,
                    "check_run_url": "https://x/check-runs/555",
                },
            ]
        },
        ANNOTATIONS: [
            {
                "title": "external canary verdict",
                "annotation_level": "notice",
                "message": f"pass {HEAD}",
            }
        ],
    }


def test_dispatch_runs_in_full_without_api_calls(mode: ModuleType) -> None:
    """A manual run has no pull request to read."""
    found = mode.decide({}.__getitem__, env(EVENT_NAME="workflow_dispatch"))

    assert_that(found[0]).is_equal_to("full")


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        (".github/workflows/reusable-test-python.yml", "full"),
        (".github/actions/run-pytest/action.yml", "full"),
        ("scripts/ci/actions/run-pytest.sh", "full"),
        ("schemas/renovate.json", "full"),
        ("examples/ci-python.yml", "full"),
        ("docs/workflow-contract.md", "skip"),
        ("scripts/other.sh", "skip"),
        ("tests/scripts/ci/x.bats", "skip"),
    ],
)
def test_changed_files_decide(mode: ModuleType, path: str, expected: str) -> None:
    """A relevant file counts on any page of the listing."""
    pages = {
        f"{PULL}/files?per_page=100&page=1": files(*["README.md"] * 100),
        f"{PULL}/files?per_page=100&page=2": files("docs/a.md", path),
    }

    found = mode.decide((replies() | pages).__getitem__, env())

    assert_that(found[0]).is_equal_to(expected)


def test_more_files_than_github_lists_run_in_full(mode: ModuleType) -> None:
    """A cut listing cannot prove that no relevant file changed."""

    def api(path: str) -> Any:
        return {"state": "open"} if path == PULL else files(*["README.md"] * 100)

    assert_that(mode.decide(api, env())[0]).is_equal_to("full")


@pytest.mark.parametrize(
    "changes",
    [
        {"VERSION_PR": "true", "EVENT_ACTION": "opened"},
        {"VERSION_PR": "true", "EVENT_ACTION": "synchronize"},
        {"PR_LABELS": f"docs, {FORCE}"},
        {"PR_LABELS": f"{FORCE},canary-informational", "EVENT_ACTION": "reopened"},
        {
            "PR_LABELS": f"{FORCE},canary-informational",
            "EVENT_ACTION": "labeled",
            "EVENT_LABEL": "canary-informational",
        },
    ],
)
def test_version_and_labelled_pull_requests_run_in_full(
    mode: ModuleType, changes: dict[str, str]
) -> None:
    """Neither needs a relevant file, and neither looks for an earlier pass."""
    found = mode.decide({PULL: {"state": "open"}}.__getitem__, env(**changes))

    assert_that(found[0]).is_equal_to("full")


def test_informational_label_alone_does_not_force(mode: ModuleType) -> None:
    """It changes how failures are reported, not what is tested."""
    label = "canary-informational"
    changes = {"EVENT_ACTION": "labeled", "EVENT_LABEL": label, "PR_LABELS": label}

    found = mode.decide(replies().__getitem__, env(**changes))

    assert_that(found[0]).is_equal_to("skip")


def test_closed_pull_request_has_nothing_to_do(mode: ModuleType) -> None:
    """Merged and closed pull requests report the same state."""
    api = {PULL: {"state": "closed"}}.__getitem__

    assert_that(mode.decide(api, env(PR_LABELS=FORCE))[0]).is_equal_to("skip")


FORCED = {"EVENT_ACTION": "labeled", "EVENT_LABEL": FORCE, "PR_LABELS": FORCE}


def test_force_label_reuses_a_pass_it_waited_for(mode: ModuleType) -> None:
    """The run already in progress did the work the label asks for."""
    found = mode.decide(waited().__getitem__, env(**FORCED))

    assert_that(found[0]).is_equal_to("skip")
    assert_that(found[1]).contains("run 77")


@pytest.mark.parametrize(
    ("key", "change"),
    [
        (RUNS, {"workflow_runs": []}),
        (RUNS, {"workflow_runs": [{"id": 77, "updated_at": BEFORE}]}),
        (RUNS, {"workflow_runs": [{"id": 900, "updated_at": AFTER}]}),
        (JOBS, {"jobs": []}),
        (
            JOBS,
            {
                "jobs": [
                    {"name": "🐤 External Consumer Canary", "conclusion": "skipped"}
                ]
            },
        ),
        (
            JOBS,
            {
                "jobs": [
                    {
                        "name": "🐤 External Consumer Canary",
                        "conclusion": "success",
                        "completed_at": BEFORE,
                        "check_run_url": "https://x/check-runs/555",
                    }
                ]
            },
        ),
        (ANNOTATIONS, []),
        (
            ANNOTATIONS,
            [
                {
                    "title": "external canary verdict",
                    "annotation_level": "notice",
                    "message": "pass " + "b" * 40,
                }
            ],
        ),
    ],
    ids=[
        "none",
        "before-the-label",
        "itself",
        "no-job",
        "skipped",
        "job-before-the-label",
        "waived-or-empty",
        "other-commit",
    ],
)
def test_force_label_runs_in_full_without_that_proof(
    mode: ModuleType, key: str, change: Any
) -> None:
    """Only a full pass recorded after the label was added replaces the run."""
    found = mode.decide((waited() | {key: change}).__getitem__, env(**FORCED))

    assert_that(found[0]).is_equal_to("full")


@pytest.mark.parametrize(
    "case",
    [
        ({}, {}),
        ({PULL: {"state": "unknown"}}, {}),
        ({PULL: {"state": "open"}}, {}),
        ({PULL: {"state": "open"}}, FORCED),
        (replies(), {"PR_NUMBER": ""}),
    ],
    ids=["no-state", "unknown-state", "no-files", "no-runs", "no-number"],
)
def test_an_unreadable_answer_fails_the_job(
    mode: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    case: tuple[dict[str, Any], dict[str, str]],
) -> None:
    """An error never reads as nothing to do."""
    answers, changes = case
    output = tmp_path / "output"
    for key, value in (env(**changes) | {"GITHUB_OUTPUT": str(output)}).items():
        monkeypatch.setenv(key, value)

    assert_that(mode.main(answers.__getitem__)).is_equal_to(1)
    assert_that(output.exists()).is_false()
    assert_that(capsys.readouterr().out).contains("::error title=external canary::")


def test_main_writes_the_mode_and_the_reason_for_a_skip(
    mode: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The summary of a skipped canary says why."""
    output, summary = tmp_path / "output", tmp_path / "summary"
    paths = {"GITHUB_OUTPUT": str(output), "GITHUB_STEP_SUMMARY": str(summary)}
    for key, value in (env() | paths).items():
        monkeypatch.setenv(key, value)

    assert_that(mode.main(replies().__getitem__)).is_equal_to(0)
    assert_that(output.read_text(encoding="utf-8")).is_equal_to("mode=skip\n")
    assert_that(summary.read_text(encoding="utf-8")).contains(
        "Skipped: no adoption-relevant changes"
    )

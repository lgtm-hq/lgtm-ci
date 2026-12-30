# SPDX-License-Identifier: MIT
"""When the external consumer canary has work to do (#1339)."""

import subprocess
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest
from assertpy import assert_that

REPO = "example/repo"
HEAD, NEWER = "a" * 40, "b" * 40
BASE, MERGE_BASE = "c" * 40, "d" * 40
CONTENTS = f"https://api.example/repos/{REPO}/contents/"
FORCE, WAIVE = "needs-external-canary", "canary-informational"
CANARY, DECIDE = "🐤 External Consumer Canary", "Decide canary run (42)"
OLD, OWN = 77, 900
PASS, OTHER, WAIVED = 555, 556, 557
CREATED = "2026-01-01T10:00:00Z"
BEFORE, AFTER = "2026-01-01T09:59:59Z", "2026-01-01T10:20:00Z"


@pytest.fixture(name="mode")
def fixture_mode(
    load_script: Callable[[str], ModuleType], monkeypatch: pytest.MonkeyPatch
) -> ModuleType:
    """Load the decision script with a clock that does not wait."""
    monkeypatch.setattr("time.sleep", lambda _seconds: None)
    return load_script("scripts/ci/canary/run_mode.py")


@dataclass
class GitHub:
    """Pull request 42, its canary runs by commit, and their jobs."""

    labels: tuple[str, ...] = ()
    state: str = "open"
    ref: str = "fix/thing"
    head: str = HEAD
    files: Any = field(default_factory=lambda: [{"filename": "README.md"}])
    runs: dict[str, dict[int, str]] = field(default_factory=dict)
    jobs: dict[int, list[dict[str, Any]]] = field(default_factory=dict)

    def __call__(self, url: str) -> Any:
        """Answer an API path; an unknown one is a KeyError."""
        parts = urlsplit(url)
        query = {key: value[0] for key, value in parse_qs(parts.query).items()}
        path = parts.path.removeprefix(f"repos/{REPO}/")
        if path == "pulls/42/files" and isinstance(self.files, list):
            end = int(query["page"]) * 100
            return [
                {
                    "status": "modified",
                    "contents_url": f"{CONTENTS}{item['filename']}?ref={self.head}",
                }
                | item
                for item in self.files[end - 100 : end]
            ]
        if path.endswith("/jobs"):
            return {"jobs": self.jobs[int(path.split("/")[-2])]}
        if path.endswith("/runs"):
            runs = self.runs.get(query["head_sha"], {})
            return {
                "workflow_runs": [
                    {
                        "id": run,
                        "status": status,
                        "updated_at": AFTER,
                        "pull_requests": [{"number": 42}],
                    }
                    for run, status in sorted(runs.items(), reverse=True)
                ]
            }
        return {
            "pulls/42": {
                "state": self.state,
                "updated_at": CREATED,
                "changed_files": len(self.files or []),
                "head": {"sha": self.head, "ref": self.ref},
                "base": {"sha": BASE},
                "labels": [{"name": name} for name in self.labels],
            },
            "pulls/42/files": self.files,
            f"actions/runs/{OWN}": {"id": OWN, "created_at": CREATED},
            f"check-runs/{PASS}/annotations": [verdict(f"pass {HEAD}")],
            f"check-runs/{OTHER}/annotations": [verdict(f"pass {NEWER}")],
            f"check-runs/{WAIVED}/annotations": [],
        }[path]


def verdict(message: str) -> dict[str, str]:
    """The notice that a full run without a gate failure leaves."""
    title = "external canary verdict"
    return {"title": title, "annotation_level": "notice", "message": message}


def canary(
    status: str = "completed",
    conclusion: str | None = "success",
    at: str = AFTER,
    check: int = 555,
) -> list[dict[str, Any]]:
    """Jobs of a run that decided, with its canary job in the given state."""
    return [
        {"name": DECIDE, "status": "completed", "conclusion": "success"},
        {
            "name": CANARY,
            "status": status,
            "conclusion": conclusion,
            "completed_at": at,
            "check_run_url": f"https://x/check-runs/{check}",
        },
    ]


RUNNING = canary("in_progress", None)
DECIDING = [{"name": DECIDE, "status": "in_progress", "conclusion": None}]


def env(**changes: str) -> dict[str, str]:
    """Environment of run 900, a push to pull request 42."""
    return {
        "GITHUB_REPOSITORY": REPO,
        "GITHUB_RUN_ID": str(OWN),
        "GITHUB_RUN_ATTEMPT": "1",
        "EVENT_NAME": "pull_request",
        "EVENT_ACTION": "synchronize",
        "HEAD_SHA": HEAD,
        "PR_NUMBER": "42",
        "PR_UPDATED_AT": CREATED,
    } | changes


LABELED = {"EVENT_ACTION": "labeled"}
WATCHED = [{"filename": ".github/workflows/ci.yml"}]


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
@pytest.mark.parametrize("key", ["filename", "previous_filename"])
def test_changed_files_decide(
    mode: ModuleType, path: str, expected: str, key: str
) -> None:
    """A relevant file counts on any page, also when it was moved away."""
    moved = {"filename": "docs/moved.md"} | {key: path}
    github = GitHub(files=[{"filename": f"docs/{i}"} for i in range(101)] + [moved])

    assert_that(mode.decide(github, env())[0]).is_equal_to(expected)


def test_more_files_than_github_lists_run_in_full(mode: ModuleType) -> None:
    """A cut listing cannot prove that no relevant file changed."""
    github = GitHub(files=[{"filename": f"docs/{i}"} for i in range(3000)])

    assert_that(mode.decide(github, env())[0]).is_equal_to("full")


@pytest.mark.parametrize("action", ["opened", "synchronize", "ready_for_review"])
@pytest.mark.parametrize(
    "github",
    [GitHub(ref="release/v1.2.3"), GitHub(labels=("docs", FORCE))],
    ids=["release", "label"],
)
def test_current_branch_and_labels_decide(
    mode: ModuleType, github: GitHub, action: str
) -> None:
    """A release branch of any author, or a label the event did not know yet."""
    found = mode.decide(github, env(EVENT_ACTION=action))

    assert_that(found[0]).is_equal_to("full")


def test_informational_label_alone_does_not_force(mode: ModuleType) -> None:
    """It changes how failures are reported, not what is tested."""
    found = mode.decide(GitHub(labels=(WAIVE,)), env())

    assert_that(found[0]).is_equal_to("skip")


@pytest.mark.parametrize("attempt", ["1", "2"])
def test_closed_pull_request_has_nothing_to_do(mode: ModuleType, attempt: str) -> None:
    """Merged and closed pull requests report the same state."""
    github = GitHub(state="closed", labels=(FORCE,))

    found = mode.decide(github, env(GITHUB_RUN_ATTEMPT=attempt))

    assert_that(found[0]).is_equal_to("skip")


@pytest.mark.parametrize(
    ("runs", "expected"),
    [({OWN + 1: "queued"}, "skip"), ({}, "full"), ({OLD: "completed"}, "full")],
    ids=["newer-run", "no-run", "older-run"],
)
@pytest.mark.parametrize("attempt", ["1", "2"])
def test_replaced_commit_leaves_the_new_one_alone(
    mode: ModuleType, attempt: str, runs: dict[int, str], expected: str
) -> None:
    """Its canary would be wasted; an answer without a newer run proves nothing.

    The labels and files of that answer ask for no canary, and do not count.
    """
    github = GitHub(
        files=[{"filename": "README.md"}],
        head=NEWER,
        runs={NEWER: runs},
        jobs={OWN + 1: DECIDING},
    )

    found = mode.decide(github, env(GITHUB_RUN_ATTEMPT=attempt))

    assert_that(found[0]).is_equal_to(expected)


@pytest.mark.parametrize("status", ["queued", "pending", "in_progress"])
def test_a_canary_at_work_is_not_repeated(mode: ModuleType, status: str) -> None:
    """The label, or any later event, leaves the running canary alone."""
    github = GitHub(
        labels=(FORCE,),
        runs={HEAD: {OLD: "in_progress"}},
        jobs={OLD: canary(status, None)},
    )

    found = mode.decide(github, env(**LABELED))

    assert_that(found[0]).is_equal_to("skip")
    assert_that(found[1]).contains(f"run {OLD}")


def test_a_pass_recorded_meanwhile_is_not_repeated(mode: ModuleType) -> None:
    """The older run ended between this run's creation and its decision."""
    github = GitHub(
        labels=(FORCE,), runs={HEAD: {OLD: "completed"}}, jobs={OLD: canary()}
    )

    assert_that(mode.decide(github, env(**LABELED))[0]).is_equal_to("skip")


@pytest.mark.parametrize(
    ("run", "jobs"),
    [
        (OLD, canary(at=BEFORE)),
        (OLD, canary(conclusion="skipped")),
        (OLD, canary(conclusion="failure")),
        (OLD, canary(conclusion="cancelled")),
        (OLD, canary(check=WAIVED)),
        (OLD, canary(check=OTHER)),
        (OLD, []),
        (OLD, [RUNNING[0] | {"name": "Decide canary run (43)"}, RUNNING[1]]),
        (OLD, [RUNNING[0] | {"name": "Decide canary run (43)"}, canary()[1]]),
        (OWN + 1, RUNNING),
    ],
    ids=[
        "before-this-run",
        "skipped",
        "failed",
        "cancelled",
        "no-verdict",
        "other-commit",
        "cancelled-while-deciding",
        "other-pull-request-running",
        "other-pull-request-passed",
        "newer-run",
    ],
)
def test_anything_less_runs_in_full(
    mode: ModuleType, run: int, jobs: list[dict[str, Any]]
) -> None:
    """Only a canary at work, or its recorded pass, stands in for this run."""
    github = GitHub(labels=(FORCE,), runs={HEAD: {run: "completed"}}, jobs={run: jobs})

    assert_that(mode.decide(github, env(**LABELED))[0]).is_equal_to("full")


@pytest.mark.parametrize(
    "changes",
    [
        LABELED | {"GITHUB_RUN_ATTEMPT": "2"},
        {"EVENT_ACTION": "reopened"},
        {"EVENT_ACTION": "synchronize"},
    ],
    ids=["re-run", "reopened", "head-again"],
)
@pytest.mark.parametrize("jobs", [canary(), RUNNING], ids=["passed", "running"])
def test_a_rerun_and_a_returning_commit_do_the_work(
    mode: ModuleType, changes: dict[str, str], jobs: list[dict[str, Any]]
) -> None:
    """An older canary may have failed, seen the PR closed, or be cancelled now."""
    github = GitHub(labels=(FORCE,), runs={HEAD: {OLD: "completed"}}, jobs={OLD: jobs})

    assert_that(mode.decide(github, env(**changes))[0]).is_equal_to("full")


def test_a_rerun_does_the_work_without_the_label(mode: ModuleType) -> None:
    """Removing the label must not leave the failed attempt red for ever."""
    found = mode.decide(GitHub(), env(GITHUB_RUN_ATTEMPT="2"))

    assert_that(found[0]).is_equal_to("full")


@pytest.mark.parametrize(
    ("then", "expected"),
    [(RUNNING, "skip"), (canary(conclusion="skipped"), "full")],
    ids=["works", "skips"],
)
def test_runs_on_one_commit_decide_in_order(
    mode: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    then: list[dict[str, Any]],
    expected: str,
) -> None:
    """This run waits for the older one's decision, then follows it."""
    github = GitHub(
        labels=(FORCE,), runs={HEAD: {OLD: "in_progress"}}, jobs={OLD: DECIDING}
    )
    waits: list[float] = []

    def sleep(seconds: float) -> None:
        waits.append(seconds)
        if len(waits) == 3:
            github.jobs[OLD] = then

    monkeypatch.setattr("time.sleep", sleep)

    assert_that(mode.decide(github, env(**LABELED))[0]).is_equal_to(expected)
    assert_that(waits).is_length(3)


@pytest.mark.parametrize("change", ["moved", "closed"])
@pytest.mark.parametrize("then", [DECIDING, canary(conclusion="skipped")])
def test_the_pull_request_is_read_after_the_wait(
    mode: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    change: str,
    then: list[dict[str, Any]],
) -> None:
    """An old commit that wakes up late, or a closed pull request, is skipped."""
    github = GitHub(
        labels=(FORCE,), runs={HEAD: {OLD: "in_progress"}}, jobs={OLD: DECIDING}
    )

    def sleep(_seconds: float) -> None:
        github.jobs[OLD] = then
        if change == "closed":
            github.state = "closed"
        else:
            github.head = NEWER
            github.runs[NEWER] = {OWN + 1: "in_progress"}
            github.jobs[OWN + 1] = DECIDING

    monkeypatch.setattr("time.sleep", sleep)

    assert_that(mode.decide(github, env(**LABELED))[0]).is_equal_to("skip")


def test_the_wait_ends_inside_the_job_and_then_runs_in_full(
    mode: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An older run that never decides does not block or excuse this one."""
    github = GitHub(labels=(FORCE,), runs={HEAD: {OLD: "queued"}}, jobs={OLD: DECIDING})
    waits: list[float] = []
    monkeypatch.setattr("time.sleep", waits.append)

    assert_that(mode.decide(github, env(**LABELED))[0]).is_equal_to("full")
    assert_that(sum(waits)).is_between(240, 300)


def test_one_canary_for_each_way_a_pull_request_starts(mode: ModuleType) -> None:
    """Open, both labels twice and ready: one full run, whatever comes first."""
    for ref in ("release/v1.2.3", "docs/page"):
        github = GitHub(ref=ref, labels=(FORCE,), runs={HEAD: {}})
        events = ["opened", "labeled", "labeled", "labeled", "ready_for_review"]
        full = []
        for run, action in enumerate(events, start=OWN - len(events)):
            changes = {"GITHUB_RUN_ID": str(run), "EVENT_ACTION": action}

            def api(url: str, own: int = run, world: GitHub = github) -> Any:
                """Give every run its creation time."""
                if url == f"repos/{REPO}/actions/runs/{own}":
                    return {"id": own, "created_at": CREATED}
                return world(url)

            decision = mode.decide(api, env(**changes))[0]
            if decision == "full":
                full.append(action)
            github.runs[HEAD][run] = "in_progress"
            github.jobs[run] = (
                RUNNING if decision == "full" else canary(conclusion="skipped")
            )
        assert_that(full).described_as(ref).is_equal_to(["opened"])


@pytest.mark.parametrize(
    ("github", "changes"),
    [
        ({}.__getitem__, {}),
        (GitHub(state="unknown"), {}),
        (GitHub(files={}), {}),
        (GitHub(files={"message": "Not Found"}), {}),
        (GitHub(files=None), {}),
        (GitHub(labels=(FORCE,), runs={HEAD: {OLD: "completed"}}), LABELED),
        (GitHub(), {"PR_NUMBER": ""}),
    ],
    ids=["no-pull", "state", "empty", "message", "null", "no-jobs", "no-number"],
)
def test_an_unreadable_answer_fails_the_job(
    mode: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    github: Callable[[str], Any],
    changes: dict[str, str],
) -> None:
    """An error never reads as nothing to do."""
    output = tmp_path / "output"
    for key, value in (env(**changes) | {"GITHUB_OUTPUT": str(output)}).items():
        monkeypatch.setenv(key, value)

    assert_that(mode.main(github)).is_equal_to(1)
    assert_that(output.exists()).is_false()


def test_main_writes_the_mode_and_the_reason_for_a_skip(
    mode: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The summary of a skipped canary says why."""
    output, summary = tmp_path / "output", tmp_path / "summary"
    paths = {"GITHUB_OUTPUT": str(output), "GITHUB_STEP_SUMMARY": str(summary)}
    for key, value in (env() | paths).items():
        monkeypatch.setenv(key, value)

    assert_that(mode.main(GitHub())).is_equal_to(0)
    assert_that(output.read_text(encoding="utf-8")).is_equal_to("mode=skip\n")
    assert_that(summary.read_text(encoding="utf-8")).contains(
        "Skipped: no adoption-relevant changes"
    )


def replacement(
    associated: tuple[int, ...], jobs: list[dict[str, Any]]
) -> Callable[[str], Any]:
    """Return a newer run for the commit in a possibly stale PR response."""
    github = GitHub(
        head=NEWER, runs={NEWER: {OWN + 1: "completed"}}, jobs={OWN + 1: jobs}
    )

    def api(url: str) -> Any:
        """Override only the links on the newer run."""
        response = github(url)
        if "workflow_runs" in response:
            response["workflow_runs"][0]["pull_requests"] = [
                {"number": n} for n in associated
            ]
        return response

    return api


@pytest.mark.parametrize("associated", [(), (43,), (42, 43)])
def test_wrong_or_ambiguous_pull_request_runs_in_full(
    mode: ModuleType,
    associated: tuple[int, ...],
) -> None:
    """A newer run of the same commit need not belong to this PR (#2148)."""
    github = replacement(associated=associated, jobs=[])

    assert_that(mode.decide(github, env())[0]).is_equal_to("full")


@pytest.mark.parametrize(
    ("reported", "listed"), [(2, 1), (0, 1), (2, 2), (1, 2), (None, 1)]
)
def test_inconsistent_file_list_runs_in_full(
    mode: ModuleType,
    reported: int | None,
    listed: int,
) -> None:
    """A short, long or duplicate page cannot rule out a relevant path."""

    def github(url: str) -> Any:
        """Let the PR and its file list disagree."""
        response = GitHub(files=[{"filename": "README.md"}] * listed)(url)
        if isinstance(response, dict):
            if reported is None:
                del response["changed_files"]
            else:
                response["changed_files"] = reported
        return response

    assert_that(mode.decide(github, env())[0]).is_equal_to("full")


@pytest.mark.parametrize("associated", [(), (43, 42)])
def test_numbered_decision_identifies_the_replacement(
    mode: ModuleType,
    associated: tuple[int, ...],
) -> None:
    """GitHub can omit the PR or list every PR from one branch (#2148)."""
    github = replacement(associated=associated, jobs=RUNNING)

    assert_that(mode.decide(github, env())[0]).is_equal_to("skip")


@pytest.mark.parametrize("associated", [(), (42,), (42, 43)])
@pytest.mark.parametrize(
    "decision",
    [
        {"name": DECIDE, "status": "completed", "conclusion": "skipped"},
        {
            "name": "Decide canary run (43)",
            "status": "completed",
            "conclusion": "success",
        },
        {"name": DECIDE, "status": "completed", "conclusion": "cancelled"},
        {"name": DECIDE, "status": "completed", "conclusion": "failure"},
        {"name": DECIDE, "status": "queued", "conclusion": None},
    ],
    ids=["skipped", "other-pr", "cancelled", "failed", "queued"],
)
def test_decision_must_run_for_this_pull_request(
    mode: ModuleType,
    associated: tuple[int, ...],
    decision: dict[str, str | None],
) -> None:
    """A fork or another PR cannot excuse a run on a possibly stale head."""
    github = replacement(associated=associated, jobs=[decision])

    assert_that(mode.decide(github, env())[0]).is_equal_to("full")


@pytest.mark.parametrize("starts_after", [1, 8, 9])
def test_queued_decision_gets_a_bounded_wait(
    mode: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    starts_after: int,
) -> None:
    """The newer decision normally still waits for a runner; two minutes suffice."""
    waits: list[float] = []
    monkeypatch.setattr("time.sleep", waits.append)

    def api(url: str) -> Any:
        """Start the newer decision after some waits."""
        started = len(waits) >= starts_after
        queued = [{"name": DECIDE, "status": "queued", "conclusion": None}]
        return replacement((42,), RUNNING if started else queued)(url)

    expected = "skip" if starts_after < mode.NEWER_POLLS else "full"
    assert_that(mode.decide(api, env())[0]).is_equal_to(expected)
    assert_that(sum(waits)).is_less_than_or_equal_to(120)


def test_failed_read_names_command_without_response(
    mode: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Name the failing command without copying API responses into annotations."""

    def broken(url: str) -> None:
        """Simulate a failed API request."""
        raise subprocess.CalledProcessError(
            1, ["gh", "api", url], stderr=b"private response"
        )

    for key, value in env().items():
        monkeypatch.setenv(key, value)
    assert_that(mode.main(broken)).is_equal_to(1)
    assert_that(capsys.readouterr().out).contains("gh api").does_not_contain(
        "private response"
    )


@pytest.mark.parametrize("status", ["renamed", "copied"])
@pytest.mark.parametrize("previous", [{}, {"previous_filename": None}])
def test_a_rename_without_its_old_name_runs_in_full(
    mode: ModuleType, status: str, previous: dict[str, None]
) -> None:
    """The old name can be a watched path, so its absence proves nothing."""
    moved = {
        "filename": "docs/moved.md",
        "status": status,
        "contents_url": f"{CONTENTS}docs%2Fmoved.md?ref={HEAD}",
        **previous,
    }

    assert_that(mode.decide(GitHub(files=[moved]), env())[0]).is_equal_to("full")


@pytest.mark.parametrize("fresh_after", [1, 3, 4])
def test_a_state_from_before_the_event_decides_nothing(
    mode: ModuleType, monkeypatch: pytest.MonkeyPatch, fresh_after: int
) -> None:
    """A reopened pull request that still reads as closed must not skip (#2148)."""
    waits: list[float] = []
    monkeypatch.setattr("time.sleep", waits.append)

    def api(url: str) -> Any:
        """Answer with the state before the reopening for a while."""
        response = GitHub(files=WATCHED)(url)
        if len(waits) < fresh_after and "state" in response:
            response |= {"state": "closed", "updated_at": BEFORE}
        return response

    if fresh_after < mode.STALE_POLLS:
        assert_that(mode.decide(api, env(EVENT_ACTION="reopened"))[0]).is_equal_to(
            "full"
        )
    else:
        with pytest.raises(ValueError, match="older pull request"):
            mode.decide(api, env(EVENT_ACTION="reopened"))


def test_a_new_run_without_jobs_gets_the_wait(
    mode: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """GitHub lists a run before it lists the run's jobs."""
    waits: list[float] = []
    monkeypatch.setattr("time.sleep", waits.append)

    def api(url: str) -> Any:
        """Show the jobs of the queued newer run after one wait."""
        response = replacement((42,), RUNNING if waits else [])(url)
        if "workflow_runs" in response:
            response["workflow_runs"][0]["status"] = "queued"
        return response

    assert_that(mode.decide(api, env())[0]).is_equal_to("skip")


def test_ignored_label_cannot_replace_the_run(mode: ModuleType) -> None:
    """A newer run linked to the right PR can be skipped entirely (#2148)."""

    def api(url: str) -> Any:
        """GitHub may still list the PR on an ignored label event."""
        response = replacement((42,), [])(url)
        if "workflow_runs" in response:
            response["workflow_runs"][0]["conclusion"] = "skipped"
        return response

    assert_that(mode.decide(api, env())[0]).is_equal_to("full")


@pytest.mark.parametrize("status", ["modified", "added", "renamed"])
@pytest.mark.parametrize("ref", [NEWER, HEAD, "", None])
def test_each_file_must_belong_to_the_head(
    mode: ModuleType, status: str, ref: str | None
) -> None:
    """Even a complete second page can belong to a different commit."""
    files = [{"filename": f"docs/{i}"} for i in range(100)]
    last = {
        "filename": "docs/final",
        "previous_filename": "docs/first" if status == "renamed" else None,
        "status": status,
        "contents_url": f"{CONTENTS}docs%2Ffinal?ref={ref}" if ref else ref,
    }
    github = GitHub(files=[*files, last])

    assert_that(mode.decide(github, env())[0]).is_equal_to(
        "skip" if ref == HEAD else "full"
    )


@pytest.mark.parametrize(
    ("ref", "deleted", "expected"),
    [
        (MERGE_BASE, "guide", "skip"),
        (HEAD, "guide", "full"),
        (MERGE_BASE, "other", "full"),
    ],
)
def test_deletion_must_belong_to_this_comparison(
    mode: ModuleType, ref: str, deleted: str, expected: str
) -> None:
    """Two revisions can remove different files from the same merge base."""
    removed = {
        "filename": "guide",
        "status": "removed",
        "contents_url": f"{CONTENTS}guide?ref={ref}",
    }
    github = GitHub(files=[removed])

    def api(url: str) -> Any:
        """A removal links to the common ancestor, which can predate the base tip."""
        if url == f"repos/{REPO}/compare/{BASE}...{HEAD}?per_page=1":
            return {
                "merge_base_commit": {"sha": MERGE_BASE},
                "files": [{"filename": deleted, "status": "removed"}],
            }
        return github(url)

    assert_that(mode.decide(api, env())[0]).is_equal_to(expected)

# SPDX-License-Identifier: MIT
"""The title check from its start to its end, run as a runner does (#2209)."""

from __future__ import annotations

import io
import json
import subprocess
import sys
import urllib.request
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from assertpy import assert_that
from workflow_run import Done, Scene, Stand

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = "reusable-semantic-pr-title.yml"
POST = "Post semantic PR title failure comment"
CLEAR = "Clear semantic PR title failure comment"
CHECK = "Validate semantic PR title"
TITLE = "Add <b>thing</b> ::error::x"
SENTENCE = (
    f'No release type found in pull request title "{TITLE}". Add a prefix to indicate '
    "what kind of release this pull request corresponds to."
)
WRONG = Stand("failure", {"error_message": SENTENCE})
RIGHT = Stand(outputs={"type": "fix", "scope": "", "subject": "it"})
#: A Python whose only way out is a file with the titles GitHub says, one for each time
#: it is asked. There is no gh on the path of these tests.
PYTHON = """#!REAL
import io, json, runpy, sys, urllib.request
from pathlib import Path

ANSWERS = Path(__file__).with_name("titles.json")

def answer(self, request, *args, **options):
    title, *more = json.loads(ANSWERS.read_text("utf-8"))
    ANSWERS.write_text(json.dumps(more))
    asked = (request.full_url, request.get_header("Authorization"))
    if title is None or asked != (
        "https://api.github.com/repos/octo-org/octo-repo/pulls/7", "Bearer of-the-job"
    ):
        raise OSError("no answer")
    return io.BytesIO(json.dumps({"title": title}).encode())

urllib.request.OpenerDirector.open = answer
sys.argv = [word for word in sys.argv[1:] if not word.startswith("-")]
runpy.run_path(sys.argv[0], run_name="__main__")
"""
SILENT = Stand("failure")
FORK = {"github.event.pull_request.head.repo.fork": True}


def _done(scene: Scene, stands: dict[str, Stand]) -> Done:
    """Run the one job of the workflow; it is never skipped."""
    done = scene.job("semantic-title", stands)
    if done is None:
        raise AssertionError("the job was skipped")
    return done


@pytest.fixture(name="github", autouse=True)
def fixture_github(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Run our scripts with that Python; return the file with the titles."""
    folder = tmp_path / "python"
    folder.mkdir()
    program = folder / "python3"
    program.write_text(PYTHON.replace("REAL", sys.executable))
    program.chmod(0o755)
    (folder / "gh").write_text("#!/bin/sh\nexit 127\n")
    (folder / "gh").chmod(0o755)
    monkeypatch.setattr(sys, "executable", str(program))
    return folder / "titles.json"


def _run(
    root: Path,
    check: Stand,
    event: dict[str, Any] | None = None,
    before: str | None = "",
    now: str | None = "",
    **inputs: Any,
) -> Done:
    """Run the job with this answer of the action that checks the format.

    ``before`` and ``now`` are the titles GitHub has when it is asked before and after
    it; the one the action read when they are "".
    """
    right = check is RIGHT
    title = "fix: it" if right else TITLE
    there: list[str | None] = []
    for one in (before, now):  # without an answer it is asked twice
        there += [None, None] if one is None else [one or title]
    Path(sys.executable).with_name("titles.json").write_text(json.dumps(there), "utf-8")
    scene = Scene(root, WORKFLOW, **inputs)
    scene.context["github.event.pull_request.title"] = title
    scene.context["github.event.pull_request.number"] = 7.0
    scene.context.update(event or {})
    queue = scene.context["github.event_name"] == "merge_group"
    return _done(scene, {} if queue else {CHECK: check})


def _comment(done: Done) -> str:
    """Return the file the comment is posted from."""
    path = Path(done.context["runner.temp"]) / "lgtm-ci-pr-title.md"
    return path.read_text("utf-8") if path.is_file() else ""


#: The answer of the check, the event and the inputs; then the result of the job and
#: whether it posts or clears the comment.
OFF = {"post_failure_comment": False}
TARGET = {"github.event_name": "pull_request_target"}
NEITHER, POSTS, CLEARS = (
    ("skipped", "skipped"),
    ("success", "skipped"),
    ("skipped", "success"),
)
CASES: dict[str, tuple[Stand, dict[str, Any], dict[str, Any], bool, Any]] = {
    "wrong": (WRONG, {}, {}, True, POSTS),
    "right": (RIGHT, {}, {}, False, CLEARS),
    "no answer": (SILENT, {}, {}, True, POSTS),
    "too long": (RIGHT, {}, {"max_length": "0000000006"}, True, POSTS),
    "wrong in a fork": (WRONG, FORK, {}, True, NEITHER),
    "right in a fork": (RIGHT, FORK, {}, False, NEITHER),
    "wrong without comments": (WRONG, {}, OFF, True, NEITHER),
    "right without comments": (RIGHT, {}, OFF, False, NEITHER),
    "another event": (WRONG, TARGET, {}, True, NEITHER),
}


@pytest.mark.parametrize("case", CASES)
def test_the_page_always_has_the_result_and_the_comment_only_a_failure(
    tmp_path: Path, case: str
) -> None:
    """Both are the same bytes, with the fields of the caller in both."""
    check, event, inputs, red, steps = CASES[case]
    done = _run(tmp_path, check, event, comment_fields="Team: docs", **inputs)
    assert_that(done.result).is_equal_to("failure" if red else "success")
    assert_that((done.steps[POST], done.steps[CLEAR])).is_equal_to(steps)
    assert_that(done.page).is_equal_to(_comment(done))
    assert_that(done.page).starts_with("## 📝 Semantic PR Title\n")
    assert_that(done.page).contains("| 🏷️ **Team** | docs |")
    title = "fix: it" if check is RIGHT else TITLE
    assert_that(done.page).contains(f"`{title}`")
    assert_that("[!TIP]" in done.page).is_not_equal_to(red)
    errors = [line for line in done.log.splitlines() if line.startswith("::")]
    assert_that(errors).is_length(1 if red else 0)


def test_the_message_blames_the_right_one(tmp_path: Path) -> None:
    """The title when it is wrong, the check when it gave no answer."""
    wrong = _run(tmp_path / "a", WRONG).page
    assert_that(wrong).contains("The title does not start with a type")
    assert_that(wrong).contains("```text\nfix: Add <b>thing</b> ::error::x\n```")
    silent = _run(tmp_path / "b", SILENT).page
    assert_that(silent).contains("The title could not be checked")


def test_the_merge_queue_says_nothing(tmp_path: Path) -> None:
    """There is no title; the job only answers for its required check."""
    done = _run(tmp_path, RIGHT, {"github.event_name": "merge_group"})
    assert_that(done.result).is_equal_to("success")
    assert_that(done.page).is_empty()
    assert_that(done.steps["Judge the title"]).is_equal_to("skipped")
    assert_that((done.steps[POST], done.steps[CLEAR])).is_equal_to(
        ("skipped", "skipped")
    )


def test_a_job_that_stops_before_the_check_leaves_the_comment_alone(
    tmp_path: Path,
) -> None:
    """An earlier comment is neither replaced nor taken away."""
    scene = Scene(tmp_path, WORKFLOW)
    stands = {"Prepare semantic PR lists": Stand("failure")}
    done = _done(scene, stands)
    assert_that(done.result).is_equal_to("failure")
    assert_that(done.page).is_empty()
    assert_that((done.steps[POST], done.steps[CLEAR])).is_equal_to(
        ("skipped", "skipped")
    )


def test_a_run_that_is_started_again_judges_the_present_title(tmp_path: Path) -> None:
    """The event still has the title of the first run, wrong or right."""
    old = {"github.event.pull_request.title": "bad and long"}
    done = _run(tmp_path / "a", RIGHT, old, max_length="7")
    assert_that(done.result).is_equal_to("success")
    assert_that(done.page).contains("`fix: it`").does_not_contain("bad")
    assert_that(done.steps[CLEAR]).is_equal_to("success")


@pytest.mark.parametrize("limit", ["", "7"])
@pytest.mark.parametrize("check", [RIGHT, WRONG, SILENT])
@pytest.mark.parametrize("now", ["fix: another", "fix!: it"])
def test_a_title_changed_during_the_run_leaves_the_comment_alone(
    tmp_path: Path, check: Stand, limit: str, now: str
) -> None:
    """The job is red, so no old verdict counts, and a new run says the rest."""
    done = _run(tmp_path / "a", check, now=now, max_length=limit)
    assert_that(done.result).is_equal_to("failure")
    assert_that(done.page).contains("The title was changed during this check")
    assert_that((done.steps[POST], done.steps[CLEAR])).is_equal_to(NEITHER)


UNREAD = "The current title could not be read from GitHub"


def test_no_answer_of_github_turns_no_run_red_without_a_limit(tmp_path: Path) -> None:
    """A runner that cannot ask judges the format as before, and the message says so."""
    done = _run(tmp_path / "a", RIGHT, before=None, now=None)
    assert_that(done.result).is_equal_to("success")
    assert_that(done.page).contains("The format of the title is right").contains(UNREAD)
    assert_that((done.steps[POST], done.steps[CLEAR])).is_equal_to(NEITHER)
    old = {"github.event.pull_request.title": "bad"}
    done = _run(tmp_path / "b", RIGHT, old, before=None, now=None)
    assert_that(done.result).is_equal_to("success")
    assert_that(done.page).contains("The format of the title is right").contains(UNREAD)
    assert_that((done.steps[POST], done.steps[CLEAR])).is_equal_to(NEITHER)


def test_no_answer_of_github_turns_no_run_green(tmp_path: Path) -> None:
    """A wrong or long title stays so; no comment is about one nobody confirmed."""
    for name, before in (("a", None), ("c", "")):
        done = _run(tmp_path / name, WRONG, before=before, now=None)
        assert_that((done.result, done.steps[POST])).is_equal_to(("failure", "skipped"))
        assert_that(done.page).contains(UNREAD)
    done = _run(tmp_path / "b", RIGHT, before=None, now=None, max_length="6")
    assert_that((done.result, done.steps[POST])).is_equal_to(("failure", "skipped"))
    assert_that(done.page).contains(UNREAD)


def test_no_answer_of_github_fails_a_length_limit_closed(tmp_path: Path) -> None:
    """A title that may fit is not passed unseen; no comment is posted or cleared."""
    done = _run(tmp_path, RIGHT, before=None, now=None, max_length="72")
    assert_that(done.result).is_equal_to("failure")
    assert_that((done.steps[POST], done.steps[CLEAR])).is_equal_to(NEITHER)
    assert_that(done.page).contains("The length of the title could not be checked")
    assert_that(done.page).contains(UNREAD).does_not_contain("[!TIP]")


@pytest.mark.parametrize(
    ("server", "api"),
    [
        ("https://github.com", "https://api.github.com"),
        ("https://acme.ghe.com", "https://api.acme.ghe.com"),
        ("https://git.example.com", "https://git.example.com/api/v3"),
    ],
)
def test_the_title_is_asked_twice_at_most_and_of_the_own_server(
    load_script: Callable[[str], ModuleType],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    server: str,
    api: str,
) -> None:
    """With a time limit, and a token that no redirect carries on."""
    script = load_script("scripts/ci/actions/pr_title.py")
    asked: list[tuple[str, Any, dict[str, str]]] = []
    waits: list[float] = []
    answers: list[bytes] = [b"<html>", b'{"title": "fix:  a\\u2028b"}']

    def answer(_: Any, request: Any, timeout: float) -> io.BytesIO:
        """Keep the question; give the next answer."""
        asked.append((request.full_url, timeout, dict(request.headers)))
        assert_that(request.unredirected_hdrs).contains_entry(
            {"Authorization": "Bearer t"}
        )
        return io.BytesIO(answers.pop(0) if answers else b"{}")

    monkeypatch.setattr(urllib.request.OpenerDirector, "open", answer)
    monkeypatch.setattr(script.time, "sleep", waits.append)
    for name, value in {
        "GITHUB_SERVER_URL": server,
        "GITHUB_REPOSITORY": "o/r",
        "PULL_REQUEST": "7",
        "GH_TOKEN": "t",
    }.items():
        monkeypatch.setenv(name, value)
    output = tmp_path / "output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    assert_that([script.read(), script.read()]).is_equal_to([0, 0])
    name, _, title = output.read_text("utf-8").partition("=")
    assert_that((name, json.loads(title))).is_equal_to(("title", "fix:  a\u2028b"))
    assert_that(asked).is_length(4)
    assert_that({(url, limit) for url, limit, _ in asked}).is_equal_to(
        {(f"{api}/repos/o/r/pulls/7", script.SECONDS)}
    )
    assert_that(
        [headers for _, _, headers in asked if "Authorization" in headers]
    ).is_empty()
    assert_that(sum(waits)).is_less_than(5)


def test_the_poster_drops_only_the_last_line_break(tmp_path: Path) -> None:
    """So page and comment are the same bytes but for that one."""
    done = _run(tmp_path / "a", WRONG)
    library = ROOT / "scripts/ci/lib/github/comment_body_file.sh"
    script = (
        f'source "{library}"; comment_body_snapshot_read "$1"; '
        'printf %s "$COMMENT_BODY"'
    )
    file = Path(done.context["runner.temp"]) / "lgtm-ci-pr-title.md"
    posted = subprocess.run(
        ["bash", "-c", script, "_", str(file)], capture_output=True, check=True
    )
    assert_that(posted.stdout + b"\n").is_equal_to(done.page.encode("utf-8"))

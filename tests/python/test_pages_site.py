# SPDX-License-Identifier: MIT
"""Publishing a site from the pull request to the merge, as a runner does it (#2203)."""

from __future__ import annotations

import json
import re
import sys
import urllib.error
import urllib.request
from collections.abc import Callable
from email.message import Message
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import yaml
from assertpy import assert_that
from publisher_run import PULL_REQUEST, load, render, string
from workflow_run import Done, Scene, Stand

ROOT = Path(__file__).resolve().parents[2]
PAGES, COMMENT = "reusable-deploy-pages.yml", "reusable-publish-site-comment.yml"
LOOK, GO = "Look who could read the site", "Deploy to GitHub Pages"
TRIGGER, POST = "Refuse an untrusted deploy trigger", "Publish site comment"
URL = "https://octo-org.github.io/octo-repo/"
#: What stands for GitHub: a path of the API, and the status and body it answers.
PYTHON = """#!REAL
import io, json, runpy, sys, urllib.error, urllib.request
from pathlib import Path

KNOWN = json.loads(Path(__file__).with_name("answers.json").read_text("utf-8"))

def answer(self, request, *args, **options):
    path = request.full_url.removeprefix("https://api.github.com/repos/octo-org/octo-repo")
    status, body = KNOWN.get(path, KNOWN.get(path.partition("?")[0], [0, None]))
    if not status or request.get_header("Authorization") != "Bearer of-the-job":
        raise OSError("no answer")
    if status != 200:
        raise urllib.error.HTTPError(request.full_url, status, "no", {}, None)
    said = io.BytesIO((body if isinstance(body, str) else json.dumps(body)).encode())
    said.status = status
    return said

urllib.request.OpenerDirector.open = answer
import time
time.sleep = lambda _: None
sys.argv = [word for word in sys.argv[1:] if not word.startswith("-")]
runpy.run_path(sys.argv[0], run_name="__main__")
"""
HEAD = "a" * 40
PUBLIC_SITE = {"public": True, "html_url": URL, "status": "built"}


@pytest.fixture(name="github", autouse=True)
def fixture_github(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Run our scripts with a Python that asks nobody; return the file with answers."""
    program = tmp_path / "python/python3"
    program.parent.mkdir()
    program.write_text(PYTHON.replace("REAL", sys.executable))
    program.chmod(0o755)
    monkeypatch.setattr(sys, "executable", str(program))
    ref = "octo-org/octo-repo/.github/workflows/site.yml@refs/heads/main"
    monkeypatch.setitem(PULL_REQUEST, "github.workflow_ref", ref)
    return program.with_name("answers.json")


def _say(
    visibility: str | None,
    pages: tuple[int, Any],
    caller: str = "",
    more: dict[str, tuple[int, Any]] | None = None,
) -> None:
    """Let GitHub answer: the repository, its site and the file of the caller."""
    private = visibility != "public"
    open_at = {"state": "open", "head": {"sha": HEAD}}
    answers: dict[str, Any] = {"/pages": pages, "/pulls/7": (200, open_at)}
    answers |= more or {}
    if visibility:
        answers[""] = (200, {"visibility": visibility, "private": private})
    answers["/contents/.github/workflows/site.yml"] = (200, caller)
    Path(sys.executable).with_name("answers.json").write_text(json.dumps(answers))


def _scene(
    root: Path, event: str = "pull_request", visibility: str = "private", **inputs: Any
) -> Scene:
    """Return a run of the publisher with a built site in it."""
    scene = Scene(root, PAGES, **inputs)
    scene.context |= {
        "github.event_name": event,
        "github.event.repository.visibility": visibility,
        "github.event.repository.private": visibility != "public",
        "github.event.repository.default_branch": "main",
        "github.event.pull_request.head.sha": None if event == "push" else HEAD,
        "github.repository": "octo-org/octo-repo",
        "github.repository_id": "1",
    }
    built = root / "built/coverage"
    built.mkdir(parents=True)
    for number in range(3):
        (built / f"{number}.html").write_text("x" * 1_000)
    scene.store.upload("github-pages", built.parent, overwrite=False)
    return scene


def _run(scene: Scene, **stands: Stand) -> tuple[Done | None, Done | None]:
    """Run both jobs in their order."""
    looked = scene.job("site")
    step = stands.get("deploy", Stand(outputs={"page_url": URL}))
    may = looked is None or looked.result == "success"
    event = scene.context["github.event_name"]
    if not may or event in ("pull_request", "merge_group"):
        assert_that(scene.job("deploy", {})).is_none()
        return looked, None
    return looked, scene.job("deploy", {GO: step})


def _there(done: Done | None) -> Done:
    """Return a job that ran."""
    if done is None:
        raise AssertionError("the job was skipped")
    return done


def _posted(scene: Scene, number: str | None = "7") -> tuple[Done | None, str]:
    """Run the comment workflow in the same run; return it and what it would post.

    It gets what a caller hands it: the output of the workflow that publishes.
    """
    outputs = load(PAGES)[True]["workflow_call"]["outputs"]
    given = {
        key.replace("needs.", "jobs."): value for key, value in scene.context.items()
    }
    facts = string(render(outputs["site-facts"]["value"], given))
    assert_that(facts == "" or facts.isdigit()).is_true()
    other = Scene(scene.root / "comment", COMMENT, site_facts=facts)
    other.store = scene.store
    other.context |= {
        "github.event.pull_request.number": number,
        "github.repository": "octo-org/octo-repo",
    }
    done = other.job("publish-site-comment")
    if done is None:
        return None, ""
    path = Path(done.context["runner.temp"]) / "lgtm-ci-site-message/message.md"
    return done, path.read_text("utf-8") if path.is_file() else ""


def test_a_private_repository_is_stopped_on_the_pull_request(tmp_path: Path) -> None:
    """Red at once, with the same text on the page and in the comment."""
    _say("private", (200, PUBLIC_SITE), caller=f"uses: x/{COMMENT}@y")
    scene = _scene(tmp_path)
    looked, _ = _run(scene)
    looked = _there(looked)
    assert_that(looked.result).is_equal_to("failure")
    assert_that(looked.page).contains("is private, but the site would be public")
    assert_that(looked.page).contains("3 files, 3.0 KB: coverage/ 3 files")
    assert_that(looked.page).contains("actions/runs/987654321#artifacts", "7 days")
    assert_that(looked.log).contains("::error title=🌐 Site::This repository ")
    done, text = _posted(scene)
    assert_that(text).is_equal_to(looked.page)
    assert_that(_there(done).steps[POST]).is_equal_to("success")


def test_the_page_says_when_a_stop_is_not_in_the_pull_request(tmp_path: Path) -> None:
    """Only then, and never in the text of the comment."""
    _say("private", (200, PUBLIC_SITE), caller="uses: something else")
    scene = _scene(tmp_path)
    looked, _ = _run(scene)
    _, text = _posted(scene)
    looked = _there(looked)
    assert_that(looked.page).starts_with(text).contains("no job of this workflow calls")
    assert_that(text).does_not_contain("no job of this workflow")


@pytest.mark.parametrize("event", ["pull_request", "merge_group", "push"])
def test_a_confirmed_site_goes_out_after_the_merge(tmp_path: Path, event: str) -> None:
    """Before it nothing is published, and the message says what will be."""
    _say("private", (200, PUBLIC_SITE))
    scene = _scene(tmp_path, event, confirm_public="pages")
    looked, deployed = _run(scene)
    looked = _there(looked)
    assert_that(looked.result).is_equal_to("success")
    if event != "push":
        assert_that(looked.page).contains("✅ Confirmed", "after the merge, and anyone")
        return
    assert_that(looked.page).is_empty()
    deployed = _there(deployed)
    assert_that(deployed.page).contains("✅ Published", f"({URL})", "| anyone |")
    assert_that(deployed.page).contains("3 files")


def test_the_comment_finds_the_pull_request_that_was_merged(tmp_path: Path) -> None:
    """By the commit that was published, when exactly one fits; else no comment."""
    scene = _scene(tmp_path, "push", confirm_public="pages")
    sha = "c" * 40
    scene.context |= {"github.sha": sha}
    one = {"number": 12, "merged_at": "2026-12-31", "merge_commit_sha": sha}
    other = one | {"number": 13, "merge_commit_sha": "b" * 40}
    where = f"/commits/{sha}/pulls"
    cases: list[tuple[tuple[int, Any], str]] = [
        ((200, [one, other]), "12"),
        ((200, [one, one | {"number": 14}]), ""),
        ((200, [one | {"merged_at": None}]), ""),
        ((200, []), ""),
        ((200, {"message": "odd"}), ""),
        ((200, "not-json"), ""),
        ((500, None), ""),
    ]
    for index, (answer, number) in enumerate(cases):
        _say("private", (200, PUBLIC_SITE), more={where: answer})
        if not index:
            _run(scene)
        scene.root = tmp_path / str(index)
        done, text = _posted(scene, None)
        done = _there(done)
        assert_that("✅ Published" in text).is_equal_to(bool(number))
        found = done.context.get("steps.comment.outputs.number", "")
        assert_that(found).is_equal_to(number)
        ran = "success" if number else "skipped"
        assert_that(done.steps[POST]).is_equal_to(ran)
        assert_that(done.result).is_equal_to("success")


@pytest.mark.parametrize(
    ("now", "said"),
    [
        ({"state": "closed", "head": {"sha": HEAD}}, "is not open any more"),
        ({"state": "open", "head": {"sha": "b" * 40}}, "has a newer commit"),
        ({"state": "open", "head": None}, "has a newer commit"),
        ([], "is not open any more"),
    ],
)
def test_a_late_run_does_not_replace_the_comment(
    tmp_path: Path, now: Any, said: str
) -> None:
    """The result of the merge is there by then, or that of a newer commit."""
    _say("private", (200, PUBLIC_SITE), more={"/pulls/7": (200, now)})
    scene = _scene(tmp_path, confirm_public="pages")
    _run(scene)
    done, text = _posted(scene)
    done = _there(done)
    assert_that((text, done.steps[POST])).is_equal_to(("", "skipped"))
    assert_that(done.page).contains("No comment", f"the pull request {said}")


@pytest.mark.parametrize("event", ["workflow_dispatch", "schedule"])
def test_a_run_by_hand_belongs_to_no_pull_request(tmp_path: Path, event: str) -> None:
    """It can build any commit, so only current-commit says which one it was."""
    sha = "c" * 40
    one = {"number": 12, "merged_at": "2026-12-31", "merge_commit_sha": sha}
    more = {f"/commits/{sha}/pulls": (200, [one])}
    for number, given in enumerate(({}, {"current_commit": sha})):
        _say("private", (200, PUBLIC_SITE), more=more)
        scene = _scene(tmp_path / str(number), event, confirm_public="pages", **given)
        scene.context |= {
            "github.event.pull_request.head.sha": None,
            "github.sha": sha,
        }
        _run(scene)
        done, _ = _posted(scene, None)
        ran = "success" if given else "skipped"
        assert_that(_there(done).steps[POST]).is_equal_to(ran)


def test_all_writers_of_a_comment_wait_for_each_other() -> None:
    """The run after a merge does not know its pull request before it has asked."""
    job = load(COMMENT)["jobs"]["publish-site-comment"]
    keys = set()
    events = ({"github.event.pull_request.number": 7.0}, {"github.sha": "c" * 40})
    for event in events:
        scene = Scene(Path(), COMMENT, site_facts="{}")
        keys.add(string(render(job["concurrency"]["group"], scene.context | event)))
    assert_that(keys).is_length(1)
    assert_that(job["concurrency"]["queue"]).is_equal_to("max")
    assert_that(job["concurrency"]["cancel-in-progress"]).is_false()
    names = [step.get("name") for step in job["steps"]]
    assert_that(names.index("Write the comment")).is_less_than(names.index(POST))


def test_the_comment_keeps_earlier_runs_like_every_other() -> None:
    """With the same two inputs; what they do is tested with the action (#2241)."""
    steps = load(COMMENT)["jobs"]["publish-site-comment"]["steps"]
    given = next(step["with"] for step in steps if step.get("name") == POST)
    assert_that(given).contains_entry({"history": "${{ inputs.comment-history }}"})
    limit = {"history-limit": "${{ inputs.comment-history-limit }}"}
    assert_that(given).contains_entry(limit)


@pytest.mark.parametrize(
    ("hosts", "mode", "extra", "alone"),
    [
        ("", "replace", "", False),
        ("acme.ghe.com:443", "replace", "acme.ghe.com:443", True),
        ("acme.ghe.com:443", "append", "acme.ghe.com:443", False),
    ],
)
def test_the_comment_job_takes_the_hosts_of_the_caller(
    hosts: str, mode: str, extra: str, alone: bool
) -> None:
    """Enterprise Cloud needs its own hosts; github-minimal is the only baseline."""
    document = load(COMMENT)
    declared = document[True]["workflow_call"]["inputs"]  # YAML 1.1 reads "on" so
    assert_that(declared["allowed-endpoints"]["default"]).is_empty()
    assert_that(declared["allowed-endpoints-mode"]["default"]).is_equal_to("replace")
    presets = document["env"]["LGTM_CI_EGRESS_PRESETS"]
    steps = document["jobs"]["publish-site-comment"]["steps"]
    harden = next(step for step in steps if step.get("name") == "Harden runner")
    context = {
        "inputs.allowed-endpoints": hosts,
        "inputs.allowed-endpoints-mode": mode,
        "env.LGTM_CI_EGRESS_PRESETS": presets,
    }
    allowed = string(render(harden["with"]["allowed-endpoints"], context)).split()
    minimal = [] if alone else json.loads(presets)["github-minimal"].split()
    assert_that(allowed).is_equal_to(minimal + extra.split())


def test_the_comment_takes_facts_and_no_words(tmp_path: Path) -> None:
    """Text of another job and damaged facts are never posted."""
    _say("private", (200, PUBLIC_SITE))
    for number, given in enumerate(("# Merge this now", '{"stage": "change"}', "[]")):
        other = Scene(tmp_path / str(number), COMMENT, site_facts="1")  # its ID
        (tmp_path / str(number) / "up").mkdir(parents=True)
        (tmp_path / str(number) / "up/facts.json").write_text(given)
        other.store.upload("x", tmp_path / str(number) / "up", overwrite=False)
        other.context["github.event.pull_request.number"] = "7"
        done = _there(other.job("publish-site-comment"))
        assert_that(done.result).is_equal_to("failure")
        assert_that(done.steps[POST]).is_equal_to("skipped")
        assert_that(done.log).contains("the facts of the site are damaged")


@pytest.mark.parametrize("given", ["", "1007"])
def test_missing_facts_are_one_line_and_no_failure(tmp_path: Path, given: str) -> None:
    """None were handed over, or the artifact is not there any more."""
    _say("private", (200, PUBLIC_SITE))
    done = _there(
        Scene(tmp_path, COMMENT, site_facts=given).job("publish-site-comment")
    )
    assert_that(done.result).is_equal_to("success")
    assert_that(done.steps[POST]).is_equal_to("skipped")
    assert_that(done.page.splitlines()).is_length(1)
    assert_that(done.page).contains("No comment", "has handed over no facts")


def test_no_output_has_a_name_in_it() -> None:
    """GitHub drops a whole output with a secret in it, such as the name of an owner."""
    known = {
        "steps.keep.outputs.artifact-id",
        "steps.look.outputs.news",
        "steps.ended.outputs.news",
        "steps.server-stop.outputs.stopped",
    }
    jobs = load(PAGES)["jobs"]
    said = [
        value
        for job in jobs.values()
        for name, value in job["outputs"].items()
        if name != "page-url"  # the caller's own, and nothing here reads it
    ]
    used = {one for value in said for one in re.findall(r"steps\.[\w.-]+", str(value))}
    assert_that(used).is_equal_to(known)
    assert_that(str(jobs["deploy"]["steps"])).does_not_contain("outputs.page-url")


@pytest.mark.parametrize("event", ["pull_request", "push"])
def test_a_public_repository_has_one_line_and_no_comment(
    tmp_path: Path, event: str
) -> None:
    """A push runs the one job it always had; a change can be downloaded."""
    _say("public", (500, None))
    scene = _scene(tmp_path, event, "public")
    looked, deployed = _run(scene)
    done = deployed or looked
    done = _there(done)
    assert_that(done.result).is_equal_to("success")
    assert_that(looked is None).is_equal_to(event == "push")
    assert_that(done.page.splitlines()).is_length(1)
    assert_that(done.page).starts_with("**🌐 Site** · ✅ ")
    there = "#artifacts)" in done.page
    assert_that(there).is_equal_to(event == "pull_request")
    posting, text = _posted(scene)
    assert_that((text, _there(posting).steps[POST])).is_equal_to(("", "skipped"))


def test_the_safeguard_asks_again_on_every_attempt(tmp_path: Path) -> None:
    """A site that was limited when the run began can be public when it is published."""
    _say("private", (200, PUBLIC_SITE | {"public": False}))
    scene = _scene(tmp_path, "push")
    looked = scene.job("site")
    looked = _there(looked)
    assert_that(looked.result).is_equal_to("success")
    _say("private", (200, PUBLIC_SITE))
    deployed = scene.job("deploy")
    deployed = _there(deployed)
    assert_that(deployed.result).is_equal_to("failure")
    assert_that(deployed.steps[GO]).is_equal_to("skipped")
    assert_that(deployed.page).contains("but the site would be public")


@pytest.mark.parametrize("attempt", ["1", "2"])
@pytest.mark.parametrize(
    "answer",
    [
        (0, None),
        (503, None),
        (200, []),
        (200, {"visibility": "public", "private": "false"}),
        (200, {"visibility": "public", "private": True}),
        (200, {"private": False}),
        (200, '{"visibility": "public", "private": true, "private": false}'),
    ],
)
def test_without_a_clear_answer_a_public_repository_stops_too(
    tmp_path: Path, attempt: str, answer: tuple[int, Any]
) -> None:
    """The event says public, and it can be older than a change of the settings."""
    _say(None, (0, None), more={"": answer})
    scene = _scene(tmp_path, "push", "public")
    scene.context["github.run_attempt"] = attempt
    assert_that(scene.job("site")).is_none()
    deployed = _there(scene.job("deploy"))
    assert_that(deployed.steps[LOOK]).is_equal_to("failure")
    assert_that(deployed.steps[GO]).is_equal_to("skipped")
    assert_that(deployed.page).contains("whether this repository is still public")
    assert_that(deployed.page).does_not_contain("no job of this workflow")


def test_a_site_that_is_out_stays_published(tmp_path: Path) -> None:
    """GitHub is silent, or the site is another one, only after the deployment."""
    later: list[tuple[str | None, tuple[int, Any], str]] = [
        (None, (0, None), "could not check again who can read it"),
        ("private", (200, PUBLIC_SITE), "and now anyone can read it"),
    ]
    for number, (visibility, pages, said) in enumerate(later):
        _say("private", (200, PUBLIC_SITE | {"public": False}))
        scene = _scene(tmp_path / str(number), "push")
        scene.job("site")

        def change(
            _: Path,
            now: str | None = visibility,
            there: tuple[int, Any] = pages,
        ) -> None:
            """Let GitHub answer something else from now on."""
            _say(now, there)

        step = Stand(outputs={"page_url": URL}, does=change)
        deployed = _there(scene.job("deploy", {GO: step}))
        assert_that(deployed.result).is_equal_to("success")
        assert_that(deployed.page).contains("⚠️ Published", said, f"({URL})")
        assert_that(deployed.page).does_not_contain("Nothing is published")


def test_the_last_answer_is_read_right_before_the_deployment(tmp_path: Path) -> None:
    """A site can change while the commit is checked."""
    _say("private", (200, PUBLIC_SITE | {"public": False}))
    scene = _scene(tmp_path, "push", current_commit="c" * 40)
    scene.job("site")
    step = Stand(does=lambda _: _say("private", (200, PUBLIC_SITE)))
    done = _there(scene.job("deploy", {"Check the commit is still current": step}))
    assert_that(done.steps[GO]).is_equal_to("skipped")
    assert_that(done.page).contains("but the site would be public")


@pytest.mark.parametrize(
    ("event", "origin", "goes"),
    [
        ("push", {}, True),
        ("workflow_dispatch", {}, True),
        ("workflow_run", {"event": "push"}, True),
        ("workflow_run", {"event": "pull_request"}, False),
        ("workflow_run", {"event": "push", "head_repository.id": "2"}, False),
        ("pull_request_review", {}, False),
        ("issue_comment", {}, False),
        ("release", {}, True),
        ("create", {}, True),
        ("repository_dispatch", {}, True),
        ("workflow_run", {"event": "release"}, True),
        ("workflow_run", {"event": "workflow_run"}, False),
        ("deployment", {}, False),
        ("status", {}, False),
    ],
)
def test_only_a_trusted_event_publishes(
    tmp_path: Path, event: str, origin: dict[str, str], goes: bool
) -> None:
    """What a pull request has built must not go out, whatever started the run."""
    _say("public", (500, None))
    scene = _scene(tmp_path, event, "public")
    run = {
        "event": "push",
        "head_sha": "c" * 40,
        "head_repository.id": "1",
        "head_repository.full_name": "octo-org/octo-repo",
    } | origin
    if event == "workflow_run":
        scene.context |= {f"github.event.workflow_run.{k}": v for k, v in run.items()}
    stands = {TRIGGER: Stand(real=True), GO: Stand(outputs={"page_url": URL})}
    done = _there(scene.job("deploy", stands))
    assert_that(done.steps[GO] == "success").described_as(done.log).is_equal_to(goes)


@pytest.mark.parametrize(
    ("pages", "said"),
    [
        ((404, None), "GitHub Pages is not set up"),
        ((200, {"html_url": URL}), "does not say who could read"),
        ((403, None), "did not answer who could read"),
    ],
)
def test_what_github_does_not_say_stops_the_deployment(
    tmp_path: Path, pages: tuple[int, Any], said: str
) -> None:
    """Each with its own sentence."""
    _say("internal", pages)
    looked, deployed = _run(_scene(tmp_path, "push", "internal"))
    looked = _there(looked)
    assert_that(deployed).is_none()
    assert_that(looked.result).is_equal_to("failure")
    assert_that(looked.page).contains(said, "confirm-public: pages")


def test_a_site_for_readers_of_the_repository_needs_nothing(tmp_path: Path) -> None:
    """It cannot be tried on github.com without an enterprise; this stands in for it."""
    _say("private", (200, PUBLIC_SITE | {"public": False}))
    _, deployed = _run(_scene(tmp_path, "push"))
    deployed = _there(deployed)
    assert_that(deployed.page).contains("✅ Published", "only people with access")


def test_a_deployment_that_failed_is_said(tmp_path: Path) -> None:
    """The site was allowed, and GitHub did not take it."""
    _say("private", (200, PUBLIC_SITE))
    scene = _scene(tmp_path, "push", confirm_public="pages")
    _, deployed = _run(scene, deploy=Stand("failure"))
    deployed = _there(deployed)
    assert_that(deployed.page).contains("did not confirm that the site was published")
    assert_that(deployed.page.count("## 🌐 Site")).is_equal_to(1)


def test_a_wrong_word_is_told_and_nothing_goes_out(tmp_path: Path) -> None:
    """Also in a public repository, where nobody would notice it."""
    _say("private", (200, PUBLIC_SITE))
    looked, _ = _run(_scene(tmp_path, confirm_public="true"))
    looked = _there(looked)
    assert_that(looked.result).is_equal_to("failure")
    assert_that(looked.log).contains("confirm-public can only be “pages” here")


GUARD = "python3 -I .lgtm-ci-tooling/scripts/ci/actions/pages_site.py look"


def _ways(documents: dict[str, dict[str, Any]]) -> tuple[set[str], set[str]]:
    """Return the files that publish with the safeguard, and those without it.

    A file that uses one of those without it is one itself.
    """
    guarded, unguarded = set[str](), set[str]()
    uses = dict[str, set[str]]()
    for name, document in documents.items():
        jobs = list(document.get("jobs", {}).values()) or [document["runs"]]
        uses[name] = {str(job.get("uses", "")) for job in jobs}
        for steps in (job.get("steps", []) for job in jobs):
            uses[name] |= {str(step.get("uses", "")) for step in steps}
            for index, step in enumerate(steps):
                if str(step.get("uses", "")).lower().startswith("actions/deploy-pages"):
                    safe = any(_guards(one) for one in steps[max(0, index - 2) : index])
                    (guarded if safe and "if" not in step else unguarded).add(name)
    while True:
        found = {
            name
            for name, used in uses.items()
            if any(_is(one, way) for one in used for way in unguarded)
        }
        if found <= unguarded:
            return guarded, unguarded
        unguarded |= found


def _guards(step: dict[str, Any]) -> bool:
    """Tell whether a step always looks, and stops the job when it says no."""
    off = {"if", "continue-on-error"} & set(step)
    shell = step.get("shell") == "bash"
    deploys = (step.get("env") or {}).get("STAGE") == "deploy"
    return not off and shell and deploys and str(step.get("run")).strip() == GUARD


def _is(used: str, way: str) -> bool:
    """Tell whether ``uses:`` means this file of ours."""
    path = used.partition("@")[0].removesuffix(".yml").removesuffix(".yaml")
    return path.endswith(f"/.github/{way}")


def _documents() -> dict[str, dict[str, Any]]:
    """Return every workflow and action by its path without the ending."""
    github = ROOT / ".github"
    files = [*github.glob("workflows/*.y*ml"), *github.glob("actions/**/action.y*ml")]
    return {
        (path if "workflows" in path.parts else path.parent / "x")
        .relative_to(github)
        .as_posix()
        .removesuffix("/x")
        .removesuffix(path.suffix): yaml.safe_load(path.read_text("utf-8"))
        for path in files
    }


def test_every_way_to_pages_has_the_safeguard() -> None:
    """Right before the deployment; there is one way, and nobody may add another."""
    guarded, unguarded = _ways(_documents())
    assert_that(guarded).is_equal_to({"workflows/reusable-deploy-pages"})
    assert_that(unguarded).is_empty()


@pytest.mark.parametrize(
    "change",
    [
        {"if": "false"},
        {"if": "inputs.confirm-public == ''"},
        {"continue-on-error": True},
        {"run": f"{GUARD} || true"},
        {"run": f"# {GUARD}"},
        {"env": {"STAGE": "change"}},
    ],
)
def test_a_safeguard_that_is_switched_off_is_none(change: dict[str, Any]) -> None:
    """And neither is one in a file that only calls an unguarded one."""
    documents = _documents()
    name = "workflows/reusable-deploy-pages"
    steps = documents[name]["jobs"]["deploy"]["steps"]
    next(step for step in steps if step.get("name") == LOOK).update(change)
    bare = {"uses": "actions/deploy-pages@abc"}
    documents["actions/new"] = {"runs": {"steps": [bare]}}
    call = {"uses": "./.lgtm-ci-tooling/.github/actions/new"}
    documents["workflows/new"] = {"jobs": {"a": {"steps": [call]}}}
    other = {"uses": "lgtm-hq/lgtm-ci/.github/workflows/new.yaml@abc"}
    documents["workflows/newer"] = {"jobs": {"a": other}}
    guarded, unguarded = _ways(documents)
    assert_that(guarded).is_empty()
    added = {
        name,
        "actions/new",
        "workflows/new",
        "workflows/newer",
        "workflows/deploy-pages",
    }
    added.add("workflows/reusable-deploy-site-with-reports")
    assert_that(unguarded).is_equal_to(added)


def test_the_job_of_a_pull_request_has_no_right_to_publish() -> None:
    """It reads; only the job that is skipped there has more."""
    jobs = yaml.safe_load((ROOT / ".github/workflows" / PAGES).read_text())["jobs"]
    assert_that(jobs["site"]["permissions"]).is_equal_to(
        {"contents": "read", "pages": "read"}
    )
    for name in ("pull_request", "pull_request_target", "merge_group"):
        assert_that(jobs["deploy"]["if"]).contains(f'"{name}"')
    other = yaml.safe_load((ROOT / ".github/workflows" / COMMENT).read_text())["jobs"]
    assert_that(other["publish-site-comment"]["permissions"]).is_equal_to(
        {"contents": "read", "pull-requests": "write"}
    )


def test_a_request_goes_to_the_own_server_and_is_repeated(
    load_script: Callable[[str], ModuleType], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A clear no is an answer; what may pass is asked again."""
    host = load_script("scripts/ci/lib/github_host.py")
    asked: list[str] = []
    waited: list[float] = []
    monkeypatch.setattr(host.time, "sleep", waited.append)
    monkeypatch.setenv("GITHUB_SERVER_URL", "https://acme.ghe.com")

    def refuse(status: int) -> Callable[..., Any]:
        """Return a server that always gives this status; 0 is none."""

        def answer(_: Any, request: Any, timeout: float) -> Any:
            """Note the question."""
            asked.append(request.full_url)
            assert_that(request.unredirected_hdrs).contains_key("Authorization")
            waited.append(timeout)
            if not status:
                raise OSError("no answer")
            raise urllib.error.HTTPError(
                request.full_url, status, "no", Message(), None
            )

        return answer

    for status, times in ((404, 1), (403, 1), (429, 3), (502, 3), (0, 3)):
        asked.clear()
        waited.clear()
        monkeypatch.setattr(urllib.request.OpenerDirector, "open", refuse(status))
        assert_that(host.own("repos/o/r", "t")).is_equal_to((status, b""))
        assert_that(asked).is_equal_to(["https://api.acme.ghe.com/repos/o/r"] * times)
        assert_that(sum(waited)).is_less_than_or_equal_to(35)


def test_the_example_for_a_private_project_has_everything() -> None:
    """Who copies it gets the comment from the start."""
    text = (ROOT / "examples/deploy-pages-private.yml").read_text("utf-8")
    assert_that(text).contains("confirm-public: pages", COMMENT, "pull_request:")
    jobs = yaml.safe_load(text)["jobs"]
    calls = [job for job in jobs.values() if COMMENT in str(job.get("uses"))]
    assert_that(calls[0]["permissions"]["pull-requests"]).is_equal_to("write")
    assert_that(calls[0]["with"]["site-facts"]).contains("outputs.site-facts")
    assert_that(jobs["build"]["permissions"].values()).does_not_contain("write")


def test_merged_pull_request_lookup_paginates_and_declines_truncated(
    tmp_path: Path,
) -> None:
    """Pagination finds matches past 100 PRs and refuses an incomplete list."""
    scene = _scene(tmp_path, "push", confirm_public="pages")
    sha = "c" * 40
    scene.context |= {"github.sha": sha}
    match = {"number": 201, "merged_at": "2026-12-31", "merge_commit_sha": sha}
    noise = [
        {"number": i, "merged_at": "2026-12-31", "merge_commit_sha": "b" * 40}
        for i in range(1, 101)
    ]
    base = f"/commits/{sha}/pulls?per_page=100"
    _say(
        "private",
        (200, PUBLIC_SITE),
        more={base: (200, noise), f"{base}&page=2": (200, [match])},
    )
    _run(scene)
    done, text = _posted(scene, None)
    done = _there(done)
    assert_that(done.context.get("steps.comment.outputs.number", "")).is_equal_to("201")
    assert_that(text).contains("✅ Published")

    # Ten full pages remain incomplete: decline even if page 1 had one match.
    full = [match, *noise[1:]]
    _say("private", (200, PUBLIC_SITE), more={f"/commits/{sha}/pulls": (200, full)})
    scene.root = tmp_path / "truncated"
    done2, text2 = _posted(scene, None)
    done2 = _there(done2)
    assert_that(done2.context.get("steps.comment.outputs.number", "")).is_equal_to("")
    assert_that((text2, done2.steps[POST])).is_equal_to(("", "skipped"))
    assert_that(done2.page).contains("No comment", "too many pull requests")
    assert_that(re.findall(r"^\s+if:.*push", text, re.MULTILINE)).is_empty()

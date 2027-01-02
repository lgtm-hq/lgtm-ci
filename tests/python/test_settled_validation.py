# SPDX-License-Identifier: MIT
"""The failure of a validation is settled on its comment once it is gone (#2241).

The workflow is walked as a runner does, with its own conditions and our own
scripts; only GitHub's answer is a stand-in.
"""

from __future__ import annotations

import io
import json
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping
from email.message import Message as Headers
from pathlib import Path
from types import ModuleType
from typing import Any

import publisher_run as base
import pytest
from assertpy import assert_that
from poster_run import BOT, Posted, comment, post
from workflow_run import Scene, Stand, publish_alone

VALIDATE = "reusable-validate.yml"
REPORT = "reusable-publish-artifact-report.yml"
LOOK = "Look for the failure of an earlier run"
NAME = "Name the validation report"
UPLOAD = "Upload validation report"
LAST = "Recheck harden-runner agent"
REAL = Stand(real=True)
REPORTS = {"Compose report comment": REAL, "Say when there is no report": REAL}
FAILED = "## Doc pins Failed\n\n2 pins are behind."


def _validate(
    root: Path,
    passes: bool,
    earlier: str,
    ends: Mapping[str, str] | None = None,
    **inputs: Any,
) -> Scene:
    """Run the job with a script that passes or not; ``ends`` says how steps end.

    A ``store`` among the inputs has the artifacts of an earlier job.
    """
    store = inputs.pop("store", None)
    given = {"publish_validation_report": True, "job_name": "Doc pins"} | inputs
    given = {"comment_marker": "doc-pins", "script": "check.sh"} | given

    def script(workspace: Path) -> None:
        (workspace / "check.sh").write_text(
            f"#!/bin/sh\necho found it; exit {0 if passes else 3}\n"
        )

    scene = Scene(root, VALIDATE, **given)
    scene.context["github.event.pull_request.number"] = 7.0
    if store is not None:
        scene.store = store
    stands = {
        "Checkout repository": Stand(does=script),
        LOOK: Stand(outputs={"earlier-failure": earlier}),
        "Run validation script": REAL,
        NAME: REAL,
        "Fail on validation errors": REAL,
    } | {step: Stand(end) for step, end in (ends or {}).items()}
    scene.job("validate", stands)
    return scene


def _publishes(scene: Scene) -> dict[str, Any] | None:
    """Return the inputs the publishing job starts with, or None when it does not."""
    job = base.load(VALIDATE)["jobs"]["publish-validation-report"]
    if not base.admitted(job["if"], scene.context):
        return None
    return dict(base.publisher_inputs(job, scene.context, REPORT))


@pytest.mark.parametrize(
    ("passes", "earlier", "after", "posts"),
    [
        (False, "false", "success", True),
        (False, "unknown", "success", True),
        (True, "true", "success", True),
        (True, "true", "failure", False),  # the job failed later: nothing is settled
        (True, "false", "success", False),
        (True, "unknown", "success", True),  # as in a private repository
        (True, "unknown", "failure", False),
        (True, "", "success", True),  # the step that looks gave no answer
    ],
)
def test_a_validation_costs_a_second_job_only_when_there_is_something_to_say(
    tmp_path: Path, passes: bool, earlier: str, after: str, posts: bool
) -> None:
    """After a pass it does not start when there is surely no failure to settle."""
    scene = _validate(tmp_path, passes, earlier, {LAST: after})
    given = _publishes(scene)
    assert_that(given is not None).is_equal_to(posts)
    if given:
        assert_that(given["inputs.resolved"]).is_equal_to(passes)


def test_without_publishing_nobody_looks_and_nothing_is_posted(tmp_path: Path) -> None:
    """The switch of the caller, a fork and another event keep both steps off."""
    job = base.load(VALIDATE)["jobs"]["validate"]
    (look,) = [step for step in job["steps"] if step.get("name") == LOOK]
    fork = {"github.event.pull_request.head.repo.fork": True}
    off: dict[str, Any] = {"publish_validation_report": False}
    cases: list[tuple[dict[str, Any], dict[str, Any]]] = [
        (off, {}),
        ({}, fork),
        ({}, {"github.event_name": "push"}),
    ]
    for number, (inputs, event) in enumerate(cases):
        scene = _validate(tmp_path / str(number), True, "true", **inputs)
        scene.context |= event
        assert_that(base.admitted(look["if"], scene.context)).is_false()
        assert_that(_publishes(scene)).is_none()


def test_the_step_that_has_the_token_runs_before_any_command_of_the_caller() -> None:
    """No other step of the job gets the token by an environment of its own."""
    job = base.load(VALIDATE)["jobs"]["validate"]
    names = [step.get("name") for step in job["steps"]]
    assert_that(names.index(LOOK)).is_less_than(names.index("Run setup commands"))
    holders = [
        s["name"]
        for s in job["steps"]
        if "github.token" in json.dumps(s.get("env") or {})
    ]
    assert_that(holders).is_equal_to([LOOK])
    assert_that(job["permissions"]).is_equal_to({"contents": "read"})


def _publish(root: Path, scene: Scene, there: list[dict[str, Any]]) -> Posted:
    """Run the publishing job and then the real script that posts."""
    given = _publishes(scene) or {}
    done, told = publish_alone(root, REPORT, REPORTS, given, scene.store)
    downloads = done.steps["Download report artifact"] != "skipped"
    assert_that(downloads).is_equal_to(given["inputs.artifact-id"] in scene.store.sent)
    return post(root, told, (done.workspace / told["file"]).read_text("utf-8"), there)


@pytest.mark.parametrize("earlier", ["true", "unknown"])
def test_a_failure_and_then_its_repair_say_so_on_one_comment(
    tmp_path: Path, earlier: str
) -> None:
    """In a private repository the answer is unknown, and the job that posts looks."""
    failed = _publish(tmp_path / "b", _validate(tmp_path / "a", False, "false"), [])
    assert_that(failed.written).contains("POST", "## Doc pins Failed", "found it")
    there = [
        comment(FAILED, "doc-pins", {"login": "someone", "id": 1}),
        comment(FAILED, "doc-pins"),
    ]
    passed = _publish(tmp_path / "d", _validate(tmp_path / "c", True, earlier), there)
    assert_that(passed.written).contains(
        "PATCH", "The check passes now", "Previous runs (1)"
    )
    assert_that(passed.written).contains("2 pins are behind.").does_not_contain("POST")


def test_a_pass_writes_nothing_where_no_failure_of_it_is_shown(tmp_path: Path) -> None:
    """No comment, one of a person, of another check and one that is settled."""
    settled = f"## ✅ Doc pins Passed\n\nfine\n\n{FAILED}"
    person = comment(FAILED, "doc-pins", {"login": "someone", "id": 1})
    bodies = (settled, "## Release Failed\n\nx")
    for number, there in enumerate(
        [[], [person], *([comment(b, "doc-pins")] for b in bodies)]
    ):
        root = tmp_path / str(number)
        posted = _publish(root / "b", _validate(root / "a", True, "unknown"), there)
        assert_that(posted.code).described_as(posted.log).is_equal_to(0)
        assert_that(posted.written).is_empty()


@pytest.mark.parametrize("earlier", ["true", "unknown", ""])
def test_nothing_is_settled_where_the_publisher_cannot_run(
    tmp_path: Path, earlier: str
) -> None:
    """It stops on GitHub Enterprise Server, so a pass must not start it there."""
    scene = _validate(tmp_path, True, earlier)
    for server, starts in {
        "https://github.com": True,
        "https://acme.ghe.com": True,
        "https://git.example.com": False,
        "https://ghe.com.example.com": False,
    }.items():
        scene.context["github.server_url"] = server
        assert_that(_publishes(scene) is not None).is_equal_to(starts)


def test_a_cancelled_run_settles_nothing(tmp_path: Path) -> None:
    """The validation had passed before somebody stopped the run."""
    job = base.load(VALIDATE)["jobs"]["publish-validation-report"]
    for passes, admitted in ((True, False), (False, True)):
        scene = _validate(tmp_path / str(passes), passes, "true")
        scene.context["job.status"] = "cancelled"
        assert_that(base.admitted(job["if"], scene.context)).is_equal_to(admitted)


def test_two_validations_of_one_run_never_swap_their_reports(tmp_path: Path) -> None:
    """Each marker has its own artifact, also when they look alike."""
    like = "a-b-c14cddc0"
    one = _validate(
        tmp_path / "a", False, "false", comment_marker="a/b", job_name="One"
    )
    two = _validate(
        tmp_path / "b",
        False,
        "false",
        comment_marker=like,
        job_name="Two",
        store=one.store,
    )
    assert_that([*two.store]).is_length(2)
    for name, scene in {"One": one, "Two": two}.items():
        written = _publish(tmp_path / name, scene, []).written
        assert_that(written).contains(f"## {name} Failed")


@pytest.mark.parametrize("publishes", [True, False])
@pytest.mark.parametrize("marker", ["validation-report", "doc-pins"])
def test_the_name_of_the_artifact_depends_on_the_marker_alone(
    tmp_path: Path, marker: str, publishes: bool
) -> None:
    """A caller reads it from an output, whether or not a comment is published."""
    scene = _validate(
        tmp_path, False, "", comment_marker=marker, publish_validation_report=publishes
    )
    (name,) = scene.store
    assert_that(scene.context["needs.validate.outputs.report-artifact"]).is_equal_to(
        name
    )
    default = "validation-report"
    end = "" if marker == default else r"-doc-pins-[0-9a-f]{12}"
    assert_that(name).matches(f"^{default}{end}$")


def test_a_failed_upload_never_shows_the_report_of_an_earlier_attempt(
    tmp_path: Path,
) -> None:
    """The artifact of attempt 1 is still there; a later pass settles the notice too."""
    first = _validate(tmp_path / "a", False, "false")
    again = _validate(
        tmp_path / "b", False, "false", {UPLOAD: "failure"}, store=first.store
    )
    assert_that([*again.store]).is_length(1)
    assert_that(again.context.get("needs.validate.outputs.report-artifact")).is_none()
    posted = _publish(tmp_path / "c", again, [comment(FAILED, "doc-pins")])
    assert_that(posted.written).contains(
        "PATCH", "We couldn't download this run's report"
    )
    assert_that(posted.written).does_not_contain("found it")
    shown = posted.written[posted.written.index("## ") :]
    passed = _validate(tmp_path / "d", True, "true")
    settled = _publish(tmp_path / "e", passed, [comment(shown, "doc-pins")])
    assert_that(settled.written).contains("PATCH", "The check passes now")


# What the step that looks answers, for each answer of GitHub.

SHOWN = (
    "<!-- lgtm-ci:pins -->\n<!-- lgtm-ci:history:latest sha=a -->\n"
    "## Doc pins Failed\n\nx"
)
PASSED = (
    SHOWN.replace("## Doc pins Failed", "## ✅ Doc pins Passed")
    + "\n## Doc pins Failed"
)


@pytest.fixture(name="look")
def fixture_look(
    load_script: Callable[[str], ModuleType],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> Callable[..., dict[str, str]]:
    """Return a function that runs the step against pages of comments."""
    script = load_script("scripts/ci/actions/earlier_failure.py")

    def look(pages: list[Any], marker: str = "pins") -> dict[str, str]:
        asked: list[str] = []

        def answer(
            _: object, request: urllib.request.Request, **__: object
        ) -> io.BytesIO:
            asked.append(request.full_url)
            assert_that(request.get_header("Authorization")).is_equal_to(
                "Bearer of-the-job"
            )
            page = pages[len(asked) - 1]
            if isinstance(page, Exception):
                raise page
            return io.BytesIO(json.dumps(page).encode())

        monkeypatch.setattr(urllib.request.OpenerDirector, "open", answer)
        output = tmp_path / "output"
        output.write_text("")
        for name, value in {
            "GITHUB_OUTPUT": str(output),
            "GITHUB_REPOSITORY": "octo-org/octo-repo",
            "GITHUB_SERVER_URL": "https://github.com",
            "GH_TOKEN": "of-the-job",
            "PULL_REQUEST": "7",
            "COMMENT_MARKER": marker,
            "VALIDATION_NAME": "Doc pins",
        }.items():
            monkeypatch.setenv(name, value)
        assert_that(script.main()).is_equal_to(0)
        where = "https://api.github.com/repos/octo-org/octo-repo/issues/7/comments"
        pages_asked = [
            f"{where}?per_page=100&page={n}" for n in range(1, len(asked) + 1)
        ]
        assert_that(asked).is_equal_to(pages_asked)
        return dict(
            line.split("=", 1) for line in output.read_text("utf-8").splitlines()
        )

    return look


def _by(login: str, body: str | None) -> dict[str, Any]:
    """Return a comment of an account."""
    return {"user": {"login": login, "type": "Bot"}, "body": body}


US = str(BOT["login"])


REFUSED = urllib.error.HTTPError("https://x", 403, "no", Headers(), None)
OTHERS = [_by("someone", "hello"), {"user": None, "body": None}]


@pytest.mark.parametrize(
    ("pages", "answer"),
    [
        ([[]], "false"),
        ([[*OTHERS, _by(US, SHOWN)]], "true"),
        ([[_by(US, PASSED)]], "false"),
        ([[_by(US, PASSED), _by(US, SHOWN)]], "true"),
        ([[_by("other-app[bot]", SHOWN)]], "false"),
        ([[_by(US, f"see\n{SHOWN}")]], "false"),
        ([[_by(US, SHOWN.replace("Doc pins", "Release"))]], "false"),
        ([[_by(US, "<!-- lgtm-ci:pins -->\nplain")]], "false"),
        ([[_by(US, SHOWN.replace("pins -->", "pins-2 -->"))]], "false"),
        ([OTHERS * 50, [_by(US, SHOWN)]], "true"),
        ([OTHERS * 50] * 20, "unknown"),
        ([REFUSED], "unknown"),
        ([OTHERS * 50, OSError("gone")], "unknown"),
        ([{"message": "odd"}], "unknown"),
    ],
)
def test_the_step_finds_a_failure_that_is_still_shown(
    look: Callable[..., dict[str, str]],
    capsys: pytest.CaptureFixture[str],
    pages: list[Any],
    answer: str,
) -> None:
    """Where GitHub does not say, the answer is unknown and the log tells it."""
    assert_that(look(pages)["earlier-failure"]).is_equal_to(answer)
    log = capsys.readouterr().out
    assert_that(log.startswith("Not known whether")).is_equal_to(answer == "unknown")
    assert_that("(HTTP 403)" in log).is_equal_to(pages == [REFUSED])


def test_the_first_line_is_read_as_the_poster_reads_it(
    look: Callable[..., dict[str, str]],
) -> None:
    """It ends at a line feed alone, and one carriage return before it is dropped."""
    marker = "pins\u2028docs"
    for body, answer in {
        SHOWN.replace("pins -->", f"{marker} -->", 1): "true",
        SHOWN.replace("pins -->", f"{marker} -->", 1).replace("\n", "\r\n"): "true",
        SHOWN.replace("pins -->", f"{marker} -->\r\r", 1): "false",
    }.items():
        assert_that(look([[_by(US, body)]], marker)["earlier-failure"]).is_equal_to(
            answer
        )


def test_the_name_of_an_artifact_has_only_letters_it_may_have(
    load_script: Callable[[str], ModuleType],
) -> None:
    """A digest of all characters tells apart what looks the same then."""
    name = load_script("scripts/ci/actions/validation_artifact.py").artifact
    names = [name(marker) for marker in ("a/b", "a:b", "a-b", "", "ü" * 300, "x" * 300)]
    assert_that({*names}).is_length(len(names))
    for one in names:
        assert_that(one).matches(
            r"^validation-report-[A-Za-z0-9._-]{0,60}-[0-9a-f]{12}$"
        )


def test_settlement_forwards_runner_override(tmp_path: Path) -> None:
    """Passing private PR settlement stays on the caller's runner."""
    scene = _validate(
        tmp_path,
        passes=True,
        earlier="unknown",
        runner_image="self-hosted-linux",
    )
    given = _publishes(scene) or {}
    assert_that(given).contains_entry({"inputs.runner-image": "self-hosted-linux"})


def test_settlement_forwards_the_callers_hosts_and_not_its_preset(
    tmp_path: Path,
) -> None:
    """Enterprise Cloud hosts reach the report job; its preset stays github-minimal."""
    hosts = "acme.ghe.com:443 api.acme.ghe.com:443"
    scene = _validate(
        tmp_path,
        passes=True,
        earlier="unknown",
        allowed_endpoints=hosts,
        allowed_endpoints_mode="append",
        egress_preset="github-tooling",
    )
    given = _publishes(scene) or {}
    assert_that(given).contains_entry({"inputs.allowed-endpoints": hosts})
    assert_that(given).contains_entry({"inputs.allowed-endpoints-mode": "append"})
    minimal = {"inputs.egress-preset": "github-minimal"}
    assert_that(given).contains_entry(minimal)

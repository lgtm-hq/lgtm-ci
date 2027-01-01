# SPDX-License-Identifier: MIT
"""The comment and the page of the run are one text, byte for byte (#2209).

Each run goes through the steps of its real workflow. Some page of it must have the very
text that is posted, once. The poster's own test (``test_post_pr_comment_fields.bats``)
shows that it puts nothing between that text and the marker or the history.
"""

from __future__ import annotations

import io
import json
import re
from collections.abc import Callable
from contextlib import redirect_stdout
from hashlib import sha256
from pathlib import Path
from types import ModuleType
from typing import Any

import publisher_run
import pytest
import report_scenes as scenes
from assertpy import assert_that
from test_report_render_limits import at_the_limits
from workflow_run import Done, Scene, Stand

from report import examples, publish, view  # isort: skip
from report.accepted import Accepted, Arrived  # isort: skip
from report.given import Given  # isort: skip

FIELDS = {
    "comment_fields": "Environment: staging\nno colon\nTeam: d\u00f6cs \U0001f680"
}
LATE = {"Recheck harden-runner agent": Stand("failure")}
MATRICES = tuple(name for name, one in scenes.LANGUAGES.items() if one.matrix[0])
Play = Callable[[Path], scenes.Play]


def _plays(language: str) -> dict[str, Play]:
    """Return the runs of one test job in this language."""
    own = scenes.LANGUAGES[language]
    covered = {"coverage": language in scenes.WITH_COVERAGE}
    stopped = {own.setup: Stand("failure"), own.step: Stand("skipped")}

    def run(case: str, stands: Any = None, **inputs: Any) -> Play:
        """Return one run that is played later."""
        return lambda root: scenes.play(
            root, language, case, stands=stands, **FIELDS, **inputs
        )

    flaky = {f"{language}: flaky": run("flaky")}
    there = (scenes.RUNNERS / own.tool / "flaky").is_dir()
    return (flaky if there else {}) | {
        f"{language}: passed": run("passed", **covered),
        f"{language}: failed": run("failed", **covered),
        f"{language}: no file of the tool": run("passed", {own.step: Stand("failure")}),
        f"{language}: set-up failed": run("passed", stopped),
        f"{language}: failed after its report": run("passed", LATE),
    }


def _several(language: str) -> dict[str, Play]:
    """Return the runs of a workflow with a matrix."""

    def lost(root: Path) -> scenes.Play:
        """Play a job whose record never arrived."""
        stands = {"Upload test record": Stand("failure")}
        return scenes.play(root, language, "passed", stands=stands, **FIELDS)

    def broken(stands: dict[str, Stand]) -> Play:
        """Return a green matrix whose collecting job ends in another way."""
        return lambda root: scenes.play(
            root, language, "passed", "passed", collector=stands, **FIELDS
        )

    def unprepared(root: Path) -> scenes.Play:
        """Play a run that stopped before there was a matrix."""
        own = scenes.LANGUAGES[language]
        scene = Scene(root, own.workflow, **{**own.inputs, **FIELDS})
        if language == "python":
            scene.job("validate-inputs", {})
            scene.context["needs.validate-inputs.outputs.package-manager"] = "uv"
        scene.job("prepare", {own.matrix[1]: Stand("failure")})
        tests = [done for done in [scene.job(own.test)] if done]
        return scenes.Play(scene, tests, scene.job(own.collect), scene.publish())

    return {
        f"{language}: two versions": lambda root: scenes.play(
            root, language, "passed", "failed", **FIELDS
        ),
        f"{language}: record lost": lost,
        f"{language}: the collector failed at its end": broken(LATE),
        f"{language}: the collector got no record": broken(
            {"Wait for and download test records": Stand("failure")}
        ),
        f"{language}: the collector was cancelled": broken(
            {"Checkout and harden": Stand("cancelled")}
        ),
        f"{language}: no matrix": unprepared,
    }


def _coverage(root: Path) -> scenes.Play:
    """Play the workflow that has coverage and no tests."""
    scene = Scene(root, "reusable-coverage.yml", threshold=80.0, **FIELDS)
    source = scenes.RUNNERS / "pytest/passed/coverage.json"

    def lay(workspace: Path) -> None:
        """Leave the merged file."""
        (workspace / "merged-coverage.json").write_bytes(source.read_bytes())

    merged = {"merged-coverage-file": "merged-coverage.json", "merged-format": "json"}
    done = scene.job("coverage", {"Collect coverage": Stand(outputs=merged, does=lay)})
    posting = [name for name in scene.job_names() if name.startswith("publish-")]
    return scenes.Play(scene, [done] if done else [], None, scene.publish(posting[-1]))


def _shards(*cases: str, **more: Any) -> Play:
    """Return a run of shell shards that is played later."""
    return lambda root: scenes.shards(root, *cases, **more, **FIELDS)


PLAYS: dict[str, Play] = {
    **{name: one for lang in scenes.LANGUAGES for name, one in _plays(lang).items()},
    **{name: one for lang in MATRICES for name, one in _several(lang).items()},
    "shards: passed": _shards("passed", "passed"),
    "shards: failed": _shards("passed", "failed"),
    "shards: one lost": _shards("passed", "passed", lose=(1,)),
    "playwright: no report uploaded": lambda root: scenes.play(
        root, "playwright", "failed", upload_report=False, **FIELDS
    ),
    "coverage alone": _coverage,
}


def _pages(played: scenes.Play) -> list[str]:
    """Return the page of every job of a run."""
    jobs = [*played.tests, played.collected, played.published]
    return [done.page for done in jobs if done]


@pytest.mark.parametrize("name", PLAYS)
def test_a_page_has_the_text_of_the_comment(tmp_path: Path, name: str) -> None:
    """Once, and with the fields of the caller, which the poster does not add again."""
    played = PLAYS[name](tmp_path)
    comment = played.scene.comment or ""
    assert_that(comment).contains("| \U0001f30d **Environment** | staging |")
    assert_that(comment).contains("no colon found", "d\u00f6cs \U0001f680")
    # A late failure adds a line of its own below the report, never inside it.
    having = [page for page in _pages(played) if page.startswith(comment)]
    assert_that(having).described_as(name).is_length(1)
    assert_that(played.scene.posted["COMMENT_FIELDS_STYLE"]).is_equal_to("none")


@pytest.mark.parametrize("language", ["python", "shell", "playwright"])
@pytest.mark.parametrize("off", ["input", "fork"])
def test_without_a_comment_the_page_has_the_same(
    tmp_path: Path, language: str, off: str
) -> None:
    """Who switches comments off, or cannot have them, loses nothing."""
    cases = ("passed", "failed") if language == "python" else ("failed",)
    told = scenes.play(tmp_path / "on", language, *cases, **FIELDS)
    fork = "github.event.pull_request.head.repo.fork"
    with pytest.MonkeyPatch.context() as patch:
        if off == "fork":
            patch.setitem(publisher_run.PULL_REQUEST, fork, True)
        more = {"publish_test_summary": False} if off == "input" else {}
        quiet = scenes.play(tmp_path / "off", language, *cases, **FIELDS, **more)
    assert_that(quiet.published).is_none()
    assert_that(quiet.scene.comment).is_none()
    # These are two runs, and one can end a minute later than the other.
    moment = re.compile(r"\d+ \w{3} \d{4}, \d{2}:\d{2} UTC")
    pages = [moment.sub("then", page) for page in _pages(quiet)]
    assert_that(pages).contains(moment.sub("then", told.scene.comment or ""))


def _found() -> dict[str, publish.Found]:
    """Return every example, and a report that has to be shortened."""
    found = {
        example.title: publish.Found(
            tuple(view.line_up(example.records, example.ended)), None, []
        )
        for example in (*examples.examples(), *examples.several())
    }
    names = tuple(f"job {number:03d}" for number in range(256))
    found["too long"] = publish.Found(
        tuple(view.line_up(at_the_limits(names))), None, []
    )
    return found


FOUND = _found()


@pytest.mark.parametrize("title", FOUND)
def test_every_example_is_one_text_for_both_places(
    load_script: Callable[[str], ModuleType],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    title: str,
) -> None:
    """Made once; the page gets it unless a job has this very text there already."""
    script = load_script("scripts/ci/actions/results_report.py")
    monkeypatch.setattr(publish, "entries", lambda _: FOUND[title])
    page, comment = tmp_path / "page.md", tmp_path / "comment.md"
    env = {
        "COMMENT_EXTRAS": "skipped",
        "COMMENT_FIELDS": FIELDS["comment_fields"],
        "COMMENT_OUTPUT": str(comment),
        "GITHUB_REPOSITORY": "octo-org/octo-repo",
        "GITHUB_SERVER_URL": "https://github.com",
        "GITHUB_STEP_SUMMARY": str(page),
        "GITHUB_WORKSPACE": str(tmp_path),
        "PAGE": "true",
        "RESULTS_DIR": str(tmp_path / "records"),
    }
    said = io.StringIO()
    with redirect_stdout(said):
        assert_that(script.main(["report"], env)).described_as(said).is_equal_to(0)
    text = comment.read_bytes()
    assert_that(page.read_bytes()).is_equal_to(text)
    assert_that(text.decode("utf-8")).contains("staging")
    assert_that(b"Shortened" in text).is_equal_to(title == "too long")

    for choice in ("false", ""):
        page.unlink(missing_ok=True)
        with redirect_stdout(said):
            script.main(["report"], env | {"PAGE": choice})
        assert_that(page.exists()).described_as(choice).is_false()


def _proofs(text: str) -> dict[str, tuple[bytes, bool]]:
    """Return what can lie in the file with the proof, and whether it is one."""
    right = sha256(f"7\n2\n{text}".encode()).hexdigest().encode()
    return {
        "right": (right, True),
        "nothing": (b"", False),
        "more than a digest": (right + b"\n", False),
        "a digest and a book": (right + b"x" * 10_000, False),
        "only its start": (right[:-1], False),
        "another text": (sha256(b"7\n2\nother").hexdigest().encode(), False),
        "another attempt": (
            sha256(f"7\n1\n{text}".encode()).hexdigest().encode(),
            False,
        ),
        "another run": (sha256(f"8\n2\n{text}".encode()).hexdigest().encode(), False),
        "no run": (sha256(f"2\n{text}".encode()).hexdigest().encode(), False),
        "no text at all": (b"\xff\xfe", False),
    }


@pytest.mark.parametrize("name", _proofs(""))
def test_only_the_exact_proof_leaves_a_page_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    """Beside an accepted record or from the collector; in doubt it is written."""
    content, proves = _proofs("text")[name]
    env = {"GITHUB_RUN_ID": "7", "GITHUB_RUN_ATTEMPT": "2"}
    env |= {"GITHUB_WORKSPACE": str(tmp_path)}
    said = content.decode("utf-8", "replace")
    assert_that(publish.on_page(Given(env), "text")).is_false()
    # What a workflow hands over has no blanks around it.
    told = proves or name == "more than a digest"
    assert_that(publish.on_page(Given(env | {"PAGE_PROOF": said}), "text")).is_equal_to(
        told
    )
    call = Arrived(folders={"one": tmp_path})
    monkeypatch.setattr(publish, "accepted", lambda *_: Accepted(calls=[call]))
    given = Given(env | {"RESULTS_DIR": "records"})
    assert_that(publish.on_page(given, "text")).is_false()
    (tmp_path / publish.PAGE).write_bytes(content)
    assert_that(publish.on_page(given, "text")).is_equal_to(proves)
    (tmp_path / publish.PAGE).unlink()
    (tmp_path / publish.PAGE).mkdir()
    assert_that(publish.on_page(given, "text")).is_false()


def _own_matrix(root: Path) -> Scene:
    """Return a run whose caller ran two versions with our action, and posts them."""
    scene = Scene(root, "reusable-test-e2e.yml")
    for version in ("3.12", "3.13"):

        def lay(workspace: Path) -> None:
            """Leave the file of a real run."""
            source = scenes.RUNNERS / "pytest/passed/pytest-report.json"
            (workspace / "report.json").write_bytes(source.read_bytes())

        done = scene.action(
            "pytest-results",
            {},
            lay,
            report="report.json",
            matrix_key="python-version",
            matrix_value=version,
        )
        record = done.workspace / done.outputs["results-json"]
        scene.store[f"pytest-results-{version}"] = record.parent
    return scene


def _direct(scene: Scene, *, matrix: bool) -> Done:
    """Call the workflow that posts for the results of the caller's own jobs."""
    versions = [{"python-version": one} for one in ("3.12", "3.13")]
    given = {"test-suite-name": "Unit", "comment-marker": "unit"}
    given |= {"results-artifact-pattern": "pytest-results-*", "job-result": "success"}
    if matrix:
        given |= {
            "report-matrix": json.dumps({"include": versions}),
            "report-matrix-key": "python-version",
        }
    return scene.post(publisher_run.publisher_inputs({"with": given}, {}))


@pytest.mark.parametrize("matrix", [True, False])
def test_a_direct_call_always_has_its_page(tmp_path: Path, matrix: bool) -> None:
    """Nobody else has the report of both jobs; a file by chance proves nothing."""
    scene = _own_matrix(tmp_path)
    done = _direct(scene, matrix=matrix)
    assert_that(done.page).is_equal_to(scene.comment).contains("3.12", "3.13")
    proof = sha256(f"{publisher_run.RUN_ID}\n1\n{done.page}".encode()).hexdigest()
    stray = scene.store["pytest-results-3.12"] / "unrelated"
    stray.mkdir()
    (stray / publish.PAGE).write_text(proof)
    assert_that(_direct(scene, matrix=matrix).page).is_equal_to(done.page)


@pytest.mark.parametrize("cases", [("passed",), ("passed", "failed")])
def test_the_posting_job_alone_started_again_writes_its_page(
    tmp_path: Path, cases: tuple[str, ...]
) -> None:
    """The pages of the first attempt are not those of the second one."""
    played = scenes.play(tmp_path, "python", *cases, **FIELDS)
    first = played.published
    played.scene.context["github.run_attempt"] = "2"
    second = played.scene.publish()
    assert_that(first and first.page).is_equal_to("")
    assert_that(second.page if second else None).is_equal_to(played.scene.comment)

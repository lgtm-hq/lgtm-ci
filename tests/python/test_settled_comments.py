# SPDX-License-Identifier: MIT
"""A comment whose problem is gone is edited, never deleted or left standing (#2241).

The publishers are walked as a runner does, with their own conditions and our own
scripts. What they hand over goes to the real script that posts.
"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path
from typing import Any

import publisher_run as base
import pytest
from assertpy import assert_that
from poster_run import SCRIPTS, Posted, comment, post
from workflow_run import Done, Stand, publish_alone

REPORT = "reusable-publish-artifact-report.yml"
PREVIEW = "reusable-publish-artifact-preview.yml"
TITLE = "reusable-semantic-pr-title.yml"
REAL = Stand(real=True)
REPORTS = {"Compose report comment": REAL, "Say when there is no report": REAL}
PREVIEWS = {
    "Compose artifact preview comment": REAL,
    "Say when there is no preview": REAL,
}
POSTS = {REPORT: "Publish report comment", PREVIEW: "Publish artifact preview comment"}
FAILED = "## Doc pins Failed\n\n2 pins are behind."
GONE = {"inputs.resolved": True, "inputs.title": "Doc pins", "inputs.marker": "m"}


def _report(root: Path, text: str | None, **given: Any) -> tuple[Done, dict[str, str]]:
    """Publish a report that says this; None is an artifact that cannot be had."""

    def lay(workspace: Path) -> None:
        (workspace / "lint.md").write_text(text or "")

    got = Stand("failure") if text is None else Stand(does=lay)
    inputs = {"artifact-name": "lint", "report-file": "lint.md", "marker": "m"} | given
    named = {key if "." in key else f"inputs.{key}": one for key, one in inputs.items()}
    stands = REPORTS | {"Download report artifact": got}
    published: tuple[Done, dict[str, str]]
    published = publish_alone(root, REPORT, stands, named)
    return published


def _settle(root: Path, there: str, name: str = "Doc pins", **more: Any) -> Posted:
    """Say that the problem of a check is gone, over a comment that is there."""
    given = GONE | {"inputs.title": name}
    done, told = publish_alone(root, REPORT, REPORTS, given)
    text = (done.workspace / told["file"]).read_text("utf-8")
    return post(root, told, text, [comment(there)], **more)


def test_a_problem_that_is_gone_is_said_without_a_report(tmp_path: Path) -> None:
    """The caller says so; then nothing is downloaded, and nothing is warned about."""
    done, told = publish_alone(tmp_path, REPORT, REPORTS, GONE)
    assert_that(told["history-summary"]).is_equal_to("passed")
    assert_that(done.steps["Download report artifact"]).is_equal_to("skipped")
    assert_that(done.steps["Warn on missing artifact"]).is_equal_to("skipped")
    text = (done.workspace / told["file"]).read_text("utf-8")
    assert_that(text).starts_with("## ✅ Doc pins Passed\n").contains(
        "The check passes now"
    )
    posted = post(tmp_path, told, text, [comment(FAILED)])
    assert_that(posted.code).described_as(posted.log).is_equal_to(0)
    assert_that(posted.written).contains(
        "PATCH", text.strip(), "Previous runs (1)", FAILED
    )


@pytest.mark.parametrize("raw", [True, False])
@pytest.mark.parametrize(
    ("text", "mode", "says"),
    [
        ("## Mine\n\nfound\n", "upsert", "found"),
        ("", "settle", "No report was published for this run"),
        (" \n\t\n", "settle", "No report was published for this run"),
        ("\u00a0\u2028\n", "settle", "No report was published for this run"),
        (None, "settle", "We couldn't download this run's report"),
    ],
)
def test_a_report_that_is_missing_is_said_on_a_comment_that_is_there(
    tmp_path: Path, text: str | None, mode: str, says: str, raw: bool
) -> None:
    """Nothing of it says that the run was good, whatever the job before it says."""
    done, told = _report(tmp_path, text, raw=raw, **{"upstream-result": "success"})
    assert_that(done.result).is_equal_to("success")
    assert_that(told["mode"]).is_equal_to(mode)
    assert_that(told).does_not_contain_key("delete-on-empty")
    said = (done.workspace / told["file"]).read_text("utf-8")
    assert_that(said).contains(says)
    if mode == "settle":
        assert_that(said.lower()).does_not_contain("passe")
        assert_that(post(tmp_path, told, said).written).is_empty()


@pytest.mark.parametrize("locale", ["C", "en_US.UTF-8"])
@pytest.mark.parametrize("raw", ["true", "false"])
def test_what_is_blank_does_not_depend_on_the_runner(
    tmp_path: Path, raw: str, locale: str
) -> None:
    """A frame around a blank report would say that it passed."""
    for text, empty in {
        "\u00a0\n": True,
        "\u2003\u200b\n": True,
        "\u00a0é\n": False,
    }.items():
        (tmp_path / "lint.md").write_text(text, "utf-8")
        own = {"REPORT_FILE": "lint.md", "COMMENT_OUTPUT": "said.md", "RAW": raw}
        own |= {"TITLE": "Lint", "UPSTREAM_RESULT": "success", "LC_ALL": locale}
        script = ["bash", str(SCRIPTS / "compose-artifact-report-comment.sh")]
        subprocess.run(script, cwd=tmp_path, env=dict(os.environ) | own, check=True)
        said = (tmp_path / "said.md").read_text("utf-8")
        assert_that(said == "").described_as(repr(said)).is_equal_to(empty)


@pytest.mark.parametrize(
    ("address", "mode", "says"),
    [
        ("https://github.com/o/r/actions/runs/1/artifacts/2", "upsert", "artifacts/2"),
        ("", "settle", "No preview was published for this run"),
        ("javascript:alert(1)", "settle", "The preview of this run is not linked"),
    ],
)
def test_a_preview_that_is_missing_is_said_without_a_link(
    tmp_path: Path, address: str, mode: str, says: str
) -> None:
    """An earlier run keeps one line, without the link that may no longer work."""
    given = {
        "inputs.artifact-name": "site",
        "inputs.artifact-url": address,
        "inputs.marker": "m",
    }
    done, told = publish_alone(tmp_path, PREVIEW, PREVIEWS, given)
    assert_that(told["mode"]).is_equal_to(mode)
    assert_that(told).does_not_contain_key("delete-on-empty")
    said = (done.workspace / told["file"]).read_text("utf-8")
    assert_that(said).contains(says)
    assert_that("](" in said).is_equal_to(mode == "upsert")
    assert_that(said).does_not_contain("javascript")
    written = post(
        tmp_path, told, said, [comment("[old](https://x.example/1)")]
    ).written
    assert_that(written).contains("- Earlier run · preview").does_not_contain(
        "x.example"
    )


NOT_OURS: list[dict[str, Any]] = [
    {"github.event_name": "push", "github.event.pull_request.number": None},
    {"github.event_name": "merge_group", "github.event.pull_request.number": None},
    {"github.event.pull_request.head.repo.full_name": "someone/octo-repo"},
]


@pytest.mark.parametrize("event", NOT_OURS)
def test_a_notice_is_only_for_the_pull_request_of_the_event(
    tmp_path: Path, event: dict[str, Any]
) -> None:
    """For a push the poster would look for one; a report is posted there as before."""
    empty = {"inputs.artifact-name": "site", "inputs.marker": "m"} | event
    done, _ = publish_alone(tmp_path / "a", PREVIEW, PREVIEWS, empty)
    assert_that(done.steps[POSTS[PREVIEW]]).is_equal_to("skipped")
    done, _ = _report(tmp_path / "b", None, **event)
    assert_that(done.steps[POSTS[REPORT]]).is_equal_to("skipped")
    done, _ = _report(tmp_path / "c", "## Mine", **event)
    assert_that(done.steps[POSTS[REPORT]]).is_equal_to("success")


def test_a_run_of_an_older_commit_writes_over_nothing(tmp_path: Path) -> None:
    """Both publishers and both steps of the title ask for the newest commit."""
    posted = _settle(tmp_path / "a", FAILED, head="c" * 40)
    assert_that((posted.code, posted.written)).is_equal_to((0, ""))
    assert_that(posted.log).contains("Replaced by a newer commit")
    for name in (REPORT, PREVIEW, TITLE):
        (job,) = base.load(name)["jobs"].values()
        uses = [one for one in job["steps"] if "post-pr-comment" in one.get("uses", "")]
        assert_that(uses).is_not_empty()
        for step in uses:
            assert_that(step["with"]["skip-outdated-commit"]).is_equal_to("true")


STAMP = "<!-- lgtm-ci:history:latest sha=a run=1 attempt=1 number=1 at=x -->\n"
BOX = (
    "> [!WARNING]\n> **⚠️ We couldn't download this run's report** · "
    "Check the run log for details."
)
NONE = "> [!NOTE]\n> **ℹ️ No report was published for this run**"
BEFORE = (
    "\n\n---\n\n<details><summary>🕘 Previous runs (1)</summary>\n\n"
    f"<!-- lgtm-ci:history:start -->\n\n{FAILED}\n\n{BOX}\n\n</details>"
)
NOTICE = "## ℹ️ Doc pins Failed\n\n"


@pytest.mark.parametrize(
    ("there", "settles"),
    [
        (FAILED, True),
        (STAMP + FAILED, True),
        (STAMP + FAILED.replace("\n", "\r\n"), True),
        (f"{STAMP}  \n\n{FAILED}", True),
        (f"{NOTICE}{BOX}", True),
        (f"{STAMP}{NOTICE}{NONE}{BEFORE}", True),
        (f"{STAMP}{NOTICE}All is well.\n\n---\n\n{NONE}\n\nmore", False),
        (f"{STAMP}All is well.{BEFORE.replace(BOX, NONE)}", False),
        (f"{STAMP}{NOTICE}**Team:** docs\n\n{BOX}{BEFORE}", True),
        # The icon is part of another check's name.
        (f"{NOTICE}2 pins are behind.", False),
        (f"{NOTICE}```\n{BOX}\n```", False),
        (f"{STAMP}{NOTICE}2 pins are behind.{BEFORE}", False),
        # Only an example, or an earlier run.
        (f"# Checks passed\n\n```text\n{FAILED}\n```", False),
        ("    ## Doc pins Failed", False),
        (f"{STAMP}All is well.{BEFORE}", False),
        (f"{STAMP}{STAMP}{FAILED}", False),
        ("## Release Failed\n\nfound", False),
        (f"## ✅ Doc pins Passed\n\nfine\n\n{FAILED}", False),
        ("Doc pins Failed", False),
    ],
)
def test_only_the_open_failure_of_this_check_is_settled(
    tmp_path: Path, there: str, settles: bool
) -> None:
    """A comment of another check or one that is settled stays, with its history."""
    posted = _settle(tmp_path, there)
    assert_that(posted.code).described_as(posted.log).is_equal_to(0)
    assert_that("PATCH" in posted.written).is_equal_to(settles)


@pytest.mark.parametrize("text", [None, ""])
def test_a_long_name_is_not_taken_for_another_that_begins_alike(
    tmp_path: Path, text: str | None
) -> None:
    """Both notices of a failed check have a digest of the whole name then."""
    one, two = (f"{'x' * 190}{end}" for end in ("One", "Two"))
    done, told = _report(tmp_path / "a", text, title=f"{one} Failed")
    shown = (done.workspace / told["file"]).read_text("utf-8")
    assert_that(shown.splitlines()[0]).ends_with(" Failed")
    assert_that(_settle(tmp_path / "b", shown, two).written).is_empty()
    assert_that(_settle(tmp_path / "c", shown, one).written).contains("PATCH")


def test_a_name_that_fits_has_no_digest(tmp_path: Path) -> None:
    """The heading of a notice has room for 190 characters of it."""
    name = "x" * 190
    done, told = _report(tmp_path, None, title=f"{name} Failed")
    shown = (done.workspace / told["file"]).read_text("utf-8")
    assert_that(shown.splitlines()[0]).is_equal_to(f"## ℹ️ {name} Failed")


#: A file in a place that is refused. On macOS a descriptor stays under /dev; on Linux
#: it leads to the file it was opened from, which may be permitted.
REFUSED = "/proc/version" if Path("/proc/version").is_file() else "/dev/fd/8"


@pytest.mark.parametrize("mode", ["settle", "update"])
def test_a_refused_file_is_red_in_every_mode(tmp_path: Path, mode: str) -> None:
    """Neither its text nor its name may be taken for a fault that can wait."""
    (tmp_path / "harmless").write_text("harmless")
    (tmp_path / "body").write_text("x")
    own = {"PATH": os.environ["PATH"], "MODE": mode, "RUNNER_TEMP": str(tmp_path)}
    own |= {"GITHUB_OUTPUT": str(tmp_path / "output")}
    posts = own | {"STEP": "post", "GH_TOKEN": "x", "BODY_FILE_GIVEN": "true"}
    cases = {
        "under /proc, /sys or /dev": own
        | {"STEP": "load-file", "COMMENT_FILE": REFUSED},
        "is not the file the load step wrote": posts
        | {"BODY_SNAPSHOT_STATE": "ok", "BODY_SNAPSHOT": str(tmp_path / "body")},
        "reported no state": posts,
        "has an unknown state": posts | {"BODY_SNAPSHOT_STATE": "odd"},
    }
    command = (
        f"exec 8<'{tmp_path / 'harmless'}'; bash '{SCRIPTS / 'post-pr-comment.sh'}'"
    )
    for why, env in cases.items():
        done = subprocess.run(
            ["bash", "-c", command],
            env=env,
            capture_output=True,
            check=False,
            text=True,
        )
        assert_that(done.returncode).described_as(done.stdout).is_equal_to(3)
        assert_that(done.stdout + done.stderr).contains(why, "::error::")
        assert_that(done.stdout).does_not_contain("::warning::")


NAMES = ["Pins & `locks` <b> @octo #7 _x_", "✨ Pins", "x" * 250, f"📍{'x' * 219}"]


@pytest.mark.parametrize("name", NAMES)
def test_a_settled_comment_is_left_alone_under_any_name(
    tmp_path: Path, name: str
) -> None:
    """A long name is shortened before the word that says how the check ended."""
    given = GONE | {"inputs.title": name}
    done, told = publish_alone(tmp_path, REPORT, REPORTS, given)
    said = (done.workspace / told["file"]).read_text("utf-8")
    assert_that(said.splitlines()[0]).ends_with(" Passed")
    assert_that(post(tmp_path, told, said, [comment(said)]).written).is_empty()


@pytest.mark.parametrize("name", NAMES)
def test_a_failure_is_found_under_any_name(tmp_path: Path, name: str) -> None:
    """Its report is sanitised twice; a notice has a heading of its own."""
    done, told = _report(tmp_path / "n", None, title=f"{name} Failed")
    shown = (done.workspace / told["file"]).read_text("utf-8")
    assert_that(_settle(tmp_path / "m", shown, name).written).contains("PATCH")
    (tmp_path / "check.sh").write_text("#!/bin/sh\nexit 3\n")
    (tmp_path / "output").touch()
    own = {
        "SCRIPT_PATH": "check.sh",
        "VALIDATION_NAME": name,
        "GITHUB_OUTPUT": "output",
    }
    script = ["bash", str(SCRIPTS / "run-validate-script.sh")]
    subprocess.run(script, cwd=tmp_path, env=dict(os.environ) | own, check=True)
    made = (tmp_path / "validation-report.md").read_text("utf-8")
    more = {"raw": True, "raw-sanitize": "report"}
    done, told = _report(tmp_path / "a", made, **more)
    shown = (done.workspace / told["file"]).read_text("utf-8")
    assert_that(_settle(tmp_path / "b", shown, name).written).contains("PATCH")


@pytest.mark.parametrize("fails", ["/comments?", "PATCH", "/pulls/7"])
def test_what_cannot_be_settled_is_one_warning(tmp_path: Path, fails: str) -> None:
    """A report that cannot be posted still turns its job red."""
    posted = _settle(tmp_path / "a", FAILED, fails=fails)
    assert_that((posted.code, posted.written)).is_equal_to((0, ""))
    said = re.findall(r"^::(\w+)", posted.log, re.M)
    assert_that(said).described_as(posted.log).is_equal_to(["warning"])
    _, told = _report(tmp_path / "b", "## Mine")
    assert_that(
        post(tmp_path / "b", told, "x", [comment("y")], fails=fails).code
    ).is_equal_to(1)


@pytest.mark.parametrize(
    ("fails", "runs"),
    [("pr view", "Detect PR number"), ("lgtm-ci-comment", "Load test summary body")],
)
def test_settle_fails_in_no_step_of_the_action(
    tmp_path: Path, fails: str, runs: str
) -> None:
    """One warning, and the steps after it are skipped; any other mode fails there."""
    push = {"github.event_name": "push", "github.event.pull_request.number": None}
    event = push if fails == "pr view" else None
    for mode, code, outcome in (("settle", 0, "success"), ("upsert", 1, "failure")):
        root = tmp_path / mode
        root.mkdir()
        told = {"marker": "m", "mode": mode}
        posted = post(root, told, "new", [comment("old")], fails=fails, event=event)
        assert_that((posted.code, posted.written)).is_equal_to((code, ""))
        assert_that(posted.steps[runs]).is_equal_to(outcome)
        after = [*posted.steps.values()][[*posted.steps].index(runs) + 1 :]
        assert_that({*after}).is_equal_to({"skipped"})
        said = re.findall(r"^::(\w+)", posted.log, re.M)
        assert_that(said).is_equal_to(["error" if code else "warning"])


@pytest.mark.parametrize("mode", ["upsert", "settle"])
def test_a_comment_on_the_title_is_only_for_the_title_it_judged(
    tmp_path: Path, mode: str
) -> None:
    """Somebody may edit it while the comments are read; the new run says the rest."""
    told = {"marker": "m", "mode": mode, "expected-title": '"fix: it"'}
    there = [comment("old")]
    for number, (title, writes) in enumerate(
        {"fix: it": True, "fix: that": False}.items()
    ):
        root = tmp_path / str(number)
        root.mkdir()
        posted = post(root, told, "new", there, title=title)
        assert_that(posted.code).described_as(posted.log).is_equal_to(0)
        assert_that("PATCH" in posted.written).is_equal_to(writes)
    assert_that(posted.log).contains("The title was changed")


def test_a_right_title_changes_only_a_comment_that_is_there() -> None:
    """It hands over what a wrong one does, and that no comment is made or deleted."""
    job = base.load(TITLE)["jobs"]["semantic-title"]
    wrong, right = (
        step["with"]
        for step in job["steps"]
        if step.get("uses", "").endswith("/post-pr-comment")
    )
    assert_that(right).is_equal_to({**wrong, "mode": "settle"})
    assert_that(right["expected-title"]).contains("steps.title.outputs.title")


@pytest.mark.parametrize("doc_pins_first", [True, False])
def test_settling_one_check_leaves_unrelated_same_marker_comment_alone(
    tmp_path: Path, doc_pins_first: bool
) -> None:
    """Both comment orderings update only the matching check and delete no other."""
    doc_fail = "## Doc pins Failed\n\n2 pins are behind."
    rel_fail = "## Release Failed\n\nVersion check failed."
    if doc_pins_first:
        comments = [
            comment(doc_fail) | {"id": 10},
            comment(rel_fail) | {"id": 20},
            comment(doc_fail) | {"id": 30},
        ]
        keep_id, dup_id, other_id = 30, 10, 20
    else:
        comments = [
            comment(rel_fail) | {"id": 10},
            comment(doc_fail) | {"id": 20},
            comment(rel_fail) | {"id": 30},
        ]
        keep_id, dup_id, other_id = 20, None, 30
    done, told = publish_alone(
        tmp_path / "pub",
        REPORT,
        REPORTS,
        GONE | {"inputs.title": "Doc pins"},
    )
    body = (done.workspace / told["file"]).read_text("utf-8")
    post_dir = tmp_path / "post"
    post_dir.mkdir()
    posted = post(post_dir, told, body, comments)
    assert_that(posted.code).described_as(posted.log).is_zero()
    assert_that(posted.written).contains("PATCH", f"/issues/comments/{keep_id}")
    assert_that(posted.written).does_not_contain(f"/issues/comments/{other_id}")
    if dup_id is not None:
        assert_that(posted.written).contains("DELETE", f"/issues/comments/{dup_id}")
    else:
        assert_that(posted.written).does_not_contain("DELETE")

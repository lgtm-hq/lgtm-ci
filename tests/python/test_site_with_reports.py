# SPDX-License-Identifier: MIT
"""The site with reports goes out through the one publisher (#2203)."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest
from assertpy import assert_that
from publisher_run import call_inputs, facade_context, load, render, string
from workflow_run import Scene, Stand

OUTER, PUBLISHER = "reusable-deploy-site-with-reports.yml", "reusable-deploy-pages.yml"
OLD, NEW = "a" * 40, "b" * 40
#: A push to main whose commit was checked out.
PUSH: dict[str, Any] = {
    "github.event_name": "push",
    "github.sha": NEW,
    "github.ref_type": "branch",
    "github.ref_name": "main",
    "github.event.repository.default_branch": "main",
    "steps.source.outputs.commit": NEW,
}
RUN = {"github.event_name": "workflow_run", "github.event.workflow_run.head_sha": OLD}


def _handed(
    attempt: str = "1",
    event: dict[str, Any] | None = None,
    now: str = "",
    **inputs: Any,
) -> dict[str, str]:
    """Return what the publisher gets, for these inputs of a caller and this event."""
    given = {f"inputs.{name.replace('_', '-')}": v for name, v in inputs.items()}
    context = facade_context(OUTER, given | {"github.run_attempt": attempt})
    context |= PUSH | (event or {})
    jobs = load(OUTER)["jobs"]
    for name, value in jobs["build"]["outputs"].items():
        context[f"needs.build.outputs.{name}"] = string(render(value, context))
    context["github.run_attempt"] = now or attempt
    return {
        name: string(render(value, context))
        for name, value in jobs["deploy"]["with"].items()
    }


def test_the_publisher_gets_every_input_it_shares_with_the_caller() -> None:
    """Only what the site with reports has settled already is left out, by name."""
    shared = set(call_inputs(OUTER)) & set(call_inputs(PUBLISHER))
    assert_that(shared - set(_handed())).is_empty()
    left = set(call_inputs(PUBLISHER)) - set(_handed())
    assert_that(left).is_equal_to({"egress-preset", "current-paths"})


def test_what_the_caller_says_reaches_the_publisher() -> None:
    """Above all the confirmation, and nothing when there is none."""
    assert_that(_handed()["confirm-public"]).is_empty()
    handed = _handed(confirm_public="pages", environment="docs", timeout_minutes=20)
    assert_that(handed).contains_entry({"confirm-public": "pages"})
    assert_that(handed).contains_entry({"environment": "docs"})
    assert_that(handed).contains_entry({"timeout-minutes": "20"})


@pytest.mark.parametrize(
    ("deploy", "both", "want"),
    [("", "", ""), ("", "a:443", "a:443"), ("b:443", "a:443", "b:443")],
)
def test_the_hosts_for_the_deployment_are_those_of_before(
    deploy: str, both: str, want: str
) -> None:
    """Its own list first, then the one for both jobs."""
    handed = _handed(allowed_endpoints_deploy=deploy, allowed_endpoints=both)
    assert_that(handed["allowed-endpoints"]).is_equal_to(want)
    assert_that(handed["allowed-endpoints-mode"]).is_equal_to("replace")


def test_each_attempt_has_a_package_of_its_own() -> None:
    """So a run that is started again needs no right to delete the earlier one."""
    names = {_handed(attempt)["artifact-name"] for attempt in ("1", "2")}
    assert_that(names).is_equal_to({"github-pages-1", "github-pages-2"})
    build = load(OUTER)["jobs"]["build"]
    context = facade_context(OUTER, {"github.run_attempt": "2"})
    (upload,) = [
        step
        for step in build["steps"]
        if "deploy-pages" in str(step)[:400]
        and str(step.get("uses", "")).endswith("/deploy-pages")
    ]
    name = string(render(upload["with"]["artifact-name"], context))
    assert_that(name).is_equal_to(_handed("2")["artifact-name"])
    assert_that(build["permissions"]).is_equal_to(
        {"contents": "read", "actions": "read"}
    )


def test_the_results_of_the_publisher_are_handed_on() -> None:
    """The address, and the facts for the comment."""
    outer, inner = (
        load(name)[True]["workflow_call"]["outputs"] for name in (OUTER, PUBLISHER)
    )
    assert_that(set(outer)).is_equal_to(set(inner))
    for name in outer:
        value = outer[name]["value"]
        assert_that(value).is_equal_to(f"${{{{ jobs.deploy.outputs.{name} }}}}")


@pytest.mark.parametrize(
    ("event", "commit", "branch"),
    [
        ({}, NEW, "main"),
        ({"steps.source.outputs.commit": OLD}, OLD, "main"),
        ({"github.event_name": "schedule"}, NEW, "main"),
        ({"github.event_name": "workflow_dispatch"}, NEW, "main"),
        (
            RUN
            | {
                "github.event.workflow_run.head_branch": "main",
                "steps.source.outputs.commit": OLD,
            },
            OLD,
            "main",
        ),
        (
            {
                "github.event_name": "workflow_dispatch",
                "steps.source.outputs.commit": OLD,
            },
            OLD,
            "",
        ),
        ({"github.ref_type": "tag", "github.ref_name": "v1"}, NEW, ""),
        (RUN | {"github.event.workflow_run.head_branch": "v1"}, NEW, ""),
    ],
)
def test_the_publisher_judges_the_commit_that_was_built(
    event: dict[str, Any], commit: str, branch: str
) -> None:
    """Against its branch; what has none is only named, for the comment."""
    handed = _handed(event=event)
    assert_that(handed["site-commit"]).is_equal_to(commit)
    assert_that(handed["current-commit"]).is_empty()
    retried = _handed(event=event, now="2")["current-commit"]
    assert_that(retried).is_equal_to(commit if branch else "")
    if branch:
        assert_that(handed["current-branch"]).is_equal_to(branch)


def test_no_output_of_the_build_has_a_name_in_it() -> None:
    """GitHub drops one with a secret in it, and the publisher would get nothing."""
    outputs = load(OUTER)["jobs"]["build"]["outputs"]
    want = {"attempt", "commit", "judged", "skip"}
    assert_that(set(outputs)).is_equal_to(want)


GIT = f"""#!/bin/sh
case "$*" in
*git/ref/heads/main*) echo {NEW} ;;
*) exit 1 ;;
esac
"""


@pytest.mark.parametrize(("built", "goes"), [(NEW, True), (OLD, False)])
def test_a_retry_of_the_publisher_alone_needs_the_newest_commit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, built: str, goes: bool
) -> None:
    """It has not asked what is published; running all jobs again does."""
    tools = tmp_path / "bin"
    tools.mkdir()
    (tools / "gh").write_text(GIT)
    (tools / "gh").chmod(0o755)
    monkeypatch.setenv("PATH", f"{tools}{os.pathsep}{os.environ['PATH']}")
    handed = _handed(event={"steps.source.outputs.commit": built}, now="2")
    given = {name.replace("-", "_"): value for name, value in handed.items()}
    scene = Scene(tmp_path / "run", PUBLISHER, **given)
    scene.context |= PUSH | {
        "github.run_attempt": "2",
        "github.event.repository.visibility": "public",
    }
    deploy, check = "Deploy to GitHub Pages", "Check the commit is still current"
    stands = {check: Stand(real=True), "Look who could read the site": Stand()}
    done = scene.job("deploy", stands)
    if done is None:
        raise AssertionError("the job was skipped")
    assert_that(done.steps[check]).is_equal_to("success" if goes else "failure")
    assert_that(done.steps[deploy]).is_equal_to("success" if goes else "skipped")


def test_the_message_names_the_commit_that_was_built() -> None:
    """In each step that looks, also when that is not the commit of the event."""
    given = {"inputs.site-commit": OLD}
    context = facade_context(PUBLISHER, given) | PUSH
    context["github.event.pull_request.head.sha"] = None
    for job in load(PUBLISHER)["jobs"].values():
        for step in job["steps"]:
            if value := (step.get("env") or {}).get("SITE_COMMIT"):
                assert_that(string(render(value, context))).is_equal_to(OLD)


def test_a_late_run_does_not_push_out_one_that_waits() -> None:
    """GitHub keeps one that waits, unless the group says otherwise."""
    group = load(OUTER)["concurrency"]
    assert_that(group["queue"]).is_equal_to("max")
    assert_that(group["cancel-in-progress"]).is_false()

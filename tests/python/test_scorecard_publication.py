# SPDX-License-Identifier: MIT
"""Run the publication decision of reusable-scorecards.yml as a run does (#2173).

The steps of the ``egress-preset`` job run from the workflow text, with their
``env:`` evaluated for a made-up repository. What counts is what the
``scorecards`` job then hands to scorecard-action and harden-runner.
"""

import os
import re
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from assertpy import assert_that
from test_egress_preset_equivalence import _text, evaluate
from workflow_fixtures import workflow_document

WORKFLOW = (
    Path(__file__).resolve().parents[2] / ".github/workflows/reusable-scorecards.yml"
)
DECISION_STEPS = ("repository-visibility", "scorecard-publication")
SERVICE = {"api.scorecard.dev:443", "api.securityscorecards.dev:443"}
GITHUB = "https://github.com"
# github.event.repository.visibility and .private, and github.server_url.
Repository = tuple[str | None, bool | None, str]
PUBLIC: Repository = ("public", False, GITHUB)
PRIVATE: Repository = ("private", True, GITHUB)
NOT_PUBLIC = [
    pytest.param(("private", True, GITHUB), "it is private", id="private"),
    pytest.param(("internal", True, GITHUB), "it is internal", id="internal"),
    pytest.param((None, None, GITHUB), "did not confirm", id="missing"),
    pytest.param(("public", True, GITHUB), "did not confirm", id="contradictory"),
    pytest.param(
        ("public", False, "https://github.example.com"),
        "server other than github.com",
        id="public-on-another-server",
    ),
]


@dataclass(frozen=True)
class Run:
    """What the scorecards job receives, and what the caller reads.

    Attributes:
        publish: The ``publish_results`` value scorecard-action gets.
        endpoints: The ``allowed-endpoints`` value harden-runner gets.
        summary: The job summary the decision wrote.
        composed: The list before the decision, as the caller asked for it.
    """

    publish: str
    endpoints: str
    summary: str
    composed: str


def _outputs(path: Path) -> dict[str, str]:
    """Read a step output file, multi-line values included."""
    text = path.read_text(encoding="utf-8")
    values = dict(re.findall(r"^([a-z-]+)=(.*)$", text, flags=re.M))
    for name, _, value in re.findall(
        r"^([a-z-]+)<<(\S+)\n(.*?)\n\2$",
        text,
        flags=re.M | re.S,
    ):
        values[name] = value
    return values


def _step(job: dict[str, Any], uses: str) -> dict[str, Any]:
    """Return the ``with:`` of the job's step that uses one action."""
    found: dict[str, Any] = next(
        step["with"] for step in job["steps"] if step.get("uses", "").startswith(uses)
    )
    return found


def _context(
    document: dict[Any, Any],
    repository: Repository,
    inputs: dict[str, Any],
) -> dict[str, Any]:
    """Return the contexts of a run: inputs over their defaults, env, event."""
    # PyYAML reads the key `on` as true.
    declared = document[True]["workflow_call"]["inputs"]
    env = document["jobs"]["egress-preset"]["env"]
    return {
        **{f"inputs.{name}": spec.get("default") for name, spec in declared.items()},
        **{f"inputs.{name.replace('_', '-')}": v for name, v in inputs.items()},
        **{f"env.{name}": value for name, value in env.items()},
        "github.event.repository.visibility": repository[0],
        "github.event.repository.private": repository[1],
        "github.server_url": repository[2],
    }


def _run_step(step: dict[str, Any], context: dict[str, Any], folder: Path) -> None:
    """Run one step's script and add its outputs to the context."""
    output = folder / step["id"]
    output.touch()
    subprocess.run(
        ["bash", "-e", "-o", "pipefail", "-c", step["run"]],
        env={
            "PATH": os.environ["PATH"],
            "GITHUB_OUTPUT": str(output),
            "GITHUB_STEP_SUMMARY": str(folder / "summary"),
            **{name: _text(evaluate(v, context)) for name, v in step["env"].items()},
        },
        cwd=folder,
        check=True,
    )
    for name, value in _outputs(output).items():
        context[f"steps.{step['id']}.outputs.{name}"] = value


def _decide(
    tmp_path: Path,
    document: dict[Any, Any],
    repository: Repository,
    inputs: dict[str, Any],
) -> dict[str, Any]:
    """Run the decision steps and return the contexts the scorecards job sees."""
    decide = document["jobs"]["egress-preset"]
    context = _context(document, repository, inputs)
    (tmp_path / "summary").write_text("", encoding="utf-8")
    for step in decide["steps"]:
        if step.get("id") in DECISION_STEPS:
            (tmp_path / step["id"]).unlink(missing_ok=True)
            _run_step(step, context, tmp_path)
    for name, value in decide["outputs"].items():
        context[f"needs.egress-preset.outputs.{name}"] = _text(evaluate(value, context))
    return context


def _run(tmp_path: Path, repository: Repository, **inputs: Any) -> Run:
    """Run the decision steps and evaluate what the scorecards job gets."""
    document = workflow_document(WORKFLOW.read_bytes())
    decide, scan = document["jobs"]["egress-preset"], document["jobs"]["scorecards"]
    context = _decide(tmp_path, document, repository, inputs)
    harden = "step-security/harden-runner@"
    publish = _step(scan, "ossf/scorecard-action@")["publish_results"]
    return Run(
        publish=_text(evaluate(publish, context)),
        endpoints=_text(evaluate(_step(scan, harden)["allowed-endpoints"], context)),
        summary=(tmp_path / "summary").read_text(encoding="utf-8"),
        composed=_text(evaluate(_step(decide, harden)["allowed-endpoints"], context)),
    )


@pytest.mark.parametrize("requested", [True, False])
@pytest.mark.parametrize(("repository", "reason"), NOT_PUBLIC)
def test_a_repository_not_known_to_be_public_never_publishes(
    tmp_path: Path,
    repository: Repository,
    reason: str,
    requested: bool,
) -> None:
    """The action gets false, the service hosts are gone and the summary says why."""
    run = _run(tmp_path, repository, publish_results=requested)

    assert_that(run.publish).is_equal_to("false")
    assert_that(set(run.endpoints.split())).is_equal_to(
        set(run.composed.split()) - SERVICE,
    )
    assert_that(set(run.composed.split())).contains(*SERVICE)
    assert_that(run.summary).contains(reason)
    assert_that("was not used" in run.summary).is_equal_to(requested)


@pytest.mark.parametrize("requested", [True, False])
@pytest.mark.parametrize(
    "extra",
    [
        {},
        {"allowed_endpoints": "a.example.com:443\n  b.example.com:443\n"},
        {
            "allowed_endpoints": "a.example.com:443",
            "allowed_endpoints_mode": "append",
        },
    ],
    ids=["preset", "replace", "append"],
)
def test_a_public_repository_gets_what_the_caller_set(
    tmp_path: Path,
    requested: bool,
    extra: dict[str, str],
) -> None:
    """Nothing changes for a public repository: value, network list or summary."""
    run = _run(tmp_path, PUBLIC, publish_results=requested, **extra)

    assert_that(run.publish).is_equal_to(str(requested).lower())
    assert_that(run.endpoints).is_equal_to(run.composed)
    assert_that(run.summary).is_empty()


def test_a_public_repository_publishes_by_default(tmp_path: Path) -> None:
    """The default stays true for a public repository."""
    assert_that(_run(tmp_path, PUBLIC).publish).is_equal_to("true")


@pytest.mark.parametrize("mode", ["replace", "append"])
def test_the_callers_own_list_cannot_bring_the_service_back(
    tmp_path: Path,
    mode: str,
) -> None:
    """Service hosts in the caller's list go too, in any spelling; others stay."""
    listed = (
        "API.scorecard.dev:443 *.scorecard.dev:443\napi.securityscorecards.dev.:8443"
        " api.scorecard.dev scorecard.dev.example.com:443 *.example.com:443"
    )
    run = _run(
        tmp_path,
        PRIVATE,
        allowed_endpoints=listed,
        allowed_endpoints_mode=mode,
    )

    kept = {"scorecard.dev.example.com:443", "*.example.com:443"}
    if mode == "append":
        kept |= set(_run(tmp_path, PRIVATE).endpoints.split())
    assert_that(set(run.endpoints.split())).is_equal_to(kept)


# What StepSecurity's agent matches (matchWildcardDomain in dnsproxy.go of agent
# v0.18.2, which the pinned harden-runner installs): the text before the first
# `*` as a prefix and the text up to the second one as a suffix.
@pytest.mark.parametrize("mode", ["replace", "append"])
@pytest.mark.parametrize(
    "entry",
    [
        "api.*.dev:443",
        "API.*.Dev:8443",
        "api.*.dev.:443",
        "api.*.dev",
        "api.score*:443",
        "api.security*cards.dev:443",
        "*:443",
        "*.dev:443",
        "*.score*.dev:443",
        "a*.s*.d*:443",
        "**.example.com:443",
        "api.*.dev.*.example.com:443",
        "api.scorecard.dev.*:443",
    ],
)
def test_a_wildcard_that_covers_the_service_goes(
    tmp_path: Path,
    mode: str,
    entry: str,
) -> None:
    """A wildcard anywhere in the host counts, however often and however written."""
    run = _run(
        tmp_path,
        PRIVATE,
        allowed_endpoints=f"a.example.com:443 {entry}",
        allowed_endpoints_mode=mode,
    )

    assert_that(run.endpoints.split()).contains("a.example.com:443")
    assert_that(run.endpoints.split()).does_not_contain(entry)


@pytest.mark.parametrize(
    "entry",
    ["api.*.example.com:443", "*.api.dev:443", "web.*.dev:443", "api.*.devel:443"],
)
def test_a_wildcard_that_does_not_cover_the_service_stays(
    tmp_path: Path,
    entry: str,
) -> None:
    """Only what would let the scan job reach the service is dropped."""
    run = _run(tmp_path, PRIVATE, allowed_endpoints=entry)

    assert_that(run.endpoints).is_equal_to(entry)


@pytest.mark.parametrize("profile", ["block", "none", "audit"])
@pytest.mark.parametrize(
    ("repository", "publish"),
    [(PUBLIC, "true"), (PRIVATE, "false")],
    ids=["public", "private"],
)
def test_a_generated_copy_decides_the_same_under_every_profile(
    tmp_path: Path,
    load_script: Callable[[str], ModuleType],
    profile: str,
    repository: Repository,
    publish: str,
) -> None:
    """The rewrite for an egress profile keeps both steps and their wiring."""
    render = load_script("scripts/ci/bootstrap/render-egress-profile.py")
    text, _counts = render.REWRITE.rewrite(
        WORKFLOW.read_text(encoding="utf-8"),
        render.Profile(profile),
        render.REWRITE.inline_bodies(),
    )
    document = workflow_document(text)

    context = _decide(tmp_path, document, repository, {})

    scorecard = _step(document["jobs"]["scorecards"], "ossf/scorecard-action@")
    given = _text(evaluate(scorecard["publish_results"], context))
    assert_that(given).is_equal_to(publish)
    summary = (tmp_path / "summary").read_text(encoding="utf-8")
    assert_that("it is private" in summary).is_equal_to(repository == PRIVATE)

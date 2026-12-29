# SPDX-License-Identifier: MIT
"""Least-privilege contracts for GitHub App installation token mints."""

from collections.abc import Callable
from functools import cache
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from assertpy import assert_that
from tooling_app_tree import is_mint
from workflow_fixtures import workflow_document

GITHUB_DIR = Path(__file__).resolve().parents[2] / ".github"
WORKFLOWS = GITHUB_DIR / "workflows"
MINT_ACTION = "actions/create-github-app-token@"
VERSION_PR_WORKFLOWS = ("reusable-release-version-pr.yml",)
WORKFLOWS_INPUT = "request-workflows-permission"
WORKFLOWS_EXPRESSION = "${{ inputs.request-workflows-permission && 'write' || '' }}"
PACKAGES_INPUT = "inputs.release-metadata-container-package"
PACKAGES_EXPRESSION = "${{ " + PACKAGES_INPUT + " != '' && 'read' || '' }}"
CHECK_STEP = "Refuse workflow file changes"
CHECK_SCRIPT = ".lgtm-ci-tooling/scripts/ci/release/check_workflow_file_changes.py"
CHECK_COMMAND = f"python3 {CHECK_SCRIPT}"

VERSION_PR = "workflows/reusable-release-version-pr.yml"
# The tooling App credential (#1622) mints one token per job that checks out
# the tooling, with the step id below; every one reads the tooling repository
# and nothing else. Held by pattern so the rollout adds no entry per job.
TOOLING_MINT_ID = "tooling-app-token"
TOOLING_PERMISSIONS = {"permission-contents": "read"}
VERSION_PR_WRITE = {
    "permission-contents": "write",
    "permission-pull-requests": "write",
    "permission-workflows": WORKFLOWS_EXPRESSION,
}
PREPARE_READ = {
    "permission-contents": "read",
    "permission-pull-requests": "read",
    "permission-packages": PACKAGES_EXPRESSION,
}

# Every App token mint under .github/, keyed "file:job:step-id", except the
# tooling App mints (below). A new mint, or a changed permission on an old
# one, fails until it is recorded here.
EXPECTED_PERMISSIONS: dict[str, dict[str, str]] = {
    "workflows/duplication-scan.yml:duplication-scan:read-token": {
        "permission-contents": "read",
    },
    "workflows/external-consumer-canary.yml:canary:fixture-token": {
        "permission-actions": "write",
        "permission-contents": "write",
        "permission-workflows": "write",
    },
    # Merges a tool-pin-only version PR, or turns the release bot's own
    # auto-merge off (#1946): GitHub refuses
    # enablePullRequestAutoMerge without contents: write. Never workflows.
    "workflows/release-auto-merge.yml:release:app-token": {
        "permission-contents": "write",
        "permission-pull-requests": "write",
    },
    "workflows/reusable-ai-review.yml:ai-review:lintro-review-app": {
        "permission-issues": "write",
        "permission-pull-requests": "write",
    },
    "workflows/reusable-release-auto-tag.yml:auto-tag:app-token": {
        "permission-contents": "write",
        "permission-workflows": "write",
    },
    f"{VERSION_PR}:prepare:app-token": PREPARE_READ,
    f"{VERSION_PR}:version-pr:app-token": VERSION_PR_WRITE,
    # The hold after a red or cancelled run (#910): reads the own PRs and
    # turns auto-merge off. GitHub refuses disablePullRequestAutoMerge
    # without contents: write (live runs 46597037577, 46597652982). Never
    # workflows.
    f"{VERSION_PR}:hold-auto-merge:app-token": {
        "permission-contents": "write",
        "permission-pull-requests": "write",
    },
    "workflows/reusable-trivyignore-check.yml:check:app-token": {
        "permission-contents": "write",
        "permission-pull-requests": "write",
    },
    # The cleanup PR token (#1687): commit, branch, PR and labels only.
    "workflows/reusable-vuln-suppression-check.yml:vuln-suppression-check:app-token": {
        "permission-contents": "write",
        "permission-pull-requests": "write",
    },
    # Exception: create-github-app-token has no input for the organisation
    # Variables permission the governor writes with, and naming any other
    # permission would drop it. This token keeps the App's own narrow set
    # (see docs/runner-governor.md). Do not add a second empty entry.
    "workflows/runner-governor.yml:governor:token": {},
}
UNLISTED_PERMISSIONS_EXCEPTIONS = frozenset(
    {"workflows/runner-governor.yml:governor:token"},
)


def load(path: Path) -> dict[Any, Any]:
    """Parse one workflow or action file.

    Args:
        path: The YAML file to read.

    Returns:
        The parsed document, or an empty mapping for a non-mapping file.
    """
    document = workflow_document(path.read_text(encoding="utf-8"))
    return document if isinstance(document, dict) else {}


def mint_places() -> list[tuple[str, str, int]]:
    """Find every App token mint under ``.github/``.

    Returns:
        The file, job and step index of each mint. A composite action's steps
        are reported under the job name "runs".
    """
    places = []
    for path in sorted([*GITHUB_DIR.rglob("*.yml"), *GITHUB_DIR.rglob("*.yaml")]):
        document = load(path=path)
        jobs = dict(document.get("jobs") or {})
        if isinstance(document.get("runs"), dict):
            jobs["runs"] = document["runs"]
        relative = path.relative_to(GITHUB_DIR).as_posix()
        places += [
            (relative, job_name, index)
            for job_name, job in jobs.items()
            for index, step in enumerate((job or {}).get("steps") or [])
            if is_mint(step)
        ]
    return places


MINT_PLACES = mint_places()


@cache
def collect_mints() -> dict[str, dict[str, str]]:
    """Read the permissions of every App token mint under ``.github/``.

    Returns:
        The ``permission-*`` inputs of each mint, keyed "file:job:step-id".
    """
    mints: dict[str, dict[str, str]] = {}
    for file, job_name, index in MINT_PLACES:
        document = load(path=GITHUB_DIR / file)
        job = document["runs"] if job_name == "runs" else document["jobs"][job_name]
        step = job["steps"][index]
        key = f"{file}:{job_name}:{step.get('id', step.get('name'))}"
        assert_that(mints).described_as("one key per mint").does_not_contain_key(key)
        # The runner ignores the letter case of an input name.
        mints[key] = {
            name: value
            for name, value in (step.get("with") or {}).items()
            if name.lower().startswith("permission-")
        }
    return mints


def version_pr_steps(workflow: str) -> list[dict[str, Any]]:
    """Return the steps of a version-PR reusable's ``version-pr`` job.

    Args:
        workflow: File name under ``.github/workflows``.

    Returns:
        The job's steps in order.
    """
    job = load(path=WORKFLOWS / workflow)["jobs"]["version-pr"]
    steps: list[dict[str, Any]] = job["steps"]
    return steps


def step_index(steps: list[dict[str, Any]], name: str) -> int:
    """Locate a step by its exact name.

    Args:
        steps: The job's steps.
        name: The step name to find.

    Returns:
        The position of the only step with that name.
    """
    matches = [index for index, step in enumerate(steps) if step.get("name") == name]
    assert_that(matches).described_as(name).is_length(1)
    return matches[0]


def split_mints() -> tuple[dict[str, dict[str, str]], dict[str, dict[str, str]]]:
    """Return the tooling App mints and every other mint, apart.

    Returns:
        The mints whose step id is ``TOOLING_MINT_ID`` in a workflow, then the
        rest, both keyed as :func:`collect_mints` keys them.
    """
    tooling: dict[str, dict[str, str]] = {}
    others: dict[str, dict[str, str]] = {}
    for key, grants in collect_mints().items():
        in_workflow = key.startswith("workflows/")
        tooling_mint = in_workflow and key.endswith(f":{TOOLING_MINT_ID}")
        (tooling if tooling_mint else others)[key] = grants
    return tooling, others


def test_every_mint_requests_exactly_the_recorded_permissions() -> None:
    """Every mint but the tooling ones matches the recorded permission map."""
    assert_that(split_mints()[1]).is_equal_to(EXPECTED_PERMISSIONS)


def test_every_tooling_mint_requests_contents_read_only() -> None:
    """Each tooling App mint asks for exactly ``contents: read`` (#1622)."""
    tooling = split_mints()[0]

    assert_that(tooling).is_not_empty()
    for key, grants in tooling.items():
        assert_that(grants).described_as(key).is_equal_to(TOOLING_PERMISSIONS)


def test_no_composite_action_mints() -> None:
    """The environment rule reads workflows, so a composite may not mint (#1630)."""
    outside = [place for place in MINT_PLACES if not place[0].startswith("workflows/")]

    assert_that(outside).is_empty()


@pytest.mark.parametrize(("file", "job_name", "index"), MINT_PLACES)
def test_mint_environment_adds_no_permission(
    file: str,
    job_name: str,
    index: int,
    load_script: Callable[[str], ModuleType],
) -> None:
    """The process a mint starts with asks for its named permissions only (#1630).

    The action reads every ``INPUT_*`` variable, so the workflow, job and step
    ``env:`` count as well as ``with:``. They may set none, only names on the
    reviewed list.

    Args:
        file: The workflow or action, relative to ``.github``.
        job_name: The minting job, or "runs" for a composite action.
        index: The mint's position in the job.
        load_script: Loads the validator, and the ambient rules beside it.
    """
    ambient = load_script("scripts/ci/quality/validate_tooling_token.py").app.ambient
    root, problems = ambient.parse((GITHUB_DIR / file).read_text(encoding="utf-8"))
    assert_that(problems).is_empty()
    # A composite action's steps sit under `runs`, not under a job.
    job = ambient.descend(root, *(["jobs"] if job_name != "runs" else []), job_name)
    mint = ambient.descend(job, "steps").items[index]

    for owner in (root, job):
        env = ambient.descend(owner, "env")
        if env is None:
            continue
        # An expression could set any name.
        assert_that(env.kind).is_equal_to(ambient.MAPPING)
        names = [key.text for key, _ in env.pairs]
        given = [name for name in names if name.upper().startswith("INPUT_")]
        assert_that(given).is_empty()
        assert_that(set(names) - set(ambient.ENV_KEYS)).is_empty()
    assert_that(ambient.descend(mint, "env")).is_none()
    inputs = ambient.descend(mint, "with")
    assert_that(inputs).is_not_none()
    assert_that(inputs.kind).is_equal_to(ambient.MAPPING)
    for name in ambient.fields(inputs):
        assert_that(name).matches(r"^[a-z][a-z-]*$")


def test_only_the_governor_mint_omits_permissions() -> None:
    """A mint without permission inputs must be a recorded exception."""
    unlisted = {key for key, grants in collect_mints().items() if not grants}
    assert_that(unlisted).is_equal_to(UNLISTED_PERMISSIONS_EXCEPTIONS)


@pytest.mark.parametrize("key", sorted(EXPECTED_PERMISSIONS))
def test_mint_permissions_cannot_all_be_empty(key: str) -> None:
    """At least one permission is a literal, so the token never inherits all.

    The action skips an empty permission value. If every value on a mint were
    an expression, all could be empty at once and the token would carry every
    permission the App holds.

    Args:
        key: The mint to check.
    """
    if key in UNLISTED_PERMISSIONS_EXCEPTIONS:
        pytest.skip("recorded exception: the action cannot express its scope")
    literals = {
        name: value
        for name, value in collect_mints()[key].items()
        if isinstance(value, str) and value.strip() and "${{" not in value
    }
    assert_that(literals).described_as(key).is_not_empty()


@pytest.mark.parametrize("workflow", VERSION_PR_WORKFLOWS)
def test_version_pr_write_token_permissions(workflow: str) -> None:
    """The write mint keeps two literal scopes and one opt-out scope.

    Args:
        workflow: The version-PR reusable to check.
    """
    steps = version_pr_steps(workflow=workflow)
    mints = [step for step in steps if step.get("id") == "app-token"]
    assert_that(mints).is_length(1)
    assert_that(mints[0]["uses"]).starts_with(MINT_ACTION)
    grants = mints[0]["with"]
    permissions = {k: v for k, v in grants.items() if k.startswith("permission-")}
    assert_that(permissions).is_equal_to(
        {
            "permission-contents": "write",
            "permission-pull-requests": "write",
            "permission-workflows": WORKFLOWS_EXPRESSION,
        },
    )


@pytest.mark.parametrize("workflow", VERSION_PR_WORKFLOWS)
def test_request_workflows_permission_input(workflow: str) -> None:
    """The opt-out is an optional boolean that defaults to requesting.

    Args:
        workflow: The version-PR reusable to check.
    """
    document = load(path=WORKFLOWS / workflow)
    # PyYAML reads the bare `on` key as the boolean True.
    triggers = document.get("on") or document[True]
    declared = triggers["workflow_call"]["inputs"][WORKFLOWS_INPUT]
    assert_that(declared["type"]).is_equal_to("boolean")
    assert_that(declared["default"]).is_true()
    assert_that(declared["required"]).is_false()


@pytest.mark.parametrize("workflow", VERSION_PR_WORKFLOWS)
def test_workflow_file_check_runs_only_without_the_permission(workflow: str) -> None:
    """The check is gated on the input being false and calls the script.

    Args:
        workflow: The version-PR reusable to check.
    """
    steps = version_pr_steps(workflow=workflow)
    check = steps[step_index(steps=steps, name=CHECK_STEP)]
    conditions = [clause.strip() for clause in check["if"].split("&&")]
    assert_that(conditions).contains("!inputs.request-workflows-permission")
    assert_that(conditions).contains(
        "steps.version.outputs.release-needed == 'true'",
    )
    assert_that(check["run"].strip()).is_equal_to(CHECK_COMMAND)
    assert_that(check).does_not_contain_key("continue-on-error")
    references = [
        step.get("name")
        for step in steps
        if "check_workflow_file_changes" in str(step.get("run", ""))
    ]
    assert_that(references).is_equal_to([CHECK_STEP])


# The publication step of a supersede caller (#1870).
SCRIPT_PUBLICATION = "Publish version PR from the validated head"


@pytest.mark.parametrize("workflow", VERSION_PR_WORKFLOWS)
def test_workflow_file_check_sits_between_updates_and_publish(workflow: str) -> None:
    """Every writer runs before the check; the tooling and the PR come after.

    Args:
        workflow: The version-PR reusable to check.
    """
    steps = version_pr_steps(workflow=workflow)
    check = step_index(steps=steps, name=CHECK_STEP)
    writers = [
        index
        for index, step in enumerate(steps)
        if "/scripts/ci/release/ecosystems/" in str(step.get("run", ""))
        or step.get("name") in {"Update CHANGELOG.md", "Apply version update changes"}
    ]
    assert_that(len(writers)).is_greater_than_or_equal_to(3)
    assert_that(max(writers)).is_less_than(check)
    publish = step_index(steps=steps, name="Create or update version PR")
    # The exact steps between the check and publication. None of them writes
    # to the working tree. A step added here must be reviewed for that, and a
    # writer belongs before the check.
    between = [step.get("name") for step in steps[check + 1 : publish]]
    assert_that(between).is_equal_to(
        [
            "Check for version file changes",
            # No token (#910): builds a tree from objects through a temporary
            # index; the work tree and the real index are byte-identical
            # afterwards (test_record_prepared_tree.bats).
            "Record prepared tree",
            # Re-reads main, tags and open PRs (#910): fetches into .git and
            # compares the PR's tree with the recorded one as data; never
            # touches the work tree or the index.
            "Revalidate before publishing",
            "Check version PR merge queue",
            "Notice skipped queued version PR update",
            # Supersede callers only (#1870), in place of the action below:
            # the generated agent recheck, then the publication script. It
            # reads the prepared tree from the object store and fetches one
            # commit into .git; it never touches the work tree or the index
            # (test_publish_version_pr.bats).
            f"Recheck harden-runner agent before {SCRIPT_PUBLICATION}",
            SCRIPT_PUBLICATION,
            # Fails on a tooling-ref older than the stash script (#1622):
            # one echo, writes nothing.
            "Refuse a tooling-ref without the tooling stash script",
            # Packs the tooling into runner.temp and removes it from the
            # workspace (#1622): writes nothing the PR could commit.
            "Move tooling checkout out of the workspace before PR creation",
            # Generated agent recheck (#1551): reads systemd state and
            # resolved.conf from runner.temp, writes nothing.
            "Recheck harden-runner agent before Create or update version PR",
        ],
    )

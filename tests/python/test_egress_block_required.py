# SPDX-License-Identifier: MIT
"""Jobs that hold a write token fail on a private subscription downgrade.

``scripts/ci/bootstrap/egress_block_required.py`` derives each verify step's
``EGRESS_BLOCK_REQUIRED`` and ``sync_inline_blocks.py`` writes it; the
generator's ``--check`` is the gate on the committed workflows. These tests
pin the derivation on small fixture workflows, the coverage rule that no job
holding a write token runs without a strict verify step before it, the writer,
and the generator's gate.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import yaml
from assertpy import assert_that
from harden_runner_publishers import all_publish_steps

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / ".github" / "workflows"
VERIFY = {"name": "Verify harden-runner agent", "run": "true"}
READ = {"contents": "read"}


@pytest.fixture(name="derivation")
def fixture_derivation(load_script: Callable[[str], ModuleType]) -> ModuleType:
    """Load the derivation module from its source path."""
    return load_script("scripts/ci/bootstrap/egress_block_required.py")


@pytest.fixture(name="writer")
def fixture_writer(load_script: Callable[[str], ModuleType]) -> ModuleType:
    """Load the writer module from its source path."""
    return load_script("scripts/ci/bootstrap/egress_block_writer.py")


def _verified(permissions: Any = None, **extra: Any) -> dict[str, Any]:
    """Return a job with the verify step and, unless ``None``, its permissions."""
    job: dict[str, Any] = {"steps": [dict(VERIFY)], **extra}
    if permissions is not None:
        job["permissions"] = permissions
    return job


def _derive(
    derivation: ModuleType,
    jobs: dict[str, Any],
    reusables: Path = WORKFLOWS,
    **workflow: Any,
) -> dict[str, str]:
    """Derive the values of a fixture workflow."""
    values: dict[str, str] = derivation.derive(
        {"jobs": jobs, **workflow},
        "fixture.yml",
        reusables,
    )
    return values


# --- a verified job's own token and secrets ----------------------------------


@pytest.mark.parametrize(
    "permissions",
    ["write-all", {"contents": "write"}, {"id-token": "write"}, {"issues": "write"}],
)
def test_any_write_permission_is_strict(
    derivation: ModuleType,
    permissions: Any,
) -> None:
    """``write-all`` and any single write scope, OIDC included, are strict."""
    values = _derive(derivation, {"job": _verified(permissions)})
    assert_that(values).is_equal_to({"job": "true"})


@pytest.mark.parametrize("permissions", ["read-all", {}, READ, {"pages": "read"}])
def test_read_permissions_are_ordinary(
    derivation: ModuleType,
    permissions: Any,
) -> None:
    """Read scopes and an empty mapping leave a job ordinary."""
    values = _derive(derivation, {"job": _verified(permissions)})
    assert_that(values).is_equal_to({"job": "false"})


def test_workflow_permissions_apply_when_the_job_has_none(
    derivation: ModuleType,
) -> None:
    """A job without ``permissions:`` gets the workflow's, write included."""
    jobs = {"plain": _verified(), "narrowed": _verified(READ)}
    values = _derive(derivation, jobs, permissions={"packages": "write"})
    assert_that(values).is_equal_to({"plain": "true", "narrowed": "false"})


def test_undeclared_permissions_are_refused(derivation: ModuleType) -> None:
    """A reusable job with no permissions inherits the caller's: not judged."""
    with pytest.raises(derivation.DerivationError, match="no permissions declared"):
        _derive(derivation, {"job": _verified()})


def test_publishing_through_oidc_is_strict(derivation: ModuleType) -> None:
    """A trusted-publishing step needs ``id-token: write``, which is strict."""
    job = _verified({"contents": "read", "id-token": "write"})
    job["steps"].append({"name": "Publish", "run": "npm publish --provenance"})
    assert_that(_derive(derivation, {"job": job})).is_equal_to({"job": "true"})


def test_publishing_through_a_secret_checks_that_secret(
    derivation: ModuleType,
) -> None:
    """A publish step with a registry token is strict whenever the token is passed."""
    job = _verified(READ)
    job["steps"].append(
        {
            "name": "Publish",
            "run": "npm publish",
            "env": {"NODE_AUTH_TOKEN": "${{ secrets.NPM_TOKEN }}"},
        },
    )
    assert_that(_derive(derivation, {"job": job})).is_equal_to(
        {"job": "${{ secrets.NPM_TOKEN != '' }}"},
    )


def test_unknown_secrets_fail_closed_sorted(derivation: ModuleType) -> None:
    """Every secret not documented read-only is named in a presence check."""
    job = _verified(
        READ,
        env={
            "B": "${{ secrets.ZED_TOKEN }}",
            "A": "${{ secrets.app-key || secrets.ZED_TOKEN }}",
        },
    )
    assert_that(_derive(derivation, {"job": job})).is_equal_to(
        {"job": "${{ secrets.APP-KEY != '' || secrets.ZED_TOKEN != '' }}"},
    )


def test_workflow_env_secrets_reach_every_job(derivation: ModuleType) -> None:
    """A secret in the workflow's ``env:`` is held by every job."""
    values = _derive(
        derivation,
        {"job": _verified(READ)},
        env={"TOKEN": "${{ secrets.DEPLOY_TOKEN }}"},
    )
    assert_that(values).is_equal_to({"job": "${{ secrets.DEPLOY_TOKEN != '' }}"})


@pytest.mark.parametrize(
    "secret",
    [
        "GITHUB_TOKEN",
        "LGTM_CI_TOOLING_TOKEN",
        "LGTM_CI_TOOLING_APP_CLIENT_ID",
        "LGTM_CI_TOOLING_APP_PRIVATE_KEY",
        "GIT_DEPS_TOKEN",
    ],
)
def test_read_only_secrets_leave_the_job_ordinary(
    derivation: ModuleType,
    secret: str,
) -> None:
    """The documented read-only credentials never make a job strict."""
    assert_that(derivation.READ_ONLY_SECRETS).contains(secret)
    job = _verified(READ, env={"T": f"${{{{ secrets.{secret} }}}}"})
    assert_that(_derive(derivation, {"job": job})).is_equal_to({"job": "false"})


@pytest.mark.parametrize(
    "expression",
    ["${{ toJSON(secrets) }}", "${{ secrets[inputs.name] }}", "${{ secrets }}"],
)
def test_the_whole_secrets_context_is_strict(
    derivation: ModuleType,
    expression: str,
) -> None:
    """A job that can read any secret by name fails closed."""
    job = _verified(READ, env={"ALL": expression})
    assert_that(_derive(derivation, {"job": job})).is_equal_to({"job": "true"})


def test_secret_names_outside_expressions_do_not_count(derivation: ModuleType) -> None:
    """Shell text or comments that name a secret hold nothing."""
    job = _verified(READ)
    job["steps"].append({"run": "echo 'pass secrets.NPM_TOKEN to publish'"})
    assert_that(_derive(derivation, {"job": job})).is_equal_to({"job": "false"})


# --- jobs behind a verified prerequisite -------------------------------------


def _scorecard_shape(dependent: dict[str, Any] | None = None) -> dict[str, Any]:
    """Return an ordinary verified gate and an unverified write job needing it."""
    return {
        "gate": _verified({}),
        "publish": dependent
        or {
            "needs": "gate",
            "permissions": {"security-events": "write"},
            "steps": [{"uses": "some/action@0123"}],
        },
    }


def test_a_gate_is_strict_for_an_unverified_write_dependent(
    derivation: ModuleType,
) -> None:
    """The gate's own token is read-only, but what it admits can write."""
    values = _derive(derivation, _scorecard_shape())
    assert_that(values).is_equal_to({"gate": "true"})


def test_a_gate_is_found_through_intermediate_jobs(derivation: ModuleType) -> None:
    """``needs`` is followed transitively."""
    jobs = _scorecard_shape(
        {"needs": "middle", "permissions": "write-all", "steps": [{"run": "x"}]},
    )
    jobs["middle"] = {"needs": ["gate"], "permissions": {}, "steps": [{"run": "y"}]}
    assert_that(_derive(derivation, jobs)).is_equal_to({"gate": "true"})


def test_a_gate_stays_ordinary_when_the_dependent_cannot_write(
    derivation: ModuleType,
) -> None:
    """A read-only dependent asks nothing of its gate."""
    jobs = _scorecard_shape({"needs": "gate", "permissions": READ, "steps": []})
    assert_that(_derive(derivation, jobs)).is_equal_to({"gate": "false"})


@pytest.mark.parametrize(
    "condition",
    [
        "${{ always() }}",
        "failure()",
        "${{ !cancelled() && inputs.x }}",
        "${{ !success() }}",
        "success() || inputs.force",
        "${{ ALWAYS() }}",
        "Success()",
    ],
)
def test_a_status_function_breaks_the_gate(
    derivation: ModuleType,
    condition: str,
) -> None:
    """Any status function, ``success()`` and any case included, breaks the gate."""
    jobs = _scorecard_shape(
        {
            "needs": "gate",
            "if": condition,
            "permissions": {"contents": "write"},
            "steps": [{"run": "x"}],
        },
    )
    error = derivation.DerivationError
    with pytest.raises(error, match="publish: holds a write token"):
        _derive(derivation, jobs)


def test_an_ungated_write_job_fails_the_derivation(derivation: ModuleType) -> None:
    """A job holding a write token with no verify step and no gate is an error."""
    jobs = {
        "publish": {
            "permissions": {"packages": "write"},
            "steps": [{"run": "docker push x"}],
        },
    }
    with pytest.raises(derivation.DerivationError, match="no verified prerequisite"):
        _derive(derivation, jobs)


def test_an_ungated_secret_holder_fails_the_derivation(derivation: ModuleType) -> None:
    """Coverage counts write credentials too, not only token permissions."""
    jobs = {
        "publish": {
            "permissions": READ,
            "steps": [{"run": "x", "env": {"T": "${{ secrets.NPM_TOKEN }}"}}],
        },
    }
    error = derivation.DerivationError
    with pytest.raises(error, match="publish: holds a write token"):
        _derive(derivation, jobs)


def test_an_undeclared_unverified_job_counts_as_writing(derivation: ModuleType) -> None:
    """Without ``permissions:`` a job may hold the caller's write scopes."""
    with pytest.raises(derivation.DerivationError, match="no verified prerequisite"):
        _derive(derivation, {"job": {"steps": [{"run": "x"}]}})


@pytest.mark.parametrize(
    "uses",
    [
        "./.github/workflows/reusable-github-release.yml",
        "lgtm-hq/lgtm-ci/.github/workflows/reusable-github-release.yml@0123abcd",
    ],
)
def test_calls_to_local_reusables_are_covered_by_their_own_jobs(
    derivation: ModuleType,
    uses: str,
) -> None:
    """A called reusable of this repository verifies its own jobs."""
    jobs = {"release": {"uses": uses, "permissions": {"contents": "write"}}}
    assert_that(_derive(derivation, jobs)).is_empty()


@pytest.mark.parametrize(
    "uses",
    [
        "other/org/.github/workflows/release.yml@main",
        "./.github/workflows/no-such-reusable.yml",
    ],
)
def test_other_reusable_calls_with_write_access_fail(
    derivation: ModuleType,
    uses: str,
) -> None:
    """A reusable this repository does not verify cannot be handed a write token."""
    jobs = {"release": {"uses": uses, "permissions": {"contents": "write"}}}
    error = derivation.DerivationError
    with pytest.raises(error, match="release: holds a write token"):
        _derive(derivation, jobs)


def test_inherited_secrets_count_as_a_write_credential(derivation: ModuleType) -> None:
    """``secrets: inherit`` hands every secret to the called workflow."""
    jobs = {
        "call": {
            "uses": "other/org/.github/workflows/x.yml@main",
            "permissions": READ,
            "secrets": "inherit",
        },
    }
    with pytest.raises(derivation.DerivationError, match="call: holds a write token"):
        _derive(derivation, jobs)


# --- the committed workflows --------------------------------------------------


def _committed(name: str) -> dict[str, Any]:
    """Return a committed workflow, parsed."""
    data: dict[str, Any] = yaml.safe_load((WORKFLOWS / name).read_text())
    return data


def test_scorecard_prerequisite_is_strict(derivation: ModuleType) -> None:
    """The uses-only Scorecard job holds write scopes; its sole gate is strict."""
    workflow = _committed("reusable-scorecards.yml")
    assert_that(workflow["jobs"]["scorecards"]["needs"]).is_equal_to("egress-preset")
    values = derivation.derive(workflow, "reusable-scorecards.yml", WORKFLOWS)
    assert_that(values).is_equal_to({"egress-preset": "true"})


def test_scorecard_prerequisite_would_be_ordinary_without_the_dependent(
    derivation: ModuleType,
) -> None:
    """Regression: the gate is strict only because of the write dependent."""
    workflow = _committed("reusable-scorecards.yml")
    workflow["jobs"]["scorecards"]["permissions"] = READ
    values = derivation.derive(workflow, "reusable-scorecards.yml", WORKFLOWS)
    assert_that(values).is_equal_to({"egress-preset": "false"})


def test_committed_publishing_jobs_are_never_ordinary(derivation: ModuleType) -> None:
    """Every job the publish detector flags fails on a downgrade when it can write."""
    problems: list[str] = []
    publishing = {key[:2] for key in all_publish_steps()}
    for workflow_name, job_id in sorted(publishing):
        path = WORKFLOWS / workflow_name
        if not path.is_file():
            path = ROOT / "examples" / workflow_name
        workflow = yaml.safe_load(path.read_text())
        values = derivation.derive(workflow, workflow_name, WORKFLOWS)
        if values.get(job_id) == "false":
            problems.append(f"{workflow_name} {job_id}")
    assert_that(publishing).is_not_empty()
    assert_that(problems).is_empty()


# --- the writer ---------------------------------------------------------------

SWITCH = "LGTM_CI_REQUIRE_EGRESS_BLOCK: ${{ vars.LGTM_CI_REQUIRE_EGRESS_BLOCK }}"
STEP = """jobs:
  build:
    steps:
      - name: Verify harden-runner agent
        id: verify-harden-runner
        env:
          LGTM_CI_REQUIRE_EGRESS_BLOCK: ${{ vars.LGTM_CI_REQUIRE_EGRESS_BLOCK }}
%s        run: |
          echo ok
      - name: Other
        env:
          EGRESS_BLOCK_REQUIRED: untouched
"""


@pytest.mark.parametrize(
    "existing",
    [
        "",
        '          EGRESS_BLOCK_REQUIRED: "false"\n',
        "          EGRESS_BLOCK_REQUIRED: >-\n"
        "            ${{ secrets.A != ''\n            || secrets.B != '' }}\n",
    ],
)
def test_writer_inserts_or_replaces_only_the_verify_entry(
    writer: ModuleType,
    existing: str,
) -> None:
    """The entry follows the switch; another step's same-named key is kept."""
    text = STEP % existing
    written = writer.write_values(text, {"build": "true"}, "fixture.yml")
    assert_that(written).is_equal_to(
        STEP % '          EGRESS_BLOCK_REQUIRED: "true"\n',
    )


def test_writer_folds_long_presence_checks(writer: ModuleType) -> None:
    """A value longer than one line is folded, one check per line."""
    value = "${{ " + " || ".join(f"secrets.SECRET_{n} != ''" for n in range(5)) + " }}"
    lines = writer.render_value("          ", value)
    assert_that(lines[0]).is_equal_to("          EGRESS_BLOCK_REQUIRED: >-")
    assert_that(lines).is_length(6)
    assert_that(all(len(line) <= writer.MAX_LINE for line in lines)).is_true()
    folded = yaml.safe_load("\n".join(line[10:] for line in lines))
    assert_that(folded).is_equal_to({"EGRESS_BLOCK_REQUIRED": value})


def test_writer_needs_the_switch_entry(writer: ModuleType) -> None:
    """A verify step without the switch entry is an error, not a silent skip."""
    text = (STEP % "").replace(f"          {SWITCH}\n", "")
    assert_that(text).does_not_contain(SWITCH)
    with pytest.raises(writer.DerivationError, match="build"):
        writer.write_values(text, {"build": "true"}, "fixture.yml")


# --- the generator's gate -----------------------------------------------------


@pytest.fixture(name="scratch")
def fixture_scratch(
    load_script: Callable[[str], ModuleType],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[ModuleType, Path]:
    """Copy the workflows and examples to scratch dirs for the generator."""
    sync = load_script("scripts/ci/bootstrap/sync_inline_blocks.py")
    examples = tmp_path / "examples"
    workflows = tmp_path / "workflows"
    for source, target in ((WORKFLOWS, workflows), (ROOT / "examples", examples)):
        target.mkdir()
        for path in source.glob("*.y*ml"):
            (target / path.name).write_bytes(path.read_bytes())
    monkeypatch.setenv("WORKFLOWS_DIR", str(workflows))
    monkeypatch.setenv("EXAMPLES_DIR", str(examples))
    return sync, workflows


def test_check_rejects_a_hand_edited_value_and_sync_restores_it(
    scratch: tuple[ModuleType, Path],
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Making the Scorecard gate ordinary by hand fails the generator's check."""
    sync, workflows = scratch
    path = workflows / "reusable-scorecards.yml"
    original = path.read_text()
    assert_that(original).contains('EGRESS_BLOCK_REQUIRED: "true"')
    strict, ordinary = 'EGRESS_BLOCK_REQUIRED: "true"', 'EGRESS_BLOCK_REQUIRED: "false"'
    path.write_text(original.replace(strict, ordinary))
    assert_that(sync.main(argv=["--check"])).is_equal_to(1)
    assert_that(capsys.readouterr().err).contains("reusable-scorecards.yml")
    assert_that(sync.main(argv=[])).is_equal_to(0)
    assert_that(path.read_text()).is_equal_to(original)


def test_check_fails_on_an_uncovered_write_job(
    scratch: tuple[ModuleType, Path],
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Removing the Scorecard gate's dependency leaves a write job uncovered."""
    sync, workflows = scratch
    path = workflows / "reusable-scorecards.yml"
    text = path.read_text()
    assert_that(text).contains("    needs: egress-preset\n")
    path.write_text(text.replace("    needs: egress-preset\n", "", 1))
    assert_that(sync.main(argv=["--check"])).is_equal_to(1)
    assert_that(capsys.readouterr().err).contains(
        "reusable-scorecards.yml scorecards: holds a write token",
    )

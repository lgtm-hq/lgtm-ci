# SPDX-License-Identifier: MIT
"""Reads of the secrets context no name resolves, and the mint source (#1829).

A job that reads the secrets context in a way the validator cannot resolve to
a name (a computed index, ``toJSON(secrets)``, the bare context) could hand
over the tooling App credential, so it counts as taking the token before any
name is looked at: every use of the three listed actions in it is held to the
tooling's pins. A workflow that reads only literal, unrelated secrets is not.
"""

from __future__ import annotations

import shutil
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from assertpy import assert_that
from tooling_app_tree import PILOT, ROOT, VALIDATOR, Tree, pinned

OTHER = "0123456789abcdef0123456789abcdef01234567"
HARDEN = "step-security/harden-runner"
CHECKOUT = "actions/checkout"
MINT = "actions/create-github-app-token"
MINT_SOURCE = "scripts/ci/bootstrap/tooling-app-mint.yml"
HELD = "in a job that takes the tooling App token"
HEAD = "---\nname: Shape\non:\n  push:\n"


def job(mint_with: str, job_extra: str = "", pin: str = OTHER) -> str:
    """Return a job with the three actions at ``pin`` and an unreviewed step."""
    return (
        "jobs:\n  mint:\n    runs-on: ubuntu-latest\n"
        + job_extra
        + "    steps:\n"
        + f"      - uses: {HARDEN}@{pin}\n"
        + f"      - uses: {CHECKOUT}@{pin}\n"
        + "      - run: ./prepare.sh\n"
        + f"      - uses: {MINT}@{pin}\n        with:\n"
        + mint_with
    )


ALL_ENV = "ALL: ${{ toJSON(secrets) }}\n"
FROM_ALL = "fromJSON(env.ALL)[format('{0}{1}', 'LGTM_CI_TOOLING_', 'APP_PRIVATE_KEY')]"
# Each shape with the three actions at another commit; the held uses fail.
SHAPES = {
    "computed-name": job(
        "          client-id: ${{ secrets[format('{0}{1}', 'LGTM_CI_TOOLING_', "
        "'APP_CLIENT_ID')] }}\n"
        "          private-key: ${{ secrets[format('{0}{1}', 'LGTM_CI_TOOLING_', "
        "'APP_PRIVATE_KEY')] }}\n",
    ),
    "tojson-then-index": job(
        f"          private-key: ${{{{ {FROM_ALL} }}}}\n",
        "    env:\n      " + ALL_ENV,
    ),
    "env-index": job(
        "          private-key: ${{ secrets[env.X] }}\n",
        "    env:\n      X: KEY\n",
    ),
    "matrix-index": job(
        "          private-key: ${{ secrets[matrix.x] }}\n",
        "    strategy:\n      matrix:\n        x: [KEY]\n",
    ),
    "workflow-env": "env:\n  " + ALL_ENV + job("          private-key: x\n"),
    "job-env": job("          private-key: x\n", "    env:\n      " + ALL_ENV),
    "step-env": job("          private-key: x\n        env:\n          " + ALL_ENV),
    "local-action-with": (
        "jobs:\n  mint:\n    runs-on: ubuntu-latest\n    steps:\n"
        f"      - uses: {HARDEN}@{OTHER}\n"
        f"      - uses: {CHECKOUT}@{OTHER}\n"
        "      - uses: ./.github/actions/wrap\n        with:\n"
        "          all: ${{ toJSON(secrets) }}\n"
        f"      - uses: {MINT}@{OTHER}\n        with:\n          private-key: x\n"
    ),
}


@pytest.fixture(name="validator")
def fixture_validator(load_script: Callable[[str], ModuleType]) -> ModuleType:
    """Load the validator, which loads the App rules beside it."""
    return load_script(VALIDATOR)


@pytest.fixture(name="tree")
def fixture_tree(tmp_path: Path, validator: ModuleType) -> Tree:
    """Return scratch copies of the real pilot and composite."""
    return Tree(tmp_path / ".github", validator)


def run(tree: Tree) -> tuple[list[str], list[tuple[str, str, str]]]:
    """Return the rendered violations and the noted (file, job, action)."""
    notes: list[Any] = []
    findings, _ = tree.validator.validate(
        workflows_dir=tree.github / "workflows",
        actions_dir=tree.github / "actions",
        notes=notes,
    )
    rows = [(note.file, note.job, note.action) for note in notes]
    return [finding.render() for finding in findings], rows


def accepted(action: str) -> str:
    """Return the commit the real tooling pins ``action`` at."""
    commit: str = pinned(action).partition("@")[2]
    return commit


@pytest.mark.parametrize("shape", sorted(SHAPES))
def test_an_unresolved_secrets_read_holds_the_job(tree: Tree, shape: str) -> None:
    """Every use of the three actions in such a job must be the tooling's."""
    tree.write("shape.yml", HEAD + SHAPES[shape])

    findings, notes = run(tree)

    mine = [line for line in findings if line.startswith("shape.yml:")]
    assert_that(mine).is_length(3)
    for action in (HARDEN, CHECKOUT, MINT):
        assert_that("\n".join(mine)).contains(f"uses `{action}@{OTHER}` {HELD}")
    assert_that(findings).is_length(3)
    assert_that([row[0] for row in notes]).does_not_contain("shape.yml")


@pytest.mark.parametrize("shape", sorted(SHAPES))
def test_an_unresolved_read_at_the_tooling_pins_passes(tree: Tree, shape: str) -> None:
    """Held, not refused: as on main, accepted pins pass (no new failure)."""
    text = HEAD + SHAPES[shape]
    for action in (HARDEN, CHECKOUT, MINT):
        text = text.replace(f"{action}@{OTHER}", f"{action}@{accepted(action)}")
    tree.write("shape.yml", text)

    findings, notes = run(tree)

    assert_that(findings).is_empty()
    assert_that(notes).is_empty()


@pytest.mark.parametrize(
    "read",
    [
        "${{ secrets.DEPLOY_KEY }}",
        "${{ secrets['DEPLOY_KEY'] }}",
        "${{ secrets . DEPLOY_KEY }}",
    ],
    ids=["property", "literal-index", "spaced-property"],
)
def test_a_literal_unrelated_secret_is_not_held(tree: Tree, read: str) -> None:
    """A read that resolves to a name other than the App pair is not taking it."""
    tree.write("shape.yml", HEAD + job(f"          private-key: {read}\n"))

    findings, notes = run(tree)

    assert_that(findings).is_empty()
    assert_that(notes).is_equal_to(
        [
            ("shape.yml", "mint", CHECKOUT),
            ("shape.yml", "mint", MINT),
            ("shape.yml", "mint", HARDEN),
        ],
    )


def test_secrets_inherit_on_a_nested_call_is_not_a_held_job(tree: Tree) -> None:
    """``secrets: inherit`` is checked in the called file, as before."""
    caller = (
        HEAD + "jobs:\n  call:\n    uses: example/tooling/.github/workflows/"
        f"{PILOT}@{OTHER}\n    secrets: inherit\n"
        + "  own:\n    runs-on: ubuntu-latest\n    steps:\n"
        + f"      - uses: {CHECKOUT}@{OTHER}\n"
    )
    tree.write("caller.yml", caller)

    findings, notes = run(tree)

    assert_that(findings).is_empty()
    assert_that(notes).is_equal_to([("caller.yml", "own", CHECKOUT)])


def test_classification_reads_before_names(validator: ModuleType, tree: Tree) -> None:
    """The shapes count as taking the token; literal reads do not."""
    workflows = tree.github / "workflows"
    tree.write("control.yml", HEAD + job("          k: ${{ secrets.DEPLOY_KEY }}\n"))
    for shape, text in SHAPES.items():
        tree.write(f"{shape}.yml", HEAD + text)

    def held(name: str) -> int:
        root = validator.WorkflowCheck(workflows / name).root
        return len(validator.app.held_jobs(root))

    assert_that(held("control.yml")).is_zero()
    for shape in SHAPES:
        assert_that(held(f"{shape}.yml")).described_as(shape).is_equal_to(1)


# The mint source is read like the other two anchors.


def _scratch_tooling(root: Path, sync: ModuleType) -> None:
    """Copy every block source and pin source the validator reads."""
    sources = {block.script for block in sync.BLOCKS.values()}
    sources |= set(sync.PROFILE_BLOCKS.values())
    sources |= {
        "scripts/ci/actions/validate-harden-runner-action-ref.sh",
        ".github/actions/checkout-and-harden/action.yml",
    }
    for source in sorted(sources):
        (root / source).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / source, root / source)


def test_a_missing_mint_source_is_a_failure_on_that_file(
    tree: Tree,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """No traceback: an error on the source, and on each mint it would check."""
    ambient = tree.validator.app.ambient
    root = tmp_path / "tooling"
    _scratch_tooling(root, ambient.sync_inline_blocks)
    (root / MINT_SOURCE).unlink()
    monkeypatch.setattr(ambient, "SOURCE_ROOT", root)
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    argv = ["--workflows-dir", str(tree.github / "workflows")]
    argv += ["--actions-dir", str(tree.github / "actions")]

    code = tree.validator.main(argv)

    err = capsys.readouterr().err
    assert_that(code).is_equal_to(1)
    assert_that(err).does_not_contain("Traceback")
    assert_that(err).contains(
        f"  - {MINT_SOURCE}:1: [app] {MINT_SOURCE} is missing\n",
        f"[app] the mint step cannot be checked: its source {MINT_SOURCE} is "
        "missing or its tooling-app-mint block cannot be read",
    )

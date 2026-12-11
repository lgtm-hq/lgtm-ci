# SPDX-License-Identifier: MIT
"""Which jobs are held to the tooling's pins, and the drift notice (#1829).

Only a job that mints the tooling App token is held to the one commit the
tooling pins each pre-mint action at, read from the tooling's own files. A
workflow with no minting job may pin those actions differently; the validator
lists each difference as a notice and never fails on it.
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
ACTIONS = (HARDEN, CHECKOUT, MINT)
SOURCES = {
    HARDEN: "scripts/ci/actions/validate-harden-runner-action-ref.sh",
    CHECKOUT: ".github/actions/checkout-and-harden/action.yml",
    MINT: "scripts/ci/bootstrap/tooling-app-mint.yml",
}
REPOSITORY_STEP = "      - name: Checkout repository\n"
JOB_ENV = "    env:\n      # Every tooling consumer below"
FLAG_LINES = (
    "      LGTM_CI_TOOLING_APP_ID_SET: "
    "${{ secrets.LGTM_CI_TOOLING_APP_CLIENT_ID != '' }}\n"
    "      LGTM_CI_TOOLING_APP_KEY_SET: "
    "${{ secrets.LGTM_CI_TOOLING_APP_PRIVATE_KEY != '' }}\n"
)
APP_SECRETS = (
    "      LGTM_CI_TOOLING_APP_CLIENT_ID: "
    "${{ secrets.LGTM_CI_TOOLING_APP_CLIENT_ID }}\n"
    "      LGTM_CI_TOOLING_APP_PRIVATE_KEY: "
    "${{ secrets.LGTM_CI_TOOLING_APP_PRIVATE_KEY }}\n"
)
DIRECT = "own-title.yml"

# A workflow of the repository's own: no tooling, other pins.
OWN = f"""---
name: Own checks
on:
  push:
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: {HARDEN}@{OTHER} # v9.9.9
      - uses: {CHECKOUT}@{OTHER} # v9.9.9
"""
# A reusable that names the App secrets (declares and forwards them) and
# mints nothing itself.
FORWARDS = f"""---
name: Forwards only
on:
  workflow_call:
    secrets:
      LGTM_CI_TOOLING_TOKEN:
        required: false
      LGTM_CI_TOOLING_APP_CLIENT_ID:
        required: false
      LGTM_CI_TOOLING_APP_PRIVATE_KEY:
        required: false
jobs:
  title:
    uses: ./.github/workflows/{PILOT}
    secrets:
      LGTM_CI_TOOLING_TOKEN: ${{{{ secrets.LGTM_CI_TOOLING_TOKEN }}}}
{APP_SECRETS}  other:
    runs-on: ubuntu-latest
    steps:
      - uses: {CHECKOUT}@{OTHER} # v9.9.9
"""
# A caller that hands the App secrets to a remote reusable: not checked,
# because it mints nothing.
CALLER = f"""---
name: Caller
on:
  pull_request:
jobs:
  title:
    uses: example/tooling/.github/workflows/{PILOT}@{OTHER}
    secrets:
{APP_SECRETS}  app:
    runs-on: ubuntu-latest
    steps:
      - uses: {MINT}@{OTHER} # v9.9.9
        with:
          client-id: ${{{{ vars.OTHER_APP_ID }}}}
          private-key: ${{{{ secrets.OTHER_APP_KEY }}}}
"""
# A hand-written job that mints the tooling App token without the generated
# block.
HAND_MINT = f"""---
name: Hand mint
on:
  push:
jobs:
  mint:
    runs-on: ubuntu-latest
    steps:
      - uses: {HARDEN}@{OTHER} # v9.9.9
      - uses: {MINT}@{OTHER} # v9.9.9
        with:
          client-id: ${{{{ secrets.LGTM_CI_TOOLING_APP_CLIENT_ID }}}}
          private-key: ${{{{ secrets.LGTM_CI_TOOLING_APP_PRIVATE_KEY }}}}
"""


@pytest.fixture(name="validator")
def fixture_validator(load_script: Callable[[str], ModuleType]) -> ModuleType:
    """Load the validator, which loads the App rules beside it."""
    return load_script(VALIDATOR)


@pytest.fixture(name="tree")
def fixture_tree(tmp_path: Path, validator: ModuleType) -> Tree:
    """Return scratch copies of the real pilot and composite."""
    return Tree(tmp_path / ".github", validator)


def direct(tree: Tree, *, flags: bool = True) -> str:
    """Return the pilot as a workflow that cannot be called and mints itself.

    Only what ``workflow_call`` needs goes: the trigger and the secret
    declarations, and the presence flags when ``flags`` is False.
    """
    text: str = tree.pilot
    start = text.index("    secrets:\n      LGTM_CI_TOOLING_TOKEN:")
    text = text[:start] + text[text.index("\nenv:\n") :]
    text = text.replace("on:\n  workflow_call:\n", "on:\n  workflow_dispatch:\n", 1)
    if not flags:
        assert_that(text).contains(FLAG_LINES)
        text = text.replace(FLAG_LINES, "")
    return text


def run(tree: Tree) -> tuple[list[str], list[tuple[str, str, str, str]]]:
    """Return the rendered violations and the noted pin differences."""
    notes: list[Any] = []
    findings, _ = tree.validator.validate(
        workflows_dir=tree.github / "workflows",
        actions_dir=tree.github / "actions",
        notes=notes,
    )
    rows = [(n.file, n.action, n.found, n.accepted) for n in notes]
    return [finding.render() for finding in findings], rows


def accepted(action: str) -> str:
    """Return the commit the real tooling pins ``action`` at."""
    commit: str = pinned(action).partition("@")[2]
    return commit


# The accepted pins and where they come from.


def test_pin_sources_agree_with_the_minting_jobs(validator: ModuleType) -> None:
    """Each source names one commit, the one every minting job here uses."""
    pins, problems = validator.pin_sources.accepted_pins(ROOT)
    used: dict[str, set[str]] = {action: set() for action in ACTIONS}

    for path in sorted((ROOT / ".github" / "workflows").glob("reusable-*.yml")):
        check = validator.WorkflowCheck(path)
        check.run()
        for _, steps, target in check.minting:
            for step in steps.items[:target]:
                uses = validator.descend(step, "uses")
                name, _, ref = (uses.text if uses else "").partition("@")
                if name in used:
                    used[name].add(ref.split()[0])

    assert_that(problems).is_empty()
    assert_that(sorted(pins)).is_equal_to(sorted(ACTIONS))
    for action in ACTIONS:
        assert_that(used[action]).described_as(action).is_equal_to({pins[action]})


def test_the_repository_result_is_unchanged(validator: ModuleType) -> None:
    """The real tree passes, and nothing in it differs from the tooling's pins."""
    notes: list[Any] = []

    findings, converted = validator.validate(
        workflows_dir=ROOT / ".github" / "workflows",
        actions_dir=ROOT / ".github" / "actions",
        notes=notes,
    )

    assert_that(findings).is_empty()
    assert_that(converted).is_greater_than(0)
    assert_that(notes).is_empty()


def _break_source(root: Path, action: str) -> str:
    """Make one copied pin source unreadable; return the expected wording."""
    path = root / SOURCES[action]
    text = path.read_text(encoding="utf-8")
    if action == HARDEN:
        commit = accepted(HARDEN)
        path.write_text(text.replace(f"'{commit}'", "'v2.24.0'", 1), encoding="utf-8")
        return "found `v2.24.0`"
    if action == CHECKOUT:
        path.write_text(text + f"# uses: {CHECKOUT}@{OTHER}\n", encoding="utf-8")
        first, second = sorted((accepted(CHECKOUT), OTHER))
        return f"found `{first}`, `{second}`"
    path.unlink()
    return f"{SOURCES[MINT]} is missing"


@pytest.mark.parametrize("action", ACTIONS)
def test_unreadable_pin_source_fails_naming_the_file(
    tree: Tree,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    action: str,
) -> None:
    """A source without exactly one full commit is an error, never a count."""
    root = tmp_path / "tooling"
    for source in SOURCES.values():
        (root / source).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / source, root / source)
    expected = _break_source(root, action)
    monkeypatch.setattr(tree.validator.app.ambient, "SOURCE_ROOT", root)
    (tree.github / "workflows" / PILOT).unlink()
    tree.write("own.yml", OWN)

    findings, notes = run(tree)

    assert_that(findings).is_length(1)
    assert_that(findings[0]).starts_with(f"{SOURCES[action]}:").contains(
        (
            f"[app] {SOURCES[action]} is missing"
            if action == MINT
            else f"the accepted pin of {action} before the tooling App mint is read"
        ),
        expected,
    )
    # The action without an accepted pin is not compared at all.
    assert_that([row[1] for row in notes]).does_not_contain(action)


# Jobs that mint are held to the tooling's pins.


@pytest.mark.parametrize("action", ACTIONS)
def test_a_lone_minting_job_cannot_set_its_own_pin(tree: Tree, action: str) -> None:
    """Every copy of a pin moved together in the only workflow is still refused."""
    tree.edit(f"{action}@{accepted(action)}", f"{action}@{OTHER}", count=-1)

    findings, _ = run(tree)

    assert_that(findings).is_not_empty()
    assert_that("\n".join(findings)).contains(f"{action}@{OTHER}")


@pytest.mark.parametrize("kind", ["generated", "hand-written"])
def test_other_pre_mint_commit_fails_in_any_minting_workflow(
    tree: Tree,
    kind: str,
) -> None:
    """Generated or not, a pre-mint step at another commit fails its file."""
    step = f"      - name: Early\n        uses: {CHECKOUT}@{OTHER}\n"
    tree.edit(REPOSITORY_STEP, step + REPOSITORY_STEP)
    name = PILOT
    if kind == "hand-written":
        tree.write(DIRECT, direct(tree))
        (tree.github / "workflows" / PILOT).unlink()
        name = DIRECT

    findings, notes = run(tree)

    early = [line for line in findings if "`Early`" in line]
    assert_that(early).is_length(1)
    assert_that(early[0]).starts_with(f"{name}:").contains(
        f"it uses `{CHECKOUT}@{OTHER}`",
        f"must be pinned at the full commit the tooling pins it at in "
        f"{SOURCES[CHECKOUT]} ({CHECKOUT}@{accepted(CHECKOUT)})",
    )
    assert_that(notes).is_empty()


# A workflow that cannot be called and mints the tooling App token.


@pytest.mark.parametrize("flags", [True, False], ids=["flags", "no-flags"])
def test_direct_mint_passes_without_workflow_call_rules(
    tree: Tree,
    flags: bool,
) -> None:
    """No secret declarations, and the presence flags are optional."""
    tree.write(DIRECT, direct(tree, flags=flags))

    findings, notes = run(tree)

    assert_that(findings).is_empty()
    assert_that(notes).is_empty()


@pytest.mark.parametrize(
    ("old", "new", "expected"),
    [
        (
            JOB_ENV,
            JOB_ENV.replace("    env:\n", "    env:\n      MY_SETTING: x\n"),
            "may not set `MY_SETTING`: only the names on the reviewed list",
        ),
        (
            JOB_ENV,
            "    container: ubuntu:24.04\n" + JOB_ENV,
            "a job that mints the tooling App token may not run in a `container:`",
        ),
        (
            JOB_ENV,
            "    defaults:\n      run:\n        shell: python\n" + JOB_ENV,
            "job `semantic-title` sets `defaults.run`",
        ),
        (
            REPOSITORY_STEP,
            "      - name: Early\n        run: ./prepare.sh\n" + REPOSITORY_STEP,
            "step `Early` runs before the tooling App mint and is not a reviewed shape",
        ),
    ],
    ids=["env", "container", "defaults-run", "step-shape"],
)
def test_direct_mint_gets_every_pre_mint_check(
    tree: Tree,
    old: str,
    new: str,
    expected: str,
) -> None:
    """The ambient rule applies to a direct mint as it does to a reusable."""
    tree.edit(old, new)
    tree.write(DIRECT, direct(tree))
    (tree.github / "workflows" / PILOT).unlink()

    findings, _ = run(tree)

    assert_that([line for line in findings if expected in line]).is_length(1)
    assert_that([line.partition(":")[0] for line in findings]).contains_only(DIRECT)


def test_hand_written_mint_without_the_block_fails(tree: Tree) -> None:
    """A direct mint outside the generated block is checked, not skipped."""
    tree.write("hand-mint.yml", HAND_MINT)

    findings, notes = run(tree)

    mine = [line for line in findings if line.startswith("hand-mint.yml:")]
    assert_that(mine).is_not_empty()
    assert_that("\n".join(mine)).contains("LGTM_CI_TOOLING_APP_CLIENT_ID")
    assert_that(notes).is_empty()


def test_naming_the_secrets_is_not_minting(validator: ModuleType, tree: Tree) -> None:
    """Forwarding the App secrets does not make a job a minting job."""
    tree.write(DIRECT, direct(tree))
    tree.write("caller.yml", CALLER)
    tree.write("hand-mint.yml", HAND_MINT)
    workflows = tree.github / "workflows"

    def mints(name: str) -> bool:
        root = validator.WorkflowCheck(workflows / name).root
        return bool(validator.app.mints_directly(root))

    assert_that(mints("caller.yml")).is_false()
    assert_that(mints(DIRECT)).is_true()
    assert_that(mints("hand-mint.yml")).is_true()


# Workflows with no minting job: a notice, never a failure.


def test_mixed_directory_passes_and_notes_each_difference(tree: Tree) -> None:
    """Generated and hand-written workflows on different pins."""
    tree.write("own.yml", OWN)
    tree.write("reusable-forwards.yml", FORWARDS)
    tree.write("caller.yml", CALLER)

    findings, notes = run(tree)

    assert_that(findings).is_empty()
    assert_that(notes).is_equal_to(
        [
            ("caller.yml", MINT, OTHER, accepted(MINT)),
            ("own.yml", CHECKOUT, OTHER, accepted(CHECKOUT)),
            ("own.yml", HARDEN, OTHER, accepted(HARDEN)),
            ("reusable-forwards.yml", CHECKOUT, OTHER, accepted(CHECKOUT)),
        ],
    )


def test_notice_names_both_commits_and_never_fails(
    tree: Tree,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A notice and a summary line per difference; exit status stays 0."""
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    tree.write("own.yml", OWN)
    argv = ["--workflows-dir", str(tree.github / "workflows")]
    argv += ["--actions-dir", str(tree.github / "actions")]

    code = tree.validator.main(argv)

    out = capsys.readouterr().out
    assert_that(code).is_equal_to(0)
    notices = [line for line in out.splitlines() if line.startswith("::notice")]
    assert_that(notices).is_length(2)
    for action, line in zip((CHECKOUT, HARDEN), notices, strict=True):
        assert_that(line).contains(
            f"own.yml pins {action}@{OTHER}, different from the tooling's "
            f"{action}@{accepted(action)} ({SOURCES[action]})",
        )
    written = summary.read_text(encoding="utf-8")
    assert_that(written).contains(f"- own.yml pins {HARDEN}@{OTHER}, different")
    for text in (out, written):
        assert_that(text.lower()).does_not_contain("older").does_not_contain("newer")


def test_unwritable_summary_does_not_fail(
    tree: Tree,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The notice cannot turn a pass into a failure."""
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path))
    tree.write("own.yml", OWN)
    argv = ["--workflows-dir", str(tree.github / "workflows")]
    argv += ["--actions-dir", str(tree.github / "actions")]

    code = tree.validator.main(argv)

    assert_that(code).is_equal_to(0)
    err = capsys.readouterr().err
    assert_that(err).contains("WARNING: job summary not written")

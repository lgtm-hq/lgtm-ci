# SPDX-License-Identifier: MIT
"""Which jobs are held to the tooling's pins, and the drift notice (#1829).

In a job that takes the tooling App token every use of the three listed
actions must be the commit the tooling pins it at, read from the tooling's
own files. Every other use may differ; the validator lists each difference
as a notice and never fails on it.
"""

from __future__ import annotations

import shutil
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from assertpy import assert_that
from tooling_app_tree import PILOT, ROOT, VALIDATOR, Tree, accepted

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
DRIFT = "::notice title=pin different from the tooling::"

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
# A caller that hands the App secrets to a remote reusable, and mints
# another App's token from two literal secrets. Naming the pair taints the
# file, so that job is held too (#1829).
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
          client-id: ${{{{ secrets.OTHER_APP_ID }}}}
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
# Indirect mints, each with an unapproved step and checkout before the mint:
# the App credential reaches the mint through an alias or a local action.
INDIRECT_HEAD = """---
name: Indirect mint
on:
  push:
"""
PREPARE = f"      - uses: {CHECKOUT}@{OTHER}\n" "      - run: ./prepare.sh\n"
WORKFLOW_ALIAS = "env:\n  K: ${{ secrets.LGTM_CI_TOOLING_APP_PRIVATE_KEY }}\n"
INDIRECT = {
    "job-env": INDIRECT_HEAD + "jobs:\n  mint:\n    runs-on: ubuntu-latest\n    env:\n"
    "      K: ${{ secrets.LGTM_CI_TOOLING_APP_PRIVATE_KEY }}\n    steps:\n"
    + PREPARE
    + f"      - uses: {MINT}@{OTHER}\n        with:\n"
    "          private-key: ${{ env.K }}\n",
    "step-env": INDIRECT_HEAD
    + "jobs:\n  mint:\n    runs-on: ubuntu-latest\n    steps:\n"
    + PREPARE
    + "      - run: ./mint.sh\n        env:\n"
    "          K: ${{ secrets.LGTM_CI_TOOLING_APP_PRIVATE_KEY }}\n",
    "workflow-env": INDIRECT_HEAD
    + WORKFLOW_ALIAS
    + "jobs:\n  mint:\n    runs-on: ubuntu-latest\n    steps:\n"
    + PREPARE
    + f"      - uses: {MINT}@{OTHER}\n        with:\n"
    "          private-key: ${{ env.K }}\n",
    "local-action": INDIRECT_HEAD
    + "jobs:\n  mint:\n    runs-on: ubuntu-latest\n    steps:\n"
    + PREPARE
    + "      - uses: ./.github/actions/mint-wrapper\n        with:\n"
    "          key: ${{ secrets.LGTM_CI_TOOLING_APP_PRIVATE_KEY }}\n",
}
# Pins a raw text search would misread: a quoted key, a folded value and a
# YAML alias count; a commented-out step does not.
HIDDEN = f"""---
name: Hidden pins
on:
  push:
jobs:
  quoted:
    runs-on: ubuntu-latest
    steps:
      - "uses": {CHECKOUT}@{OTHER}
      - uses: >-
          {HARDEN}@{OTHER}
      - &shared
        uses: {MINT}@{OTHER}
        with:
          app-id: ${{{{ secrets.OTHER_APP_ID }}}}
          private-key: ${{{{ secrets.OTHER_APP_KEY }}}}
      # - uses: {CHECKOUT}@0000000000000000000000000000000000000000
  again:
    runs-on: ubuntu-latest
    steps:
      - *shared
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


def run(tree: Tree) -> tuple[list[str], list[tuple[str, str, str, str, str]]]:
    """Return the rendered violations and the noted pin differences."""
    findings, noted = tree.validated()
    return findings, [(n.file, n.job, n.action, n.found, n.accepted) for n in noted]


def after_mint(text: str, action: str) -> str:
    """Move the first use of ``action`` after the mint to ``OTHER``."""
    if action == MINT:
        # A second, hand-written mint later in the job.
        end = "      # lgtm-ci-inline:end tooling-app-mint\n"
        step = f"      - name: Late\n        uses: {MINT}@{OTHER}\n"
        assert_that(text).contains(end)
        return text.replace(end, end + step, 1)
    start = text.index("id: tooling-app-token")
    at = text.index(f"{action}@{accepted(action)}", text.index("\n", start))
    return text[:at] + text[at:].replace(accepted(action), OTHER, 1)


# The accepted pins and where they come from.


def test_pin_sources_agree_with_the_minting_jobs(validator: ModuleType) -> None:
    """Each source names one commit, the one every held job here uses."""
    pins, problems = validator.pin_sources.accepted_pins(ROOT)
    used: dict[str, set[str]] = {action: set() for action in ACTIONS}

    for path in sorted((ROOT / ".github" / "workflows").glob("reusable-*.yml")):
        root = validator.WorkflowCheck(path).root
        for job in validator.app.held_jobs(root):
            for step in validator.descend(job, "steps").items:
                action, ref = validator.pin_sources.listed_uses(step)
                if action:
                    used[action].add(ref)

    assert_that(problems).is_empty()
    assert_that(sorted(pins)).is_equal_to(sorted(ACTIONS))
    for action in ACTIONS:
        assert_that(used[action]).described_as(action).is_equal_to({pins[action]})


@pytest.mark.parametrize("scope", ["global", "tooling"])
def test_the_repository_result_is_unchanged(validator: ModuleType, scope: str) -> None:
    """The real tree passes in both scopes, and nothing in it differs."""
    notes: list[Any] = []

    findings, converted = validator.validate(
        workflows_dir=ROOT / ".github" / "workflows",
        actions_dir=ROOT / ".github" / "actions",
        notes=notes,
        scope=scope,
    )

    assert_that(findings).is_empty()
    assert_that(converted).is_greater_than(0)
    assert_that(notes).is_empty()


def _copy_sources(root: Path) -> None:
    """Copy the three pin sources into a scratch tooling checkout."""
    for source in SOURCES.values():
        (root / source).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / source, root / source)


def _rewrite(root: Path, action: str, old: str, new: str) -> None:
    """Replace ``old`` once in one copied source, ``{sha}`` its commit."""
    path = root / SOURCES[action]
    text = path.read_text(encoding="utf-8")
    old = old.format(sha=accepted(action), other=OTHER)
    assert_that(text).contains(old)
    new = new.format(sha=accepted(action), other=OTHER)
    path.write_text(text.replace(old, new, 1), encoding="utf-8")


BROKEN_SOURCES = [
    pytest.param((HARDEN, "'{sha}'", "'v2.24.0'", "`HARDEN_SHA='v2.24.0' #"), id="tag"),
    pytest.param(
        (HARDEN, "'{sha}'", "'{sha}'junk", "`HARDEN_SHA='{sha}'junk #"),
        id="harden-junk",
    ),
    pytest.param(
        (
            HARDEN,
            "'{sha}'",
            "'{sha}'\nHARDEN_SHA='{other}'",
            "`HARDEN_SHA='{other}' #",
        ),
        id="harden-twice",
    ),
    pytest.param(
        (CHECKOUT, "@{sha}", "@{sha}#junk", f"`{CHECKOUT}@{{sha}}#junk`"),
        id="checkout-junk",
    ),
    pytest.param(
        (
            CHECKOUT,
            "branding:",
            f"extra:\n  uses: {CHECKOUT}@{{other}}\nbranding:",
            f"`{CHECKOUT}@{{other}}`",
        ),
        id="checkout-two-commits",
    ),
    pytest.param(
        (MINT, "@{sha}", "@{sha}#junk", f"`{MINT}@{{sha}}#junk`"),
        id="mint-junk",
    ),
]


@pytest.mark.parametrize("case", BROKEN_SOURCES)
def test_unreadable_pin_source_fails_naming_the_file(
    tree: Tree,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    case: tuple[str, str, str, str],
) -> None:
    """Only the whole literal value is read; anything else names the file."""
    action, old, new, expected = case
    root = tmp_path / "tooling"
    _copy_sources(root)
    _rewrite(root, action, old, new)
    monkeypatch.setattr(tree.validator.app.ambient, "SOURCE_ROOT", root)
    (tree.github / "workflows" / PILOT).unlink()
    tree.write("own.yml", OWN)

    findings, notes = run(tree)

    assert_that(findings).is_length(1)
    assert_that(findings[0]).starts_with(f"{SOURCES[action]}:").contains(
        f"[app] the accepted pin of {action} is read from {SOURCES[action]}",
        expected.format(sha=accepted(action), other=OTHER),
    )
    # The action without an accepted pin is not compared at all.
    assert_that([row[2] for row in notes]).does_not_contain(action)


def test_missing_pin_source_fails_naming_the_file(
    tree: Tree,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A source that is gone is an error on that path."""
    root = tmp_path / "tooling"
    _copy_sources(root)
    (root / SOURCES[MINT]).unlink()
    monkeypatch.setattr(tree.validator.app.ambient, "SOURCE_ROOT", root)
    (tree.github / "workflows" / PILOT).unlink()

    findings, _ = run(tree)

    assert_that(findings).is_equal_to(
        [f"{SOURCES[MINT]}:1: [app] {SOURCES[MINT]} is missing"],
    )


def test_a_commented_pin_in_a_source_is_not_read(
    tree: Tree,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A YAML source is parsed, so a comment cannot add a second commit."""
    root = tmp_path / "tooling"
    _copy_sources(root)
    _rewrite(root, CHECKOUT, "branding:", f"# uses: {CHECKOUT}@{OTHER}\nbranding:")
    monkeypatch.setattr(tree.validator.app.ambient, "SOURCE_ROOT", root)
    (tree.github / "workflows" / PILOT).unlink()
    tree.write("own.yml", OWN)

    findings, notes = run(tree)

    assert_that(findings).is_empty()
    assert_that(notes).contains(
        ("own.yml", "test", CHECKOUT, OTHER, accepted(CHECKOUT)),
    )


# Every use in a job that takes the token is held to the tooling's pins.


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


@pytest.mark.parametrize("kind", ["generated", "hand-written"])
@pytest.mark.parametrize("action", [CHECKOUT, MINT])
def test_a_use_after_the_mint_is_held(tree: Tree, kind: str, action: str) -> None:
    """The tooling checkout that receives the token is held too."""
    name, text = PILOT, tree.pilot
    if kind == "hand-written":
        (tree.github / "workflows" / PILOT).unlink()
        name, text = DIRECT, direct(tree)
    tree.write(name, after_mint(text, action))

    findings, notes = run(tree)

    held = [line for line in findings if "in a job that takes the tooling App" in line]
    assert_that(held).is_length(1)
    assert_that(held[0]).starts_with(f"{name}:").contains(
        f"uses `{action}@{OTHER}`",
        f"every use of {action} in such a job must be the full commit the tooling "
        f"pins it at in {SOURCES[action]} ({action}@{accepted(action)})",
    )
    assert_that(notes).is_empty()


def test_hand_written_mint_without_the_block_fails(tree: Tree) -> None:
    """A direct mint outside the generated block is checked, not skipped."""
    tree.write("hand-mint.yml", HAND_MINT)

    findings, notes = run(tree)

    mine = [line for line in findings if line.startswith("hand-mint.yml:")]
    assert_that("\n".join(mine)).contains(
        "[leak] `LGTM_CI_TOOLING_APP_CLIENT_ID` may appear only",
        f"uses `{HARDEN}@{OTHER}` in a job that takes the tooling App token",
        f"uses `{MINT}@{OTHER}` in a job that takes the tooling App token",
    )
    assert_that(notes).is_empty()


@pytest.mark.parametrize("kind", sorted(INDIRECT))
def test_indirect_mint_is_checked_and_refused(tree: Tree, kind: str) -> None:
    """An alias or a local action does not hide a job that takes the token."""
    wrapper = tree.github / "actions" / "mint-wrapper"
    wrapper.mkdir()
    (wrapper / "action.yml").write_text(
        "---\nname: Mint wrapper\ninputs:\n  key:\n    required: true\n"
        "runs:\n  using: composite\n  steps:\n"
        f"    - uses: {MINT}@{OTHER}\n      with:\n"
        "        private-key: ${{ inputs.key }}\n",
        encoding="utf-8",
    )
    tree.write("indirect.yml", INDIRECT[kind])

    findings, notes = run(tree)

    mine = "\n".join(line for line in findings if line.startswith("indirect.yml:"))
    assert_that(mine).contains(
        "[leak] `LGTM_CI_TOOLING_APP_PRIVATE_KEY` may appear only",
        f"uses `{CHECKOUT}@{OTHER}` in a job that takes the tooling App token",
    )
    assert_that([row[0] for row in notes]).does_not_contain("indirect.yml")


def test_naming_the_secrets_is_not_minting(validator: ModuleType, tree: Tree) -> None:
    """Forwarding the App secrets to a reusable is not taking them."""
    tree.write(DIRECT, direct(tree))
    tree.write("caller.yml", CALLER)
    tree.write("hand-mint.yml", HAND_MINT)
    for kind, text in INDIRECT.items():
        tree.write(f"indirect-{kind}.yml", text)
    workflows = tree.github / "workflows"

    def takes(name: str) -> bool:
        root = validator.WorkflowCheck(workflows / name).root
        return bool(validator.app.takes_pair_directly(root))

    assert_that(takes("caller.yml")).is_false()
    indirect = [f"indirect-{kind}.yml" for kind in INDIRECT]
    for name in (DIRECT, "hand-mint.yml", *indirect):
        assert_that(takes(name)).described_as(name).is_true()


# Everything not held: a notice, never a failure.


def test_mixed_directory_holds_tainted_files_and_notes_the_rest(tree: Tree) -> None:
    """Generated and hand-written workflows on different pins (#1829).

    A file that names the tooling App pair (a declaration, or a call's
    ``secrets:``) is tainted, so every job in it is held, mint or not; an
    untainted file is only noted.
    """
    tree.write("own.yml", OWN)
    tree.write("reusable-forwards.yml", FORWARDS)
    tree.write("caller.yml", CALLER)

    findings, notes = run(tree)

    held = sorted(line.partition(":")[0] for line in findings)
    assert_that(held).is_equal_to(["caller.yml", "reusable-forwards.yml"])
    assert_that("\n".join(findings)).contains(
        f"uses `{MINT}@{OTHER}` in a job that takes the tooling App token",
        f"uses `{CHECKOUT}@{OTHER}` in a job that takes the tooling App token",
    )
    assert_that(notes).is_equal_to(
        [
            ("own.yml", "test", CHECKOUT, OTHER, accepted(CHECKOUT)),
            ("own.yml", "test", HARDEN, OTHER, accepted(HARDEN)),
        ],
    )


def test_a_non_minting_job_in_a_tainted_file_is_held(tree: Tree) -> None:
    """Outputs flow between jobs of one file, so every job there is held."""
    side = "  side:\n    runs-on: ubuntu-latest\n    steps:\n"
    side += f"      - uses: {CHECKOUT}@{OTHER}\n"
    tree.edit("  semantic-title:\n", side + "  semantic-title:\n")

    findings, notes = run(tree)

    assert_that(findings).is_length(1)
    assert_that(findings[0]).starts_with(f"{PILOT}:").contains(
        f"uses `{CHECKOUT}@{OTHER}` in a job that takes the tooling App token",
    )
    assert_that(notes).is_empty()


def test_notice_reads_the_parsed_steps(tree: Tree) -> None:
    """Quoted keys, folded values and aliases count; comments do not."""
    tree.write("hidden.yml", HIDDEN)

    findings, notes = run(tree)

    assert_that(findings).is_empty()
    assert_that(notes).is_equal_to(
        [
            ("hidden.yml", "again", MINT, OTHER, accepted(MINT)),
            ("hidden.yml", "quoted", CHECKOUT, OTHER, accepted(CHECKOUT)),
            ("hidden.yml", "quoted", MINT, OTHER, accepted(MINT)),
            ("hidden.yml", "quoted", HARDEN, OTHER, accepted(HARDEN)),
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
    monkeypatch.setenv("LGTM_CI_TOOLING_PIN_SCOPE", "tooling")
    tree.write("own.yml", OWN)
    argv = ["--workflows-dir", str(tree.github / "workflows")]
    argv += ["--actions-dir", str(tree.github / "actions")]

    code = tree.validator.main(argv)

    out = capsys.readouterr().out
    assert_that(code).is_equal_to(0)
    lines = out.splitlines()
    scope_notice = [line for line in lines if "title=tooling pin scope::" in line]
    assert_that(scope_notice).is_length(1)
    notices = [line for line in lines if line.startswith(DRIFT)]
    for action, line in zip((CHECKOUT, HARDEN), notices, strict=True):
        assert_that(line).is_equal_to(
            "::notice title=pin different from the tooling::own.yml job `test` uses "
            f"{action}@{OTHER}, different from the tooling's "
            f"{action}@{accepted(action)} ({SOURCES[action]}); this job does not "
            "take the tooling App token, so it is not held to that pin",
        )
    written = summary.read_text(encoding="utf-8")
    line = f"- own.yml job `test` uses {HARDEN}@{OTHER}, different"
    assert_that(written).contains(line)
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
    monkeypatch.setenv("LGTM_CI_TOOLING_PIN_SCOPE", "tooling")
    tree.write("own.yml", OWN)
    argv = ["--workflows-dir", str(tree.github / "workflows")]
    argv += ["--actions-dir", str(tree.github / "actions")]

    code = tree.validator.main(argv)

    assert_that(code).is_equal_to(0)
    err = capsys.readouterr().err
    assert_that(err).contains("WARNING: job summary not written")

# SPDX-License-Identifier: MIT
"""A job that contains a mint is held by default (#1829).

A mint is a step that uses ``actions/create-github-app-token``, or any other
action except checkout and harden-runner whose inputs or environment receive
anything from the secrets context. Such a job is exempt from the pin rule only
in a workflow that cannot be called, when every mint takes both credentials as
one literal ``${{ secrets.NAME }}`` each, neither naming the tooling App pair,
and the job neither names the pair nor reads the secrets context loosely.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path
from types import ModuleType

import pytest
from assertpy import assert_that
from tooling_app_tree import VALIDATOR, Tree, pinned

OTHER = "0123456789abcdef0123456789abcdef01234567"
HARDEN = "step-security/harden-runner"
CHECKOUT = "actions/checkout"
MINT = "actions/create-github-app-token"
HELD = "in a job that takes the tooling App token"
PUSH = (
    "---\nname: Shape\non:\n  push:\n  workflow_dispatch:\n    inputs:\n"
    "      id:\n        type: string\njobs:\n"
)
CALL = (
    "---\nname: Named\non:\n  workflow_call:\n    secrets:\n      id:\n"
    "        required: false\n      key:\n        required: false\njobs:\n"
)
LITERAL_AND_OWNER_LINE = "          owner: ${{ secrets.OWNER }}\n"
QUOTED_MINT = '"Actions/Create-GitHub-App-Token'
LITERAL = (
    "          app-id: ${{ secrets.OTHER_APP_ID }}\n"
    "          private-key: ${{ secrets.OTHER_APP_KEY }}\n"
)
LITERAL_AND_OWNER = LITERAL + LITERAL_AND_OWNER_LINE


def job(name: str, credentials: str, extra: str = "", mint: str = MINT) -> str:
    """Return a job with the three actions at ``OTHER`` and a mint step."""
    return (
        f"  {name}:\n    runs-on: ubuntu-latest\n{extra}    steps:\n"
        f"      - uses: {HARDEN}@{OTHER}\n"
        f"      - uses: {CHECKOUT}@{OTHER}\n"
        "      - run: ./prepare.sh\n"
        f"      - id: mint\n        uses: {mint}@{OTHER}\n        with:\n" + credentials
    )


PRODUCER = (
    "  produce:\n    runs-on: ubuntu-latest\n    outputs:\n"
    "      key: ${{ steps.k.outputs.key }}\n    steps:\n"
    "      - id: k\n        run: ./encode.sh\n"
)
# A producer that hands a key on through its outputs (#1829): from the
# tooling pair by name, or from the whole secrets context.
SOURCE_BY_NAME = "${{ secrets.LGTM_CI_TOOLING_APP_PRIVATE_KEY }}"
SOURCE_WHOLE = "${{ toJSON(secrets) }}"


def producer(source: str) -> str:
    """Return a job whose step output carries ``source``."""
    return PRODUCER.replace(
        "        run: ./encode.sh\n",
        f"        run: ./encode.sh\n        env:\n          K: {source}\n",
    )


def receiver(action: str, key: str, before: str = "") -> str:
    """Return the job ``mint``: no mint action, a key handed to ``action``."""
    return (
        "  mint:\n    runs-on: ubuntu-latest\n"
        + ("    needs: produce\n" if "needs." in key else "")
        + "    steps:\n"
        + f"      - uses: {HARDEN}@{OTHER}\n"
        + f"      - uses: {CHECKOUT}@{OTHER}\n"
        + before
        + f"      - uses: {action}\n        with:\n          key: {key}\n"
    )


NEEDS_KEY = "${{ needs.produce.outputs.key }}"
STEP_KEY = "${{ steps.k.outputs.key }}"
LOCAL = "./.github/actions/wrap"
REMOTE = f"example-org/app-token@{OTHER}"
RENAMED_CALLER = (
    "---\nname: Caller\non:\n  push:\njobs:\n  call:\n"
    "    uses: ./.github/workflows/reusable-named.yml\n    secrets:\n"
    "      id: ${{ secrets.LGTM_CI_TOOLING_APP_CLIENT_ID }}\n"
    "      key: ${{ secrets.LGTM_CI_TOOLING_APP_PRIVATE_KEY }}\n"
)


def callable_job(steps: str) -> str:
    """Return a callable workflow whose job ``mint`` runs ``steps``."""
    return (
        CALL
        + "  mint:\n    runs-on: ubuntu-latest\n    steps:\n"
        + f"      - uses: {HARDEN}@{OTHER}\n"
        + f"      - uses: {CHECKOUT}@{OTHER}\n"
        + steps
    )


KEY_ENV = "          KEY: ${{ secrets.key }}\n"
KEY_STEP = "      - id: k\n        run: ./encode.sh\n        env:\n" + KEY_ENV
TO_LOCAL = f"      - uses: {LOCAL}\n        with:\n          key: {STEP_KEY}\n"
# Each shape: workflow files, and the file whose minting job is held.
HELD_SHAPES = {
    "forwarded-under-other-names": (
        {
            "caller.yml": "---\nname: Caller\non:\n  push:\njobs:\n  call:\n"
            "    uses: ./.github/workflows/reusable-named.yml\n    secrets:\n"
            "      id: ${{ secrets.LGTM_CI_TOOLING_APP_CLIENT_ID }}\n"
            "      key: ${{ secrets.LGTM_CI_TOOLING_APP_PRIVATE_KEY }}\n",
            "reusable-named.yml": CALL
            + job(
                "mint",
                "          app-id: ${{ secrets.id }}\n"
                "          private-key: ${{ secrets.key }}\n",
            ),
        },
        "reusable-named.yml",
    ),
    "key-through-needs": (
        {
            "shape.yml": PUSH
            + PRODUCER
            + job(
                "mint",
                "          app-id: ${{ vars.APP_ID }}\n"
                "          private-key: ${{ needs.produce.outputs.key }}\n",
                "    needs: produce\n",
            ),
        },
        "shape.yml",
    ),
    "vars": (
        {
            "shape.yml": PUSH
            + job(
                "mint",
                "          app-id: ${{ vars.APP_ID }}\n"
                "          private-key: ${{ secrets.OTHER_APP_KEY }}\n",
            ),
        },
        "shape.yml",
    ),
    "inputs": (
        {
            "shape.yml": PUSH
            + job(
                "mint",
                "          app-id: ${{ inputs.id }}\n"
                "          private-key: ${{ secrets.OTHER_APP_KEY }}\n",
            ),
        },
        "shape.yml",
    ),
    "steps-outputs": (
        {
            "shape.yml": PUSH
            + job(
                "mint",
                "          app-id: ${{ secrets.OTHER_APP_ID }}\n"
                "          private-key: ${{ steps.k.outputs.key }}\n",
            ),
        },
        "shape.yml",
    ),
    "env": (
        {
            "shape.yml": PUSH
            + job(
                "mint",
                "          app-id: ${{ secrets.OTHER_APP_ID }}\n"
                "          private-key: ${{ env.K }}\n",
                "    env:\n      K: x\n",
            ),
        },
        "shape.yml",
    ),
    "concatenated": (
        {
            "shape.yml": PUSH
            + job(
                "mint",
                "          app-id: ${{ secrets.OTHER_APP_ID }}\n"
                "          private-key: ${{ secrets.A }}${{ secrets.B }}\n",
            ),
        },
        "shape.yml",
    ),
    "defaulted": (
        {
            "shape.yml": PUSH
            + job(
                "mint",
                "          app-id: ${{ secrets.OTHER_APP_ID }}\n"
                "          private-key: ${{ secrets.KEY || secrets.OTHER_APP_KEY }}\n",
            ),
        },
        "shape.yml",
    ),
    "callable-unrelated-names": (
        {"reusable-other.yml": CALL + job("mint", LITERAL)},
        "reusable-other.yml",
    ),
    "tooling-pair-by-name": (
        {
            "shape.yml": PUSH
            + job(
                "mint",
                "          app-id: ${{ secrets.LGTM_CI_TOOLING_APP_CLIENT_ID }}\n"
                "          private-key: ${{ secrets.OTHER_APP_KEY }}\n",
            ),
        },
        "shape.yml",
    ),
    "other-input-reads-a-secret": (
        {
            "shape.yml": PUSH + job("mint", LITERAL_AND_OWNER),
        },
        "shape.yml",
    ),
    "letter-case-and-quoting": (
        {
            "shape.yml": PUSH
            + job("mint", "          private-key: x\n", mint=QUOTED_MINT).replace(
                f"Token@{OTHER}\n",
                f'Token@{OTHER}"\n',
            ),
        },
        "shape.yml",
    ),
    "remote-action-with-a-secret": (
        {
            "shape.yml": PUSH
            + job(
                "mint",
                "          key: ${{ secrets.OTHER_APP_KEY }}\n",
                mint="example-org/app-token",
            ),
        },
        "shape.yml",
    ),
    "needs-to-local-action": (
        {"shape.yml": PUSH + producer(SOURCE_WHOLE) + receiver(LOCAL, NEEDS_KEY)},
        "shape.yml",
    ),
    "needs-to-remote-action": (
        {"shape.yml": PUSH + producer(SOURCE_WHOLE) + receiver(REMOTE, NEEDS_KEY)},
        "shape.yml",
    ),
    "needs-to-local-action-pair-by-name": (
        {"shape.yml": PUSH + producer(SOURCE_BY_NAME) + receiver(LOCAL, NEEDS_KEY)},
        "shape.yml",
    ),
    "step-output-to-local-action": (
        {
            "shape.yml": PUSH
            + receiver(
                LOCAL,
                STEP_KEY,
                f"      - id: k\n        run: ./encode.sh\n        env:\n"
                f"          K: {SOURCE_WHOLE}\n",
            ),
        },
        "shape.yml",
    ),
    "tainted-file-non-minting-job": (
        {
            "shape.yml": PUSH
            + producer(SOURCE_WHOLE)
            + "  mint:\n    runs-on: ubuntu-latest\n    steps:\n"
            + f"      - uses: {HARDEN}@{OTHER}\n"
            + f"      - uses: {CHECKOUT}@{OTHER}\n"
            + "      - run: ./build.sh\n",
        },
        "shape.yml",
    ),
    "callable-renamed-pair-to-a-script": (
        {
            "caller.yml": RENAMED_CALLER,
            "reusable-named.yml": callable_job(
                "      - run: ./sign-jwt.sh && gh api /app\n        env:\n"
                "          ID: ${{ secrets.id }}\n          KEY: ${{ secrets.key }}\n",
            ),
        },
        "reusable-named.yml",
    ),
    "callable-step-output-to-local-action": (
        {
            "reusable-step.yml": callable_job(
                KEY_STEP + TO_LOCAL,
            ),
        },
        "reusable-step.yml",
    ),
    "callable-github-env-to-local-action": (
        {
            "reusable-env.yml": callable_job(
                "      - run: ./to-github-env.sh\n        env:\n"
                "          KEY: ${{ secrets.key }}\n"
                f"      - uses: {LOCAL}\n",
            ),
        },
        "reusable-env.yml",
    ),
    "callable-one-unrelated-literal-secret": (
        {
            "reusable-npm.yml": callable_job(
                "      - run: ./publish.sh\n        env:\n"
                "          NPM: ${{ secrets.NPM_TOKEN }}\n",
            ),
        },
        "reusable-npm.yml",
    ),
    "caller-renaming-the-pair-own-job": (
        {
            "caller.yml": RENAMED_CALLER
            + "  mint:\n    runs-on: ubuntu-latest\n    steps:\n"
            + f"      - uses: {HARDEN}@{OTHER}\n"
            + f"      - uses: {CHECKOUT}@{OTHER}\n",
            "reusable-named.yml": CALL.replace("jobs:\n", "jobs: {}\n"),
        },
        "caller.yml",
    ),
    "local-action-with-a-secret": (
        {
            "shape.yml": PUSH
            + job(
                "mint",
                "          key: ${{ secrets.OTHER_APP_KEY }}\n",
                mint="./.github/actions/wrap",
            ).replace(f"./.github/actions/wrap@{OTHER}", "./.github/actions/wrap"),
        },
        "shape.yml",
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
    findings, noted = tree.validated()
    return findings, [(note.file, note.job, note.action) for note in noted]


def at_tooling_pins(text: str) -> str:
    """Return ``text`` with the three actions at the tooling's commits."""
    for action in (HARDEN, CHECKOUT, MINT):
        found = re.compile(rf"{re.escape(action)}@{OTHER}", re.I)
        text = found.sub(pinned(action).replace("\\", "\\\\"), text)
    return text


@pytest.mark.parametrize("shape", sorted(HELD_SHAPES))
def test_a_job_with_a_mint_is_held(tree: Tree, shape: str) -> None:
    """Anything but the exact exempt shape holds the job's three actions."""
    files, held = HELD_SHAPES[shape]
    for name, text in files.items():
        tree.write(name, text)

    findings, notes = run(tree)

    mine = [line for line in findings if line.startswith(f"{held}:")]
    for action in (HARDEN, CHECKOUT):
        assert_that("\n".join(mine)).contains(f"uses `{action}@{OTHER}` {HELD}")
    assert_that([row[:2] for row in notes]).does_not_contain((held, "mint"))


@pytest.mark.parametrize("shape", sorted(HELD_SHAPES))
def test_a_held_job_at_the_tooling_pins_passes(tree: Tree, shape: str) -> None:
    """Held, as main holds every pin: at the tooling's commits it passes.

    Naming the tooling pair outside the generated block stays a ``leak``.
    """
    files, held = HELD_SHAPES[shape]
    for name, text in files.items():
        tree.write(name, at_tooling_pins(text))

    findings, _ = run(tree)

    mine = [line for line in findings if line.startswith(f"{held}:")]
    leaks = [line for line in mine if "[leak]" in line]
    assert_that(findings).is_equal_to(leaks)
    assert_that(bool(leaks)).is_equal_to(shape.endswith("pair-by-name"))


def test_another_apps_literal_mint_is_exempt_and_noted(tree: Tree) -> None:
    """Not callable, two literal secrets, neither the tooling pair: a notice."""
    tree.write("shape.yml", PUSH + job("mint", LITERAL))

    findings, notes = run(tree)

    assert_that(findings).is_empty()
    assert_that(notes).is_equal_to(
        [
            ("shape.yml", "mint", CHECKOUT),
            ("shape.yml", "mint", MINT),
            ("shape.yml", "mint", HARDEN),
        ],
    )


def test_a_callable_workflow_that_reads_no_secret_is_free(tree: Tree) -> None:
    """Callable, but no secret to hold the tooling pair: only a notice."""
    text = (
        "---\nname: Plain\non:\n  workflow_call:\njobs:\n"
        "  build:\n    runs-on: ubuntu-latest\n    steps:\n"
        f"      - uses: {HARDEN}@{OTHER}\n      - uses: {CHECKOUT}@{OTHER}\n"
        "      - run: ./build.sh\n"
    )
    tree.write("reusable-plain.yml", text)

    findings, notes = run(tree)

    assert_that(findings).is_empty()
    assert_that(notes).is_equal_to(
        [
            ("reusable-plain.yml", "build", CHECKOUT),
            ("reusable-plain.yml", "build", HARDEN),
        ],
    )


def test_a_workflow_without_a_mint_is_exempt(tree: Tree) -> None:
    """No mint, no App name, no loose read: only a notice."""
    text = (
        PUSH + "  build:\n    runs-on: ubuntu-latest\n    env:\n"
        "      NPM: ${{ secrets.NPM_TOKEN }}\n    steps:\n"
        f"      - uses: {HARDEN}@{OTHER}\n      - uses: {CHECKOUT}@{OTHER}\n"
        "      - run: ./build.sh\n"
    )
    tree.write("shape.yml", text)

    findings, notes = run(tree)

    assert_that(findings).is_empty()
    assert_that(notes).is_equal_to(
        [("shape.yml", "build", CHECKOUT), ("shape.yml", "build", HARDEN)],
    )


def test_every_mint_job_here_is_held_or_mints_another_app(
    validator: ModuleType,
) -> None:
    """In this repository only four jobs are exempt: each mints its own App."""
    app, descend = validator.app, validator.descend
    root_dir = Path(__file__).resolve().parents[2] / ".github" / "workflows"
    exempt = []
    for path in sorted(root_dir.glob("*.y*ml")):
        check = validator.WorkflowCheck(path)
        held = {id(job) for job in app.held_jobs(check.root, called=check.called)}
        workflow_env = app.reads_secrets(descend(check.root, "env"))
        for key, entry in validator.fields(descend(check.root, "jobs")).values():
            env = workflow_env or app.reads_secrets(descend(entry, "env"))
            steps = descend(entry, "steps")
            items = steps.items if steps is not None else []
            if id(entry) not in held and any(app.is_mint(s, env) for s in items):
                exempt.append(f"{path.name}:{key.text}")

    assert_that(exempt).is_equal_to(
        [
            "duplication-scan.yml:duplication-scan",
            "external-consumer-canary.yml:canary",
            "release-auto-merge.yml:release",
            "runner-governor.yml:governor",
        ],
    )

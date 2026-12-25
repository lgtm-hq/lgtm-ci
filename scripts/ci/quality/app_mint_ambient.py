#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""What reaches any App token mint besides its own ``with:`` (#1630).

``actions/create-github-app-token`` requests every ``INPUT_PERMISSION-*``
variable of its process environment, whoever set it. ``tooling_app_ambient.py``
guards the tooling App mint; this module applies its rules to every job that
mints any App token, in every workflow of the checked directory, callable or
not. ``validate_tooling_token.py`` runs it in the global scope only: in the
tooling scope the directory belongs to another repository.

Rule ``app-mint``, for the environment (the checks of
``tooling_app_ambient.py``, reported under its rule ``app``):

- The workflow ``env:`` and the job ``env:`` hold only names on ``ENV_KEYS``.
- No ``defaults.run`` in the file.

And for the job itself:

- No ``container:``.
- Every step up to and including the last mint is a known shape. A ``uses:``
  names an action in ``PRE_MINT_ACTIONS`` or ``EXPORTS_REVIEWED`` and has no
  ``env:``, the mint included. A ``run:`` is a script of ``PRE_MINT_SCRIPTS``
  or ``INLINE_REVIEWED``, a generated block, or one call of a tooling script
  (``SCRIPT_CALL``); neither the block nor the script may name ``GITHUB_ENV``
  or its helper. Its ``env:`` ends with the step, so ``INPUT_*`` is allowed
  there, but no other loader name: ``BASH_ENV`` would run code.

The steps are held less tightly than those before the tooling mint, because
these jobs run the tooling first. Not seen: a library a script sources, and
what a reviewed action does beyond the reason given for it. The App's
registration is the real limit of a token in every case.
"""

from __future__ import annotations

import re
from pathlib import Path

import tooling_app_ambient as ambient
import tooling_app_credential as app
from tooling_token_yaml import MAPPING, SCALAR, SEQUENCE, Node, descend, fields

THIS_FILE = "scripts/ci/quality/app_mint_ambient.py"
# The checkout this file is in: the scripts the steps call are read from it.
TOOLING_ROOT = Path(__file__).resolve().parents[3]
COMPOSITE = "./.lgtm-ci-tooling/.github/actions/checkout-and-harden"

# Actions that may run before an App mint, besides PRE_MINT_ACTIONS, with
# what each exports to later steps.
EXPORTS_REVIEWED = {
    COMPOSITE: "the tooling's own composite; none of its steps exports a variable",
    "astral-sh/setup-uv": "exports UV_* names and VIRTUAL_ENV only",
    "actions/setup-node": "exports NPM_CONFIG_USERCONFIG and NODE_AUTH_TOKEN only",
    "actions/download-artifact": "exports nothing",
}
# Inline scripts that may run before an App mint, besides PRE_MINT_SCRIPTS.
INLINE_REVIEWED = frozenset(
    {
        # The generated check step of the tooling mint.
        str(app.TARGET_STEP["run"]),
        # reusable-ai-review.yml: fails when the review App pair is not set.
        '[[ -z "${APP_ID}" || "${APP_KEY_PRESENT}" != "true" ]] || exit 0\n'
        "printf '%s\\n' \"${MISSING_APP_ERRORS}\"\nexit 1\n",
    },
)
SCRIPT_CALL = re.compile(
    r"(?:bash |python3 -I )?(\.lgtm-ci-tooling/)?"
    r"(scripts/ci/(?:[\w-]+/)*[\w-]+\.(?:sh|py))(?: --[\w-]+)*\n?",
)
EXPORT = re.compile(r"GITHUB_ENV|set_github_env")
USES_KEYS = ambient.USES_KEYS | {"continue-on-error"}
RUN_KEYS = ambient.RUN_KEYS | {"continue-on-error"}


def is_app_mint(step: Node) -> bool:
    """Tell whether a step uses the minting action, in any letter case."""
    uses = descend(step, "uses")
    if uses is None or uses.kind != SCALAR:
        return False
    name: str = uses.text.strip().partition("@")[0].lower()
    return name == str(ambient.MINT_NAME)


def run_problem(run: str, *, called: bool) -> str:
    """Tell why a ``run:`` before an App mint is refused.

    Args:
        run: The ``run:`` text.
        called: Whether the workflow can be called; a bare ``scripts/ci`` path
            is then a file of the calling repository.

    Returns:
        str: The reason, or an empty string for a known shape.
    """
    if run in ambient.PRE_MINT_SCRIPTS or run in INLINE_REVIEWED:
        return ""
    begin = ambient.BEGIN.match(run)
    call = SCRIPT_CALL.fullmatch(run)
    sync = ambient.sync_inline_blocks
    if begin and begin.group(1) in {*sync.BLOCKS, *sync.PROFILE_BLOCKS}:
        text = run if run == ambient.block_text(begin.group(1)) else ""
    elif call and (call.group(1) or not called):
        script = TOOLING_ROOT / call.group(2)
        text = script.read_text(encoding="utf-8") if script.is_file() else ""
    else:
        text = ""
    if not text:
        return (
            "its `run:` is not a generated block, one call of a tooling script "
            f"or a script listed in {THIS_FILE}"
        )
    return "it can write GITHUB_ENV" if EXPORT.search(text) else ""


def env_problem(step: Node) -> str:
    """Tell why the ``env:`` of a ``run:`` step before an App mint is refused."""
    keys = ambient.env_keys(step)
    if keys is None:
        return "its `env:` is not a plain mapping"
    for name in sorted(keys):
        if ambient.refused_key(name) and not name.startswith("INPUT_"):
            return f"its `env:` sets `{name}`"
    return ""


def step_problem(step: Node, *, called: bool) -> str:
    """Tell why a step up to and including an App mint is refused.

    Args:
        step: The step mapping.
        called: Whether the workflow can be called.

    Returns:
        str: The reason, or an empty string for a known shape.
    """
    uses = descend(step, "uses")
    extra = sorted(set(fields(step)) - (USES_KEYS if uses else RUN_KEYS))
    if extra:
        return f"it sets `{extra[0]}`"
    if uses is not None:
        name = uses.text.strip().partition("@")[0]
        if is_app_mint(step) or name in {*ambient.PRE_MINT_ACTIONS, *EXPORTS_REVIEWED}:
            return ""
        return f"it uses `{name}`, which is not listed in {THIS_FILE}"
    shell = descend(step, "shell")
    if shell is not None and (shell.kind, shell.text) != (SCALAR, "bash"):
        return "its `shell:` is not `bash`"
    run = descend(step, "run")
    text = run.text if run is not None and run.kind == SCALAR else ""
    return run_problem(text, called=called) or env_problem(step)


def check_app_mints(check: app.Workflow) -> None:
    """Apply the rule to every job of a workflow that mints an App token.

    Args:
        check: The workflow check.
    """
    minting: list[tuple[Node, list[Node]]] = []
    for _, job in fields(descend(check.root, "jobs")).values():
        sequence = descend(job, "steps") if job.kind == MAPPING else None
        steps = sequence.items if sequence and sequence.kind == SEQUENCE else []
        mints = [index for index, step in enumerate(steps) if is_app_mint(step)]
        if mints:
            minting.append((job, steps[: mints[-1] + 1]))
    if not minting:
        return
    jobs = {id(job) for job, _ in minting}
    for where, env, owner in ambient.env_mappings(check.root):
        if owner is None or id(owner) in jobs:
            ambient.check_env(check, where, env, listed=True)
    ambient.check_defaults(check)
    for job, steps in minting:
        container = fields(job).get("container")
        if container is not None:
            message = "a job that mints an App token may not run in a `container:`"
            check.fail(container[0].line, "app-mint", message)
        for step in steps:
            problem = step_problem(step, called=check.called)
            if problem:
                label = ambient.step_label(step)
                message = f"step `{label}` runs up to an App token mint: {problem}"
                check.fail(step.line, "app-mint", message)

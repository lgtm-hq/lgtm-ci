#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""What reaches any App token mint besides its own ``with:`` (#1630).

``actions/create-github-app-token`` requests every ``INPUT_PERMISSION-*``
variable of its process environment, whoever set it. ``tooling_app_ambient.py``
guards the tooling App mint; this module holds every other App mint, in every
workflow of the checked directory, callable or not, to the same kind of list.
``validate_tooling_token.py`` runs it in the global scope only: in the tooling
scope the directory belongs to another repository.

A job is held when it mints any App token but the generated tooling one. For
the environment, under the rule ``app`` of ``tooling_app_ambient.py``: the
workflow and job ``env:`` hold only names on ``ENV_KEYS``, and neither sets
``defaults.run``. Under the rule ``app-mint``, the job has no ``container:``
or ``services:`` and every step up to and including its last such mint is on the
lists of ``app_mint_allowed.py``:

- A ``uses:`` is spelled exactly as listed in ``ACTIONS``, at the one commit
  the directory pins it at, with only the inputs listed there and no ``env:``.
  The mint itself is held the same way, and its ``owner`` and
  ``repositories`` are exactly those ``MINT_SCOPES`` lists for its file, job
  and step id (#2049); a mint that is not listed is refused.
- A ``run:`` is exactly a reviewed block or script (``PRE_MINT_BLOCKS`` and
  ``PRE_MINT_SCRIPTS`` of ``tooling_app_ambient.py``, ``MORE_BLOCKS``,
  ``MORE_SCRIPTS``) or one of ``PRE_MINT_CALLS``, with exactly the ``env:``
  keys listed for it.
- A called script comes from a checkout this check knows: the tooling checkout
  in a callable workflow, the default checkout of the workflow's own
  repository in any other. Neither the script nor ``checkout-and-harden`` and
  its helpers may name ``GITHUB_ENV`` or ``set_github_env``.

Not seen: a library a script sources, and what a reviewed action does beyond
the reason given for it. Two more limits: a remote action after the mint is not
read, though a ``runs.pre`` hook would run before it (none of the six in use
has one); and ``GITHUB_PATH`` writes are allowed (``install-blacksmith.sh`` and
``install-ai-review-cli.sh`` add their pinned tools). The App's registration is
the real limit of a token.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Protocol

import tooling_app_ambient as ambient
import tooling_app_credential as app
import tooling_app_pins as pin_sources
from app_mint_allowed import (
    ACTIONS,
    CALLER_CHECKOUT,
    COMPOSITE,
    COMPOSITE_DIR,
    MINT_SCOPES,
    MORE_BLOCKS,
    MORE_SCRIPTS,
    PRE_MINT_CALLS,
    REQUIRED,
    THIS_FILE,
    TOOLING_CHECKOUT,
    TOOLING_REFS,
    TOOLING_SCOPE,
    Inputs,
)
from tooling_token_check import Finding
from tooling_token_yaml import (
    MAPPING,
    SCALAR,
    SEQUENCE,
    TOOLING_PATH,
    Node,
    descend,
    fields,
    walk,
)

Entries = dict[str, tuple[Node, Node]]
SCRIPT = re.compile(rf"(?:{re.escape(TOOLING_PATH)}/)?scripts/ci/[\w./-]+\.(?:sh|py)")
EXPORT = re.compile(r"GITHUB_ENV|set_github_env")
PERMISSION = re.compile(r"permission-[a-z][a-z-]*")
USES_KEYS = ambient.USES_KEYS | {"continue-on-error"}
RUN_KEYS = ambient.RUN_KEYS | {"continue-on-error"}
NO_CHECKOUT = (
    "no earlier step always checks out the repository its code comes from (the "
    "tooling in a callable workflow, the workflow's own in any other)"
)


class Workflow(app.Workflow, Protocol):  # pylint: disable=too-few-public-methods
    """What this rule needs from the workflow check that calls it."""

    pair: bool
    findings: list[Finding]


def is_app_mint(step: Node) -> bool:
    """Tell whether a step runs the minting action, however it is spelled."""
    uses = descend(step, "uses")
    if uses is None or uses.kind != SCALAR:
        return False
    found: bool = pin_sources.action_repository(uses.text) == pin_sources.MINT_NAME
    return found


def exporter(root: Path, script: str) -> str:
    """Tell why a script cannot be trusted not to export a variable.

    Args:
        root: The checkout the script is read from.
        script: Its path in that checkout.

    Returns:
        str: The reason, or an empty string.
    """
    path = root / script
    if not path.is_file():
        return f"`{script}` is not in the checkout it is called from"
    if EXPORT.search(path.read_text(encoding="utf-8")):
        return f"`{script}` can write GITHUB_ENV"
    return ""


def composite_problem() -> str:
    """Tell why ``checkout-and-harden`` may not run before a mint.

    Returns:
        str: What is wrong with the first of its files, or of the tooling
        scripts it names, that can write ``GITHUB_ENV``; empty when none can.
    """
    root = ambient.SOURCE_ROOT
    action = f"{COMPOSITE_DIR}/action.yml"
    problem = exporter(root, action)
    if problem:
        return problem
    helpers = sorted((root / COMPOSITE_DIR).glob("*.sh"))
    names = [f"{COMPOSITE_DIR}/{helper.name}" for helper in helpers]
    for name in SCRIPT.findall((root / action).read_text(encoding="utf-8")):
        names.append(name.removeprefix(f"{TOOLING_PATH}/"))
    return next(filter(None, (exporter(root, name) for name in names)), "")


def inputs_problem(inputs: Entries, allowed: Inputs) -> str:
    """Tell why the ``with:`` of a step up to a mint is refused.

    Args:
        inputs: The entries of the ``with:`` mapping.
        allowed: The accepted inputs of the action.

    Returns:
        str: The reason, or an empty string.
    """
    for name, (_, value) in inputs.items():
        if name not in allowed:
            return f"it sets the input `{name}`, which is not listed in {THIS_FILE}"
        expected = allowed[name]
        if expected is not None and (value.kind, value.text) != (SCALAR, expected):
            return f"its input `{name}` is not exactly `{expected}`"
    return ""


def reviewed_run(run: str) -> frozenset[str] | None:
    """Return the ``env:`` keys of a reviewed block or script, or None."""
    begin = ambient.BEGIN.match(run)
    block_id = begin.group(1) if begin else ""
    keys: frozenset[str] | None = ambient.reviewed_run(run)
    if block_id in MORE_BLOCKS and run == ambient.block_text(block_id):
        keys = MORE_BLOCKS[block_id]
    else:
        keys = MORE_SCRIPTS.get(run, keys)
    return keys


class JobSteps:
    """Judges the steps of one job in order, up to its last App mint.

    Args:
        check: The workflow check.
        pins: The commits in use per remote action of ``ACTIONS``.
        job: The job's key.
    """

    def __init__(self, check: Workflow, pins: ambient.Pins, job: str) -> None:
        self.called = check.called
        self.generated = check.called and check.pair
        self.place = (check.path.name, job)
        self.pins = pins
        # The validated repository, which a bare `scripts/ci` path is read from.
        self.own_root = check.path.resolve().parent.parent.parent
        # Which known checkout is in the workspace at this point of the job.
        self.tooling = False
        self.own = False

    def checkout_problem(self, step: Node, inputs: Entries) -> str:
        """Judge a checkout, and record what it leaves in the workspace."""
        given = {name: value.text for name, (_, value) in inputs.items()}
        always = not {"if", "continue-on-error"} & set(fields(step))
        if self.called and TOOLING_CHECKOUT.items() <= given.items():
            self.tooling = always
            if given.get("ref") in TOOLING_REFS:
                return ""
            return f"its `ref` is not one of TOOLING_REFS in {THIS_FILE}"
        allowed = ACTIONS[pin_sources.CHECKOUT_NAME] or {}
        if self.called:
            allowed = allowed | CALLER_CHECKOUT
        # A checkout into the workspace removes what an earlier one left.
        self.tooling = False
        self.own = always and not self.called
        return inputs_problem(inputs, allowed)

    def mint_scope(self, step: Node) -> Inputs | None:
        """Return the exact scope inputs of a mint, or None when not listed."""
        step_id = app.step_id(step)
        if self.generated and step_id == app.MINT_ID:
            return TOOLING_SCOPE
        return MINT_SCOPES.get((*self.place, step_id))

    def uses_problem(self, step: Node, uses: Node) -> str:
        """Tell why a ``uses:`` step up to a mint is refused."""
        text = uses.text.strip() if uses.kind == SCALAR else ""
        given = descend(step, "with")
        if given is not None and given.kind != MAPPING:
            return "its `with:` is not a plain mapping"
        # A local action takes no ref, so its whole text is the name looked up.
        name = text if text.startswith("./") else text.partition("@")[0]
        if name not in ACTIONS:
            return f"it uses `{text}`, which is not spelled as listed in {THIS_FILE}"
        inputs = fields(given)
        problem: str
        if name == COMPOSITE:
            problem = composite_problem() if self.tooling else NO_CHECKOUT
        else:
            problem = ambient.uses_problem(uses, self.pins)
        if name == pin_sources.CHECKOUT_NAME:
            return self.checkout_problem(step, inputs) or problem
        allowed = ACTIONS[name]
        if allowed is None:
            return problem
        required = REQUIRED.get(name, frozenset())
        if name == pin_sources.MINT_NAME:
            scope = self.mint_scope(step)
            if scope is None:
                return problem or (
                    "its file, job and step `id` are not listed in MINT_SCOPES in "
                    f"{THIS_FILE}"
                )
            named = [key for key in inputs if PERMISSION.fullmatch(key)]
            allowed = allowed | dict.fromkeys(named) | scope
            required = frozenset(scope)
        missing = required - set(inputs)
        if missing:
            problem = problem or f"it does not set `{min(missing)}:`"
        return problem or inputs_problem(inputs, allowed)

    def call_problem(self, run: str) -> str:
        """Tell why the script of a listed call may not run at this point."""
        script = SCRIPT.findall(run)[0]
        bare = script.removeprefix(f"{TOOLING_PATH}/")
        ready, root = self.own, self.own_root
        if bare != script:
            ready, root = self.tooling, ambient.SOURCE_ROOT
        return exporter(root, bare) if ready else NO_CHECKOUT

    def run_problem(self, step: Node) -> str:
        """Tell why a ``run:`` step up to a mint is refused."""
        shell = descend(step, "shell")
        if shell is not None and (shell.kind, shell.text) != (SCALAR, "bash"):
            return "its `shell:` is not `bash`"
        run = descend(step, "run")
        text = run.text if run is not None and run.kind == SCALAR else ""
        selected = descend(step, "env", "STEP")
        call = (text, selected.text if selected is not None else "")
        allowed = PRE_MINT_CALLS.get(call)
        if allowed is None:
            allowed = reviewed_run(text)
        elif problem := self.call_problem(text):
            return problem
        if allowed is None:
            return (
                "its `run:` is not exactly a block, script or call listed in "
                f"{THIS_FILE} or {ambient.THIS_FILE}"
            )
        found = ambient.env_keys(step)
        if found is None or frozenset(found) != allowed:
            return f"its `env:` keys are not exactly {sorted(allowed) or 'none'}"
        return ""

    def problem(self, step: Node) -> str:
        """Tell why a step up to and including a mint is refused.

        Args:
            step: The next step of the job.

        Returns:
            str: The reason, or an empty string for a reviewed step.
        """
        uses = descend(step, "uses")
        extra = sorted(set(fields(step)) - (USES_KEYS if uses else RUN_KEYS))
        if extra:
            return f"it sets `{extra[0]}`"
        return self.uses_problem(step, uses) if uses else self.run_problem(step)


def held_steps(check: Workflow, job: Node) -> list[Node]:
    """Return the steps of a job up to its last App mint.

    Args:
        check: The workflow check.
        job: The job mapping.

    Returns:
        list[Node]: Empty when the job mints nothing, or only the generated
        tooling token in a file the ``app`` rule holds.
    """
    sequence = descend(job, "steps")
    steps = sequence.items if sequence and sequence.kind == SEQUENCE else []
    generated = check.called and check.pair
    mints = [
        index
        for index, step in enumerate(steps)
        if is_app_mint(step) and not (generated and app.step_id(step) == app.MINT_ID)
    ]
    return steps[: mints[-1] + 1] if mints else []


def check_steps(
    check: Workflow,
    steps: list[Node],
    judge: JobSteps,
    reported: set[int],
) -> None:
    """Report every refused step of one job.

    Args:
        check: The workflow check.
        steps: The job's steps up to its last App mint.
        judge: The judge of that job.
        reported: Lines the ``app`` rule already refused.
    """
    for step in steps:
        problem = judge.problem(step)
        if problem and reported.isdisjoint(node.line for node, _ in walk(step)):
            label = ambient.step_label(step)
            message = f"step `{label}` runs up to an App token mint: {problem}"
            check.fail(step.line, "app-mint", message)


def check_app_mints(check: Workflow) -> None:
    """Apply the rule to every job of a workflow that mints an App token.

    Runs after the ``app`` rule: a step or container that rule already refused
    is not reported a second time.

    Args:
        check: The workflow check.
    """
    jobs = fields(descend(check.root, "jobs"))
    held = [
        (name, job, steps)
        for name, (_, job) in jobs.items()
        if (steps := held_steps(check, job))
    ]
    if not held:
        return
    reported = {found.line for found in check.findings if found.rule == "app"}
    minting = {id(job) for _, job, _ in held}
    for where, env, owner in ambient.env_mappings(check.root):
        if owner is None or id(owner) in minting:
            ambient.check_env(check, where, env, listed=True)
    ambient.check_defaults(check, minting)
    pins = ambient.accepted_pins(check.path.parent, set(ACTIONS) - {COMPOSITE})
    for name, job, steps in held:
        for key in ("container", "services"):
            entry = fields(job).get(key)
            if entry is not None and entry[0].line not in reported:
                message = f"a job that mints an App token may not set `{key}:`"
                check.fail(entry[0].line, "app-mint", message)
        check_steps(check, steps, JobSteps(check, pins, name), reported)

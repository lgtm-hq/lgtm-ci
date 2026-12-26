#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Check how reusable workflows handle the optional tooling token (#1451).

Usage: validate_tooling_token.py --workflows-dir DIR --actions-dir DIR

A private mirror of this repository needs a credential for the tooling
checkout, so a converted reusable takes the optional secret
``LGTM_CI_TOOLING_TOKEN`` and hands it to that checkout and to nothing else.

Principle. A value is allowed when it is exactly a permitted text at a
permitted place; everything else is denied. Nothing is exempt because of
where it sits, and no expression is parsed: a scalar is compared as a whole.

How the files are read. Every ``*.yml`` and ``*.yaml`` under the workflows
directory is parsed with PyYAML into a node tree, with aliases expanded, so a
step is seen the same way whether it is written in block style, flow style,
through an anchor, or with quoted or folded scalars. A file that does not
parse is an error whatever its name. A file is checked when its name starts
with ``reusable-`` or it has ``on.workflow_call``; in the tooling pin scope
(below), also when it takes the tooling App credential other than by
forwarding it (see ``tooling_app_credential.py`` for what such a file is
spared). Every mapping with a ``uses:`` key is classified, wherever it sits:

- tooling checkout: ``actions/checkout`` (any case) whose ``with.path``
  normalises to ``.lgtm-ci-tooling``, or whose ``with.repository`` is
  exactly ``${{ job.workflow_repository }}`` or
  ``${{ job.workflow_repository || 'lgtm-hq/lgtm-ci' }}`` whatever its path;
- composite call: ``./.lgtm-ci-tooling/.github/actions/checkout-and-harden``,
  with or without a trailing slash, and no other spelling. That is the copy
  the tooling checkout staged, the one this check has read. A remote
  ``<owner>/<repo>/.github/actions/checkout-and-harden@<ref>`` runs whatever
  that repository holds at that ref, and this repository's own name cannot be
  known here without breaking mirrors, so every remote form is unclassified.
  ``./.github/actions/checkout-and-harden`` is the caller's repository in a
  called workflow, so it is unclassified too;
- nested call: a ``uses:`` that ends in ``.github/workflows/<file>``. It is
  local when it is exactly ``./.github/workflows/<file>``.

Each violation is printed as ``file:line: [rule] message``:

- ``token``: a tooling checkout must carry
  ``token: ${{ secrets.LGTM_CI_TOOLING_TOKEN || github.token }}`` and
  ``persist-credentials: false``.
- ``composite-call``: a composite call must pass
  ``tooling-token: ${{ secrets.LGTM_CI_TOOLING_TOKEN }}``.
- ``declaration``: a file that does either must declare the secret under
  ``on.workflow_call.secrets`` with ``required: false``.
- ``forward``: a local nested call whose target declares the secret must
  forward it by name, and the secret may be forwarded only to a local target
  that exists and declares it.
- ``unclassified``: what cannot be classified is an error, never "not
  tooling". A checkout whose ``path`` holds an expression, unless its last
  path component is a literal other than ``.lgtm-ci-tooling``, ``.`` or
  ``..``; a literal path that mentions ``.lgtm-ci-tooling`` without
  normalising to it; ``.lgtm-ci-tooling`` as the ``with.path`` of a step that
  is not ``actions/checkout``; ``checkout-and-harden`` in a ``uses:`` that is
  not the composite call; and, in a file that names the secret, a nested call
  that is remote or whose target file does not exist.
- ``yaml``: the file cannot be read as GitHub would read it: it does not
  parse, is nested more than ``MAX_DEPTH`` levels, repeats a key, uses a merge
  key (``<<``, which GitHub Actions does not support), or is an empty or
  non-mapping file named ``reusable-*``.
- ``leak``: applies to a file that names the secret, in any letter case,
  anywhere in a key or a value. A scalar that names the secret must be the
  declaration key, the forwarded key of a local nested call, or exactly one
  of the three values above at its place. A scalar that holds ``${{``, and
  every ``if:``, is searched as a whole for the word ``secrets``: each one
  must be followed by ``.NAME``. ``toJSON(secrets)``, ``secrets[...]``,
  ``secrets.*`` and a bare ``secrets`` are leaks, and so is the word inside a
  string literal, because telling a literal from code needs the parsing this
  check refuses to do. No job may say ``secrets: inherit``, and the secret
  may not be forwarded to a remote workflow.
- ``composite``: in ``checkout-and-harden/action.yml`` the tooling checkout
  must carry ``token: ${{ inputs.tooling-token || github.token }}`` and
  ``persist-credentials: false``. In every scalar that holds ``${{`` and in
  every ``if:``, ``tooling-token`` in any letter case may appear only as that
  exact ``token:`` value, and each ``inputs`` must be followed by ``.name``
  or ``['name']``. Every other ``action.yml`` or ``action.yaml`` under the
  actions directory is read too: no step in it may have ``.lgtm-ci-tooling``
  as its ``with.path``, and a checkout whose ``path`` cannot be told apart
  from it is an error, except the pass-through ``path: ${{ inputs.path }}``
  of an input whose default is not the tooling directory (the caller's
  ``with.path`` is then covered by ``unclassified``). No composite may mint an
  App token (#1630): ``app-mint`` reads the steps of workflows only.

- ``app``: a file that names a tooling App secret (#1622) takes the App
  credential. Its tooling checkouts and composite calls carry the fail-closed
  App expressions instead of the two above, and the rules of
  ``tooling_app_credential.py`` and ``tooling_app_ambient.py`` apply: the
  generated mint steps, exactly, right before each job's first tooling
  consumer and only when a consumer will run; nothing in the environment that
  could add a mint input; no caller code before the mint; and no other use
  of the minted token, the App secrets or the step ids. A step before the
  mint uses the one commit the directory uses for each listed action. In the
  tooling pin scope instead, in a held job (see
  ``tooling_app_credential.held_jobs``), steps that call one of the three
  actions directly must use the tooling's pin before and after the mint
  (``tooling_app_pins.py``); a pin source that does not hold exactly that
  literal is an ``app`` error on that file.

- ``app-mint``: every job of every workflow that mints an App token (#1630),
  callable or not, is held to the environment and step rules of
  ``app_mint_ambient.py``. The ``yaml`` rule then covers every workflow too,
  because a repeated key could hide a mint. Not in the tooling pin scope.

Pin scope (#1829): ``LGTM_CI_TOOLING_PIN_SCOPE`` is ``global`` (the default,
also when unset or empty) or ``tooling``; any other value exits 2. With
``tooling`` the run prints one ``::notice::`` saying so and, never an error,
for each job that is not held each use of the three actions that is not the
tooling's commit, as a ``::notice::`` and a job-summary line naming the file,
the job and both refs, escaped (``tooling_app_pins.escape_data``). It says
"different", because a commit carries no order. The command line refuses
``tooling`` when checking this checkout's own workflows or actions.

The shared constants, classifiers and the ``Check`` base class live in
``tooling_token_check.py``; the YAML reader in ``tooling_token_yaml.py``.

Every rule applies to every checked file; no file is exempt.

Not seen: a reusable that never names the secret is not searched for reads of
the whole ``secrets`` context; a ``run:`` script that clones the tooling by
hand; and what a called action does with the values it is given.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path

try:
    import yaml  # noqa: F401  # pylint: disable=unused-import
except ImportError:  # pragma: no cover - only on an interpreter without PyYAML
    print("ERROR: validate_tooling_token.py needs PyYAML", file=sys.stderr)
    sys.exit(2)

# The YAML reader and the App credential rules live next to this script.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# pylint: disable=wrong-import-position
import app_mint_ambient as app_mints  # noqa: E402
import tooling_app_credential as app  # noqa: E402
import tooling_app_pins as pin_sources  # noqa: E402
from tooling_token_check import (  # noqa: E402
    ANYTHING,
    CHECKOUT,
    CHECKOUT_LIKE,
    COMPOSITE,
    COMPOSITE_CALL,
    COMPOSITE_MENTION,
    COMPOSITE_REPOSITORY,
    COMPOSITE_TOKEN_EXPR,
    FORWARD_EXPR,
    INPUT,
    INPUT_NAME,
    INPUTS_WORD,
    LOCAL_WORKFLOW,
    NESTED,
    OTHER,
    PASS_THROUGH_PATH,
    PATH_NONE,
    PATH_OTHER,
    PATH_TOOLING,
    PATH_UNKNOWN,
    PROPERTY,
    PROPERTY_OR_INDEX,
    SECRET,
    SECRET_NAME,
    SECRETS_WORD,
    SELF_REPOSITORIES,
    TOKEN_EXPR,
    Check,
    Finding,
    classify_path,
    declares,
    is_reusable,
    log_safe,
    secret_declaration,
)
from tooling_token_yaml import (  # noqa: E402
    MAPPING,
    SCALAR,
    TOOLING_PATH,
    WORKFLOW_REPOSITORY,
    Node,
    descend,
    fields,
    is_expression,
    line_at,
    loose_reads,
    walk,
)

# pylint: enable=wrong-import-position

# The pin scope (#1829): GLOBAL unless the variable says TOOLING.
SCOPE_VARIABLE = "LGTM_CI_TOOLING_PIN_SCOPE"
GLOBAL = app.ambient.GLOBAL
TOOLING = app.ambient.TOOLING
SCOPES = (GLOBAL, TOOLING)
SCOPE_NOTICE = (
    f"::notice title=tooling pin scope::{SCOPE_VARIABLE} is {TOOLING}: only the "
    "jobs that may hold the tooling App token are held to the tooling's pins; "
    "every other pin difference is reported as a notice and does not fail. "
    f"The default, {GLOBAL}, holds every workflow in the directory to one "
    "commit per action."
)
# A value naming either credential is settled where it is checked.
GUARDED = re.compile(f"{SECRET_NAME.pattern}|{app.WORDS.pattern}", re.I)


class WorkflowCheck(Check):
    """Collects the violations of one reusable workflow.

    Args:
        path: The reusable workflow file, read and parsed on construction.
        scope: The pin rule for this workflow.
    """

    def __init__(self, path: Path, *, scope: str = GLOBAL) -> None:
        super().__init__(path)
        self.first_use: int | None = None
        self.inherits: list[tuple[Node, str, bool | None]] = []
        self.tooling_uses: set[int] = set()
        self.composite_uses: set[int] = set()
        self.scope = scope
        # Takes the tooling App credential (#1622): see tooling_app_credential.
        self.pair = app.takes_pair(self.scalars())
        names_token = any(SECRET_NAME.search(node.text) for node, _ in self.scalars())
        self.named = self.pair or names_token

    @property
    def called(self) -> bool:
        """Whether the file can be called.

        True when it is named ``reusable-*`` or has ``on.workflow_call``. A
        workflow checked only because it mints the tooling App token is not
        (#1829).
        """
        reusable: bool = self.name.startswith("reusable-") or is_reusable(self.root)
        return reusable

    def check_forwarded(
        self,
        uses: Node,
        name: str,
        declared: bool | None,
        forwarded: dict[str, tuple[Node, Node]],
    ) -> bool:
        """Check a nested call that has the secret among its ``secrets:``.

        Args:
            uses: The job's ``uses`` value node.
            name: The called file's name; empty for a call that is not local.
            declared: Whether that file declares the secret; None when it does
                not exist.
            forwarded: The entries of the job's ``secrets:`` mapping.

        Returns:
            bool: Whether the secret goes to a target that may take it.
        """
        key, value = forwarded[SECRET]
        if not name:
            problem = (
                f"forwards {SECRET} to `{uses.text}`, which is not a "
                "`./.github/workflows/<file>` of this repository"
            )
            rule = "leak"
        elif declared is None:
            problem = f"forwards {SECRET} to {name}, which does not exist"
            rule = "forward"
        elif not declared:
            problem = f"forwards {SECRET} to {name}, which does not declare it"
            rule = "forward"
        else:
            self.settled.add(id(key))
            self.expect(
                keys=forwarded,
                name=SECRET,
                expected=FORWARD_EXPR,
                anchor=uses,
                rule="forward",
                guard=SECRET_NAME,
            )
            return True
        self.settled.update((id(key), id(value)))
        self.fail(key.line, rule, problem)
        return False

    def check_nested(
        self,
        uses: Node,
        target: str,
        keys: dict[str, tuple[Node, Node]],
    ) -> bool:
        """Apply the ``forward`` rule to one nested reusable call.

        Args:
            uses: The job's ``uses`` value node.
            target: The called workflow, without ``@ref``.
            keys: The job's entries.

        Returns:
            bool: Whether the call takes, or should take, the secret.
        """
        local = LOCAL_WORKFLOW.fullmatch(uses.text.strip())
        name = local.group(1) if local else ""
        declared = declares(self.path.parent / name) if local else None
        given = keys["secrets"][1] if "secrets" in keys else None
        if given and given.kind == SCALAR and given.text.strip().lower() == "inherit":
            self.inherits.append((given, name or target, declared))
            return bool(declared)
        forwarded = fields(given)
        if SECRET in forwarded:
            return self.check_forwarded(uses, name, declared, forwarded)
        if declared:
            self.expect(
                keys=forwarded,
                name=SECRET,
                expected=FORWARD_EXPR,
                anchor=uses,
                rule="forward",
            )
            return True
        if self.named and declared is None:
            reason = "does not exist" if local else "is not a local workflow file"
            self.fail(
                uses.line,
                "unclassified",
                f"`uses: {uses.text}` {reason}, so whether it takes {SECRET} "
                "cannot be checked; in a file that names the secret a nested "
                "call must be `./.github/workflows/<file>`",
            )
        return False

    def check_checkout(
        self,
        inputs: dict[str, tuple[Node, Node]],
        uses: Node,
        repository: str = WORKFLOW_REPOSITORY,
    ) -> None:
        """Apply the ``token`` rule to one tooling checkout.

        Args:
            inputs: The step's ``with:`` entries.
            uses: The step's ``uses`` value node.
            repository: The exact ``repository`` value allowed.
        """
        self.tooling_uses.add(id(uses))
        self.check_destination(inputs, repository, "token")
        self.expect(
            keys=inputs,
            name="token",
            expected=app.APP_TOKEN_EXPR if self.pair else TOKEN_EXPR,
            anchor=uses,
            rule="token",
            guard=GUARDED,
        )
        self.expect(
            keys=inputs,
            name="persist-credentials",
            expected="false",
            anchor=uses,
            rule="token",
        )

    def check_step(  # pylint: disable=too-many-return-statements
        self,
        keys: dict[str, tuple[Node, Node]],
        uses: Node,
        kind: str,
        target: str,
    ) -> bool:
        """Apply the rules to one ``uses:``.

        Args:
            keys: The entries of the step or job.
            uses: The ``uses`` value node.
            kind: The kind from :func:`classify_uses`.
            target: The target from :func:`classify_uses`.

        Returns:
            bool: Whether this is a classified place the tooling token
            applies to. A step that cannot be classified is reported on its
            own and is not counted as a use.
        """
        if kind == NESTED:
            return self.check_nested(uses, target, keys)
        if kind == COMPOSITE_MENTION:
            self.fail(
                uses.line,
                "unclassified",
                f"`uses: {uses.text}` names {COMPOSITE} but is not "
                f"`./{TOOLING_PATH}/.github/actions/{COMPOSITE}`, the staged "
                "copy and the only one this check has read",
            )
            return False
        inputs = self.step_inputs(keys, uses, "unclassified")
        if kind == COMPOSITE_CALL:
            self.check_case(inputs, "composite-call")
            if "tooling-repository" in inputs:
                value = inputs["tooling-repository"][1]
                if value.kind != SCALAR or value.text != WORKFLOW_REPOSITORY:
                    found = value.text if value.kind == SCALAR else f"a {value.kind}"
                    self.fail(
                        value.line,
                        "composite-call",
                        "`tooling-repository` must be exactly "
                        f"`{WORKFLOW_REPOSITORY}`, found `{found}`",
                    )
            self.composite_uses.add(id(uses))
            self.expect(
                keys=inputs,
                name=INPUT,
                expected=app.APP_FORWARD_EXPR if self.pair else FORWARD_EXPR,
                anchor=uses,
                rule="composite-call",
                guard=GUARDED,
            )
            return True
        if kind == OTHER:
            where = classify_path(inputs["path"][1] if "path" in inputs else None)
        else:
            where = self.checkout_path(inputs, "unclassified")
        if where != PATH_TOOLING:
            named = inputs.get("repository", (None, None))[1]
            if (
                kind == CHECKOUT
                and named is not None
                and named.kind == SCALAR
                and named.text in SELF_REPOSITORIES
            ):
                # Another directory, the same tooling repository.
                self.check_checkout(inputs, uses, named.text)
                return True
            return False
        if kind != CHECKOUT:
            self.fail(
                uses.line,
                "unclassified",
                f"`uses: {uses.text}` writes to {TOOLING_PATH} but is not "
                "actions/checkout, so its token cannot be checked",
            )
            return False
        self.check_checkout(inputs, uses)
        return True

    def check_declaration(self) -> None:
        """Apply the ``declaration`` rule once every use is known."""
        key, optional = secret_declaration(self.root)
        if key is not None:
            self.settled.add(id(key))
            if not optional:
                self.fail(
                    key.line,
                    "declaration",
                    f"secret {SECRET} must be declared with `required: false`",
                )
        elif self.first_use is not None:
            self.fail(
                self.first_use,
                "declaration",
                f"uses the tooling token but does not declare secret {SECRET} "
                "under on.workflow_call.secrets with `required: false`",
            )

    def check_leaks(self) -> None:
        """Apply the ``leak`` rule to every scalar of the file."""
        for node, key in self.scalars():
            if id(node) in self.settled:
                continue
            for match in SECRET_NAME.finditer(node.text):
                self.fail(
                    line_at(node, match.start()),
                    "leak",
                    f"{SECRET} may only be declared, passed to the tooling "
                    f"checkout's `token`, to {COMPOSITE}'s `{INPUT}` and to a "
                    "nested reusable's `secrets`",
                )
            if not self.named or not is_expression(node, key):
                continue
            for offset in loose_reads(node.text, SECRETS_WORD, PROPERTY):
                self.fail(
                    line_at(node, offset),
                    "leak",
                    "the expression reads the secrets context as a whole or "
                    f"by index, which can expose {SECRET}; in a file that names "
                    "that secret every `secrets` of an expression must be "
                    "`secrets.NAME`, string literals included",
                )
        for node, target, declared in self.inherits:
            if self.named:
                self.fail(
                    node.line,
                    "leak",
                    f"`secrets: inherit` hands every secret, {SECRET} included, "
                    f"to {target}; forward secrets by name",
                )
            elif declared:
                self.fail(
                    node.line,
                    "forward",
                    f"`secrets: inherit` is not accepted; forward {SECRET} to {target}",
                )

    @property
    def uses_tooling(self) -> bool:
        """Whether the file has anything the token applies to; set by :meth:`run`."""
        return self.first_use is not None

    def run(self) -> list[Finding]:
        """Check the whole workflow.

        Returns:
            list[Finding]: The violations found.
        """
        for line, message in self.problems:
            self.fail(line, "yaml", message)
        for keys, uses, kind, target in self.steps():
            if self.check_step(keys, uses, kind, target) and self.first_use is None:
                self.first_use = uses.line
        if self.called:
            self.check_declaration()
        app.check_structure(self, self.pair)
        self.check_leaks()
        app.check_words(self, self.pair)
        findings: list[Finding] = self.findings
        return findings


class CompositeCheck(Check):
    """Collects the violations of one composite action.

    Args:
        path: The composite's ``action.yml`` or ``action.yaml``.
        label: The file name to print.
    """

    def broken(self, line: int, message: str) -> None:
        """Record a violation of the ``composite`` rule.

        Args:
            line: 1-based line number.
            message: What is wrong and what is expected.
        """
        self.fail(line, "composite", message)

    def check_mints(self) -> None:
        """Refuse an App token mint, which ``app-mint`` could not hold here."""
        for node, _ in walk(self.root) if self.root else []:
            if app_mints.is_app_mint(node):
                self.broken(node.line, "a composite may not mint an App token")

    def check_reads(self) -> None:
        """Let only the permitted ``token:`` read the token input."""
        for node, key in self.scalars():
            if id(node) in self.settled or not is_expression(node, key):
                continue
            offsets = [match.start() for match in INPUT_NAME.finditer(node.text)]
            offsets += loose_reads(node.text, INPUTS_WORD, PROPERTY_OR_INDEX)
            for offset in sorted(set(offsets)):
                self.broken(
                    line_at(node, offset),
                    f"only the tooling checkout's `token:` may read inputs.{INPUT}",
                )

    def run(self) -> list[Finding]:
        """Check ``checkout-and-harden``, the one composite with the token.

        Returns:
            list[Finding]: The violations found.
        """
        for line, message in self.problems:
            self.broken(line, message)
        self.check_mints()
        declared = fields(self.root).get("inputs")
        if declared is None or INPUT not in fields(declared[1]):
            line = declared[0].line if declared else 1
            self.broken(line, f"input `{INPUT}` is not declared")
        checkouts = 0
        for keys, uses, kind, _ in self.steps():
            if kind not in (CHECKOUT, CHECKOUT_LIKE):
                continue
            inputs = self.step_inputs(keys, uses, "composite")
            if self.checkout_path(inputs, "composite") != PATH_TOOLING:
                continue
            if kind != CHECKOUT:
                self.broken(
                    uses.line,
                    f"`uses: {uses.text}` is not actions/checkout but writes to "
                    f"the tooling directory {TOOLING_PATH}, which only it may do",
                )
                continue
            checkouts += 1
            self.check_destination(inputs, COMPOSITE_REPOSITORY, "composite")
            for name, expected, guard in (
                ("token", COMPOSITE_TOKEN_EXPR, ANYTHING),
                ("persist-credentials", "false", None),
            ):
                self.expect(
                    keys=inputs,
                    name=name,
                    expected=expected,
                    anchor=uses,
                    rule="composite",
                    subject="tooling checkout",
                    guard=guard,
                )
        if not checkouts:
            self.broken(1, f"no checkout with `path: {TOOLING_PATH}` found")
        self.check_reads()
        findings: list[Finding] = self.findings
        return findings

    def run_other(self) -> list[Finding]:
        """Check a composite that must not check out the tooling.

        Returns:
            list[Finding]: The violations found.
        """
        for line, message in self.problems:
            self.broken(line, message)
        self.check_mints()
        default = classify_path(descend(self.root, "inputs", "path", "default"))
        for keys, uses, kind, _ in self.steps():
            inputs = self.step_inputs(keys, uses, "composite")
            path = inputs["path"][1] if "path" in inputs else None
            where = classify_path(path)
            checkout = kind in (CHECKOUT, CHECKOUT_LIKE)
            if checkout:
                self.check_case(inputs, "composite")
            if where == PATH_TOOLING:
                self.broken(
                    uses.line,
                    f"`uses: {uses.text}` has `path: {TOOLING_PATH}`; only "
                    f"{COMPOSITE} may check out the tooling",
                )
            elif where == PATH_UNKNOWN and path is not None and checkout:
                passed = path.kind == SCALAR and path.text.strip() == PASS_THROUGH_PATH
                if not passed or default not in (PATH_NONE, PATH_OTHER):
                    self.unknown_path(path, "composite")
        findings: list[Finding] = self.findings
        return findings


def check_composite(action: Path) -> list[Finding]:
    """Apply the ``composite`` rule to ``checkout-and-harden/action.yml``.

    Args:
        action: The composite's ``action.yml``.

    Returns:
        list[Finding]: The violations found.
    """
    name = f"{COMPOSITE}/{action.name}"
    if not action.is_file():
        return [Finding(file=name, line=1, rule="composite", message="file not found")]
    return CompositeCheck(action, name).run()


def check_composites(actions_dir: Path) -> list[Finding]:
    """Apply the ``composite`` rule to every composite action.

    Args:
        actions_dir: Directory holding the composite actions.

    Returns:
        list[Finding]: The violations of ``checkout-and-harden`` and of every
        other ``action.yml`` or ``action.yaml`` below the directory.
    """
    primary = actions_dir / COMPOSITE / "action.yml"
    if not primary.is_file() and primary.with_suffix(".yaml").is_file():
        primary = primary.with_suffix(".yaml")
    findings = check_composite(primary)
    others = [*actions_dir.rglob("action.yml"), *actions_dir.rglob("action.yaml")]
    for action in sorted(others):
        if action != primary and action.is_file():
            label = action.relative_to(actions_dir).as_posix()
            findings += CompositeCheck(action, label).run_other()
    return findings


def unreadable(check: WorkflowCheck) -> list[Finding]:
    """Report a workflow that has no usable top-level mapping.

    Runs before a file is filtered by name or trigger, because a file that
    cannot be read cannot be shown to be something other than a reusable.

    Args:
        check: The workflow, already parsed.

    Returns:
        list[Finding]: The parse problems of any file; for a file named
        ``reusable-*``, also being empty or not a mapping.
    """
    if check.root is None and check.problems:
        problems = check.problems
    elif not check.name.startswith("reusable-"):
        return []
    elif check.root is None:
        problems = [(1, "the file is empty, so it is not a reusable workflow")]
    elif check.root.kind != MAPPING:
        problems = [(check.root.line, "the top level is not a mapping")]
    else:
        return []
    return [
        Finding(file=check.name, line=line, rule="yaml", message=message)
        for line, message in problems
    ]


def source_findings() -> list[Finding]:
    """Report each pin source of the tooling that does not name one commit.

    Returns:
        list[Finding]: One ``app`` violation per unreadable source, on that
        file (``tooling_app_pins.read_source``).
    """
    _, problems = pin_sources.accepted_pins(app.ambient.SOURCE_ROOT)
    return [
        Finding(file=item.path, line=item.line, rule="app", message=item.message)
        for item in problems
    ]


def check_workflow(
    workflow: Path,
    pins: dict[str, str],
    notes: list[pin_sources.Difference],
) -> tuple[list[Finding], int]:
    """Check one workflow file, and note the pin differences it is not held to.

    Args:
        workflow: The workflow file.
        pins: The accepted commit per action (``tooling_app_pins``).
        notes: Where each use of a listed action outside the jobs that take
            the token goes, when it differs from the tooling's pin.

    Returns:
        tuple[list[Finding], int]: Its violations, and 1 when it is a
        converted reusable.
    """
    check = WorkflowCheck(workflow, scope=TOOLING)
    broken = unreadable(check)
    if broken:
        return broken, 0
    direct = not check.called and app.takes_pair_directly(check.root)
    findings: list[Finding] = []
    if check.called or direct:
        findings = check.run()
    else:
        # Not otherwise checked: only its jobs that may take the token, by
        # a read of the secrets context no name resolves, are held (#1829).
        app.check_held(check, [])
        findings = list(check.findings)
    held = {id(job) for job in app.held_jobs(check.root, called=check.called)}
    notes += pin_sources.differences(check.name, check.root, held, pins)
    return findings, int(check.uses_tooling)


def validate_global(
    *,
    workflows_dir: Path,
    actions_dir: Path,
) -> tuple[list[Finding], int]:
    """Check every workflow and every composite (the global scope).

    Any workflow is held to the ``yaml`` and App mint rules (#1630); only a
    reusable to the rest.

    Args:
        workflows_dir: Directory holding the workflow files.
        actions_dir: Directory holding the composite actions.

    Returns:
        tuple[list[Finding], int]: The violations and the number of converted
        reusables.
    """
    findings = check_composites(actions_dir)
    converted = 0
    files = [*workflows_dir.glob("*.yml"), *workflows_dir.glob("*.yaml")]
    for workflow in sorted(path for path in files if path.is_file()):
        check = WorkflowCheck(workflow)
        broken = unreadable(check)
        if broken:
            findings += broken
            continue
        if check.called:
            check.run()
            converted += check.uses_tooling
        else:
            for line, message in check.problems:
                check.fail(line, "yaml", message)
        app_mints.check_app_mints(check)
        findings += check.findings
    return sorted(set(findings)), converted


def validate_tooling(
    *,
    workflows_dir: Path,
    actions_dir: Path,
    notes: list[pin_sources.Difference],
) -> tuple[list[Finding], int]:
    """Check the directory in the tooling scope (#1829).

    Args:
        workflows_dir: Directory holding the workflow files.
        actions_dir: Directory holding the composite actions.
        notes: Receives each use of a listed action, outside the held jobs,
            that differs from the tooling's pin (reported, never a violation).

    Returns:
        tuple[list[Finding], int]: The violations and the number of converted
        reusables.
    """
    findings = check_composites(actions_dir) + source_findings()
    pins = app.ambient.tooling_pins()
    converted = 0
    files = [*workflows_dir.glob("*.yml"), *workflows_dir.glob("*.yaml")]
    for workflow in sorted(path for path in files if path.is_file()):
        violations, counted = check_workflow(workflow, pins, notes)
        findings += violations
        converted += counted
    return sorted(set(findings)), converted


def validate(
    *,
    workflows_dir: Path,
    actions_dir: Path,
    notes: list[pin_sources.Difference] | None = None,
    scope: str = GLOBAL,
) -> tuple[list[Finding], int]:
    """Check every reusable workflow and every composite.

    Args:
        workflows_dir: Directory holding the workflow files.
        actions_dir: Directory holding the composite actions.
        notes: In the tooling scope, receives each use of a listed action
            outside the held jobs that differs from the tooling's pin.
        scope: ``GLOBAL`` (the default: one commit per action across the
            directory) or ``TOOLING`` (#1829).

    Returns:
        tuple[list[Finding], int]: The violations and the number of converted
        reusables.

    Raises:
        ValueError: For any other scope.
    """
    if scope not in SCOPES:
        raise ValueError(f"unknown pin scope {scope!r}")
    if scope == GLOBAL:
        return validate_global(workflows_dir=workflows_dir, actions_dir=actions_dir)
    return validate_tooling(
        workflows_dir=workflows_dir,
        actions_dir=actions_dir,
        notes=notes if notes is not None else [],
    )


def read_scope(value: str) -> tuple[str, str]:
    """Read ``LGTM_CI_TOOLING_PIN_SCOPE``.

    Args:
        value: The variable's value; empty when unset.

    Returns:
        tuple[str, str]: The scope, or an empty string and the error to print.
    """
    if value in ("", GLOBAL):
        return GLOBAL, ""
    if value == TOOLING:
        return TOOLING, ""
    shown = pin_sources.escape_data(value)
    return "", (
        f"ERROR: {SCOPE_VARIABLE} must be `{GLOBAL}` or `{TOOLING}` (unset or "
        f"empty means `{GLOBAL}`), found `{shown}`"
    )


def report_differences(differences: list[pin_sources.Difference]) -> None:
    """Print each pin difference as a notice and add it to the job summary.

    Never changes the outcome: a summary that cannot be written is a warning
    on stderr.

    Args:
        differences: From :func:`validate`.
    """
    if not differences:
        return
    for difference in differences:
        print(difference.notice())
    summary = os.environ.get("GITHUB_STEP_SUMMARY", "")
    if not summary:
        return
    lines = [
        "Pins different from the tooling's, in jobs that do not take the "
        "tooling App token (not held to them):",
        "",
        *(f"- {difference.text()}" for difference in differences),
    ]
    try:
        with Path(summary).open("a", encoding="utf-8") as handle:
            handle.write("\n".join(lines) + "\n")
    except OSError as error:
        print(f"WARNING: job summary not written: {error}", file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    """Run the check from the command line.

    Args:
        argv: Arguments after the program name; ``sys.argv`` when None.

    Returns:
        int: 0 when the contract holds, 1 on a violation, 2 on a bad path or
        an unknown ``LGTM_CI_TOOLING_PIN_SCOPE``.
    """
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--workflows-dir", type=Path, required=True)
    parser.add_argument("--actions-dir", type=Path, required=True)
    args = parser.parse_args(argv)
    scope, problem = read_scope(os.environ.get(SCOPE_VARIABLE, ""))
    if problem:
        print(problem, file=sys.stderr)
        return 2
    for label, directory in (
        ("workflows", args.workflows_dir),
        ("actions", args.actions_dir),
    ):
        if not directory.is_dir():
            print(f"ERROR: {label} directory not found: {directory}", file=sys.stderr)
            return 2
    if scope == TOOLING:
        own = Path(__file__).resolve().parents[3] / ".github"
        if (
            args.workflows_dir.resolve() == (own / "workflows").resolve()
            or args.actions_dir.resolve() == (own / "actions").resolve()
        ):
            print(
                f"ERROR: {SCOPE_VARIABLE}=tooling is refused when the tooling checks "
                "its own repository; its own pins are always held by the global rule",
                file=sys.stderr,
            )
            return 2
    notes: list[pin_sources.Difference] = []
    try:
        findings, converted = validate(
            workflows_dir=args.workflows_dir,
            actions_dir=args.actions_dir,
            notes=notes,
            scope=scope,
        )
    except RecursionError:
        print(
            "ERROR: tooling token contract violations:\n"
            "  - [yaml] a file is nested too deeply to be parsed",
            file=sys.stderr,
        )
        return 1
    if scope == TOOLING:
        print(SCOPE_NOTICE)
        report_differences(notes)
    if findings:
        print("ERROR: tooling token contract violations:", file=sys.stderr)
        for finding in findings:
            shown = finding.render()
            if scope == TOOLING:
                # This scope also reads files the global one skips, so a
                # file name is escaped like the other values it prints.
                name = pin_sources.escape_data(finding.file)
                shown = name + shown[len(finding.file) :]
            print(f"  - {log_safe(shown)}", file=sys.stderr)
        return 1
    print(f"OK: tooling token contract satisfied ({converted} converted)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""What reaches the tooling App mint besides its own ``with:`` (#1622).

Used by ``tooling_app_credential.py`` for a reusable that takes the tooling
App credential; ``app_mint_ambient.py`` applies parts of it to every App mint
(#1630). The minting action, ``actions/create-github-app-token`` at the
pinned commit, reads its inputs from the process environment: every variable
whose name starts with ``INPUT_PERMISSION-`` becomes a requested permission
(``lib/get-permissions-from-inputs.js``). The check step before it is a bash
script, and bash and the dynamic loader read their own variables. In a job
that mints, that environment can come only from the workflow and job
``env:`` (held to ``ENV_KEYS``) and from the steps before the mint (held to
the reviewed shapes); a job container is refused.

Rule ``app`` (ambient), in a file that takes the pair:

- Workflow ``env:`` and the ``env:`` of every job that mints: each must be a
  plain mapping, and each key must be on ``ENV_KEYS``, an explicit list with a
  reason per name, compared exactly. Nothing else is accepted, so a new key
  is one reviewed edit, as a new pinned action is. A deny-list cannot keep up:
  git (``GIT_CONFIG_*``, ``GIT_CONFIG_GLOBAL``) runs filters and hooks during
  the caller checkout, OpenSSL (``OPENSSL_CONF``, ``OPENSSL_MODULES``) loads
  modules into the mint's Node process, and ``HARDEN_RUNNER_*`` moves where
  the verification looks.
- The ``env:`` of a job that does not mint never reaches the mint; it keeps
  the plain-name and loader-list rule (``refused_key`` with ``LOADER_NAMES``
  and ``LOADER_PREFIXES``).
- No ``defaults.run`` at workflow or job level: it would change the shell of
  a step before the mint. A job that mints has no ``container:``: options, an
  image's own ``ENV`` and expressions could all hand the mint an input, and
  no reusable runs one today. Services stay allowed; they are separate
  containers.
- Every step before the check step, in a job that mints, is one of the
  reviewed shapes: a ``uses:`` of an action named in ``PRE_MINT_ACTIONS``, at
  the one pin the tooling ships for it, with no ``env:``; a ``run:`` that is
  exactly one generated block of an id in ``PRE_MINT_BLOCKS`` with that
  block's reviewed body and ``env:`` keys; or a ``run:`` that is exactly one
  script in ``PRE_MINT_SCRIPTS`` with its ``env:`` keys. Only ``shell: bash``
  or no ``shell:``, and no other key (``working-directory``,
  ``continue-on-error`` and ``timeout-minutes`` included). Anything else is
  refused, whatever its text says.

Pins. No pin is written in this file. Each workflow check carries its pin
scope (#1829):

- ``GLOBAL``, the default: the accepted pin of each listed action is the
  one every workflow in the checked directory uses (``accepted_pins``), the
  minting action's pin in ``MINT_SOURCE`` counted too, and more than one pin
  for an action is an error (``uses_problem``).
- ``TOOLING``, opt-in: the commit is read from the file of the tooling that
  already pins it (``tooling_app_pins.py``, ``tooling_pins``,
  ``tooling_uses_problem``): the minting action from the block source
``scripts/ci/bootstrap/tooling-app-mint.yml``, ``actions/checkout`` from the
``checkout-and-harden`` composite, harden-runner from ``HARDEN_SHA`` in
``validate-harden-runner-action-ref.sh``. They are read under the tooling
checkout, not under the checked directory, so no minting job, alone or with
others, sets its own pin. Renovate updates every copy of a pin in one pull
request (the ``github-actions`` manager for workflows, regex managers for the
other files, grouped by package name in ``renovate.json``), so a bump passes
this check without an edit here, and a single step pinned elsewhere does not.
In the tooling scope the steps before the mint are held to these pins by
their shape and other direct steps in a held job by ``check_held_steps``; a job
that is not held may pin the three actions as it likes, and
``validate_tooling_token.py`` reports the difference as a notice.

What this cannot stop. A reviewed remote action runs code the check cannot
read; that is why the list names each action with its reason. Inside that
bound no caller code runs before the mint. The real limit on what a
token can hold is still the App's registration
(Contents: Read-only, installed on the tooling repository only);
``permission-contents: read`` only narrows a token inside it.

``GITHUB_*`` and ``RUNNER_*`` keys are not refused: GitHub documents that a
workflow cannot overwrite the default variables with those names, and that
such an assignment is ignored ("Variables" reference, "Default environment
variables" and "Naming conventions for environment variables").
"""

from __future__ import annotations

import re
import sys
from collections import Counter
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path
from typing import Protocol

import tooling_app_pins as pin_sources
from tooling_token_yaml import MAPPING, SCALAR, Node, descend, fields, parse

# The generated blocks are registered in scripts/ci/bootstrap/inline_block_registry.py
# and read through sync_inline_blocks.py.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bootstrap"))
import sync_inline_blocks  # noqa: E402  # pylint: disable=wrong-import-position

# Where the block sources are read from; tests point it at a scratch copy.
SOURCE_ROOT = sync_inline_blocks.ROOT
THIS_FILE = "scripts/ci/quality/tooling_app_ambient.py"
MINT_SOURCE = "scripts/ci/bootstrap/tooling-app-mint.yml"
MINT_NAME = pin_sources.MINT_NAME

# A plain variable name; anything else could be a loader trick or an input.
PLAIN_KEY = re.compile(r"[A-Z_][A-Z0-9_]*")
# The narrower rule for the env: of a job that does not mint (a minting job
# is held to ENV_KEYS): names read by bash, the dynamic loader, Node or its
# TLS and proxy code, which could run code or redirect a request.
LOADER_NAMES = frozenset(
    {
        "BASHOPTS",  # bash: options such as xtrace, with PS4 below
        "ENV",  # sh: a file sourced at start
        "GCONV_PATH",  # glibc: modules loaded for character conversion
        "IFS",  # bash: word splitting of every unquoted expansion
        "PATH",  # where `bash` and every command is found
        "PROMPT_COMMAND",  # bash: run before each prompt
        "PS4",  # bash: expanded, command substitutions included, under xtrace
        "SHELLOPTS",  # bash: options such as xtrace at start
        "SSL_CERT_DIR",  # TLS trust store for the API call
        "SSL_CERT_FILE",  # TLS trust store for the API call
        "HTTP_PROXY",  # where the API call goes
        "HTTPS_PROXY",  # where the API call goes
        "ALL_PROXY",  # where the API call goes
        "NO_PROXY",  # which hosts skip the proxy
    },
)
LOADER_PREFIXES = (
    "BASH_",  # BASH_ENV (sourced by every bash step), BASH_FUNC_* (functions)
    "DYLD_",  # macOS loader: libraries injected into every process
    "INPUT_",  # read by the action as its inputs, permissions included
    "LD_",  # Linux loader: LD_PRELOAD, LD_LIBRARY_PATH and the rest
    "NODE_",  # NODE_OPTIONS, NODE_EXTRA_CA_CERTS, NODE_PATH for the action
)

# The only keys a workflow env: or a minting job's env: may set, with why.
# Every other name is refused, whatever family it belongs to.
ENV_KEYS = {
    "LGTM_CI_EGRESS_PRESETS": "generated egress preset map read by harden-runner",
    "LGTM_CI_EGRESS_RESULTS_STORAGE": "generated results storage hosts (harden-runner)",
    "LGTM_CI_EGRESS_RESULTS_STORAGE_PRESETS": "generated: presets using that storage",
    "LGTM_CI_EGRESS_HOOK_APPROVED": "generated: hosts a version hook may add (#1753)",
    # A Boolean only harden-runner's allowed-endpoints expression reads.
    "LGTM_CI_SBOM_SIGSTORE_EGRESS": "sbom: may this run reach public Sigstore (#1960)",
    "LGTM_CI_TOOLING_APP_ID_SET": "tooling App flag: is the client ID set",
    "LGTM_CI_TOOLING_APP_KEY_SET": "tooling App flag: is the private key set",
    "LGTM_CI_TOOLING_APP_NEEDED": "tooling App: will a tooling consumer run",
    # A Boolean the private-dependency steps read; git reads no such name.
    "GIT_DEPS_TOKEN_PRESENT": "test-python: is the dependency secret set",  # nosec B105
    "AI_REVIEW_PROVIDER": "ai-review: provider chosen from inputs or vars",
    "AI_REVIEW_TRANSPORT": "ai-review: transport chosen from inputs or vars",
    "AI_REVIEW_AUTH": "ai-review: auth mode chosen from inputs, vars or defaults",
    "AI_REVIEW_AUTH_SOURCE": "ai-review: where the auth mode came from",
    "LINTRO_IMAGE": "lint and audit jobs: the pinned lintro image input",
    # external-consumer-canary.yml (#1630): numbers its own scripts read.
    "CANARY_NEVER_STARTED_PRUNE_HOURS": "canary: age at which a stale ref is pruned",
    "CANARY_SWEEP_MAX_REFS": "canary: refs one sweep may visit",
    "CANARY_SWEEP_BUDGET_SECONDS": "canary: time one sweep may take",
}

# Actions that may run before the mint, by name; the pin is not written here
# (see "Pins" above). Each needs a source in tooling_app_pins.SOURCES.
PRE_MINT_ACTIONS = {
    pin_sources.HARDEN_NAME: "the egress block and its agent come first",
    pin_sources.CHECKOUT_NAME: "the caller checkout; it runs nothing it fetches",
    MINT_NAME: "the release App mint, which release jobs need before their tooling",
}
# How often each commit is used, per listed action name.
Pins = dict[str, Counter[str]]
PINNED_USES = re.compile(r"""uses:\s*['"]?([\w.-]+/[\w./-]+)@([0-9a-f]{40})""")
# Which pin rule applies (#1829): GLOBAL, the default, is the one-commit
# rule across the checked directory; TOOLING is the opt-in narrowed rule of
# tooling_app_pins.py.
GLOBAL = "global"
TOOLING = "tooling"
# Generated blocks that may run before the mint, with their env: keys.
PRE_MINT_BLOCKS = {
    # LGTM_CI_ALLOW_HARDEN_RUNNER_EBPF_AGENT: the #1668 opt-in from vars.
    # EGRESS_POLICY: the effective policy from vars.LGTM_CI_EGRESS_POLICY
    # (#1790); EGRESS_POLICY_INPUT: the block-only input; LGTM_CI_EGRESS_POLICY:
    # the raw variable, printed only.
    "verify-harden-runner-agent": frozenset(
        {
            "EGRESS_POLICY",
            "EGRESS_POLICY_INPUT",
            "LGTM_CI_EGRESS_POLICY",
            "REPOSITORY_PRIVATE",
            "LGTM_CI_ALLOW_HARDEN_RUNNER_EBPF_AGENT",
        },
    ),
    # #2102: compares the server's address and prints; reads no token and no file.
    "stop-on-enterprise-server": frozenset({"SERVER_LACKS"}),
    "fail-unknown-egress-preset": frozenset({"EGRESS_PRESET"}),
    "select-app-credential": frozenset({"APP_ID", "APP_CLIENT_ID"}),
    # reusable-release-version-pr.yml (#1753): checks the hook inputs and
    # fails, before the App token; reads no token. EGRESS_POLICY: the
    # effective policy (#1790), audit turns the runner refusal into a warning.
    "validate-hook-inputs": frozenset(
        {
            "EGRESS_POLICY",
            "VERSION_UPDATE_SCRIPT",
            "APPROVED_HOOK_ENDPOINTS",
            "HOOK_ALLOWED_ENDPOINTS",
            "HOOK_ALLOWED_PATHS",
            "HOOK_MAX_DIFF_BYTES",
            "HOOK_MAX_DIFF_FILES",
            "HOOK_BUN_VERSION",
            "HOOK_BUN_VERSION_FILE",
            "HOOK_NODE_VERSION",
        },
    ),
    # reusable-test-python.yml (#1982): checks the package-manager inputs
    # and fails, before the App token; reads no token.
    "validate-python-pm-inputs": frozenset(
        {"PYTHON_PACKAGE_MANAGER", "EXTRAS", "CACHE_MODE"},
    ),
    # reusable-deploy-site-with-reports.yml (#1739), reusable-deploy-pages.yml
    # (#2203): judges the triggering event and repository and fails, before the
    # caller checkout; reads no token. Every value is from the github context, the
    # commit-sha input or a literal.
    "refuse-untrusted-deploy-trigger": frozenset(
        {
            "EVENT_NAME",
            "REPOSITORY",
            "REPOSITORY_ID",
            "RUN_HEAD_REPOSITORY",
            "RUN_HEAD_REPOSITORY_ID",
            "RUN_EVENT",
            "RUN_HEAD_SHA",
            "COMMIT_SHA",
            "MORE_EVENTS",
        },
    ),
    # Right after the caller checkout of the lint job and the release jobs
    # (#1830): lists what the checked-out commit (HEAD)
    # tracks there with git ls-tree and fails by name, before the tooling
    # checkout. No env: reads no token and runs nothing from the checkout.
    "refuse-reserved-tooling-path": frozenset(),
    # reusable-vuln-suppression-check.yml (#1687, #1691): which token opens
    # the cleanup PR. Four booleans in; mode=app or mode=github-token out.
    "select-cleanup-token": frozenset(
        {"APP_MODE", "APP_ID_SET", "APP_KEY_SET", "GH_TOKEN_SET"},
    ),
    # Only in a copy generated with the audit or none egress profile (#1688),
    # in place of the verify step: it checks the runner, prints a notice and
    # appends to the step summary, and reads no token. EGRESS_PROFILE is the
    # literal profile, EGRESS_POLICY the egress-policy (input or literal),
    # REPOSITORY_PRIVATE the event payload's flag.
    "egress-profile-notice": frozenset(
        {"EGRESS_PROFILE", "EGRESS_POLICY", "REPOSITORY_PRIVATE"},
    ),
}


def _pipeline_skip() -> str:
    """Return the notice the Python test job prints for a skipped pipeline."""
    head = 'echo "Pipeline-irrelevant pull request; '
    return head + 'dependency installation and tests skipped."'


# Hand-written scripts that may run before the mint, exactly, with their
# env: keys. They print messages or a fixed step output and exit.
PRE_MINT_SCRIPTS = {
    (
        "echo \"::error::Matrix preparation concluded '${PREPARE_RESULT}'; "
        'failing the check."\nexit 1\n'
    ): frozenset({"PREPARE_RESULT"}),
    (
        "echo \"::error::egress-policy 'block' cannot be enforced on GitHub-hosted "
        '${RUNNER_OS};" \\\n'
        '  "use a GitHub-hosted Linux runner-image or a self-hosted runner"\n'
        "exit 1\n"
    ): frozenset(),
    _pipeline_skip(): frozenset(),
    # reusable-release-version-pr.yml version-pr (#1753): hook inputs, no hook.
    (
        'echo "::error title=hook inputs without a hook::set version-update-script '
        'or remove the hook-* inputs"\nexit 1\n'
    ): frozenset(),
    # Suppression cleanup (#1888): only a constant step output, before checkout.
    (
        'if [[ "$GITHUB_EVENT_NAME" == schedule ]] ||\n'
        '  [[ -n "$DEFAULT_BRANCH" && '
        '"$GITHUB_REF" == "refs/heads/$DEFAULT_BRANCH" ]]; then\n'
        '  echo "allowed=true" >> "$GITHUB_OUTPUT"\n'
        "fi\n"
    ): frozenset({"DEFAULT_BRANCH"}),
}
USES_KEYS = frozenset({"name", "id", "if", "uses", "with"})
RUN_KEYS = frozenset({"name", "id", "if", "shell", "env", "run"})
BEGIN = re.compile(r"\A# lgtm-ci-inline:begin (\S+)\n")


class Workflow(Protocol):  # pylint: disable=too-few-public-methods
    """What these rules need from the workflow check that calls them."""

    root: Node | None
    path: Path
    scope: str

    def fail(self, line: int, rule: str, message: str) -> None:
        """Record a violation."""


def refused_key(name: str) -> bool:
    """Tell whether a key is refused in the ``env:`` of a job that does not mint.

    A minting job and the workflow ``env:`` are held to ``ENV_KEYS`` instead.

    Args:
        name: The key as written.

    Returns:
        bool: True when it is not a plain name or is on the loader list.
    """
    upper = name.upper()
    plain = PLAIN_KEY.fullmatch(name) is not None
    return not plain or upper in LOADER_NAMES or upper.startswith(LOADER_PREFIXES)


def env_mappings(root: Node | None) -> Iterator[tuple[str, Node, Node | None]]:
    """Yield the workflow ``env:`` and every job ``env:``, with a label.

    Args:
        root: Root node of the workflow.

    Yields:
        tuple[str, Node, Node | None]: Where the ``env:`` is, its value node,
        and its job (None for the workflow ``env:``).
    """
    top = descend(root, "env")
    if top is not None:
        yield "workflow `env:`", top, None
    for key, job in fields(descend(root, "jobs")).values():
        value = descend(job, "env")
        if value is not None:
            yield f"job `{key.text}` env", value, job


def check_env(check: Workflow, where: str, env: Node, listed: bool) -> None:
    """Refuse the keys that could reach the check step or the mint.

    Args:
        check: The workflow check.
        where: Where the ``env:`` is, for the message.
        env: The ``env:`` value node.
        listed: Whether only ``ENV_KEYS`` may appear (the workflow and every
            minting job); otherwise the plain-name and loader rule applies.
    """
    if env.kind != MAPPING:
        check.fail(
            env.line,
            "app",
            f"{where} must be a mapping in a workflow that mints an App token; "
            "an expression could hand the mint an INPUT_ variable",
        )
        return
    for key, _ in env.pairs:
        name = key.text if key.kind == SCALAR else ""
        if listed and name in ENV_KEYS:
            continue
        if not listed and name and not refused_key(name):
            continue
        rule = (
            "only the names on the reviewed list may reach an App token mint; "
            f"if this one is safe, add it with its reason to ENV_KEYS in {THIS_FILE}"
            if listed
            else "only plain upper-case names off the loader list may be set"
        )
        shown = name or "a non-scalar key"
        check.fail(key.line, "app", f"{where} may not set `{shown}`: {rule}")


def check_defaults(check: Workflow, jobs: set[int] | None = None) -> None:
    """Refuse ``defaults.run`` at workflow and job level.

    Args:
        check: The workflow check.
        jobs: Identities of the jobs to look at; every job when None.
    """
    places = [("the workflow", check.root)]
    places += [
        (f"job `{key.text}`", job)
        for key, job in fields(descend(check.root, "jobs")).values()
        if key.kind == SCALAR and (jobs is None or id(job) in jobs)
    ]
    for label, node in places:
        run = descend(node, "defaults", "run")
        if run is not None:
            check.fail(
                run.line,
                "app",
                f"{label} sets `defaults.run` in a workflow that mints an App "
                "token; it would change the shell of a step before the mint",
            )


def mint_environment(root: Node | None, job: Node, mint: Node) -> set[str]:
    """Return the variable names the mint step's process starts with.

    Only what the workflow file decides: workflow and job ``env:`` keys and
    one ``INPUT_<NAME>`` per ``with:`` key, named as the runner names them.

    Args:
        root: Root node of the workflow.
        job: The minting job.
        mint: The mint step.

    Returns:
        set[str]: The variable names.
    """
    names: set[str] = set()
    for env in (descend(root, "env"), descend(job, "env")):
        names.update(fields(env))
    for name in fields(descend(mint, "with")):
        names.add(f"INPUT_{name.replace(' ', '_').upper()}")
    return names


def block_text(block_id: str) -> str:
    """Return the exact ``run:`` text of one generated block.

    Args:
        block_id: A key of ``sync_inline_blocks.BLOCKS`` or ``PROFILE_BLOCKS``.

    Returns:
        str: The markers around the reviewed source body and its header (a
        ``PROFILE_BLOCKS`` body is copied without one).
    """
    if block_id in sync_inline_blocks.PROFILE_BLOCKS:
        body = sync_inline_blocks.source_body(block_id, root=SOURCE_ROOT)
    else:
        body = sync_inline_blocks.generated_body(block_id, root=SOURCE_ROOT)
    begin = f"# lgtm-ci-inline:begin {block_id}"
    end = f"# lgtm-ci-inline:end {block_id}"
    return "\n".join([begin, *body, end]) + "\n"


def mint_uses() -> str:
    """Return the minting action and pin, as the block source writes them.

    Returns:
        str: ``actions/create-github-app-token@<sha>`` from ``MINT_SOURCE``.
    """
    lines = sync_inline_blocks.source_body("tooling-app-mint", root=SOURCE_ROOT)
    body = "\n".join(lines)
    steps = parse(body)[0]
    mint = steps.items[-1] if steps is not None else None
    uses = descend(mint, "uses")
    return uses.text.strip() if uses is not None else ""


def accepted_pins(
    directory: Path,
    names: Iterable[str] = tuple(PRE_MINT_ACTIONS),
) -> Pins:
    """Count every pin of each listed action in a workflows directory.

    The global scope. The minting action's pin in ``MINT_SOURCE`` counts too,
    so a release mint before the tooling mint must use the same commit.

    Args:
        directory: The workflows directory under check.
        names: The listed actions.

    Returns:
        Pins: How often each commit is used, per listed action name.
    """
    pins: Pins = {name: Counter() for name in names}
    paths = [*directory.glob("*.yml"), *directory.glob("*.yaml")]
    texts = [path.read_text(encoding="utf-8", errors="replace") for path in paths]
    texts.append(f"uses: {mint_uses()}")
    for text in texts:
        for name, pin in PINNED_USES.findall(text):
            if name in pins:
                pins[name][pin] += 1
    return pins


def tooling_pins() -> dict[str, str]:
    """Return the commit the tooling pins each listed action at.

    The tooling scope (#1829).

    Read under ``SOURCE_ROOT`` (``tooling_app_pins.accepted_pins``). An action
    whose source cannot be read has no entry, so every step using it is
    refused; ``validate_tooling_token.py`` reports the source itself.

    Returns:
        dict[str, str]: The accepted commit per listed action name.
    """
    pins: dict[str, str] = pin_sources.accepted_pins(SOURCE_ROOT)[0]
    return pins


def reviewed_run(run: str) -> frozenset[str] | None:
    """Return the ``env:`` keys a reviewed ``run:`` takes, or None.

    Args:
        run: The step's ``run:`` text.

    Returns:
        frozenset[str] | None: None when the text is neither an exact
        reviewed block nor an exact reviewed script.
    """
    begin = BEGIN.match(run)
    if begin is not None:
        block_id = begin.group(1)
        if block_id in PRE_MINT_BLOCKS and run == block_text(block_id):
            return PRE_MINT_BLOCKS[block_id]
        return None
    return PRE_MINT_SCRIPTS.get(run)


def env_keys(step: Node) -> set[str] | None:
    """Return a step's ``env:`` keys, or None when it is not a plain mapping."""
    env = descend(step, "env")
    if env is None:
        return set()
    if env.kind != MAPPING or any(key.kind != SCALAR for key, _ in env.pairs):
        return None
    return set(fields(env))


def uses_problem(uses: Node, pins: Pins) -> str:
    """Tell why a ``uses:`` step before the mint is not a reviewed shape.

    The global scope. A listed action passes only when its ref is a full
    commit SHA and that commit is the one and only pin the repository uses
    for it: a branch, a tag or a commit used nowhere else is refused.

    Args:
        uses: The step's ``uses`` value node.
        pins: The commits in use per listed action (``accepted_pins``).

    Returns:
        str: The reason, naming what was found and what to edit, or an empty
        string for a listed action at the repository's one pin.
    """
    found = uses.text.strip() if uses.kind == SCALAR else f"a {uses.kind}"
    name = found.partition("@")[0]
    if name not in pins:
        accepted = ", ".join(
            f"{action}@{commit}"
            for action, commits in sorted(pins.items())
            for commit in sorted(commits)
        )
        return (
            f"it uses `{found}`, which is not an action PRE_MINT_ACTIONS in "
            f"{THIS_FILE} allows before the mint (accepted: {accepted})"
        )
    ref = found.partition("@")[2]
    if len(pins[name]) == 1 and ref in pins[name]:
        return ""
    if len(pins[name]) <= 1:
        expected = ", ".join(f"{name}@{commit}" for commit in pins[name]) or "none"
        return (
            f"it uses `{found}`, but before the mint {name} must be pinned at "
            f"the full commit the repository uses for it (found: {expected})"
        )
    common = pins[name].most_common()
    counts = ", ".join(f"{commit} x{count}" for commit, count in common)
    return (
        f"it uses `{found}`, but the repository pins `{name}` at more than one "
        f"commit ({counts}); every copy must be the same commit, as a Renovate "
        f"bump leaves them (for {MINT_NAME} the source is {MINT_SOURCE})"
    )


def tooling_uses_problem(uses: Node, pins: dict[str, str]) -> str:
    """Tell why a ``uses:`` step before the mint is not a reviewed shape.

    A listed action passes only when its ref is exactly the full commit the
    tooling pins it at: a branch, a tag or any other commit is refused,
    however many workflows use it.

    Args:
        uses: The step's ``uses`` value node.
        pins: The accepted commit per listed action (``tooling_pins``).

    Returns:
        str: The reason, naming what was found and what to edit, or an empty
        string for a listed action at the tooling's pin.
    """
    found = uses.text.strip() if uses.kind == SCALAR else f"a {uses.kind}"
    shown = pin_sources.escape_data(found)
    name = found.partition("@")[0]
    if name not in PRE_MINT_ACTIONS:
        listed = [f"{action}@{commit}" for action, commit in sorted(pins.items())]
        accepted = ", ".join(listed)
        return (
            f"it uses `{shown}`, which is not an action PRE_MINT_ACTIONS in "
            f"{THIS_FILE} allows before the mint (accepted: {accepted})"
        )
    accepted = pins.get(name, "")
    if accepted and found.partition("@")[2] == accepted:
        return ""
    source = pin_sources.SOURCES[name].path
    expected = f"{name}@{accepted}" if accepted else "none could be read"
    return (
        f"it uses `{shown}`, but before the mint {name} must be pinned at the "
        f"full commit the tooling pins it at in {source} ({expected}); a "
        "workflow cannot choose another, and a Renovate bump moves both together"
    )


def run_problem(step: Node) -> str:
    """Tell why a ``run:`` step before the mint is not a reviewed shape.

    Args:
        step: The step mapping.

    Returns:
        str: The reason, or an empty string for a reviewed block or script
        with exactly its ``env:`` keys.
    """
    run = descend(step, "run")
    allowed = reviewed_run(run.text) if run is not None and run.kind == SCALAR else None
    if allowed is None:
        return (
            "its `run:` is not exactly a reviewed generated block (PRE_MINT_BLOCKS) "
            f"or script (PRE_MINT_SCRIPTS) in {THIS_FILE}; a new one is added there "
            "with its env: keys"
        )
    found = env_keys(step)
    if found is None or frozenset(found) != allowed:
        return f"its `env:` keys are not exactly {sorted(allowed) or 'none'}"
    return ""


def shape_problem(step: Node, judge: Callable[[Node], str]) -> str:
    """Tell why a step before the mint is not a reviewed shape.

    Args:
        step: The step mapping.
        judge: Tells why a ``uses`` value is refused, for the scope in force
            (``uses_problem`` or ``tooling_uses_problem``).

    Returns:
        str: The reason, or an empty string for a reviewed shape.
    """
    shell = descend(step, "shell")
    if shell is not None and (shell.kind, shell.text) != (SCALAR, "bash"):
        return "its `shell:` is not `bash`"
    uses = descend(step, "uses")
    allowed_keys = USES_KEYS if uses is not None else RUN_KEYS
    extra = sorted(set(fields(step)) - allowed_keys)
    if extra:
        return f"it sets `{extra[0]}`"
    return judge(uses) if uses is not None else run_problem(step)


def check_steps_before_mint(
    check: Workflow,
    steps: list[Node],
    judge: Callable[[Node], str],
) -> None:
    """Hold every step before the check step to a reviewed shape.

    Args:
        check: The workflow check.
        steps: The steps of a minting job before its check step.
        judge: Tells why a ``uses`` value is refused (``shape_problem``).
    """
    for step in steps:
        problem = shape_problem(step, judge)
        if not problem:
            continue
        label = step_label(step)
        if check.scope == TOOLING:
            # The global scope prints the name as main does.
            label = pin_sources.escape_data(label)
        check.fail(
            step.line,
            "app",
            f"step `{label}` runs before the tooling App mint and is not "
            f"a reviewed shape: {problem}",
        )


def step_label(step: Node) -> str:
    """Return a step's name, else its id, else its line, for a message."""
    label = descend(step, "name") or descend(step, "id")
    shown: str = f"line {step.line}"
    if label is not None and label.kind == SCALAR:
        shown = label.text
    return shown


def check_held_steps(check: Workflow, steps: list[Node]) -> None:
    """Hold every use of a listed action in a job that takes the token (#1829).

    The steps before the mint are held by their shape and the generated mint
    step by its exact text; these are all the other steps of such a job, the
    tooling checkout that receives the token included.

    Args:
        check: The workflow check.
        steps: The steps to hold.
    """
    pins = tooling_pins()
    for step in steps:
        action, ref = pin_sources.listed_uses(step)
        if not action or (action in pins and ref == pins[action]):
            continue
        source = pin_sources.SOURCES[action].path
        accepted = "none could be read"
        if action in pins:
            accepted = f"{action}@{pins[action]}"
        label = pin_sources.escape_data(step_label(step))
        found = pin_sources.escape_data((descend(step, "uses") or step).text.strip())
        check.fail(
            step.line,
            "app",
            f"step `{label}` uses `{found}` in a job that takes the "
            f"tooling App token; every use of {action} in such a job must be the "
            f"full commit the tooling pins it at in {source} ({accepted})",
        )


def scope_judge(check: Workflow, minting: bool) -> Callable[[Node], str]:
    """Return the judge of a ``uses:`` before the mint for the scope in force.

    Args:
        check: The workflow check.
        minting: Whether the file has a minting job (only then are pins read).

    Returns:
        Callable[[Node], str]: ``uses_problem`` over the directory's counted
        pins (global, as before #1829), or ``tooling_uses_problem`` over the
        tooling's pins.
    """
    if check.scope == TOOLING:
        pins = tooling_pins() if minting else {}
        return lambda uses: tooling_uses_problem(uses, pins)
    counted = accepted_pins(check.path.parent) if minting else {}
    return lambda uses: uses_problem(uses, counted)


def check_ambient(check: Workflow, minting: list[tuple[Node, Node, int]]) -> None:
    """Apply the ambient rule to a file that takes the pair.

    Args:
        check: The workflow check.
        minting: Each minting job, its steps sequence and the check step's
            index.
    """
    minting_jobs = {id(job) for job, _, _ in minting}
    for where, env, job in env_mappings(check.root):
        check_env(check, where, env, job is None or id(job) in minting_jobs)
    check_defaults(check)
    judge = scope_judge(check, bool(minting))
    for job, steps, target in minting:
        container = fields(job).get("container")
        if container is not None:
            check.fail(
                container[0].line,
                "app",
                "a job that mints the tooling App token may not run in a "
                "`container:`; its options, image and expressions could hand the "
                "mint an input",
            )
        check_steps_before_mint(check, steps.items[:target], judge)

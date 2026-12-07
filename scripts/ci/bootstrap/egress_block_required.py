#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# For license details, see the repository root LICENSE file.
"""Derive and write each verify step's ``EGRESS_BLOCK_REQUIRED`` value.

A private repository without a StepSecurity subscription can request egress
``block`` and get ``audit``: connections are logged, not blocked. An ordinary
job continues with a warning. Egress control is what stops a token from being
sent out, so a job that holds a write token fails instead. Each
"Verify harden-runner agent" step says which it is in ``EGRESS_BLOCK_REQUIRED``;
``egress_block_writer.py`` writes the value :func:`derive` returns, from
``sync_inline_blocks.py``, whose ``--check`` fails when a workflow's value is
not the derived one.

A verified job holds a write token when:

- its token has a write permission (the job's ``permissions:``, else the
  workflow's; ``write-all`` and ``id-token: write`` included), or it reads the
  whole ``secrets`` context: the value is ``"true"``;
- it reads a secret not in :data:`READ_ONLY_SECRETS`: the value checks each
  such secret's presence, so an optional secret the caller does not pass
  leaves the job ordinary. A new secret is treated as a write credential;
- or a job that depends on it (directly or through ``needs``) holds a write
  token and has no verify step of its own, so this job is the gate that keeps
  it from running after a downgrade: ``"true"``.

Every other verified job is ``"false"``. Publishing needs a credential (a
write permission, ``id-token: write`` or a secret), so these rules cover it.

Every job that holds a write token must be covered: verified itself, a call
to a reusable workflow of this repository (whose jobs are verified in turn),
or gated by a verified prerequisite through ``needs``. A gate counts only when
its failed verification fails it (no ``continue-on-error``, no ``if:`` on its
verify step) and no gated job's ``if:`` calls a status function (``success()``,
``always()``, ``failure()``, ``cancelled()``, in any case), which would replace
the implicit ``success()`` guard. Anything else is a :class:`DerivationError`:
an uncovered write job, a verified job whose token scope is undeclared, and an
expression ``actions_expressions.py`` cannot read with certainty.
"""

from __future__ import annotations

import re
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

# The expression reader lives beside this script; a caller that loads this
# module by path may not have its directory on sys.path yet.
_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

# pylint: disable-next=wrong-import-position
from actions_expressions import (  # noqa: E402
    ExpressionError,
    calls_status_function,
    embedded,
    secret_reads,
    strings,
)

ENV_NAME = "EGRESS_BLOCK_REQUIRED"
VERIFY_NAME = "Verify harden-runner agent"
STRICT = "true"
ORDINARY = "false"

# Secrets whose documented scope is read-only. Every other secret counts as
# a write credential.
READ_ONLY_SECRETS = frozenset(
    {
        # Its scope is the job's permissions, judged on their own.
        "GITHUB_TOKEN",
        # Read-only clone token for the tooling repository (#1451, onboarding.md).
        "LGTM_CI_TOOLING_TOKEN",
        # Identifies the tooling App; not a credential.
        "LGTM_CI_TOOLING_APP_CLIENT_ID",
        # Tooling App registered Contents: Read-only; each job mints its token
        # for contents: read on the tooling repository only (#1622).
        "LGTM_CI_TOOLING_APP_PRIVATE_KEY",
        # Read token for private git dependencies, scoped to their repositories
        # (workflow-contract.md).
        "GIT_DEPS_TOKEN",
    },
)

# A call to a reusable workflow of this repository, from its own workflows
# (relative) or from a caller-owned example (pinned).
_LOCAL_REUSABLE = re.compile(
    r"^(?:\./|lgtm-hq/lgtm-ci/)\.github/workflows/(?P<name>[\w.-]+\.ya?ml)(?:@\S+)?$",
)


class DerivationError(ValueError):
    """A job's write access cannot be judged or is not covered by a verify step."""


def effective_permissions(workflow: Mapping[str, Any], job: Mapping[str, Any]) -> Any:
    """Return the permissions a job's token gets.

    Args:
        workflow: The parsed workflow.
        job: One of its jobs.

    Returns:
        The job's ``permissions:``, else the workflow's, else ``None``.
    """
    if "permissions" in job:
        return job["permissions"]
    return workflow.get("permissions")


def has_write_permission(permissions: Any) -> bool:
    """Tell whether a ``permissions:`` value grants any write scope.

    Args:
        permissions: A parsed ``permissions:`` value.

    Returns:
        True for ``write-all`` or a mapping with any ``write`` scope.
    """
    if permissions == "write-all":
        return True
    return isinstance(permissions, dict) and "write" in permissions.values()


def _without_generated_value(job: Mapping[str, Any]) -> dict[str, Any]:
    """Return a copy of a job without its verify step's generated value."""
    steps = []
    for step in job.get("steps") or []:
        if isinstance(step, dict) and step.get("name") == VERIFY_NAME:
            env = dict(step.get("env") or {})
            env.pop(ENV_NAME, None)
            step = {**step, "env": env}
        steps.append(step)
    return {**job, "steps": steps}


def _secret_reads(
    workflow: Mapping[str, Any],
    job: Mapping[str, Any],
) -> tuple[set[str], bool]:
    """Return the secrets a job and the workflow's ``env:`` read.

    Secrets reach a job only through ``${{ }}`` expressions, so comments and
    shell text that merely name a secret do not count. Every parsed string is
    read as it is, with no reserialization. The verify step's own generated
    ``EGRESS_BLOCK_REQUIRED`` is output, not input: a secret it names is not
    read by the job, so a check left over from a removed secret does not keep
    itself alive.

    Returns:
        The named secrets, upper-cased, and whether the whole context is read.

    Raises:
        DerivationError: For an expression that cannot be read with certainty.
    """
    names: set[str] = set()
    whole = job.get("secrets") == "inherit"
    scopes = [workflow.get("env") or {}, _without_generated_value(job)]
    try:
        for text in strings(scopes):
            for expression in embedded(text):
                reads = secret_reads(expression)
                names |= reads.names
                whole = whole or reads.whole
    except ExpressionError as error:
        raise DerivationError(f"cannot read an expression: {error}") from error
    return names, whole


def write_secrets(workflow: Mapping[str, Any], job: Mapping[str, Any]) -> list[str]:
    """Return the secrets a job reads that are not documented read-only.

    Args:
        workflow: The parsed workflow (its ``env:`` applies to every job).
        job: One of its jobs.

    Returns:
        The secret names, upper-cased, sorted and unique.

    Raises:
        DerivationError: For an expression that cannot be read with certainty.
    """
    names, _whole = _secret_reads(workflow, job)
    return sorted(names - READ_ONLY_SECRETS)


def is_verified(job: Mapping[str, Any]) -> bool:
    """Tell whether a job runs the verify step.

    Args:
        job: A parsed job.

    Returns:
        True when one of its steps is named "Verify harden-runner agent".
    """
    return any(
        isinstance(step, dict) and step.get("name") == VERIFY_NAME
        for step in job.get("steps") or []
    )


def _own_value(workflow: Mapping[str, Any], job: Mapping[str, Any]) -> str:
    """Return the value a job's own token and secrets call for."""
    permissions = effective_permissions(workflow, job)
    if permissions is None or has_write_permission(permissions):
        return STRICT
    read, whole = _secret_reads(workflow, job)
    if whole:
        return STRICT
    names = sorted(read - READ_ONLY_SECRETS)
    if not names:
        return ORDINARY
    return "${{ " + " || ".join(f"secrets.{name} != ''" for name in names) + " }}"


def _needs(job: Mapping[str, Any]) -> list[str]:
    """Return a job's ``needs:`` as a list of job ids."""
    needs = job.get("needs") or []
    return [needs] if isinstance(needs, str) else [str(need) for need in needs]


def _status_gated(job: Mapping[str, Any]) -> bool:
    """Tell whether a job is skipped when a job it needs fails.

    An ``if:`` that calls any status function, ``success()`` included and in
    any case, replaces the implicit ``success()`` guard; one that cannot be
    read counts as such.
    """
    return not calls_status_function(job.get("if"))


def can_gate(job: Mapping[str, Any]) -> bool:
    """Tell whether a verified job's failed verification fails the job.

    A job with ``continue-on-error`` reports success when its verify step
    fails, and a verify step with ``continue-on-error`` or its own ``if:`` can
    fail or be skipped without failing the job. Either way the jobs that need
    it still run, so such a job is no gate.

    Args:
        job: A verified job.

    Returns:
        True when nothing lets the job succeed past its verify step.
    """
    if job.get("continue-on-error", False) is not False:
        return False
    return all(
        "continue-on-error" not in step and "if" not in step
        for step in job.get("steps") or []
        if isinstance(step, dict) and step.get("name") == VERIFY_NAME
    )


def gates(jobs: Mapping[str, Mapping[str, Any]], job_id: str) -> set[str]:
    """Return the verified jobs whose failure keeps ``job_id`` from running.

    A failed job skips each job that needs it, unless that job's ``if:`` has a
    status function. So a verified job gates ``job_id`` when it is reachable
    through ``needs``, every job on the way, ``job_id`` included, is skipped
    when what it needs fails, and its verification failing fails it
    (:func:`can_gate`).

    Args:
        jobs: The workflow's jobs.
        job_id: The gated job.

    Returns:
        The gating verified job ids.
    """
    found: set[str] = set()
    pending, seen = [job_id], {job_id}
    while pending:
        current = pending.pop()
        if not _status_gated(jobs[current]):
            continue
        for need in _needs(jobs[current]):
            if need in seen or need not in jobs:
                continue
            seen.add(need)
            if is_verified(jobs[need]) and can_gate(jobs[need]):
                found.add(need)
            pending.append(need)
    return found


def _local_reusable(job: Mapping[str, Any], reusables: Path) -> bool:
    """Tell whether a job calls a reusable workflow of this repository."""
    match = _LOCAL_REUSABLE.match(str(job.get("uses", "")))
    if match is None:
        return False
    return (reusables / match["name"]).is_file()


def derive(
    workflow: Mapping[str, Any],
    name: str,
    reusables: Path,
) -> dict[str, str]:
    """Derive ``EGRESS_BLOCK_REQUIRED`` for every verified job of a workflow.

    Args:
        workflow: The parsed workflow.
        name: Its file name, for error messages.
        reusables: The directory of this repository's reusable workflows.

    Returns:
        The value per verified job id.

    Raises:
        DerivationError: For a verified job without declared permissions, a job
            holding a write token that no verify step covers, or an expression
            that cannot be read with certainty.
    """
    jobs: dict[str, Mapping[str, Any]] = {
        str(job_id): job for job_id, job in (workflow.get("jobs") or {}).items()
    }
    values: dict[str, str] = {}
    problems: list[str] = []
    own: dict[str, str] = {}
    for job_id, job in jobs.items():
        try:
            own[job_id] = _own_value(workflow, job)
        except DerivationError as error:
            problems.append(f"{name} {job_id}: {error}")
            own[job_id] = STRICT
        if not is_verified(job):
            continue
        if effective_permissions(workflow, job) is None:
            problems.append(f"{name} {job_id}: no permissions declared")
        values[job_id] = own[job_id]
    for job_id, job in jobs.items():
        if is_verified(job) or own[job_id] == ORDINARY:
            continue
        if _local_reusable(job, reusables):
            continue
        gating = gates(jobs, job_id)
        if not gating:
            problems.append(
                f"{name} {job_id}: holds a write token but has no verify step and no "
                "verified prerequisite gates it",
            )
        for gate in gating:
            values[gate] = STRICT
    if problems:
        raise DerivationError("; ".join(problems))
    return values


__all__ = [
    "DerivationError",
    "ENV_NAME",
    "ORDINARY",
    "READ_ONLY_SECRETS",
    "STRICT",
    "VERIFY_NAME",
    "derive",
    "effective_permissions",
    "gates",
    "has_write_permission",
    "can_gate",
    "is_verified",
    "write_secrets",
]

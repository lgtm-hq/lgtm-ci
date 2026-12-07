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
or gated by a verified prerequisite through ``needs`` with no status function
(``always()``, ``failure()``, ``cancelled()``) in the ``if:`` of the gated
jobs. Anything else, and a verified job whose token scope is undeclared, is a
:class:`DerivationError`.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import yaml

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

_EXPRESSION = re.compile(r"\$\{\{(.*?)\}\}", re.DOTALL)
_SECRET = re.compile(r"\bsecrets\.([A-Za-z_][A-Za-z0-9_-]*)")
# ``secrets`` not followed by ``.name``: toJSON(secrets), secrets[...] and the like.
_WHOLE_SECRETS = re.compile(r"\bsecrets\b(?!\.[A-Za-z_])")
_STATUS_FUNCTION = re.compile(r"\b(?:always|failure|cancelled)\s*\(")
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


def _expressions(workflow: Mapping[str, Any], job: Mapping[str, Any]) -> list[str]:
    """Return every ``${{ }}`` expression of a job and of the workflow's ``env:``.

    Secrets reach a job only through expressions, so comments and shell text
    that merely name a secret do not count.
    """
    scopes = [workflow.get("env") or {}, job]
    text = yaml.safe_dump(scopes, sort_keys=True, width=1 << 20)
    return _EXPRESSION.findall(text)


def write_secrets(workflow: Mapping[str, Any], job: Mapping[str, Any]) -> list[str]:
    """Return the secrets a job reads that are not documented read-only.

    Args:
        workflow: The parsed workflow (its ``env:`` applies to every job).
        job: One of its jobs.

    Returns:
        The secret names, sorted and unique.
    """
    expressions = " ".join(_expressions(workflow, job))
    return sorted(set(_SECRET.findall(expressions)) - READ_ONLY_SECRETS)


def _reads_all_secrets(workflow: Mapping[str, Any], job: Mapping[str, Any]) -> bool:
    """Tell whether a job can read any secret by name."""
    if job.get("secrets") == "inherit":
        return True
    return any(_WHOLE_SECRETS.search(text) for text in _expressions(workflow, job))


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
    if _reads_all_secrets(workflow, job):
        return STRICT
    names = write_secrets(workflow, job)
    if not names:
        return ORDINARY
    return "${{ " + " || ".join(f"secrets.{name} != ''" for name in names) + " }}"


def _needs(job: Mapping[str, Any]) -> list[str]:
    """Return a job's ``needs:`` as a list of job ids."""
    needs = job.get("needs") or []
    return [needs] if isinstance(needs, str) else [str(need) for need in needs]


def _status_gated(job: Mapping[str, Any]) -> bool:
    """Tell whether a job is skipped when a job it needs fails."""
    return not _STATUS_FUNCTION.search(str(job.get("if", "")))


def gates(jobs: Mapping[str, Mapping[str, Any]], job_id: str) -> set[str]:
    """Return the verified jobs whose failure keeps ``job_id`` from running.

    A failed job skips each job that needs it, unless that job's ``if:`` has a
    status function. So a verified job gates ``job_id`` when it is reachable
    through ``needs`` and every job on the way, ``job_id`` included, is skipped
    when what it needs fails.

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
            if is_verified(jobs[need]):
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
        DerivationError: For a verified job without declared permissions, or a
            job holding a write token that no verify step covers.
    """
    jobs: dict[str, Mapping[str, Any]] = {
        str(job_id): job for job_id, job in (workflow.get("jobs") or {}).items()
    }
    values: dict[str, str] = {}
    problems: list[str] = []
    for job_id, job in jobs.items():
        if not is_verified(job):
            continue
        if effective_permissions(workflow, job) is None:
            problems.append(f"{name} {job_id}: no permissions declared")
        values[job_id] = _own_value(workflow, job)
    for job_id, job in jobs.items():
        if is_verified(job) or _own_value(workflow, job) == ORDINARY:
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
    "is_verified",
    "write_secrets",
]

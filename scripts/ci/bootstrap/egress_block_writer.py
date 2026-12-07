#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# For license details, see the repository root LICENSE file.
"""Write each verify step's derived ``EGRESS_BLOCK_REQUIRED`` into a workflow.

``sync_inline_blocks.py`` calls :func:`sync_text` for every workflow: the value
comes from ``egress_block_required.derive`` and is written as one ``env:``
entry of the job's "Verify harden-runner agent" step, right after
``LGTM_CI_REQUIRE_EGRESS_BLOCK``. An existing entry (folded lines included) is
replaced; everything else in the file is left byte for byte.
"""

from __future__ import annotations

import re
import sys
from collections.abc import Collection, Mapping
from pathlib import Path

import yaml

# The derivation lives beside this script; a caller that loads this module by
# path may not have its directory on sys.path yet.
_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

# pylint: disable-next=wrong-import-position
from egress_block_required import (  # noqa: E402
    ENV_NAME,
    ORDINARY,
    STRICT,
    VERIFY_NAME,
    DerivationError,
    derive,
)

# The env entry the derived value is written after.
ANCHOR_NAME = "LGTM_CI_REQUIRE_EGRESS_BLOCK"
# Longer single-line values are folded, one presence check per line.
MAX_LINE = 100

_JOBS = re.compile(r"^jobs:\s*(?:#.*)?$")
_JOB_KEY = re.compile(r"^  (?P<q>['\"]?)(?P<id>[A-Za-z_][\w-]*)(?P=q):\s*(?:#.*)?$")
_STEP_NAME = re.compile(r"^(?P<indent>\s*)- name:\s*(?P<name>.+?)\s*$")


def render_value(indent: str, value: str) -> list[str]:
    """Return the ``env:`` lines that carry one derived value.

    Args:
        indent: The indentation of the step's ``env:`` entries.
        value: ``"true"``, ``"false"`` or a presence expression.

    Returns:
        The lines, without line endings.
    """
    if value in (STRICT, ORDINARY):
        return [f'{indent}{ENV_NAME}: "{value}"']
    line = f"{indent}{ENV_NAME}: {value}"
    if len(line) <= MAX_LINE:
        return [line]
    checks = value[len("${{ ") : -len(" }}")].split(" || ")
    folded = [f"{indent}  ${{{{ {checks[0]}"]
    folded.extend(f"{indent}  || {check}" for check in checks[1:])
    folded[-1] += " }}"
    return [f"{indent}{ENV_NAME}: >-", *folded]


def _indent(line: str) -> int:
    """Return the number of leading spaces of a line."""
    return len(line) - len(line.lstrip(" "))


def verify_owners(lines: list[str], jobs: Collection[str]) -> list[str | None]:
    """Return, per line, the job whose verify step the line belongs to.

    Args:
        lines: The workflow's lines.
        jobs: The verified job ids.

    Returns:
        For each line, the job id when the line is inside that job's verify
        step, else ``None``.
    """
    owners: list[str | None] = []
    job: str | None = None
    owner: str | None = None
    in_jobs = False
    step_indent = 0
    for line in lines:
        bare = line.rstrip("\r\n")
        key = _JOB_KEY.match(bare) if in_jobs else None
        if _JOBS.match(bare):
            in_jobs = True
        elif key:
            job, owner = key["id"], None
        elif bare and not bare.startswith((" ", "#")):
            in_jobs, owner = False, None
        step = _STEP_NAME.match(bare)
        if step:
            owner = job if step["name"] == VERIFY_NAME and job in jobs else None
            step_indent = len(step["indent"])
        elif owner and bare.strip() and _indent(bare) <= step_indent:
            owner = None
        owners.append(owner)
    return owners


def write_values(text: str, values: Mapping[str, str], name: str) -> str:
    """Write each verified job's value into its verify step's ``env:``.

    Args:
        text: Workflow file contents.
        values: The derived value per verified job id.
        name: The file name, for error messages.

    Returns:
        The rewritten text.

    Raises:
        DerivationError: When a verified job's verify step has no
            ``LGTM_CI_REQUIRE_EGRESS_BLOCK`` entry to write after.
    """
    lines = text.splitlines(keepends=True)
    out: list[str] = []
    written: set[str] = set()
    dropping: int | None = None
    for line, owner in zip(lines, verify_owners(lines, values), strict=True):
        bare = line.rstrip("\r\n")
        if dropping is not None and bare.strip() and _indent(bare) > dropping:
            continue  # A folded line of the entry being replaced.
        dropping = None
        if owner and bare.lstrip().startswith(f"{ENV_NAME}:"):
            dropping = _indent(bare)
            continue
        out.append(line)
        if owner and bare.lstrip().startswith(f"{ANCHOR_NAME}:"):
            newline = line[len(bare) :] or "\n"
            rows = render_value(" " * _indent(bare), values[owner])
            out.extend(f"{row}{newline}" for row in rows)
            written.add(owner)
    missing = ", ".join(sorted(set(values) - written))
    if missing:
        raise DerivationError(
            f"{name}: no {ANCHOR_NAME} entry in the verify step of {missing}",
        )
    return "".join(out)


def sync_text(text: str, name: str, reusables: Path) -> str:
    """Derive and write the values of one workflow.

    Args:
        text: Workflow file contents.
        name: Its file name.
        reusables: The directory of this repository's reusable workflows.

    Returns:
        The rewritten text; unchanged for a workflow without verify steps.

    Raises:
        DerivationError: As ``derive`` and :func:`write_values` do, or for a
            file that is not a YAML mapping.
    """
    workflow = yaml.safe_load(text)
    if not isinstance(workflow, dict):
        raise DerivationError(f"{name}: not a workflow mapping")
    values = derive(workflow, name, reusables)
    if not values:
        return text
    return write_values(text, values, name)


__all__ = [
    "ANCHOR_NAME",
    "DerivationError",
    "MAX_LINE",
    "render_value",
    "sync_text",
    "verify_owners",
    "write_values",
]

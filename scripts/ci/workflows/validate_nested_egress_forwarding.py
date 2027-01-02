#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Check that nested reusable calls forward the caller's runner and egress inputs.

Usage: validate_nested_egress_forwarding.py [--repo-root DIR] [--exceptions FILE]
[--base-ref REF]

A ``reusable-*.yml`` job that calls another reusable workflow (``uses:
./.github/workflows/reusable-*.yml`` or ``lgtm-hq/lgtm-ci/.github/workflows/...@``)
must hand on each of ``runner-image``, ``allowed-endpoints`` and
``allowed-endpoints-mode`` that both the caller and the callee declare: the
job's ``with:`` value must be an expression that reads ``inputs.<name>``. A
missing key or a literal value is a violation, because a caller's runner or
egress choice would stop at the outer workflow (#2277).

Known violations are listed in
``scripts/ci/workflows/nested-egress-forwarding-exceptions.txt`` as
``<file> <job> <input> <reason>``. The list may only shrink; see
``exception_ratchet.py``.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[2]
sys.path[:0] = [str(HERE), str(HERE.parent / "catalog")]
# pylint: disable=wrong-import-position,import-error
import exception_ratchet  # noqa: E402
from catalog_lib import load_workflow, workflow_call_inputs  # noqa: E402

# pylint: enable=wrong-import-position,import-error

FORWARDED = ("runner-image", "allowed-endpoints", "allowed-endpoints-mode")
EXCEPTIONS = "scripts/ci/workflows/nested-egress-forwarding-exceptions.txt"
SCRIPT = "scripts/ci/workflows/validate_nested_egress_forwarding.py"
CALLEE = re.compile(
    r"^(?:\./|lgtm-hq/lgtm-ci/)\.github/workflows/(reusable-[\w.-]+\.ya?ml)(?:@\S+)?$",
)


def reads_input(value: Any, name: str) -> bool:
    """Return whether a ``with:`` value is an expression reading ``inputs.<name>``.

    Args:
        value: The value as PyYAML parsed it.
        name: The input name.

    Returns:
        True when the value holds ``${{ ... }}`` that names ``inputs.<name>``
        outside single-quoted string literals and not only a longer input that
        starts with it.
    """
    return bool(exception_ratchet.reads_input(value, name))


def uses_lines(text: str) -> dict[str, int]:
    """Return the line of each job's ``uses:`` key.

    Args:
        text: The workflow's text.

    Returns:
        Job id to the 1-based line of its job-level ``uses:``.
    """
    lines: dict[str, int] = {}
    job = None
    for number, line in enumerate(text.splitlines(), start=1):
        if heading := re.match(r"^  ([\w-]+):\s*(?:#.*)?$", line):
            job = heading[1]
        elif job and re.match(r"^    uses:\s", line):
            lines.setdefault(job, number)
    return lines


def callee_inputs(
    workflows: Path,
    callee: str,
    cache: dict[str, set[str]],
) -> set[str] | None:
    """Return the inputs a called reusable declares, or None when it is absent.

    Args:
        workflows: The workflows directory.
        callee: The called workflow's file name.
        cache: Inputs already read, by file name.

    Returns:
        The declared input names, or None when the file does not exist.
    """
    if callee not in cache:
        if not (workflows / callee).is_file():
            return None
        cache[callee] = set(workflow_call_inputs(load_workflow(workflows, callee)[0]))
    return cache[callee]


def check_job(
    caller: tuple[str, set[str]],
    job: tuple[str, dict[str, Any]],
    callee: tuple[str, set[str]],
) -> dict[tuple[str, ...], str]:
    """Return the forwarding violations of one nested call.

    Args:
        caller: The calling workflow's file name and declared inputs.
        job: The job id and its mapping.
        callee: The called workflow's file name and declared inputs.

    Returns:
        ``(file, job, input)`` to the message naming what is wrong.
    """
    name, declared = caller
    job_id, body = job
    given = body.get("with") or {}
    found: dict[tuple[str, ...], str] = {}
    for key in FORWARDED:
        if key not in callee[1] or key not in declared:
            continue
        if key not in given:
            wrong = f"does not forward `{key}` to {callee[0]}"
        elif not reads_input(given[key], key):
            wrong = f"passes `{key}: {given[key]}` to {callee[0]}, not inputs.{key}"
        else:
            continue
        found[(name, job_id, key)] = wrong
    return found


def violations(workflows: Path) -> dict[tuple[str, ...], str]:
    """Return every forwarding violation in a workflows directory.

    Args:
        workflows: Directory holding the ``reusable-*.yml`` files.

    Returns:
        ``(file, job, input)`` to a ``file:line: job ...`` message.

    Raises:
        ValueError: When a workflow cannot be parsed.
    """
    found: dict[tuple[str, ...], str] = {}
    cache: dict[str, set[str]] = {}
    for path in sorted(workflows.glob("reusable-*.yml")):
        document, jobs = load_workflow(workflows, path.name)
        declared = set(workflow_call_inputs(document))
        lines = uses_lines(path.read_text(encoding="utf-8"))
        for job_id, body in jobs.items():
            match = CALLEE.match(str(body.get("uses") or "").strip())
            if not match:
                continue
            where = f"{path.name}:{lines.get(job_id, 0)}: {job_id}"
            callee = callee_inputs(workflows, match[1], cache)
            if callee is None:
                found[(path.name, job_id, "-")] = f"{where} calls missing {match[1]}"
                continue
            called = check_job(
                (path.name, declared),
                (job_id, body),
                (match[1], callee),
            )
            found |= {key: f"{where} {wrong}" for key, wrong in called.items()}
    return found


GUARDRAIL = exception_ratchet.Guardrail(__doc__, (EXCEPTIONS, SCRIPT), 3, violations)


def main(argv: list[str] | None = None) -> int:
    """Run the check.

    Args:
        argv: Command-line arguments, defaulting to ``sys.argv[1:]``.

    Returns:
        0 when every nested call forwards the inputs or is listed, 1 otherwise.
    """
    return int(exception_ratchet.main(GUARDRAIL, REPO_ROOT, argv))


if __name__ == "__main__":
    sys.exit(main())

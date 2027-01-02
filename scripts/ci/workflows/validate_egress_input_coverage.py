#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Check that every hardened reusable lets its caller set the egress allowlist.

Usage: validate_egress_input_coverage.py [--repo-root DIR] [--exceptions FILE]
[--base-ref REF]

Every ``reusable-*.yml`` with a ``step-security/harden-runner@`` step runs on
GitHub Enterprise Cloud (``*.ghe.com``), whose tenant hosts no preset lists, so
the caller must be able to name them (#2277):

- Rule A, per workflow: ``on.workflow_call.inputs`` declares both
  ``allowed-endpoints`` and ``allowed-endpoints-mode``. Its exception key is
  ``<file> -``.
- Rule B, per job: each harden-runner step's ``allowed-endpoints`` is an
  expression that reads ``inputs.allowed-endpoints``. Its exception key is
  ``<file> <job>``. The one accepted other form is the scorecard job of
  ``reusable-scorecards.yml``, which takes exactly
  ``needs.egress-preset.outputs.allowed-endpoints`` from a job that composed it
  from the inputs (the Scorecard API rejects job env, #1173).

Known gaps are listed in ``scripts/ci/workflows/egress-input-exceptions.txt``
as ``<file> <job or -> <reason>``. The list may only shrink; see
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

INPUTS = ("allowed-endpoints", "allowed-endpoints-mode")
EXCEPTIONS = "scripts/ci/workflows/egress-input-exceptions.txt"
SCRIPT = "scripts/ci/workflows/validate_egress_input_coverage.py"
HARDEN = "step-security/harden-runner@"
SCORECARD_FILE = "reusable-scorecards.yml"
SCORECARD_PRESET_JOB = "egress-preset"
SCORECARD_ALLOWLIST = "${{ needs.egress-preset.outputs.allowed-endpoints }}"
SCORECARD_EXPORT = re.compile(
    r"(?<![\w.-])(?:steps\.[\w-]+\.outputs\.[\w-]+|inputs\.allowed-endpoints)(?![\w-])",
)


def harden_steps(job: dict[str, Any]) -> list[dict[str, Any]]:
    """Return a job's ``step-security/harden-runner`` steps.

    Args:
        job: The job mapping.

    Returns:
        The steps whose ``uses:`` names harden-runner, in order.
    """
    steps = job.get("steps") or []
    return [
        step
        for step in steps
        if isinstance(step, dict) and str(step.get("uses", "")).startswith(HARDEN)
    ]


def reads_input(value: Any) -> bool:
    """Return whether an ``allowed-endpoints`` value reads the caller's input.

    Args:
        value: The harden-runner step's ``allowed-endpoints`` value.

    Returns:
        True for an expression naming ``inputs.allowed-endpoints`` outside
        single-quoted string literals.
    """
    return bool(exception_ratchet.reads_input(value, "allowed-endpoints"))


def scorecard_waiver(
    name: str,
    jobs: dict[str, dict[str, Any]],
    job: dict[str, Any],
    value: Any,
) -> bool:
    """Return whether a step is the scorecard job's accepted ``needs`` allowlist.

    Args:
        name: The workflow file name.
        jobs: All jobs of the workflow.
        job: The job holding the step.
        value: The step's ``allowed-endpoints`` value.

    Returns:
        True in ``reusable-scorecards.yml`` when the value is exactly the
        egress-preset job's output, the job needs that job, that job exports a
        dynamic ``allowed-endpoints`` output, and its own harden-runner reads
        the caller's input.
    """
    needs = job.get("needs") or []
    needs = [needs] if isinstance(needs, str) else needs
    preset = jobs.get(SCORECARD_PRESET_JOB)
    outputs = preset.get("outputs") if isinstance(preset, dict) else None
    exported = outputs.get("allowed-endpoints") if isinstance(outputs, dict) else None
    return (
        name == SCORECARD_FILE
        and str(value).strip() == SCORECARD_ALLOWLIST
        and SCORECARD_PRESET_JOB in needs
        and preset is not None
        and isinstance(exported, str)
        and any(
            SCORECARD_EXPORT.search(code)
            for code in exception_ratchet.expression_code(exported)
        )
        and any(
            reads_input((step.get("with") or {}).get("allowed-endpoints"))
            for step in harden_steps(preset)
        )
    )


def check_workflow(name: str, workflows: Path) -> dict[tuple[str, ...], str]:
    """Return the coverage gaps of one reusable workflow.

    Args:
        name: The workflow file name.
        workflows: The workflows directory.

    Returns:
        ``(file, "-")`` or ``(file, job)`` to the message naming the gap; empty
        for a workflow without a harden-runner step.
    """
    document, jobs = load_workflow(workflows, name)
    hardened = {job_id: harden_steps(job) for job_id, job in jobs.items()}
    if not any(hardened.values()):
        return {}
    found: dict[tuple[str, ...], str] = {}
    declared = workflow_call_inputs(document)
    missing = [key for key in INPUTS if key not in declared]
    if missing:
        names = " and ".join(f"`{key}`" for key in missing)
        found[(name, "-")] = f"{name}: does not declare {names} (rule A)"
    for job_id, steps in hardened.items():
        for step in steps:
            value = (step.get("with") or {}).get("allowed-endpoints")
            if reads_input(value) or scorecard_waiver(
                name,
                jobs,
                jobs[job_id],
                value,
            ):
                continue
            shown = " ".join(str(value).split()) if value else "nothing"
            found[(name, job_id)] = (
                f"{name}: {job_id}: harden-runner allows {shown}, "
                "not inputs.allowed-endpoints (rule B)"
            )
    return found


def violations(workflows: Path) -> dict[tuple[str, ...], str]:
    """Return every coverage gap in a workflows directory.

    Args:
        workflows: Directory holding the ``reusable-*.yml`` files.

    Returns:
        Each gap's exception key with its message.

    Raises:
        ValueError: When a workflow's jobs are not mappings.
    """
    found: dict[tuple[str, ...], str] = {}
    for path in sorted(workflows.glob("reusable-*.yml")):
        found |= check_workflow(path.name, workflows)
    return found


GUARDRAIL = exception_ratchet.Guardrail(__doc__, (EXCEPTIONS, SCRIPT), 2, violations)


def main(argv: list[str] | None = None) -> int:
    """Run the check.

    Args:
        argv: Command-line arguments, defaulting to ``sys.argv[1:]``.

    Returns:
        0 when every hardened reusable takes the caller's allowlist or is
        listed, 1 otherwise.
    """
    return int(exception_ratchet.main(GUARDRAIL, REPO_ROOT, argv))


if __name__ == "__main__":
    sys.exit(main())

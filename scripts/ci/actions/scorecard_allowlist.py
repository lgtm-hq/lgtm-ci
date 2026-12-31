#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# For license details, see the repository root LICENSE file.
"""Print the allowlist the scan job of reusable-scorecards.yml starts from (#2173).

The ``scorecards`` job hardens with an output of the ``egress-preset`` job, and
one step of that job writes the output. This follows that wiring in the parsed
workflow and prints what the very step takes in as ``ALLOWED_ENDPOINTS``, for
validate-harden-runner-action-ref.sh to judge like any other allowlist.

Usage: scorecard_allowlist.py WORKFLOW
"""

import re
import sys
from pathlib import Path
from typing import Any

import yaml

OUTPUT = re.compile(r"\$\{\{ steps\.([a-z-]+)\.outputs\.allowed-endpoints \}\}")
DECISION = "# lgtm-ci-inline:begin scorecard-publication\n"


class WiringError(ValueError):
    """The scan job's allowlist does not come from the publication step."""


def composed_allowlist(workflow: dict[str, Any]) -> str:
    """Return the value the publication step composes the scan job's list from.

    Args:
        workflow: The parsed reusable-scorecards.yml.

    Returns:
        The unevaluated ``ALLOWED_ENDPOINTS`` value of that step's own ``env:``.

    Raises:
        WiringError: When a link between the scan job and that value is missing.
    """
    jobs = workflow["jobs"]
    if jobs["scorecards"].get("needs") != "egress-preset":
        raise WiringError("the scorecards job must need the egress-preset job")
    job = jobs["egress-preset"]
    written = OUTPUT.fullmatch(str(job["outputs"].get("allowed-endpoints")))
    if written is None:
        raise WiringError(
            "egress-preset job must output allowed-endpoints of one step for the"
            " scorecard job",
        )
    steps = [step for step in job["steps"] if step.get("id") == written[1]]
    if len(steps) != 1 or not str(steps[0].get("run")).startswith(DECISION):
        raise WiringError(
            f"step {written[1]} must be the generated scorecard-publication block",
        )
    composed = (steps[0].get("env") or {}).get("ALLOWED_ENDPOINTS")
    if not composed:
        raise WiringError(f"step {written[1]} must set ALLOWED_ENDPOINTS in its env")
    return str(composed)


def main(path: str) -> int:
    """Print the allowlist as an ``allowed-endpoints:`` entry, or the problem.

    Args:
        path: The workflow file.

    Returns:
        0 when the wiring holds, 1 otherwise.
    """
    workflow = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    try:
        print(f"allowed-endpoints: {composed_allowlist(workflow)}")
    except WiringError as error:
        print(f"{Path(path).name}: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))

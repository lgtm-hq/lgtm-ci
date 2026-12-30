# SPDX-License-Identifier: MIT
"""Whether a job is red, and the outputs its workflow reads today (#2123).

``passes`` is the one place that says so. ``results.v1`` has the same answer as its
status, because both are worked out from the same record by ``v1.to_v1``.
"""

from __future__ import annotations

import json
from typing import Any

from .model import Record
from .v1 import to_v1

GOOD = ("passed", "no-tests")  # as in reusable-required-check and the aggregate


def passes(record: Record) -> bool:
    """Tell whether the gate lets this job through."""
    return _v1(record)["status"] in GOOD


def outputs(record: Record) -> dict[str, str]:
    """Return the outputs of today's parse steps, and the gate's ``passed``."""
    value = _v1(record)
    counts = value["counts"]
    found = {
        **{
            f"tests-{name}": str(counts.get(name, 0))
            for name in ("passed", "failed", "skipped", "total", "xfailed", "xpassed")
        },
        "status": value["status"],
        "duration-ms": str(value["duration_ms"]),
        "passed": str(passes(record)).lower(),
    }
    if "coverage" in value:
        found["coverage-percent"] = value["coverage"]["lines"]
    return found


def _v1(record: Record) -> dict[str, Any]:
    """Return results.v1 with every percentage in the digits it is written with."""
    value: dict[str, Any] = json.loads(to_v1(record), parse_float=str)
    if "coverage" in value:
        value["coverage"] = {key: str(one) for key, one in value["coverage"].items()}
    return value

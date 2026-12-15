# SPDX-License-Identifier: MIT
"""Curated YAML queries for workflow and composite action contract tests.

Keep traversal here and review new queries as API changes. Field lookups return
MISSING for absent jobs, steps or keys. Explicit null, false and empty values
retain their YAML types. Conditions fold lines without evaluating expressions.

For #635 preserve step order and duplicates from egress_tooling_checkout_order_ok
in common.bash. Direct hardening precedes repository checkout, then the first
tooling checkout, then any resolve or checkout-and-harden step. Without direct
hardening, repository and tooling checkouts must precede checkout-and-harden
in that order.
"""

from pathlib import Path

import yaml

MISSING = object()
_DEFAULT_PR_TYPES = frozenset({"opened", "synchronize", "reopened"})


def _mapping(value: object) -> dict[object, object]:
    """Return value when it is a YAML mapping, otherwise an empty dict."""
    return value if isinstance(value, dict) else {}


def _condition(value: object) -> object:
    """Join nonblank condition lines, preserving spaces within each line."""
    if not isinstance(value, str):
        return value
    return " ".join(line.strip() for line in value.splitlines() if line.strip())


class Workflow:
    """Read one workflow or composite action from a YAML file."""

    def __init__(self, path: Path) -> None:
        self._document = _mapping(yaml.safe_load(path.read_text(encoding="utf-8")))
        self._jobs = _mapping(self._document.get("jobs"))
        # PyYAML resolves the unquoted YAML 1.1 key 'on' as True.
        triggers = self._document.get("on", self._document.get(True))
        if isinstance(triggers, str):
            triggers = [triggers]
        self._triggers = (
            dict.fromkeys(triggers)
            if isinstance(triggers, list)
            else _mapping(triggers)
        )

    def job_ids(self) -> tuple[str, ...]:
        """Return job IDs in document order, empty for an action."""
        return tuple(str(job_id) for job_id in self._jobs)

    def job_field(self, job: str, field: str) -> object:
        """Return a direct job field, with no path interpretation."""
        return _mapping(self._jobs.get(job)).get(field, MISSING)

    def job_uses(self, job: str) -> object:
        """Return the reusable workflow reference for a calling job."""
        return self.job_field(job, "uses")

    def job_if(self, job: str) -> object:
        """Return a job condition with line breaks folded."""
        return _condition(self.job_field(job, "if"))

    def step_field(self, name: str, field: str, *, job: str | None = None) -> object:
        """Read the first exact step name in a job or, if omitted, a composite."""
        owner = _mapping(
            self._document.get("runs") if job is None else self._jobs.get(job)
        )
        steps = owner.get("steps")
        if not isinstance(steps, list):
            return MISSING
        for step in steps:
            step_map = _mapping(step)
            if step_map.get("name") == name:
                return step_map.get(field, MISSING)
        return MISSING

    def step_if(self, name: str, *, job: str | None = None) -> object:
        """Return a named job or composite step condition with line breaks folded."""
        return _condition(self.step_field(name, "if", job=job))

    def output_expr(self, name: str) -> object:
        """Return the unmodified value of a workflow_call output."""
        call = _mapping(self._triggers.get("workflow_call"))
        outputs = _mapping(call.get("outputs"))
        return _mapping(outputs.get(name)).get("value", MISSING)

    def events(self) -> tuple[str, ...]:
        """Return trigger names for scalar, list and mapping forms of on."""
        return tuple(str(event) for event in self._triggers)

    def pull_request_types(self) -> frozenset[str]:
        """Return effective PR types, empty when pull_request is absent."""
        if "pull_request" not in self._triggers:
            return frozenset()
        config = _mapping(self._triggers["pull_request"])
        types = config.get("types", _DEFAULT_PR_TYPES)
        return (
            frozenset(types)
            if isinstance(types, (list, set, frozenset))
            else frozenset()
        )

    def permissions(self) -> object:
        """Return the workflow-level permissions declaration."""
        return self._document.get("permissions", MISSING)

    def concurrency_field(self, field: str) -> object:
        """Read a field of a workflow's concurrency policy."""
        return _mapping(self._document.get("concurrency")).get(field, MISSING)

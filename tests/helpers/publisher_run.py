# SPDX-License-Identifier: MIT
"""Run ``reusable-publish-test-summary.yml`` as a facade calls it (#1787).

Contract tests use this to exercise the publisher's real wiring instead of its
scripts in isolation: the facade's comment job ``if:`` and ``with:`` are
evaluated with ``gha_expr`` over the facade's own input defaults, and the
publisher's steps then run in workflow order. Each ``run: bash
.lgtm-ci-tooling/scripts/ci/actions/<script>.sh`` step runs that script with
the step's rendered ``env:``; the artifact downloads are simulated from the
artifacts a test says this run uploaded (download-artifact without a run-id
reads this run only), with the layout the pinned v8.0.2 writes (#1959): by
pattern, one directory per artifact only when two or more match, and brace
alternatives expanded as minimatch does. The JUnit sentinel upload adds its
artifact to the run. The rich coverage action runs its script with the
environment its ``action.yml`` maps. Step ``if:`` conditions, outcomes,
outputs and ``job.status`` are tracked as the runner tracks them, so a failed
step stops the steps after it and the comment that is posted is the one the
two publish steps would post.
"""

from __future__ import annotations

import functools
import itertools
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import gha_expr
from workflow_fixtures import workflow_document

PROJECT_ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = PROJECT_ROOT / ".github" / "workflows"
PUBLISHER = "reusable-publish-test-summary.yml"
FIXTURES = PROJECT_ROOT / "tests" / "fixtures"
RUN_ID = "987654321"
SHA = "89abcdef0123456789abcdef0123456789abcdef"
# A same-repository, ready pull request.
PULL_REQUEST: dict[str, Any] = {
    "github.event_name": "pull_request",
    "github.event.pull_request.head.repo.fork": False,
    "github.event.pull_request.head.repo.full_name": "octo-org/octo-repo",
    "github.event.pull_request.draft": False,
    "github.event.pull_request.head.sha": SHA[::-1],
    "github.run_id": RUN_ID,
    "github.run_attempt": "1",
    "github.sha": SHA,
    "github.repository": "octo-org/octo-repo",
    "github.server_url": "https://github.com",
}


class WiringError(AssertionError):
    """Raised when the workflow no longer has the shape this runner drives."""


@functools.cache
def load(name: str) -> dict[Any, Any]:
    """Return the parsed workflow ``name`` (cached; do not mutate)."""
    document: dict[Any, Any] = workflow_document((WORKFLOWS / name).read_text())
    return document


def string(value: Any) -> str:
    """Stringify an evaluated value as the runner does for inputs and env."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return "" if value is None else str(value)


def _typed(spec: Mapping[str, Any], value: Any) -> Any:
    """Coerce ``value`` to a workflow_call input's declared type."""
    kind = spec.get("type", "string")
    if kind == "boolean":
        return value is True or value == "true"
    if kind == "number":
        return float(value)
    return string(value)


def call_inputs(name: str) -> dict[str, Any]:
    """Return workflow ``name``'s workflow_call inputs (PyYAML reads ``on`` as True)."""
    document = load(name)
    events = document.get(True) or document["on"]
    inputs: dict[str, Any] = (events.get("workflow_call") or {}).get("inputs") or {}
    return inputs


def facade_context(name: str, overrides: Mapping[str, Any]) -> dict[str, Any]:
    """Bind ``inputs.*`` from workflow ``name``'s defaults, then ``overrides``.

    ``overrides`` may also carry ``needs.*``, ``matrix.*`` and ``github.*``.
    """
    context: dict[str, Any] = dict(PULL_REQUEST)
    # reusable-test-python.yml's credentialed jobs, the publisher included,
    # run only after its shell-only input validation succeeded (#1982).
    context["needs.validate-inputs.result"] = "success"
    for input_name, spec in call_inputs(name).items():
        if "default" in spec:
            context[f"inputs.{input_name}"] = _typed(spec, spec["default"])
    context.update(overrides)
    return context


def github_environment(workspace: Path, outputs: Path) -> dict[str, str]:
    """Return what the runner sets for a step, with the event in its file."""
    event = outputs.with_suffix(".event.json")
    event.write_text(json.dumps({"pull_request": {"head": {"sha": SHA[::-1]}}}))
    return {
        "GITHUB_WORKSPACE": str(workspace),
        "GITHUB_OUTPUT": str(outputs),
        "GITHUB_EVENT_NAME": "pull_request",
        "GITHUB_EVENT_PATH": str(event),
    } | {
        f"GITHUB_{key.partition('.')[2].upper()}": str(value)
        for key, value in PULL_REQUEST.items()
        if key.startswith("github.") and key.count(".") == 1
    }


def publisher_job(name: str) -> dict[str, Any]:
    """Return the one job of workflow ``name`` that calls the publisher."""
    found = [
        job
        for job in load(name)["jobs"].values()
        if str(job.get("uses", "")).endswith(PUBLISHER)
    ]
    if len(found) != 1:
        raise WiringError(f"{name}: expected one publisher job, found {len(found)}")
    job: dict[str, Any] = found[0]
    return job


def render(template: Any, context: Mapping[str, Any]) -> Any:
    """Evaluate a workflow value; a native YAML scalar is returned as is."""
    if isinstance(template, (bool, int, float)):
        return template
    return gha_expr.render(str(template), dict(context))


def admitted(condition: Any, context: Mapping[str, Any]) -> bool:
    """Evaluate an ``if:`` condition (absent: the implicit ``success()``)."""
    expression = "success()" if condition is None else str(condition)
    return bool(gha_expr.evaluate(expression, dict(context)))


def step(name: str, job_id: str, step_name: str) -> dict[str, Any]:
    """Return the step called ``step_name`` of job ``job_id`` in workflow ``name``."""
    for candidate in load(name)["jobs"][job_id]["steps"]:
        if candidate.get("name") == step_name:
            found: dict[str, Any] = candidate
            return found
    raise WiringError(f"{name}: job {job_id} has no step {step_name!r}")


def publisher_inputs(
    job: Mapping[str, Any],
    context: Mapping[str, Any],
    publisher: str = PUBLISHER,
) -> dict[str, Any]:
    """Bind the publisher's ``inputs.*``: the caller's ``with:`` over the defaults.

    A native YAML boolean in ``with:`` stays a boolean; an expression that
    renders null leaves the default in place, as an unset input does.
    """
    bound: dict[str, Any] = {}
    given = job.get("with") or {}
    for input_name, spec in call_inputs(publisher).items():
        value = spec.get("default")
        if input_name in given:
            rendered = render(given[input_name], context)
            if rendered is not None:
                value = rendered
        bound[f"inputs.{input_name}"] = _typed(spec, value)
    return bound


def expand_braces(pattern: str) -> list[str]:
    """Expand ``{a,b}`` alternatives (nested too) as minimatch does.

    A backslash escapes the next character; escapes of braces and commas are
    dropped after expansion, as brace-expansion drops them.
    """
    depth, start = 0, -1
    commas: list[int] = []
    index = 0
    while index < len(pattern):
        char = pattern[index]
        if char == "\\":
            index += 2
            continue
        if char == "{":
            if depth == 0:
                start, commas = index, []
            depth += 1
        elif char == "}" and depth:
            depth -= 1
            if depth == 0 and commas:
                head, tail = pattern[:start], pattern[index + 1 :]
                bounds = [start, *commas, index]
                return [
                    expanded
                    for left, right in itertools.pairwise(bounds)
                    for expanded in expand_braces(
                        head + pattern[left + 1 : right] + tail
                    )
                ]
        elif char == "," and depth == 1:
            commas.append(index)
        index += 1
    return [re.sub(r"\\([{},])", r"\1", pattern)]


def read_outputs(path: Path) -> dict[str, str]:
    """Parse a GITHUB_OUTPUT file (``key=value`` and ``key<<DELIM`` blocks)."""
    outputs: dict[str, str] = {}
    if not path.is_file():
        return outputs
    lines = iter(path.read_text(encoding="utf-8").splitlines())
    for line in lines:
        if "<<" in line and ("=" not in line or line.index("<<") < line.index("=")):
            key, delimiter = line.split("<<", 1)
            body: list[str] = []
            for inner in lines:
                if inner == delimiter:
                    break
                body.append(inner)
            outputs[key] = "\n".join(body)
        elif "=" in line:
            key, value = line.split("=", 1)
            outputs[key] = value
    return outputs


@dataclass
class Run:
    """What the publisher job did: its steps, its log and its comment."""

    failed: bool = False
    stderr: str = ""
    log: str = ""
    comment: str = ""
    posted_by: str = ""
    ran: list[str] = field(default_factory=list)
    context: dict[str, Any] = field(default_factory=dict)

    def output(self, step_id: str, key: str) -> str:
        """Return step ``step_id``'s output ``key`` (empty when unset)."""
        return string(self.context.get(f"steps.{step_id}.outputs.{key}"))

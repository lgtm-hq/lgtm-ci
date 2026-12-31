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

import fnmatch
import functools
import itertools
import json
import os
import re
import shutil
import subprocess
import sys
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
    "github.event.pull_request.draft": False,
    "github.event.pull_request.head.sha": SHA[::-1],
    "github.run_id": RUN_ID,
    "github.run_attempt": "1",
    "github.sha": SHA,
    "github.repository": "octo-org/octo-repo",
    "github.server_url": "https://github.com",
}
_SCRIPT_STEP = re.compile(
    r"^bash \.lgtm-ci-tooling/(scripts/ci/actions/[A-Za-z0-9_-]+\.sh)$"
)
# Steps that post nothing and need nothing simulated here.
_INERT_SCRIPTS = {"scripts/ci/actions/post-pr-comment.sh"}
RICH_COVERAGE = "Generate rich coverage summary"
COVERAGE_DOWNLOAD = "Download coverage artifact"
RESULTS_DOWNLOAD = "Download results documents"
JUNIT_DOWNLOAD = "Download JUnit reports"
JUNIT_SENTINEL_UPLOAD = "Upload JUnit download sentinel"
# The preview of the new report (#2123) and the variable that turns it on.
RECORDS_DOWNLOAD = "Download test records"
PREVIEW = "Preview the new report"
SHADOW = "vars.LGTM_CI_REPORT_SHADOW"
_BY_PATTERN = (RESULTS_DOWNLOAD, JUNIT_DOWNLOAD, RECORDS_DOWNLOAD)
POST_FILE = "Publish test summary from file"
POST_TABLE = "Publish test summary from coverage table"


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


def job_outputs(
    name: str,
    job_id: str,
    context: Mapping[str, Any],
) -> dict[str, str]:
    """Render job ``job_id``'s ``outputs:`` as ``needs.<job_id>.outputs.*``."""
    outputs = load(name)["jobs"][job_id].get("outputs") or {}
    return {
        f"needs.{job_id}.outputs.{key}": string(render(value, context))
        for key, value in outputs.items()
    }


def step(name: str, job_id: str, step_name: str) -> dict[str, Any]:
    """Return the step called ``step_name`` of job ``job_id`` in workflow ``name``."""
    for candidate in load(name)["jobs"][job_id]["steps"]:
        if candidate.get("name") == step_name:
            found: dict[str, Any] = candidate
            return found
    raise WiringError(f"{name}: job {job_id} has no step {step_name!r}")


def upload_name(
    name: str, job_id: str, step_name: str, context: Mapping[str, Any]
) -> str:
    """Render the artifact name a producer's upload step gives its files."""
    return string(render(step(name, job_id, step_name)["with"]["name"], context))


def publisher_inputs(
    job: Mapping[str, Any], context: Mapping[str, Any]
) -> dict[str, Any]:
    """Bind the publisher's ``inputs.*``: the caller's ``with:`` over the defaults.

    A native YAML boolean in ``with:`` stays a boolean; an expression that
    renders null leaves the default in place, as an unset input does.
    """
    bound: dict[str, Any] = {}
    given = job.get("with") or {}
    for input_name, spec in call_inputs(PUBLISHER).items():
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


@dataclass
class _Job:
    """State shared by the step handlers of one publisher run."""

    root: Path
    artifacts: dict[str, Mapping[str, Path]]
    run: Run
    checkout: Mapping[str, Path]
    workdir: Path = field(init=False)

    def __post_init__(self) -> None:
        self.workdir = self.root / "checkout"
        self.workdir.mkdir(parents=True)
        (self.root / "runner-temp").mkdir()
        # Files the caller's checkout already holds (committed or stale).
        for relative, source in self.checkout.items():
            (self.workdir / relative).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(source, self.workdir / relative)

    def environment(self, env: Mapping[str, Any], outputs: Path) -> dict[str, str]:
        """Render a step's ``env:`` plus what the runner always provides."""
        rendered = {
            key: string(render(value, self.run.context)) for key, value in env.items()
        }
        return rendered | {
            "PATH": os.environ["PATH"],
            "HOME": str(self.root),
            "RUNNER_TEMP": str(self.root / "runner-temp"),
            "GITHUB_WORKSPACE": str(self.workdir),
            "GITHUB_OUTPUT": str(outputs),
        }

    def preview(
        self, entry: Mapping[str, Any], outputs: Path
    ) -> tuple[bool, dict[str, str]]:
        """Run the command that writes the new report into the summary (#2123)."""
        script = PROJECT_ROOT / "scripts/ci/actions/results_report.py"
        process = subprocess.run(
            args=[sys.executable, "-I", str(script), str(entry["run"]).split()[-1]],
            env=self.environment(entry["env"], outputs)
            | github_environment(self.workdir, outputs)
            | {"GITHUB_STEP_SUMMARY": str(self.root / "preview-summary.md")},
            text=True,
            capture_output=True,
            check=False,
        )
        self.run.log += process.stdout + process.stderr
        return process.returncode == 0, read_outputs(outputs)

    def script(self, relative: str, env: dict[str, str]) -> tuple[bool, dict[str, str]]:
        """Run one tooling script; return whether it passed and its outputs."""
        process = subprocess.run(
            args=["bash", str(PROJECT_ROOT / relative)],
            cwd=self.workdir,
            env=env,
            text=True,
            capture_output=True,
            check=False,
        )
        self.run.stderr += process.stderr
        return process.returncode == 0, read_outputs(Path(env["GITHUB_OUTPUT"]))

    def download(self, entry: Mapping[str, Any], by_pattern: bool) -> bool:
        """Simulate download-artifact over this run's uploads."""
        options = entry["with"]
        # A relative path is the checkout, as on the runner.
        target = self.workdir / string(render(options["path"], self.run.context))
        wanted = string(
            render(options["pattern" if by_pattern else "name"], self.run.context)
        )
        alternatives = expand_braces(wanted) if by_pattern else [wanted]
        matched = [
            name
            for name in self.artifacts
            if any(
                (
                    fnmatch.fnmatchcase(name, alternative)
                    if by_pattern
                    else name == alternative
                )
                for alternative in alternatives
            )
        ]
        for name in matched:
            # One directory per artifact only by pattern with two or more
            # matches; otherwise the files land directly in the path.
            base = target / name if len(matched) > 1 else target
            for relative, source in self.artifacts[name].items():
                (base / relative).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy(source, base / relative)
        return bool(matched) or by_pattern

    def upload(self, entry: Mapping[str, Any]) -> None:
        """Simulate upload-artifact of one file: it lands at the artifact root."""
        options = entry["with"]
        source = Path(string(render(options["path"], self.run.context)))
        self.artifacts[string(render(options["name"], self.run.context))] = {
            source.name: source
        }

    def rich_coverage(
        self, entry: Mapping[str, Any], outputs: Path
    ) -> tuple[bool, dict[str, str]]:
        """Run generate-coverage-comment.sh with the env its action.yml maps."""
        given = {
            key: string(render(value, self.run.context))
            for key, value in entry["with"].items()
        }
        env = self.environment({}, outputs) | {
            "COVERAGE_FILE": given.get("coverage-file", ""),
            "FORMAT": given.get("format", "auto"),
            "REPORT_URL": "",
            "THRESHOLD_LINES": given.get("threshold-lines", ""),
            "THRESHOLD_BRANCHES": given.get("threshold-branches", ""),
            "THRESHOLD_FUNCTIONS": given.get("threshold-functions", ""),
            "THRESHOLD_STATEMENTS": given.get("threshold-statements", ""),
            "THRESHOLD": given.get("threshold", ""),
            "ENFORCED_THRESHOLDS": given.get("enforced-thresholds", "false"),
            "SHOW_FILE_COVERAGE": "false",
            "MAX_FILES": "10",
            "TEST_SUITE_NAME": given.get("test-suite-name", ""),
            "SCRIPTS_DIR": str(PROJECT_ROOT / "scripts"),
        }
        passed, raw = self.script(
            "scripts/ci/actions/generate-coverage-comment.sh", env
        )
        mapped = {
            "comment-body": raw.get("body", ""),
            "lines-coverage": raw.get("lines", ""),
        }
        return passed, mapped


def _run_step(
    job: _Job, entry: Mapping[str, Any], index: int
) -> tuple[bool, dict[str, str]]:
    """Run one admitted publisher step; return whether it passed and its outputs."""
    name = str(entry.get("name", ""))
    outputs = job.root / f"step-{index}.out"
    if name == JUNIT_SENTINEL_UPLOAD:
        job.upload(entry)
    elif name == COVERAGE_DOWNLOAD or name in _BY_PATTERN:
        return job.download(entry, by_pattern=name in _BY_PATTERN), {}
    if name in (RICH_COVERAGE, PREVIEW):
        run = job.preview if name == PREVIEW else job.rich_coverage
        return run(entry, outputs)
    if name == POST_FILE:
        prebuilt = string(job.run.context.get("inputs.prebuilt-test-summary-file"))
        job.run.comment = (job.workdir / (prebuilt or "test-summary.md")).read_text(
            encoding="utf-8"
        )
        job.run.posted_by = name
        return True, {}
    if name == POST_TABLE:
        job.run.comment = string(
            job.run.context.get("steps.rich-coverage.outputs.comment-body")
        )
        job.run.posted_by = name
        return True, {}
    match = _SCRIPT_STEP.match(str(entry.get("run", "")).strip())
    if match and match[1] not in _INERT_SCRIPTS:
        return job.script(match[1], job.environment(entry.get("env") or {}, outputs))
    return True, {}


def _driven(entry: Mapping[str, Any]) -> bool:
    """Whether this runner runs or simulates the step."""
    if entry.get("name") in (
        COVERAGE_DOWNLOAD,
        RESULTS_DOWNLOAD,
        JUNIT_DOWNLOAD,
        JUNIT_SENTINEL_UPLOAD,
        RICH_COVERAGE,
        POST_FILE,
        POST_TABLE,
        RECORDS_DOWNLOAD,
        PREVIEW,
    ):
        return True
    match = _SCRIPT_STEP.match(str(entry.get("run", "")).strip())
    if match is None:
        return False
    return match[1] not in _INERT_SCRIPTS


def _publisher_steps() -> list[dict[str, Any]]:
    """Return the publisher job's steps, checking the ones this runner drives."""
    steps: list[dict[str, Any]] = load(PUBLISHER)["jobs"]["publish-test-summary"][
        "steps"
    ]
    names = {str(entry.get("name")) for entry in steps}
    missing = {
        RICH_COVERAGE,
        COVERAGE_DOWNLOAD,
        RESULTS_DOWNLOAD,
        JUNIT_DOWNLOAD,
        JUNIT_SENTINEL_UPLOAD,
        POST_FILE,
        POST_TABLE,
    } - names
    if missing:
        raise WiringError(f"publisher steps renamed or removed: {sorted(missing)}")
    return steps


def run_publisher(
    root: Path,
    facade: str,
    context: Mapping[str, Any],
    artifacts: Mapping[str, Mapping[str, Path]],
    checkout: Mapping[str, Path] | None = None,
) -> Run | None:
    """Run ``facade``'s comment job; None when its ``if:`` does not admit ``context``.

    ``artifacts`` maps each artifact this run uploaded to its files
    (path inside the artifact: source file); ``checkout`` maps files the
    caller's checkout already holds to their source.
    """
    caller = publisher_job(facade)
    if not admitted(caller.get("if"), context):
        return None
    return run_caller(root, caller, context, artifacts, checkout)


def run_direct(
    root: Path,
    given: Mapping[str, Any],
    artifacts: Mapping[str, Mapping[str, Path]],
    checkout: Mapping[str, Path] | None = None,
) -> Run:
    """Run the publisher as a direct caller's job with ``with: given`` would."""
    return run_caller(root, {"with": dict(given)}, PULL_REQUEST, artifacts, checkout)


def run_caller(
    root: Path,
    caller: Mapping[str, Any],
    context: Mapping[str, Any],
    artifacts: Mapping[str, Mapping[str, Path]],
    checkout: Mapping[str, Path] | None = None,
) -> Run:
    """Run the publisher's steps for an admitted caller job ``caller``."""
    run = Run()
    run.context = (
        publisher_inputs(caller, context)
        | dict(PULL_REQUEST)
        | {"job.status": "success", "runner.temp": str(root / "runner-temp")}
        | {"steps.egress.outcome": "success", SHADOW: context.get(SHADOW)}
    )
    job = _Job(root=root, artifacts=dict(artifacts), run=run, checkout=checkout or {})
    for index, entry in enumerate(_publisher_steps()):
        if not _driven(entry):
            # Hardening, checkouts and the PR lookup: nothing here reads them.
            continue
        step_id = entry.get("id")
        if not admitted(entry.get("if"), run.context):
            if step_id:
                run.context[f"steps.{step_id}.outcome"] = "skipped"
            continue
        passed, outputs = _run_step(job, entry, index)
        run.ran.append(str(entry.get("name")))
        if step_id:
            run.context[f"steps.{step_id}.outcome"] = "success" if passed else "failure"
            for key, value in outputs.items():
                run.context[f"steps.{step_id}.outputs.{key}"] = value
        if not passed and not entry.get("continue-on-error"):
            run.failed = True
            run.context["job.status"] = "failure"
    return run


def run_script_step(
    root: Path,
    name: str,
    job_id: str,
    step_name: str,
    context: Mapping[str, Any],
) -> tuple[int, dict[str, str], str]:
    """Run a producer's ``bash .lgtm-ci-tooling/...`` step with its rendered env.

    Returns the exit code, the step's outputs and its log.
    """
    entry = step(name, job_id, step_name)
    match = _SCRIPT_STEP.match(str(entry.get("run", "")).strip())
    if not match:
        raise WiringError(f"{name}: step {step_name!r} is not a tooling script call")
    root.mkdir(parents=True, exist_ok=True)
    outputs = root / f"{job_id}-{len(list(root.glob('*.out')))}.out"
    env = {
        key: string(render(value, context))
        for key, value in (entry.get("env") or {}).items()
    }
    process = subprocess.run(
        args=["bash", str(PROJECT_ROOT / match[1])],
        cwd=root,
        env=env
        | {
            "PATH": os.environ["PATH"],
            "HOME": str(root),
            "GITHUB_OUTPUT": str(outputs),
        },
        text=True,
        capture_output=True,
        check=False,
    )
    # Workflow commands such as ::error go to stdout as often as stderr.
    return process.returncode, read_outputs(outputs), process.stdout + process.stderr


def istanbul_summary(directory: Path, percent: int) -> Path:
    """Write an Istanbul coverage summary at ``percent`` on every metric."""
    covered = {"total": 10, "covered": percent // 10, "skipped": 0, "pct": percent}
    path = directory / f"istanbul-{percent}.json"
    metrics = ("lines", "statements", "functions", "branches")
    path.write_text(
        json.dumps({"total": dict.fromkeys(metrics, covered)}), encoding="utf-8"
    )
    return path


def assert_no_post(run: Run, *errors: str) -> None:
    """The job failed with ``errors`` in its log and posted nothing."""
    if not run.failed or run.posted_by:
        raise WiringError(
            f"expected a failed job and no post, got {run.posted_by!r}:\n{run.stderr}"
        )
    missing = [error for error in errors if error not in run.stderr]
    if missing:
        raise WiringError(f"log lacks {missing!r}:\n{run.stderr}")

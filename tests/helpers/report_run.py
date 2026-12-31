# SPDX-License-Identifier: MIT
"""Run the two report commands as a workflow does, on real result files (#2123)."""

from __future__ import annotations

import json
import shutil
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from importlib import import_module
from pathlib import Path
from typing import Any

import report_build
import report_rules
import report_samples as samples

ACTIONS = report_build.ROOT / "scripts" / "ci" / "actions"
if str(ACTIONS) not in sys.path:
    sys.path.insert(0, str(ACTIONS))
command: Any = import_module("results_report")
codec: Any = import_module("report.codec")

HEAD = "fedcba9876543210fedcba9876543210fedcba98"
RUN = "https://github.com/o/r/actions/runs/42"


@dataclass(frozen=True)
class Route:
    """The files of one tool, as a workflow would name them."""

    form: str
    tests: str
    coverage: str = ""
    measured_by: str = ""


ROUTES = {
    "bats": Route("tap", "results.tap", "cobertura.xml", "kcov"),
    "bun-test": Route("junit", "junit.xml", "coverage/lcov.info"),
    "go": Route("go-json", "go-test.json", "cover.out"),
    "jest": Route("jest-json", "jest-report.json", "coverage/coverage-final.json"),
    "junit-maven": Route("junit", "TEST-*.xml", "jacoco.xml"),
    "nextest": Route("junit", "junit.xml"),
    "node-test": Route("tap", "results.tap", "lcov.info"),
    "playwright": Route("playwright-json", "playwright-report.json"),
    "pytest": Route("pytest-json", "pytest-report.json", "coverage.json"),
    "swift-testing": Route("junit", "junit-swift-testing.xml"),
    "vitest": Route(
        "jest-json", "vitest-report.json", "coverage/coverage-summary.json"
    ),
}


def states(tool: str) -> list[Path]:
    """Return the cases of a tool."""
    folders = sorted((samples.RUNNERS / tool).iterdir())
    return [path for path in folders if path.is_dir() and path.name != "project"]


def truth(case: Path) -> dict[str, Any]:
    """Return what really happened, written by hand."""
    found: dict[str, Any] = json.loads((case / "expected.json").read_text("utf-8"))
    return found


class Workflow:
    """One call of a test workflow in a workspace of its own."""

    def __init__(self, root: Path, **env: str) -> None:
        self.root = root
        event = root / "_github_workflow" / "event.json"  # as the runner has it
        event.parent.mkdir(exist_ok=True)
        event.write_text(json.dumps({"pull_request": {"head": {"sha": HEAD}}}))
        self.env = {
            "GITHUB_WORKSPACE": str(root),
            "GITHUB_RUN_ID": "42",
            "GITHUB_RUN_ATTEMPT": "1",
            "GITHUB_SERVER_URL": "https://github.com",
            "GITHUB_REPOSITORY": "o/r",
            "GITHUB_SHA": report_build.COMMIT,
            "GITHUB_EVENT_NAME": "pull_request",
            "GITHUB_EVENT_PATH": str(event),
            "GITHUB_OUTPUT": str(root / "outputs"),
            "REPORT_CALL": "sample",
            "RESULTS_RUNNER": "run-sample",
            "TOOL": "sample",
            "RESULTS_DIR": "records",
            "COMMENT_OUTPUT": "comment.md",
            "STARTED_AT": "1",
        } | env

    def run(self, name: str, **env: str) -> int:
        """Run a command and return its exit code."""
        (self.root / "outputs").write_text("")
        code: int = command.main([name], self.env | env)
        return code

    def write(self, job: str = "job", **env: str) -> Any:
        """Write the record of one job and return it."""
        path = f"records/{job}/results.v2.json"
        code = self.run("write", RESULTS_V2_OUTPUT=path, **env)
        if code:
            raise AssertionError(f"write ended with {code}")
        raw = (self.root / path).read_bytes()
        if folders := report_rules.folders(raw.decode()):
            raise AssertionError(f"the record holds folders of the runner: {folders}")
        return codec.loads(raw)

    def write_case(self, case: Path, job: str = "job", **env: str) -> Any:
        """Write the record of a real run of a tool."""
        route, folder = ROUTES[case.parent.name], f"files/{job}"
        shutil.copytree(case, self.root / folder)
        measured = bool(route.coverage and (case / route.coverage).is_file())
        given = {
            "TOOL": case.parent.name,
            "TESTS_FORMAT": route.form,
            "TESTS_FILES": f"{folder}/{route.tests}",
            "TESTS_ROOT": "/work",
            "COVERAGE": str(measured).lower(),
            "COVERAGE_FILES": f"{folder}/{route.coverage}" if measured else "",
            "COVERAGE_TOOL": route.measured_by,
            "EXIT_CODE": str(truth(case)["exit_code"]),
        }
        return self.write(job, **(given | env))

    def report(self, **env: str) -> str:
        """Write the report and return its text."""
        code = self.run("report", **env)
        if code:
            raise AssertionError(f"report ended with {code}")
        name = env.get("COMMENT_OUTPUT", "comment.md")
        return (self.root / name).read_text("utf-8")

    def outputs(self) -> dict[str, str]:
        """Return the outputs of the last command."""
        lines = (self.root / "outputs").read_text("utf-8").splitlines()
        return dict(line.split("=", 1) for line in lines)


def matrix(names: Sequence[str]) -> dict[str, str]:
    """Return the variables of a matrix over these names."""
    include = [{"state": name} for name in names]
    return {"MATRIX_KEY": "state", "MATRIX_JSON": json.dumps({"include": include})}

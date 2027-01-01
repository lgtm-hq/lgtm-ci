# SPDX-License-Identifier: MIT
"""Real runs of every test workflow, from the test job to the comment (#2123).

``play`` runs the jobs of one workflow in their order with the files a real run of its
tool left behind. The test tool and the set-up are stand-ins; every step that is about
results is the workflow's own (see ``workflow_run``).
"""

from __future__ import annotations

import json
import shutil
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any, NamedTuple

import report_run
from workflow_run import Done, Scene, Stand

RUNNERS = report_run.samples.RUNNERS
NODE = {"node-version": "v22.21.0"}


class Language(NamedTuple):
    """How one workflow is played."""

    workflow: str
    #: The jobs in their order; the first of two prepares the matrix.
    test: str
    tool: str
    #: Where the tool leaves each file of a case.
    files: Mapping[str, str]
    #: The step that runs the tests, and whether it gives an exit code.
    step: str
    tells_code: bool = True
    collect: str = ""
    matrix: tuple[str, str] = ("", "")
    inputs: Mapping[str, Any] = MappingProxyType({})
    stands: Mapping[str, Stand] = MappingProxyType({})
    #: The first set-up step the record names.
    setup: str = ""
    #: The output with the threshold of this workflow.
    threshold: str = "coverage_threshold"


LANGUAGES = {
    "python": Language(
        "reusable-test-python.yml",
        "test",
        "pytest",
        {"pytest-report.json": "pytest-results.json", "coverage.json": "coverage.json"},
        "Run pytest",
        collect="aggregate",
        matrix=("python-version", "Generate Python matrix"),
        setup="Setup Python",
    ),
    "node": Language(
        "reusable-test-node.yml",
        "test-vitest",
        "vitest",
        {
            "vitest-report.json": "vitest-results.json",
            "coverage/coverage-summary.json": "coverage/coverage-summary.json",
        },
        "Run vitest",
        collect="aggregate-tests",
        matrix=("node-version", "Generate Node.js matrix"),
        inputs={"package_manager": "npm"},
        stands={"Setup Node.js": Stand(outputs=NODE)},
        setup="Install dependencies",
    ),
    "custom": Language(
        "reusable-test-node-custom.yml",
        "test",
        "jest",
        {
            "junit.xml": "reports/junit.xml",
            "coverage/coverage-summary.json": "coverage/coverage-summary.json",
        },
        "Run custom test command",
        tells_code=False,
        collect="aggregate-tests",
        matrix=("node-version", "Generate Node.js matrix"),
        inputs={
            "package_manager": "npm",
            "test_command": "npm test",
            "test_report_path": "reports/junit.xml",
            "test_tool": "jest",
        },
        stands={"Setup Node.js": Stand(outputs=NODE)},
        setup="Install dependencies",
    ),
    "rust": Language(
        "reusable-rust-test.yml",
        "test",
        "nextest",
        {"junit.xml": "target/nextest/ci/junit.xml"},
        "Run Rust tests (nextest)",
        tells_code=False,
        collect="aggregate",
        matrix=("rust-toolchain", "Generate Rust toolchain matrix"),
        stands={"Setup Rust": Stand(outputs={"rustc-version": "1.92.0"})},
        setup="Setup nextest toolchain",
    ),
    "shell": Language(
        "reusable-test-shell.yml",
        "test",
        "bats",
        {"results.tap": "bats-report.tap"},
        "Run BATS tests",
        inputs={"test_path": "tests"},
        setup="Install BATS and helpers",
    ),
    "playwright": Language(
        "reusable-test-e2e-playwright.yml",
        "test",
        "playwright",
        {"playwright-report.json": "playwright-results.json"},
        "Run Playwright",
        inputs={"package_manager": "npm"},
        stands={"Setup Node.js": Stand(outputs=NODE)},
        setup="Install dependencies",
    ),
    "site": Language(
        "reusable-site-quality.yml",
        "site-test",
        "vitest",
        {"vitest-report.json": "vitest-results.json"},
        "Run site tests",
        tells_code=False,
        inputs={
            "package_manager": "npm",
            "vitest_json_path": "vitest-results.json",
            "publish_test_summary": True,
        },
        stands={"Setup Node.js": Stand(outputs=NODE)},
        setup="Install dependencies",
    ),
}
WITH_COVERAGE = ("python", "node", "custom")


@dataclass
class Play:
    """What a run left: its scene, each test job, and the job that collects."""

    scene: Scene
    tests: list[Done]
    collected: Done | None
    published: Done | None

    @property
    def last(self) -> Done:
        """Return the job whose outputs are those of the workflow."""
        return self.collected or self.tests[-1]


def ran(own: Language, case: str) -> Stand:
    """Return the step of the tests as a real run of the tool left it."""
    folder = RUNNERS / own.tool / case
    if not folder.is_dir():  # Playwright's green sample has a retry in it
        folder = folder.with_name("flaky")
    failed = json.loads((folder / "run.json").read_text("utf-8"))["exit_code"] != 0

    def lay(workspace: Path) -> None:
        """Copy the files of the case to where the workflow looks for them."""
        for source, target in own.files.items():
            if (folder / source).is_file():
                (workspace / target).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy(folder / source, workspace / target)

    outputs = {"exit-code": str(int(failed))} if own.tells_code else {}
    if (folder / "coverage.json").is_file() and own.tool == "pytest":
        outputs["coverage-file"] = "coverage.json"
    return Stand("failure" if failed else "success", outputs, lay)


def _shard(case: str) -> Stand:
    """Return the step of a shard: its results, and kcov's file of the green sample."""
    stand = ran(LANGUAGES["shell"], case)

    def lay(workspace: Path) -> None:
        """Copy the results and the coverage of one shard."""
        if stand.does:
            stand.does(workspace)
        (workspace / "coverage-report").mkdir()
        report = RUNNERS / "bats/passed/cobertura.xml"
        shutil.copy(report, workspace / "coverage-report/cov.xml")
        missed = workspace / "coverage-report/not-measured.json"
        missed.write_text('{"not_measured": []}', "utf-8")

    return Stand(stand.outcome, stand.outputs, lay)


def shards(
    root: Path,
    *cases: str,
    stands: Mapping[int, Stand] | None = None,
    lose: Collection[int] = (),
    **inputs: Any,
) -> Play:
    """Run the shell workflow with one shard for each case.

    kcov wrote its file for the green sample; it stands for every shard. ``stands``
    takes the place of a shard's run, and the record of a shard in ``lose`` never
    arrives.
    """
    own = LANGUAGES["shell"]
    inputs |= {"coverage": True, "coverage_shards": float(len(cases)), **own.inputs}
    scene = Scene(root, own.workflow, **inputs)
    scene.job("test")
    numbers = [str(number) for number in range(len(cases))]
    scene.job(
        "shard-setup",
        {
            "Generate coverage shard matrix": Stand(
                outputs={"matrix": json.dumps({"shard": numbers})}
            )
        },
    )
    tests = []
    for number, case in zip(numbers, cases, strict=True):
        step = (stands or {}).get(int(number), _shard(case))
        done = scene.job(
            "test-sharded", {"Run BATS tests with coverage": step}, shard=number
        )
        if done:
            tests.append(done)
    for name in [*scene.store]:
        if "-shard-record-" in name and int(name.rpartition("-")[2]) in lose:
            del scene.store[name]
    collected = scene.job("aggregate")
    return Play(scene, tests, collected, scene.publish())


def browsers(
    root: Path,
    cases: Mapping[tuple[str, str], str],
    suites: Sequence[str] = ("smoke",),
    **inputs: Any,
) -> Play:
    """Run the Playwright matrix: a case for each browser and shard, "" for none."""
    inputs = {"package_manager": "npm", "upload_report": True} | inputs
    scene = Scene(root, "reusable-test-e2e-matrix.yml", **inputs)
    matrix = {
        "suite": list(suites),
        "browser": list(dict.fromkeys(browser for browser, _ in cases)),
        "shard": list(dict.fromkeys(shard for _, shard in cases)),
    }
    scene.job(
        "setup",
        {
            "Generate matrix": Stand(outputs={"matrix": json.dumps(matrix)}),
            "Normalise reporter": Stand(
                outputs={"reporter": "json", "json-results": "true"}
            ),
        },
    )
    own, tests = LANGUAGES["playwright"], []
    every = [(suite, *place) for suite in suites for place in cases]
    for index, place in enumerate(every):
        if not (case := cases[place[1:]]):
            continue
        values = dict(zip(matrix, place, strict=True))
        step = {"Run Playwright": ran(own, case)}
        if done := scene.job("test", step, _index=index, **values):
            tests.append(done)
    if "" in cases.values():
        scene.context["needs.test.result"] = "failure"
    return Play(scene, tests, scene.job("merge"), None)


def _prepare(scene: Scene, own: Language, names: list[str]) -> None:
    """Run the jobs that make the matrix, where a workflow has one."""
    key, maker = own.matrix
    if not key:
        return
    if own is LANGUAGES["python"]:
        scene.job("validate-inputs", {})
        scene.context["needs.validate-inputs.outputs.package-manager"] = "uv"
    matrix = json.dumps({"include": [{key: name} for name in names]})
    given = {"matrix": matrix, "matrix-count": str(len(names))}
    scene.job("prepare", {maker: Stand(outputs=given)})


def play(
    root: Path,
    language: str,
    *cases: str,
    stands: Mapping[str, Stand] | None = None,
    collector: Mapping[str, Stand] | None = None,
    **inputs: Any,
) -> Play:
    """Run a workflow with one test job for each case.

    Args:
        root: A folder for this run.
        language: Which workflow.
        cases: The states of the tool's real runs, one for each version.
        stands: What other steps of the test jobs do.
        collector: What steps of the job that collects a matrix do.
        inputs: Inputs of the caller, with underscores.

    Returns:
        Everything that ran.
    """
    own = LANGUAGES[language]
    scene = Scene(root, own.workflow, **{**own.inputs, **inputs})
    names = [f"3.{number}" for number in range(12, 12 + len(cases))]
    _prepare(scene, own, names)
    tests = []
    for name, case in zip(names, cases, strict=True):
        steps = {**own.stands, own.step: ran(own, case), **(stands or {})}
        values = {own.matrix[0].replace("-", "_"): name} if own.matrix[0] else {}
        done = scene.job(own.test, steps, **values)
        if done:
            tests.append(done)
    return _ended(scene, own, tests, collector)


def _ended(
    scene: Scene,
    own: Language,
    tests: list[Done],
    collector: Mapping[str, Stand] | None,
) -> Play:
    """Run what follows the tests: the jobs that collect, and the one that posts."""
    collected = scene.job(own.collect, collector) if own.collect else None
    if own is LANGUAGES["shell"]:
        for name in ("shard-setup", "test-sharded", "aggregate"):
            scene.job(name)
    return Play(scene, tests, collected, scene.publish())

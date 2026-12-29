# SPDX-License-Identifier: MIT
"""Golden tests: the sanitised comment renderers are unchanged for normal input (#1676).

Each case runs one renderer on ordinary values (suite names, paths, URLs,
tool output) and compares the comment with a fixture under
``tests/fixtures/comment-golden/`` (``.txt``: comment bodies, not docs). The
fixtures were rendered by the renderers as they were before the shared
sanitiser (``HEAD`` before #1676); ``validate.txt`` alone has since dropped
its ``<!-- lgtm-ci:validation -->`` line, which the poster writes (#1680).
A passing case shows the migration kept the default output byte for byte.
The ``coverage-*`` format cases and ``playwright-suites`` were rendered by
the renderers as they were before #1692 tightened the report parsers; the
two LCOV cases have since changed their statements row to ``n/a``,
because LCOV holds no statement data and the row used to repeat the line
percentage (#1776). The coverage.py branch cells now show the branch rate
or ``n/a`` where they used to repeat the overall percentage (#1719).
The ``coverage-enforced-*`` and ``test-summary-*threshold*`` cases are new
with #1775: the thresholds the run's coverage gate enforced (omitted, an
explicit zero, the single line threshold, the Python lane's 80%, all four,
one unmet, one the report cannot measure, malformed evidence and a missing
report). They were read by hand when they were written, and
``test_enforced_golden_states_the_gate_decision`` holds each to the decision
the gate reaches on the same input.
Only the date line (``- **Generated:** YYYY-MM-DD``) is normalised.

The renderers need bash 4 or newer and ``jq`` on ``PATH``, as in CI.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from assertpy import assert_that

PROJECT_ROOT = Path(__file__).resolve().parents[2]
GOLDEN_DIR = PROJECT_ROOT / "tests" / "fixtures" / "comment-golden"
DATE_LINE = re.compile(r"^(- \*\*Generated:\*\*) \d{4}-\d{2}-\d{2}$", re.MULTILINE)
#: The variables a rendering keeps from the caller's environment (#1692).
KEPT_ENV = ("PATH", "HOME", "TMPDIR", "SYSTEMROOT")

BASE_ENV = {
    "GITHUB_REPOSITORY": "o/r",
    "GITHUB_RUN_ID": "42",
    "GITHUB_SERVER_URL": "https://github.com",
    "GITHUB_SHA": "0123456789abcdef0123456789abcdef01234567",
}
REPORT_URL = "https://o.github.io/r/report/"
PLAYWRIGHT_RESULTS = (
    '{"stats":{"expected":1,"unexpected":2,"flaky":0,"skipped":0,"duration":1000},'
    '"suites":[{"file":"a.spec.ts","title":"a","specs":[],"tests":['
    '{"title":"login works","status":"unexpected","projectName":"chromium"},'
    '{"title":"checkout › pays","status":"unexpected"}]}]}'
)
COVERAGE = (
    '{"total":{"lines":{"pct":85.5},"branches":{"pct":75},'
    '"functions":{"pct":90},"statements":{"pct":85}}}'
)
LIGHTHOUSE = (
    '{"categories":{"performance":{"score":0.9},"accessibility":{"score":0.95},'
    '"best-practices":{"score":0.9},"seo":{"score":0.9}}}'
)
FILES = (
    '[{"filename":"src/app_main.py","status":"modified","additions":3,"deletions":1},'
    '{"filename":"tests/test_app.py","status":"added","additions":5,"deletions":0},'
    '{"filename":"docs/guide (draft).md","status":"renamed",'
    '"additions":2,"deletions":2}]'
)
SEMANTIC_ERROR = 'No release type found in pull request title "Add thing".'
SECURITY = (
    '{"results":[{"tool":"osv_scanner","issues_count":1,"success":false,'
    '"issues":[{"message":"GHSA-xxxx-yyyy-zzzz in example-crate",'
    '"file":"Cargo.lock"}]}]}'
)
CLEAN_OSV = '{"tool":"osv_scanner","issues_count":0,"success":true,"issues":[]}'
SECURITY_CLEAN = f'{{"results":[{CLEAN_OSV}]}}'
FIXTURES = PROJECT_ROOT / "tests" / "fixtures"
PLAYWRIGHT_REPORTS = FIXTURES / "playwright" / "reports"
#: A native Playwright 1.63 report without its stats object, so the renderer
#: counts the tests in suites by their status (#1692).
_PLAYWRIGHT_MIXED = json.loads(
    (PLAYWRIGHT_REPORTS / "json-mixed.json").read_text(encoding="utf-8"),
)
PLAYWRIGHT_SUITES = json.dumps(
    {key: value for key, value in _PLAYWRIGHT_MIXED.items() if key != "stats"},
)
#: coverage.py JSON totals with and without a measured branch percentage.
COVERAGE_PY_TOTALS = (
    '"covered_lines":90,"num_statements":100,"percent_covered":86.66666666666667,'
    '"percent_covered_display":"87","missing_lines":10,"excluded_lines":0'
)
COVERAGE_PY_BRANCHES = (
    '{"meta":{"format":3,"version":"7.6.1","branch_coverage":true},"totals":{'
    + COVERAGE_PY_TOTALS
    + ',"num_branches":20,"num_partial_branches":2,"covered_branches":14,'
    '"missing_branches":6,"percent_branches_covered":70.0}}'
)
COVERAGE_PY_LINES = (
    '{"meta":{"format":3,"version":"7.6.1","branch_coverage":false},"totals":{'
    + COVERAGE_PY_TOTALS
    + "}}"
)
#: coverage.py's Cobertura XML without branch measurement.
COBERTURA_LINES = (
    '<?xml version="1.0" ?>\n'
    '<coverage version="7.6.1" timestamp="1700000000000" lines-valid="4" '
    'lines-covered="3" line-rate="0.75" branches-covered="0" branches-valid="0" '
    'branch-rate="0" complexity="0">\n'
    "\t<packages/>\n</coverage>\n"
)


def _fixture(*parts: str) -> str:
    """Return the text of a file under ``tests/fixtures``."""
    return FIXTURES.joinpath(*parts).read_text(encoding="utf-8")


@dataclass(frozen=True)
class Case:
    """One renderer run on normal input.

    Attributes:
        name: Fixture stem under ``tests/fixtures/comment-golden``.
        command: Command relative to the root under test.
        env: Extra environment.
        files: Files to write into the working directory first.
        output: ``stdout``, ``github-output`` (the ``body`` output) or a file
            name in the working directory.
    """

    name: str
    command: tuple[str, ...]
    env: dict[str, str] = field(default_factory=dict)
    files: dict[str, str] = field(default_factory=dict)
    output: str = "stdout"


def _bash(script: str) -> tuple[str, ...]:
    """Return the command that runs an action script with bash."""
    return ("bash", f"scripts/ci/actions/{script}")


@dataclass(frozen=True)
class Enforced:
    """One coverage comment under the thresholds the gate enforced (#1775).

    Attributes:
        name: Suffix of the fixture stem ``coverage-enforced-<name>``.
        file: Report file name in the working directory.
        content: The report; ``None`` leaves the file missing.
        report_format: The ``FORMAT`` the publisher passes.
        thresholds: The single line threshold, then the per-metric lines,
            branches, functions and statements thresholds, as the publisher
            passes them (empty: omitted).
        decision: What the gate decides on the same input: ``passed``,
            ``failed``, ``none`` (no threshold), ``unreadable`` or
            ``missing`` (no report).
    """

    name: str
    file: str
    content: str | None
    report_format: str
    thresholds: tuple[str, str, str, str, str]
    decision: str


#: The environment names of ``Enforced.thresholds``, in order.
ENFORCED_KEYS = (
    "THRESHOLD",
    "THRESHOLD_LINES",
    "THRESHOLD_BRANCHES",
    "THRESHOLD_FUNCTIONS",
    "THRESHOLD_STATEMENTS",
)


#: The coverage comment under enforced thresholds, one case per situation.
ENFORCED = (
    Enforced(
        "omitted", "cov.json", COVERAGE, "istanbul", ("0", "", "", "", ""), "none"
    ),
    Enforced(
        "explicit-zero",
        "cov.json",
        COVERAGE,
        "istanbul",
        ("0", "0", "0", "", ""),
        "passed",
    ),
    Enforced(
        "legacy-lines",
        "cov.json",
        COVERAGE,
        "istanbul",
        ("80", "", "", "", ""),
        "passed",
    ),
    Enforced(
        "python-80",
        "coverage.json",
        COVERAGE_PY_LINES,
        "coverage-py",
        ("80", "", "", "", ""),
        "passed",
    ),
    Enforced(
        "all-four",
        "cov.json",
        COVERAGE,
        "istanbul",
        ("0", "85", "75", "85", "80"),
        "passed",
    ),
    Enforced(
        "unmet",
        "cov.json",
        COVERAGE,
        "istanbul",
        ("0", "85", "80", "85", "85"),
        "failed",
    ),
    Enforced(
        "unavailable",
        "coverage.json",
        COVERAGE_PY_LINES,
        "coverage-py",
        ("80", "", "", "80", ""),
        "failed",
    ),
    Enforced(
        "malformed",
        "cov.json",
        _fixture("coverage", "istanbul-summary-malformed.json"),
        "istanbul",
        ("80", "", "", "", ""),
        "unreadable",
    ),
    Enforced(
        "missing", "cov.json", None, "istanbul", ("80", "", "70", "", ""), "missing"
    ),
)
TEST_COUNTS = {
    "TESTS_PASSED": "5",
    "TESTS_FAILED": "0",
    "TESTS_TOTAL": "5",
    "COVERAGE_ENABLED": "true",
    "COVERAGE_THRESHOLD": "80",
    "JOB_RESULT": "success",
    "TEST_SUITE_NAME": "Unit Tests (py3.12)",
}
CASES = [
    Case(
        "test-summary",
        _bash("generate-test-summary.sh"),
        {**TEST_COUNTS, "COVERAGE_PERCENT": "91.2"},
    ),
    Case(
        "test-summary-incomplete",
        _bash("generate-test-summary.sh"),
        {**TEST_COUNTS, "RESULTS_INCOMPLETE": "shard 3 timed out"},
    ),
    Case(
        "coverage",
        _bash("generate-coverage-comment.sh"),
        {
            "COVERAGE_FILE": "cov.json",
            "REPORT_URL": REPORT_URL,
            "TEST_SUITE_NAME": "Unit Tests (py3.12)",
        },
        {"cov.json": COVERAGE},
        "github-output",
    ),
    *(
        Case(
            name,
            _bash("generate-coverage-comment.sh"),
            {"COVERAGE_FILE": file},
            {file: content},
            "github-output",
        )
        for name, file, content in (
            ("coverage-py-branches", "coverage.json", COVERAGE_PY_BRANCHES),
            ("coverage-py-lines", "coverage.json", COVERAGE_PY_LINES),
            ("coverage-lcov", "lcov.info", _fixture("coverage", "lcov-full.info")),
            (
                "coverage-lcov-lines",
                "lcov.info",
                _fixture("coverage", "lcov-line-only.info"),
            ),
            (
                "coverage-cobertura",
                "coverage.xml",
                _fixture("coverage", "sample_cobertura.xml"),
            ),
            ("coverage-cobertura-lines", "coverage.xml", COBERTURA_LINES),
        )
    ),
    *(
        Case(
            f"coverage-enforced-{enforced.name}",
            _bash("generate-coverage-comment.sh"),
            {
                "COVERAGE_FILE": enforced.file,
                "FORMAT": enforced.report_format,
                "TEST_SUITE_NAME": "Unit Tests",
                "ENFORCED_THRESHOLDS": "true",
                **dict(zip(ENFORCED_KEYS, enforced.thresholds, strict=True)),
            },
            {} if enforced.content is None else {enforced.file: enforced.content},
            "github-output",
        )
        for enforced in ENFORCED
    ),
    Case(
        "test-summary-no-threshold",
        _bash("generate-test-summary.sh"),
        {**TEST_COUNTS, "COVERAGE_THRESHOLD": "0", "COVERAGE_PERCENT": "91.2"},
    ),
    Case(
        "test-summary-per-metric-thresholds",
        _bash("generate-test-summary.sh"),
        {
            **TEST_COUNTS,
            "COVERAGE_THRESHOLD": "80",
            "COVERAGE_THRESHOLD_LINES": "85",
            "COVERAGE_THRESHOLD_BRANCHES": "70",
            "COVERAGE_THRESHOLD_STATEMENTS": "0",
            "COVERAGE_PERCENT": "91.2",
        },
    ),
    Case(
        "playwright",
        _bash("generate-playwright-comment.sh"),
        {"RESULTS_PATH": "pw.json", "REPORT_URL": REPORT_URL},
        {"pw.json": PLAYWRIGHT_RESULTS},
        "github-output",
    ),
    Case(
        "playwright-suites",
        _bash("generate-playwright-comment.sh"),
        {"RESULTS_PATH": "pw.json"},
        {"pw.json": PLAYWRIGHT_SUITES},
        "github-output",
    ),
    Case(
        "lighthouse",
        _bash("generate-lighthouse-comment.sh"),
        {"RESULTS_PATH": "lh.json", "REPORT_URL": REPORT_URL},
        {"lh.json": LIGHTHOUSE},
        "github-output",
    ),
    Case(
        "lintro",
        _bash("generate-lintro-comment.sh"),
        {"LINTRO_OUTPUT": "lint.txt", "LINTRO_EXIT_CODE": "1"},
        {
            "lint.txt": "noise\n📊 EXECUTION SUMMARY\n| Tool | Status |\n"
            "| ruff | ⚠️ 2 |\nTotal Issues: 2\n"
        },
    ),
    Case(
        "file-breakdown",
        _bash("generate-file-breakdown.sh"),
        {
            "STEP": "generate",
            "PR_FILES_JSON": "files.json",
            "FILE_BREAKDOWN_CONFIG": "absent.yml",
        },
        {"files.json": FILES},
    ),
    Case(
        "artifact-report",
        _bash("compose-artifact-report-comment.sh"),
        {
            "REPORT_FILE": "rep.md",
            "TITLE": "Bundle Size",
            "UPSTREAM_RESULT": "success",
            "WORKFLOW_NAME": "size_check",
        },
        {"rep.md": "## Size\n\n| a | b |\n|---|---|\n| 1 | 2 |\n"},
    ),
    Case(
        "artifact-preview",
        _bash("compose-artifact-preview-comment.sh"),
        {
            "ARTIFACT_NAME": "my_build-artifact",
            "ARTIFACT_URL": "https://github.com/o/r/actions/runs/42/artifacts/7",
            "SUMMARY": "Built **3** files",
            "UPSTREAM_RESULT": "failure",
        },
    ),
    Case(
        "semantic-title",
        _bash("format-semantic-pr-title-failure-comment.sh"),
        {
            "SEMANTIC_ERROR": SEMANTIC_ERROR,
            "ALLOWED_TYPES": "feat\nfix\nchore\n",
            "COMMENT_FILE": "sem.md",
        },
        output="sem.md",
    ),
    Case(
        "link-check",
        _bash("wrap-lychee-report.sh"),
        {
            "LYCHEE_REPORT": "ly.md",
            "LYCHEE_OUTCOME": "success",
            "PATHS": "docs,README.md",
            "FILE_EXTENSIONS": "md,mdx",
            "EXCLUDE_PATTERNS": "node_modules,dist",
            "TIMEOUT": "20",
        },
        {
            "ly.md": "# Summary\n\n| Status | Count |\n|---|---|\n"
            "| 🔍 Total | 10 |\n| 🚫 Errors | 0 |\n"
        },
    ),
    Case(
        "validate",
        _bash("run-validate-script.sh"),
        {
            "SCRIPT_PATH": "check.sh",
            "VALIDATION_NAME": "Schema Check",
            "COMMENT_OUTPUT": "val.md",
            "OUTPUT_FILE": "val.txt",
        },
        {"check.sh": '#!/bin/sh\necho "check failed: 2 problems"\nexit 3\n'},
        "val.md",
    ),
    Case(
        "security",
        ("python3", "-I", "scripts/ci/security/format-security-comment.py", "osv.json"),
        files={"osv.json": SECURITY},
    ),
    Case(
        "security-clean",
        ("python3", "-I", "scripts/ci/security/format-security-comment.py", "osv.json"),
        files={"osv.json": SECURITY_CLEAN},
    ),
]


def _from_root(root: Path, part: str) -> str:
    """Resolve a ``scripts/`` path of a command against the root under test."""
    return str(root / part) if part.startswith("scripts/") else part


def _body(github_output: str) -> str:
    """Extract the multiline ``body`` output from a GITHUB_OUTPUT file."""
    match = re.search(
        r"^body<<(\S+)\n(.*?)\n\1$",
        github_output,
        re.MULTILINE | re.DOTALL,
    )
    return match.group(2) + "\n" if match else ""


def render(case: Case, root: Path, work: Path) -> str:
    """Run one case against the renderers under ``root``.

    Args:
        case: The case.
        root: Repository root whose ``scripts/ci`` is under test.
        work: Empty working directory.

    Returns:
        The comment body with the date line normalised.
    """
    for name, content in case.files.items():
        path = work / name
        path.write_text(content, encoding="utf-8")
        path.chmod(0o755)
    outputs = work / "github-output"
    outputs.touch()
    # Only what the renderers need to run; never the runner's GITHUB_*,
    # RUNNER_* or CI variables, its locale or its time zone (#1692).
    env = {key: os.environ[key] for key in KEPT_ENV if key in os.environ}
    env.update({"LC_ALL": "C", "LANG": "C", "TZ": "UTC"})
    env.update(BASE_ENV)
    env.update(case.env)
    env["GITHUB_OUTPUT"] = str(outputs)
    command = [_from_root(root, part) for part in case.command]
    result = subprocess.run(
        command,
        cwd=work,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    if case.output == "stdout":
        body = result.stdout
    elif case.output == "github-output":
        body = _body(outputs.read_text(encoding="utf-8"))
    else:
        body = (work / case.output).read_text(encoding="utf-8")
    return DATE_LINE.sub(r"\1 <date>", body)


@pytest.mark.skipif(shutil.which("jq") is None, reason="the renderers need jq")
@pytest.mark.parametrize("case", CASES, ids=[case.name for case in CASES])
def test_renderer_output_unchanged_for_normal_input(case: Case, tmp_path: Path) -> None:
    """The renderer writes the same comment as before the sanitiser, byte for byte."""
    expected = (GOLDEN_DIR / f"{case.name}.txt").read_text(encoding="utf-8")
    assert_that(render(case, PROJECT_ROOT, tmp_path)).is_equal_to(expected)


@pytest.mark.parametrize(
    ("name", "cell"),
    [("coverage-py-branches", "🟢 70%"), ("coverage-py-lines", "n/a")],
)
def test_python_branch_cell(name: str, cell: str) -> None:
    """The branch row never repeats the overall 87% (#1719)."""
    body = (GOLDEN_DIR / f"{name}.txt").read_text(encoding="utf-8")
    assert_that(body.splitlines()).contains(f"| **Branches** | {cell} | 70% |")


STATEMENTS_ROW = re.compile(
    r"^\| \*\*Statements\*\* \| (?P<cell>.+) \| - \|$", re.MULTILINE
)


@pytest.mark.parametrize("name", ["coverage-lcov", "coverage-lcov-lines"])
def test_lcov_goldens_record_no_statement_percentage(name: str) -> None:
    """LCOV has no statement data: the recorded row is n/a, never a number (#1776)."""
    body = (GOLDEN_DIR / f"{name}.txt").read_text(encoding="utf-8")
    cells = [match.group("cell") for match in STATEMENTS_ROW.finditer(body)]
    assert_that(cells).is_equal_to(["n/a"])


@pytest.mark.parametrize(
    ("name", "cell"),
    [
        ("coverage", "85%"),
        ("coverage-py-branches", "87%"),
        ("coverage-py-lines", "87%"),
        ("coverage-cobertura", "85%"),
        ("coverage-cobertura-lines", "75%"),
    ],
)
def test_other_format_goldens_keep_their_statements_row(name: str, cell: str) -> None:
    """Istanbul, coverage.py and Cobertura comments are unchanged by #1776."""
    body = (GOLDEN_DIR / f"{name}.txt").read_text(encoding="utf-8")
    cells = [match.group("cell") for match in STATEMENTS_ROW.finditer(body)]
    assert_that(cells).is_equal_to([cell])


#: The status line a comment shows for each gate decision.
DECISION_STATUS = {
    "passed": "### 📊 Status: ✅ PASSED",
    "none": "### 📊 Status: ℹ️ RECORDED",
    "unreadable": "### 📊 Status: ⚠️ UNREADABLE",
    "missing": "### 📊 Status: ⚠️ MISSING",
}


def _gate(enforced: Enforced, work: Path) -> subprocess.CompletedProcess[str]:
    """Run the coverage gate on an enforced case's report and thresholds."""
    if enforced.content is not None:
        (work / enforced.file).write_text(enforced.content, encoding="utf-8")
    outputs = work / "gate-output"
    outputs.touch()
    env = {key: os.environ[key] for key in KEPT_ENV if key in os.environ}
    # The line percentage a workflow's parse step hands the gate: all the
    # gate reads when only the single line threshold is set.
    percent = subprocess.run(
        [
            "bash",
            "-c",
            'source "$1" && extract_coverage_percent "$2" "$3"',
            "percent",
            str(PROJECT_ROOT / "scripts/ci/lib/testing/coverage/extract.sh"),
            enforced.file,
            enforced.report_format,
        ],
        cwd=work,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    ).stdout.strip()
    env.update(dict(zip(ENFORCED_KEYS, enforced.thresholds, strict=True)))
    env.update(
        {
            "COVERAGE": percent,
            "COVERAGE_FILE": enforced.file,
            "COVERAGE_FORMAT": enforced.report_format,
            "GITHUB_OUTPUT": str(outputs),
        },
    )
    return subprocess.run(
        ["bash", str(PROJECT_ROOT / "scripts/ci/actions/check-coverage-threshold.sh")],
        cwd=work,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.skipif(shutil.which("jq") is None, reason="the renderers need jq")
@pytest.mark.parametrize("enforced", ENFORCED, ids=[e.name for e in ENFORCED])
def test_enforced_golden_states_the_gate_decision(
    enforced: Enforced, tmp_path: Path
) -> None:
    """The recorded comment shows the gate's decision on the same input (#1775)."""
    body = (GOLDEN_DIR / f"coverage-enforced-{enforced.name}.txt").read_text(
        encoding="utf-8",
    )
    gate = _gate(enforced, tmp_path)
    outputs = (tmp_path / "gate-output").read_text(encoding="utf-8")
    if enforced.decision in ("passed", "none"):
        assert_that(gate.returncode).is_equal_to(0)
        assert_that(outputs).contains("passed=true")
        assert_that(body).contains(DECISION_STATUS[enforced.decision])
    else:
        # A line percentage the gate refuses outright writes no outputs.
        assert_that(gate.returncode).is_equal_to(1)
        assert_that(outputs).does_not_contain("passed=true")
        assert_that(body).does_not_contain("✅ PASSED").does_not_contain("Target met")
    if enforced.decision in DECISION_STATUS:
        assert_that(body).contains(DECISION_STATUS[enforced.decision])


@pytest.mark.parametrize("enforced", ENFORCED, ids=[e.name for e in ENFORCED])
def test_enforced_golden_never_shows_a_threshold_nobody_set(enforced: Enforced) -> None:
    """A metric is shown with a threshold of 0% only when the caller set 0 (#1775)."""
    body = (GOLDEN_DIR / f"coverage-enforced-{enforced.name}.txt").read_text(
        encoding="utf-8",
    )
    legacy, *per_metric = enforced.thresholds
    lines = per_metric[0] or (legacy if legacy != "0" else "")
    expected = [lines, *per_metric[1:]]
    rows = re.findall(r"^\| \*\*\w+\*\* \| .+ \| (.+) \|$", body, re.MULTILINE)
    assert_that(rows).is_equal_to([f"{value}%" if value else "-" for value in expected])


def test_every_golden_fixture_has_a_case() -> None:
    """No fixture is left without the case that checks it."""
    names = sorted(path.stem for path in GOLDEN_DIR.glob("*"))
    assert_that(names).is_equal_to(sorted(case.name for case in CASES))

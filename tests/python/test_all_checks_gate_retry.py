"""API regressions for same-run retry and dynamic job obligations.

Captured runner headers reproduce spotify-curator run 39800719692. Synthetic
API records and receipts exercise rejected evidence and alternate job graphs.
"""

import base64
import json
import os
import subprocess
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any
from urllib.parse import urlsplit

import pytest
from assertpy import assert_that

ROOT = Path(__file__).resolve().parents[2]
CAPTURED = Path(__file__).resolve().parent / "fixtures" / "gate_retry"
REPO = "lgtm-hq/example"
REPO_URL = f"https://github.com/{REPO}"
CHECK_URL = f"https://api.github.com/repos/{REPO}/check-runs"
SHA = "0123456789abcdef0123456789abcdef01234567"
WORKFLOW_SHA = "9ea778eb4e6b876d60b7b3d7d0d0aee5182717bb"
WORKFLOW = "lgtm-hq/lgtm-ci/.github/workflows/reusable-codeql.yml"
PREFIX = "codeql / "
ANALYSIS = PREFIX + "🔬 CodeQL Analysis"
SETUP = PREFIX + "Setup CodeQL matrix"
PLACEHOLDER = PREFIX + "inputs.job-name"


def job(job_id: int, name: str, attempt: int, conclusion: str) -> dict[str, Any]:
    """Build a synthetic, API-shaped job with exact check binding."""
    executed = name != PLACEHOLDER and conclusion != "skipped"
    return {
        "id": job_id,
        "run_id": 1,
        "run_attempt": attempt,
        "head_sha": SHA,
        "name": name,
        "status": "completed",
        "conclusion": conclusion,
        "check_run_url": f"https://api.github.com/repos/{REPO}/check-runs/{job_id}",
        "runner_id": job_id if executed else None,
        "steps": [{"name": "Set up job", "conclusion": "success"}] if executed else [],
    }


def receipt(name: str, languages: str = "actions") -> str:
    """Model the runner-generated pre-step reusable-workflow header."""
    lines = [
        "Current runner version: '2.338.0'",
        f"Uses: {WORKFLOW}@{WORKFLOW_SHA}",
        "##[group] Inputs",
        f"  languages: {languages}",
        "  build-mode: none",
        "  language-build-modes: ",
        f"  tooling-ref: {WORKFLOW_SHA}",
        "  job-name: 🔬 CodeQL Analysis",
        "##[endgroup]",
        f"Complete job name: {name}",
        "##[group]Run an action",
    ]
    return "\n".join(f"2026-10-22T15:25:05.0000000Z {line}" for line in lines)


@pytest.fixture(name="responses")
def retry_responses() -> dict[str, Any]:
    """Provide a complete same-run cancellation/retry, with immutable source."""
    jobs = [
        job(11, SETUP, 1, "cancelled"),
        job(12, PLACEHOLDER, 1, "cancelled"),
        job(21, SETUP, 2, "success"),
        job(22, ANALYSIS, 2, "success"),
    ]
    run = {
        "id": 1,
        "name": "CodeQL",
        "path": ".github/workflows/codeql.yml",
        "run_attempt": 2,
        "head_sha": SHA,
        "check_suite_id": 50,
        "status": "completed",
        "conclusion": "success",
        "referenced_workflows": [
            {"path": f"{WORKFLOW}@{WORKFLOW_SHA}", "sha": WORKFLOW_SHA},
        ],
    }
    return {
        "run": run,
        "jobs": jobs,
        "logs": {str(j["id"]): receipt(j["name"]) for j in jobs},
        "overrides": {},
    }


def gate(tmp_path: Path, responses: dict[str, Any]) -> subprocess.CompletedProcess[str]:
    """Run the real Bash/jq gate with strict, raw, paginated gh responses."""
    jobs = responses["jobs"]
    checks = [
        {
            "id": j.get("check_id", j["id"]),
            "name": j["name"],
            "status": j["status"],
            "conclusion": j["conclusion"],
            "head_sha": SHA,
            "app": {"slug": "github-actions"},
            "check_suite": {"id": j.get("suite", 50)},
            "html_url": j.get(
                "html_url",
                f"{REPO_URL}/actions/runs/{j['run_id']}/job/{j['id']}",
            ),
        }
        for j in responses.get("checks", jobs)
    ]
    urls: dict[str, Any] = {
        f"repos/{REPO}/actions/runs?head_sha={SHA}&per_page=100": {
            "workflow_runs": responses.get("runs", [responses["run"]]),
        },
        f"repos/{REPO}/commits/{SHA}/check-runs?filter=all&per_page=100": {
            "check_runs": checks,
        },
        f"repos/{REPO}/commits/{SHA}/status?per_page=100": {"statuses": []},
        f"repos/{REPO}/actions/runs/1/jobs?filter=all&per_page=100": {
            "total_count": len(jobs),
            "jobs": jobs,
        },
    }
    for job_id, log in responses["logs"].items():
        urls[f"repos/{REPO}/actions/jobs/{job_id}/logs"] = log
    for source in (
        ".github/workflows/reusable-codeql.yml",
        "scripts/ci/actions/generate-codeql-matrix.sh",
    ):
        urls[f"repos/lgtm-hq/lgtm-ci/contents/{source}?ref={WORKFLOW_SHA}"] = {
            "encoding": "base64",
            "content": base64.b64encode(
                (CAPTURED / f"{Path(source).name}.txt").read_bytes(),
            ).decode(),
        }
    urls.update(responses["overrides"])
    fixture_path = tmp_path / "responses.json"
    fixture_path.write_text(json.dumps(urls))
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    mock = bin_dir / "gh"
    # This stand-in only reads fixture JSON and calls jq. Avoid loading site
    # packages on every fake API call. The gate runs in its usual environment.
    mock.write_text(
        "#!/usr/bin/env -S python3 -S\n"
        "import json, os, subprocess, sys\n"
        "args = sys.argv[1:]\n"
        "if args == ['api', '--help']:\n"
        " print('--allow-escape-sequences'); sys.exit(0)\n"
        "url = next((a for a in args if a.startswith('repos/')), '')\n"
        "with open(os.environ['GH_CALLS'], 'a') as f: f.write(url + '\\n')\n"
        "with open(os.environ['GATE_RESPONSES']) as f: responses = json.load(f)\n"
        "if url not in responses: sys.exit('unexpected API: ' + url)\n"
        "value = responses[url]\n"
        "if isinstance(value, dict) and 'error' in value: sys.exit(value['error'])\n"
        "pages = value if isinstance(value, list) else [value]\n"
        "for page in pages:\n"
        " if isinstance(page, str): print(page); continue\n"
        " query = args[args.index('--jq') + 1] if '--jq' in args else '.'\n"
        " r = subprocess.run(['jq', '-c', query], input=json.dumps(page), "
        "text=True, check=True)\n"
    )
    mock.chmod(0o755)
    (bin_dir / "sleep").write_text("#!/bin/sh\nexit 0\n")
    (bin_dir / "sleep").chmod(0o755)
    env = os.environ | {
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
        "HEAD_SHA": SHA,
        "GITHUB_REPOSITORY": REPO,
        "SELF_RUN_ID": "900",
        "SELF_WORKFLOW_REF": f"{REPO}/.github/workflows/gate.yml@refs/heads/main",
        "GATE_RESPONSES": str(fixture_path),
        "GH_CALLS": str(tmp_path / "gh-calls"),
        "POLL_INTERVAL": "1",
        "SETTLE_SECONDS": "0",
        "TIMEOUT_SECONDS": "20",
        "MAX_API_ERRORS": "1",
        "GITHUB_OUTPUT": str(tmp_path / "output"),
        "GITHUB_STEP_SUMMARY": str(tmp_path / "summary"),
    }
    for key in (
        "IGNORE_PATTERN",
        "ALLOW_EMPTY",
        "FAIL_ON_DRAFT",
        "PR_DRAFT",
        "GITHUB_API_URL",
        "GITHUB_SERVER_URL",
    ):
        env.pop(key, None)
    env.update(responses.get("env", {}))
    return subprocess.run(
        ["bash", str(ROOT / "scripts/ci/actions/all-checks-gate.sh")],
        env=env,
        text=True,
        capture_output=True,
        timeout=30,
        check=False,
    )


def test_retry_recovers_placeholder(tmp_path: Path, responses: dict[str, Any]) -> None:
    """A runnerless attempt-1 placeholder yields to the actual attempt-2 analysis."""
    result = gate(tmp_path=tmp_path, responses=responses)
    assert_that(result.returncode).described_as(result.stdout + result.stderr).is_zero()
    assert_that(result.stdout).contains("All 2 other check(s) passed")
    assert_that((tmp_path / "output").read_text()).contains("status=passed")
    assert_that((tmp_path / "summary").read_text()).does_not_contain(PLACEHOLDER)


@pytest.mark.parametrize(
    ("api_url", "server_url"),
    [
        ("https://api.github.com", "https://github.com"),
        ("https://ghe.example.com/api/v3", "https://ghe.example.com"),
        ("https://ghe.example.com/api/v3/", "https://ghe.example.com/"),
    ],
    ids=["github", "ghes", "ghes-trailing-slash"],
)
@pytest.mark.parametrize(
    "scenario",
    ["valid", "foreign-check-host", "foreign-html-host", "unbound-check"],
)
def test_retry_respects_configured_server_urls(
    tmp_path: Path,
    responses: dict[str, Any],
    api_url: str,
    server_url: str,
    scenario: str,
) -> None:
    """Accept configured origins while rejecting foreign or unbound checks."""
    responses["env"] = {"GITHUB_API_URL": api_url, "GITHUB_SERVER_URL": server_url}
    jobs = responses["jobs"]
    if scenario == "unbound-check":
        responses["checks"] = jobs + [job(23, "Missing API job", 2, "success")]
    check_url = f"{api_url.rstrip('/')}/repos/{REPO}/check-runs/"
    job_url = f"{server_url.rstrip('/')}/{REPO}/actions/runs/1/job/"
    for record in responses.get("checks", jobs):
        record["check_run_url"] = f"{check_url}{record['id']}"
        record["html_url"] = f"{job_url}{record['id']}"
    if scenario.startswith("foreign-"):
        field = "check_run_url" if scenario == "foreign-check-host" else "html_url"
        url = jobs[-1][field]
        jobs[-1][field] = url.replace(urlsplit(url).netloc, "other.example.com")
    result = gate(tmp_path=tmp_path, responses=responses)
    if scenario == "valid":
        assert_that(result.returncode).described_as(str(result)).is_zero()
        assert_that(result.stdout).contains("All 2 other check(s) passed")
    else:
        assert_that(result.returncode).is_not_zero()
        assert_that(result.stdout).contains("consecutive API polls failed")


@pytest.mark.parametrize(
    ("job_id", "name"),
    [
        (119900303171, SETUP),
        (119914396811, SETUP),
        (119914588071, ANALYSIS),
    ],
    ids=["cancelled-setup", "retry-setup", "retry-analysis"],
)
def test_header_parses_captured_runner_bytes(
    tmp_path: Path,
    load_script: Callable[[str], ModuleType],
    job_id: int,
    name: str,
) -> None:
    """Parse real BOMs, timestamps, runner preamble and blank continuations."""
    reducer = load_script("scripts/ci/actions/reconcile_check_retries.py")
    (tmp_path / f"receipt-{job_id}.txt").write_bytes(
        (CAPTURED / f"{job_id}-header.txt").read_bytes(),
    )
    parsed = reducer.header(job={"id": job_id, "name": name}, work=tmp_path)
    assert_that(parsed).is_not_none()
    uses, inputs = parsed
    assert_that(uses).is_equal_to(f"{WORKFLOW}@{WORKFLOW_SHA}")
    assert_that(inputs).is_equal_to(
        {
            "languages": "actions",
            "build-mode": "none",
            "language-build-modes": "",
            "config-file": "",
            "category": "/language:all",
            "tooling-ref": WORKFLOW_SHA,
            "egress-policy": "block",
            "allowed-endpoints": (
                "github.com:443 api.github.com:443 codeload.github.com:443 "
                "objects.githubusercontent.com:443 raw.githubusercontent.com:443 "
                "uploads.github.com:443 pipelines.actions.githubusercontent.com:443 "
                "release-assets.githubusercontent.com:443"
            ),
            "allowed-endpoints-mode": "replace",
            "egress-preset": "github-tooling",
            "job-name": "🔬 CodeQL Analysis",
            "timeout-minutes": "60",
        },
    )


def test_captured_retry_retires_placeholder(
    tmp_path: Path,
    responses: dict[str, Any],
) -> None:
    """Real incident receipts prove recovery through the complete Bash/jq gate."""
    responses["logs"] = {
        str(job_id): (CAPTURED / f"{captured_id}-header.txt").read_text()
        for job_id, captured_id in (
            (11, 119900303171),
            (21, 119914396811),
            (22, 119914588071),
        )
    }
    # The runnerless placeholder has no log; its cancelled setup supplies proof.
    responses["logs"]["12"] = {"error": "HTTP 404"}
    result = gate(tmp_path=tmp_path, responses=responses)
    assert_that(result.returncode).described_as(result.stdout + result.stderr).is_zero()
    assert_that(result.stdout).contains("All 2 other check(s) passed")
    assert_that((tmp_path / "output").read_text()).contains("status=passed")
    assert_that((tmp_path / "summary").read_text()).does_not_contain(PLACEHOLDER)
    calls = (tmp_path / "gh-calls").read_text()
    for job_id in (11, 21, 22):
        assert_that(calls).contains(f"repos/{REPO}/actions/jobs/{job_id}/logs")
    assert_that(calls).does_not_contain(f"repos/{REPO}/actions/jobs/12/logs")


@pytest.mark.parametrize("conclusion", ["cancelled", "failure", "skipped", "neutral"])
def test_unsuccessful_replacement_retains_cancellation(
    tmp_path: Path,
    responses: dict[str, Any],
    conclusion: str,
) -> None:
    """Only actual success can recover unresolved cancelled work."""
    responses["jobs"][-1]["conclusion"] = conclusion
    result = gate(tmp_path=tmp_path, responses=responses)
    assert_that(result.returncode).is_not_zero()
    assert_that(result.stdout).contains(f"check {PLACEHOLDER}: cancelled")


def test_setup_is_insufficient(tmp_path: Path, responses: dict[str, Any]) -> None:
    """A complete but insufficient job list cannot stand in for required analysis."""
    responses["jobs"].pop()
    result = gate(tmp_path=tmp_path, responses=responses)
    assert_that(result.returncode).is_not_zero()
    assert_that(result.stdout).contains(f"check {PLACEHOLDER}: cancelled")


@pytest.mark.parametrize(
    "case",
    [
        "unrelated-sibling",
        "different-run",
        "latest-placeholder",
        "executed-cancellation",
        "real-cancellation",
        "multi-language",
        "auto-detect",
        "different-inputs",
        "missing-old-receipt",
        "missing-current-receipt",
        "spoofed-step-receipt",
        "multiline-input",
        "different-source",
        "different-tooling",
        "missing-reference",
        "retained-failure",
        "partial-matrix",
    ],
)
def test_unproven_replacements_fail_closed(
    tmp_path: Path,
    responses: dict[str, Any],
    case: str,
) -> None:
    """Require source identity, both receipts and complete single-leg execution."""
    if case == "unrelated-sibling":
        responses["jobs"][-1]["name"] = PREFIX + "Security report"
    elif case == "different-run":
        responses["jobs"][-1]["run_id"] = 2
    elif case == "latest-placeholder":
        responses["jobs"][1]["run_attempt"] = 2
    elif case == "executed-cancellation":
        responses["jobs"][1]["runner_id"] = 123
    elif case == "real-cancellation":
        responses["jobs"][1]["name"] = PREFIX + "Other required work"
    elif case in ("multi-language", "auto-detect", "partial-matrix"):
        languages = "" if case == "auto-detect" else "python,javascript"
        responses["logs"] = {
            key: receipt(j["name"], languages=languages)
            for key, j in zip(responses["logs"], responses["jobs"], strict=True)
        }
        if case == "partial-matrix":
            responses["jobs"].append(job(23, ANALYSIS, 2, "cancelled"))
    elif case == "retained-failure":
        responses["jobs"].append(job(31, "Another required job", 2, "failure"))
    else:
        invalidate_receipt(responses=responses, case=case)
    result = gate(tmp_path=tmp_path, responses=responses)
    assert_that(result.returncode).is_not_zero()
    assert_that((tmp_path / "output").read_text()).contains("status=failed")


def invalidate_receipt(responses: dict[str, Any], case: str) -> None:
    """Alter the runner/source proof independently from observed job membership."""
    if case == "different-inputs":
        responses["logs"]["11"] = receipt(SETUP, languages="python")
    elif case in ("missing-old-receipt", "missing-current-receipt"):
        key = "11" if case == "missing-old-receipt" else "22"
        responses["logs"][key] = ""
    elif case == "spoofed-step-receipt":
        step = "2026-10-22T15:25:05.0000000Z ##[group]Run echo\n"
        responses["logs"]["11"] = step + receipt(SETUP)
    elif case == "multiline-input":
        responses["logs"]["11"] = receipt(SETUP, languages="actions\n,javascript")
    elif case == "different-source":
        endpoint = (
            "repos/lgtm-hq/lgtm-ci/contents/.github/workflows/"
            f"reusable-codeql.yml?ref={WORKFLOW_SHA}"
        )
        responses["overrides"][endpoint] = {"encoding": "base64", "content": "e30="}
    elif case == "different-tooling":
        responses["logs"]["11"] = receipt(SETUP).replace(
            f"tooling-ref: {WORKFLOW_SHA}",
            "tooling-ref: main",
        )
    elif case == "missing-reference":
        responses["run"]["referenced_workflows"] = []
    else:
        raise ValueError(f"Unknown receipt scenario: {case}")


@pytest.mark.parametrize(
    "case",
    [
        "truncated",
        "duplicate",
        "inconsistent-total",
        "api-failure",
        "log-api-failure",
        "source-api-failure",
        "wrong-head",
        "missing-check",
        "wrong-check-binding",
        "job-check-absent-from-jobs",
    ],
)
def test_incomplete_api_evidence_fails_the_poll(
    tmp_path: Path,
    responses: dict[str, Any],
    case: str,
) -> None:
    """Transport, pagination and check binding errors cannot produce a verdict."""
    endpoint = f"repos/{REPO}/actions/runs/1/jobs?filter=all&per_page=100"
    jobs = responses["jobs"]
    if case == "truncated":
        responses["overrides"][endpoint] = {"total_count": 4, "jobs": jobs[:3]}
    elif case == "duplicate":
        responses["overrides"][endpoint] = {
            "total_count": 4,
            "jobs": jobs[:3] + jobs[:1],
        }
    elif case == "inconsistent-total":
        responses["overrides"][endpoint] = [
            {"total_count": 4, "jobs": jobs[:2]},
            {"total_count": 3, "jobs": jobs[2:]},
        ]
    elif case == "api-failure":
        responses["overrides"][endpoint] = {"error": "HTTP 500"}
    elif case == "log-api-failure":
        log_url = f"repos/{REPO}/actions/jobs/11/logs"
        responses["overrides"][log_url] = {"error": "HTTP 500"}
    elif case == "source-api-failure":
        responses["overrides"][
            "repos/lgtm-hq/lgtm-ci/contents/.github/workflows/"
            f"reusable-codeql.yml?ref={WORKFLOW_SHA}"
        ] = {"error": "HTTP 500"}
    elif case == "wrong-head":
        jobs[-1]["head_sha"] = "f" * 40
    elif case == "missing-check":
        responses["checks"] = jobs[:3]
    elif case == "wrong-check-binding":
        jobs[-1]["check_run_url"] = f"https://api.github.com/repos/{REPO}/check-runs/21"
    elif case == "job-check-absent-from-jobs":
        responses["checks"] = jobs + [job(23, "Missing API job", 2, "success")]
    result = gate(tmp_path=tmp_path, responses=responses)
    assert_that(result.returncode).is_not_zero()
    assert_that(result.stdout).contains("consecutive API polls failed")


def test_paginated_retry_passes(tmp_path: Path, responses: dict[str, Any]) -> None:
    """Reconciliation consumes every page rather than silently accepting a prefix."""
    jobs = responses["jobs"]
    jobs_url = f"repos/{REPO}/actions/runs/1/jobs?filter=all&per_page=100"
    responses["overrides"][jobs_url] = [
        {"total_count": 4, "jobs": jobs[:2]},
        {"total_count": 4, "jobs": jobs[2:]},
    ]
    result = gate(tmp_path=tmp_path, responses=responses)
    assert_that(result.returncode).described_as(result.stdout + result.stderr).is_zero()
    assert_that((tmp_path / "gh-calls").read_text()).contains(jobs_url)


def test_shared_name_current_matrix_failure_survives(
    tmp_path: Path,
    responses: dict[str, Any],
) -> None:
    """A newer successful matrix ID cannot hide a failed leg in the same attempt."""
    responses["jobs"] = [
        job(21, "Matrix", 2, "failure"),
        job(22, "Matrix", 2, "success"),
    ]
    result = gate(tmp_path=tmp_path, responses=responses)
    assert_that(result.returncode).is_not_zero()
    assert_that(result.stdout).contains("check Matrix: failure")
    assert_that(result.stdout).contains("check Matrix: success")


def test_retry_rate_limit_uses_outer_backoff(
    tmp_path: Path,
    responses: dict[str, Any],
) -> None:
    """New evidence requests share the gate's existing rate-limit policy."""
    endpoint = f"repos/{REPO}/actions/runs/1/jobs?filter=all&per_page=100"
    responses["overrides"][endpoint] = {"error": "secondary rate limit (HTTP 429)"}
    responses["env"] = {"TIMEOUT_SECONDS": "0"}
    result = gate(tmp_path=tmp_path, responses=responses)
    assert_that(result.returncode).is_not_zero()
    assert_that(result.stdout).contains("API rate limit hit; waiting 60s")
    assert_that(result.stdout).does_not_contain("API poll failed")


def test_matrix_success_keeps_all_ids(
    tmp_path: Path,
    responses: dict[str, Any],
) -> None:
    """Every observed successful matrix leg counts, even with shared names."""
    responses["jobs"] = [
        job(21, "Matrix", 2, "success"),
        job(22, "Matrix", 2, "success"),
    ]
    result = gate(tmp_path=tmp_path, responses=responses)
    assert_that(result.returncode).is_zero()
    assert_that(result.stdout).contains("All 2 other check(s) passed")


def test_success_in_another_run_is_insufficient(
    tmp_path: Path,
    responses: dict[str, Any],
) -> None:
    """Successful work in a different run cannot retire a renamed cancellation."""
    other = job(32, ANALYSIS, 1, "success")
    other.update(run_id=2, suite=60)
    responses["checks"] = responses["jobs"][:-1] + [other]
    responses["jobs"].pop()
    responses["runs"] = [
        responses["run"],
        responses["run"] | {"id": 2, "run_attempt": 1, "check_suite_id": 60},
    ]
    result = gate(tmp_path=tmp_path, responses=responses)
    assert_that(result.returncode).is_not_zero()
    assert_that(result.stdout).contains(f"check {PLACEHOLDER}: cancelled")


def test_distinct_job_and_check_ids(
    tmp_path: Path,
    responses: dict[str, Any],
) -> None:
    """Bind via check_run_url, without equating Actions job and check-run IDs."""
    for item in responses["jobs"]:
        item["check_id"] = item["id"] + 1000
        item["check_run_url"] = f"{CHECK_URL}/{item['check_id']}"
    result = gate(tmp_path=tmp_path, responses=responses)
    assert_that(result.returncode).described_as(result.stdout + result.stderr).is_zero()
    assert_that(result.stdout).contains("All 2 other check(s) passed")


@pytest.mark.parametrize("conclusion", ["success", "failure"])
def test_separate_suite_check_keeps_its_verdict(
    tmp_path: Path,
    responses: dict[str, Any],
    conclusion: str,
) -> None:
    """Checks API reports sharing the suite need no Actions job membership."""
    report = job(99, "Published test report", 2, conclusion)
    report["html_url"] = f"{REPO_URL}/checks/99"
    responses["checks"] = responses["jobs"] + [report]
    result = gate(tmp_path=tmp_path, responses=responses)
    assert_that(result.stdout).does_not_contain("API poll failed")
    if conclusion == "success":
        assert_that(result.returncode).is_zero()
        assert_that(result.stdout).contains("All 3 other check(s) passed")
    else:
        assert_that(result.returncode).is_not_zero()
        assert_that(result.stdout).contains("check Published test report: failure")


def test_carried_success_is_kept(
    tmp_path: Path,
    responses: dict[str, Any],
) -> None:
    """A successful job not retried remains part of the gate's obligations."""
    responses["jobs"] = [
        job(11, "Carried", 1, "success"),
        job(22, "Retry", 2, "success"),
    ]
    result = gate(tmp_path=tmp_path, responses=responses)
    assert_that(result.returncode).is_zero()
    assert_that(result.stdout).contains("All 2 other check(s) passed")


def test_ambiguous_historical_matrix_stays_closed(
    tmp_path: Path,
    responses: dict[str, Any],
) -> None:
    """A single later shared-name success does not prove both old legs recovered."""
    responses["jobs"] = [
        job(11, "Matrix", 1, "failure"),
        job(12, "Matrix", 1, "success"),
        job(22, "Matrix", 2, "success"),
    ]
    result = gate(tmp_path=tmp_path, responses=responses)
    assert_that(result.returncode).is_not_zero()
    assert_that(result.stdout).contains("check Matrix: failure")


def matrix(attempt: int, first_id: int, *conclusions: str) -> list[dict[str, Any]]:
    """Build shared-name matrix legs of one attempt (winnow run 41910932887)."""
    legs = enumerate(conclusions, start=first_id)
    return [job(leg_id, "Matrix", attempt, outcome) for leg_id, outcome in legs]


def verdicts(result: subprocess.CompletedProcess[str]) -> list[str]:
    """Return what the gate says about each check of the matrix, passed ones first."""
    start = "  - check Matrix: "
    lines = result.stdout.splitlines()
    return [line.removeprefix(start) for line in lines if line.startswith(start)]


def test_recorded_rerun_of_one_of_five_jobs_with_one_name(
    tmp_path: Path,
    responses: dict[str, Any],
) -> None:
    """GitHub's own list: attempt 2 has all five jobs, four of them copied (#2182)."""
    rows = json.loads((CAPTURED / "shared-name-rerun.json").read_text("utf-8"))
    first, second = ([j for j in rows if j["run_attempt"] == n] for n in (1, 2))
    copied = {(j["runner_id"], j["started_at"]) for j in first} & {
        (j["runner_id"], j["started_at"]) for j in second
    }
    assert_that([len(first), len(second), len(copied)]).is_equal_to([5, 5, 4])
    assert_that([j["conclusion"] for j in first]).contains("failure")
    responses["jobs"] = [
        job(j["id"], "Matrix", j["run_attempt"], j["conclusion"]) for j in rows
    ]
    result = gate(tmp_path=tmp_path, responses=responses)
    assert_that(result.returncode).described_as(result.stdout + result.stderr).is_zero()
    assert_that(verdicts(result)).is_equal_to(["success"] * 5)
    # The same list, had the job failed again: five jobs, and one of them is red.
    responses["jobs"][-1]["conclusion"] = "failure"
    result = gate(tmp_path=tmp_path, responses=responses)
    assert_that(result.returncode).is_not_zero()
    assert_that(verdicts(result)).is_equal_to(["success"] * 4 + ["failure"])


@pytest.mark.parametrize("carried", [True, False], ids=["listed again", "left out"])
def test_one_of_two_failed_jobs_run_again_is_still_red(
    tmp_path: Path,
    responses: dict[str, Any],
    carried: bool,
) -> None:
    """The other failure counts, also if GitHub did not list it in attempt 2."""
    second = ["success", "success", *(["failure"] if carried else [])]
    old = matrix(1, 11, "failure", "failure", "success")
    responses["jobs"] = old + matrix(2, 21, *second)
    result = gate(tmp_path=tmp_path, responses=responses)
    assert_that(result.returncode).is_not_zero()
    why = "failure (attempt 1; attempt 2 ran or lists fewer jobs of this name)"
    wanted = ["failure"] if carried else [why, why]
    assert_that(verdicts(result)).is_equal_to(["success", "success", *wanted])


@pytest.mark.parametrize("last", ["success", "failure"])
def test_a_job_run_again_twice_has_its_third_result(
    tmp_path: Path,
    responses: dict[str, Any],
    last: str,
) -> None:
    """Neither of the two older failures counts."""
    responses["run"]["run_attempt"] = 3
    first = matrix(1, 11, "failure", "success", "success")
    second = matrix(2, 21, "success", "success", "failure")
    responses["jobs"] = first + second + matrix(3, 31, "success", last, "success")
    result = gate(tmp_path=tmp_path, responses=responses)
    assert_that(result.returncode).is_equal_to(int(last == "failure"))
    assert_that(sorted(verdicts(result))).is_equal_to(sorted(["success"] * 2 + [last]))


@pytest.mark.parametrize("other", ["success", "failure"])
def test_two_runs_with_the_same_names_are_judged_apart(
    tmp_path: Path,
    responses: dict[str, Any],
    other: str,
) -> None:
    """A re-run in one workflow run says nothing about the jobs of another."""
    responses["jobs"] = matrix(1, 11, "failure", "success") + matrix(
        2, 21, "success", "success"
    )
    beside = [
        job(31, "Matrix", 1, "success") | {"run_id": 2, "suite": 60},
        job(32, "Matrix", 1, other) | {"run_id": 2, "suite": 60},
    ]
    responses["checks"] = responses["jobs"] + beside
    second = {"id": 2, "run_attempt": 1, "check_suite_id": 60}
    responses["runs"] = [responses["run"], responses["run"] | second]
    result = gate(tmp_path=tmp_path, responses=responses)
    assert_that(result.returncode).is_equal_to(int(other == "failure"))
    assert_that(verdicts(result)).is_equal_to(["success"] * 3 + [other])


@pytest.mark.parametrize("run_done", [False, True], ids=["run open", "run completed"])
def test_a_job_still_running_in_the_latest_attempt_is_waited_for(
    tmp_path: Path,
    responses: dict[str, Any],
    run_done: bool,
) -> None:
    """Neither its older result nor the finished jobs beside it give a verdict."""
    if not run_done:
        responses["run"].update(status="in_progress", conclusion=None)
    second = matrix(2, 21, "success", "success")
    second[0].update(status="in_progress", conclusion=None)
    responses["jobs"] = matrix(1, 11, "failure", "success") + second
    responses["env"] = {"TIMEOUT_SECONDS": "0"}
    result = gate(tmp_path=tmp_path, responses=responses)
    assert_that(result.returncode).is_not_zero()
    assert_that(result.stdout).contains("Timed out", "Still pending")
    assert_that(result.stdout).does_not_contain("Matrix: failure")


def test_full_rerun_retires_cancelled_matrix_legs(
    tmp_path: Path,
    responses: dict[str, Any],
) -> None:
    """A full successful re-run of every matrix leg retires the cancelled legs."""
    old = matrix(1, 11, *["cancelled"] * 4)
    responses["jobs"] = old + matrix(2, 21, *["success"] * 4)
    result = gate(tmp_path=tmp_path, responses=responses)
    assert_that(result.returncode).described_as(result.stdout + result.stderr).is_zero()
    assert_that(result.stdout).does_not_contain("cancelled")
    assert_that(result.stdout).contains("All 4 other check(s) passed")


def test_failed_only_rerun_keeps_cancelled_matrix_leg(
    tmp_path: Path,
    responses: dict[str, Any],
) -> None:
    """A failed-only re-run (fewer latest legs) keeps the cancelled leg gated.

    Unchanged from before #1337: the gate already failed this shape.
    """
    old = matrix(1, 11, "success", "success", "success", "cancelled")
    responses["jobs"] = old + matrix(2, 21, "success")
    result = gate(tmp_path=tmp_path, responses=responses)
    assert_that(result.returncode).is_not_zero()
    assert_that(result.stdout).contains("check Matrix: cancelled")
    assert_that(result.stdout).contains("check Matrix: success")


@pytest.mark.parametrize(
    "conclusion",
    ["failure", "timed_out", "action_required", "startup_failure", "stale"],
)
def test_full_rerun_retires_every_older_result(
    tmp_path: Path,
    responses: dict[str, Any],
    conclusion: str,
) -> None:
    """The latest attempt has all four legs again, so no older one counts (#2182)."""
    old = matrix(1, 11, conclusion, "cancelled", "cancelled", "cancelled")
    responses["jobs"] = old + matrix(2, 21, *["success"] * 4)
    result = gate(tmp_path=tmp_path, responses=responses)
    assert_that(result.returncode).described_as(result.stdout + result.stderr).is_zero()
    assert_that(verdicts(result)).is_equal_to(["success"] * 4)


def test_rerun_with_fewer_legs_keeps_cancelled_matrix_legs(
    tmp_path: Path,
    responses: dict[str, Any],
) -> None:
    """A latest attempt with fewer legs does not prove the whole matrix re-ran."""
    old = matrix(1, 11, *["cancelled"] * 4)
    responses["jobs"] = old + matrix(2, 21, *["success"] * 3)
    result = gate(tmp_path=tmp_path, responses=responses)
    assert_that(result.returncode).is_not_zero()
    assert_that(result.stdout).contains("check Matrix: cancelled")


def test_an_attempt_that_lists_fewer_jobs_keeps_the_older_failure(
    tmp_path: Path,
    responses: dict[str, Any],
) -> None:
    """One job ran in each attempt, but the skipped one is gone from the latest."""
    old = matrix(1, 11, "failure", "skipped")
    responses["jobs"] = old + matrix(2, 21, "success")
    result = gate(tmp_path=tmp_path, responses=responses)
    assert_that(result.returncode).is_not_zero()
    why = "failure (attempt 1; attempt 2 ran or lists fewer jobs of this name)"
    assert_that(verdicts(result)).is_equal_to(["success", why])


@pytest.mark.parametrize("conclusion", ["skipped", "neutral"])
def test_a_leg_that_did_not_run_again_keeps_the_older_legs(
    tmp_path: Path,
    responses: dict[str, Any],
    conclusion: str,
) -> None:
    """Three legs ran where four had to, so every older cancelled leg stays gated."""
    old = matrix(1, 11, *["cancelled"] * 4)
    current = matrix(2, 21, "success", "success", "success", conclusion)
    responses["jobs"] = old + current
    result = gate(tmp_path=tmp_path, responses=responses)
    assert_that(result.returncode).is_not_zero()
    why = "cancelled (attempt 1; attempt 2 ran or lists fewer jobs of this name)"
    wanted = ["success"] * 3 + [conclusion] + [why] * 4
    assert_that(verdicts(result)).is_equal_to(wanted)


@pytest.mark.parametrize("conclusion", ["failure", "cancelled", "timed_out"])
def test_a_leg_that_fails_again_is_red_by_itself(
    tmp_path: Path,
    responses: dict[str, Any],
    conclusion: str,
) -> None:
    """The latest attempt is red, and it alone is what the gate reports."""
    old = matrix(1, 11, *["cancelled"] * 4)
    responses["jobs"] = old + matrix(2, 21, "success", "success", "success", conclusion)
    result = gate(tmp_path=tmp_path, responses=responses)
    assert_that(result.returncode).is_not_zero()
    assert_that(verdicts(result)).is_equal_to(["success"] * 3 + [conclusion])


def test_three_attempts_compare_each_older_attempt_with_its_own_count(
    tmp_path: Path,
    responses: dict[str, Any],
) -> None:
    """A wider earlier attempt stays gated while a narrower one retires."""
    first = matrix(1, 11, *["cancelled"] * 4)
    second = matrix(2, 21, "cancelled", "cancelled")
    responses["run"]["run_attempt"] = 3
    responses["jobs"] = first + second + matrix(3, 31, "success", "success")
    result = gate(tmp_path=tmp_path, responses=responses)
    assert_that(result.returncode).is_not_zero()
    cancelled = result.stdout.count("check Matrix: cancelled")
    assert_that(cancelled).is_equal_to(4)


def test_rerun_with_more_legs_retires_cancelled_matrix_legs(
    tmp_path: Path,
    responses: dict[str, Any],
) -> None:
    """A latest attempt with more legs than the older one still proves a re-run."""
    old = matrix(1, 11, "cancelled", "cancelled")
    responses["jobs"] = old + matrix(2, 21, *["success"] * 3)
    result = gate(tmp_path=tmp_path, responses=responses)
    assert_that(result.returncode).described_as(result.stdout + result.stderr).is_zero()
    assert_that(result.stdout).does_not_contain("cancelled")


@pytest.mark.parametrize("policy", ["fail", "supersede"])
def test_cancelled_twice_before_any_job(
    tmp_path: Path,
    policy: str,
    responses: dict[str, Any],
) -> None:
    """A verified empty retry must stay red, with a rerun hint in strict mode."""
    responses["run"].update(conclusion="cancelled", run_attempt=2)
    responses["jobs"] = []
    responses["env"] = {"CANCELLED_WITHOUT_JOBS": policy}
    result = gate(tmp_path, responses)

    assert_that(result.returncode).is_equal_to(1)
    if policy == "fail":
        assert_that(result.stdout).contains("gh run rerun 1")
    else:
        assert_that(result.stdout).contains("API poll failed")


@pytest.mark.parametrize(
    "case", ["success", "skipped", "same-suite", "same-url", "two-pages"]
)
def test_strict_gate_rejects_unproven_jobless_retry(
    tmp_path: Path,
    responses: dict[str, Any],
    case: str,
) -> None:
    """Only one consistent, empty listing of a cancelled retry earns a hint."""
    conclusion = case if case in ("success", "skipped") else "cancelled"
    responses["run"].update(conclusion=conclusion)
    responses["jobs"] = []
    responses["env"] = {"CANCELLED_WITHOUT_JOBS": "fail"}
    check = job(31, "Other", 1, "success") | {"run_id": 2, "suite": 51}
    if case == "same-suite":
        check["suite"] = 50
    elif case == "same-url":
        check["run_id"] = 1
    elif case == "two-pages":
        url = f"repos/{REPO}/actions/runs/1/jobs?filter=all&per_page=100"
        responses["overrides"][url] = [{"total_count": 0, "jobs": []}] * 2
    responses["checks"] = [check]
    result = gate(tmp_path=tmp_path, responses=responses)

    assert_that(result.returncode).is_equal_to(1)
    assert_that(result.stdout).contains(
        "consecutive API polls failed"
    ).does_not_contain("gh run rerun")

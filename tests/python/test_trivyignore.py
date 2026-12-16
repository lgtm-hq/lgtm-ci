# SPDX-License-Identifier: MIT
"""Contract for the standalone Trivy policy audit and its cleanup boundary."""

from __future__ import annotations

import json
import os
import subprocess
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import yaml
from assertpy import assert_that

WORKFLOW = (
    Path(__file__).resolve().parents[2]
    / ".github/workflows/reusable-trivyignore-check.yml"
)
ID = "CVE-2025-1234"


@pytest.fixture(name="audit")
def audit_module(load_script: Callable[[str], ModuleType]) -> ModuleType:
    """Load the scanner and editor used by the workflow."""
    return load_script("scripts/ci/security/trivyignore.py")


@pytest.fixture(name="report")
def image_report() -> dict[str, Any]:
    """Trivy omits the vulnerability array for a clean inventory."""
    return {
        "SchemaVersion": 2,
        "ArtifactType": "container_image",
        "ArtifactName": "image",
        "Results": [
            {
                "Target": "image (debian 12)",
                "Class": "os-pkgs",
                "Type": "debian",
                "Packages": [{"Name": "pkg"}],
            }
        ],
    }


@pytest.mark.parametrize(
    "path",
    [
        "",
        "/tmp/file",
        "../file",
        "./a",
        "a//b",
        "a/../b",
        "a/.git/config",
        "a/",
        "-C",
        "foo\nbar",
        "a:b",
        "a\\b",
    ],
)
def test_unsafe_paths(audit: ModuleType, path: str) -> None:
    """Only unambiguous repository paths may be edited or built."""
    with pytest.raises(ValueError):
        audit.safe_path(path)


@pytest.mark.parametrize(
    "raw", ["cve-2025-1234", "CVE-1", f"{ID} extra", f"{ID} exp:never"]
)
def test_unsupported_cve(audit: ModuleType, raw: str) -> None:
    """Ambiguous policy syntax never produces a stale verdict."""
    with pytest.raises(ValueError):
        audit.entries(raw)


@pytest.mark.parametrize("eol", ["\n", "\r\n"])
@pytest.mark.parametrize("last", [True, False])
def test_preservation(audit: ModuleType, eol: str, last: bool) -> None:
    """Duplicate stale lines go while comments, whitespace and other IDs survive."""
    header = ["# header\u2028continued", "", "# section"]
    kept = ["GHSA-aaaa-bbbb-cccc", "  CVE-2026-12345 # keep", "# footer"]
    original = header + [f"  {ID} exp:2027-01-01 # rationale", ID] + kept + [ID]
    expected = header + ["  # rationale"] + kept
    suffix = eol if last else ""
    actual = audit.rewrite(text=eol.join(original) + suffix, stale={ID})
    assert_that(actual).is_equal_to(eol.join(expected) + suffix)


def test_refuse_unknown_id(audit: ModuleType) -> None:
    """A second checkout cannot remove entries that were never there."""
    with pytest.raises(ValueError):
        audit.rewrite(text=ID, stale={ID, "CVE-2025-9999"})


@pytest.mark.parametrize(
    "raw", [b"", b"[]", b"{}", b'{"Results":[],"Results":[]}', b'{"n":NaN}', b"\xff"]
)
def test_bad_json(audit: ModuleType, raw: bytes) -> None:
    """Truncated, malformed and ambiguous JSON are not absence evidence."""
    with pytest.raises((ValueError, KeyError)):
        audit.findings(raw=raw, image="image")


@pytest.mark.parametrize(
    "patch",
    [
        {"Results": []},
        {"Results": [{}]},
        {"Results": None},
        {"SchemaVersion": 1},
        {"ArtifactType": "filesystem"},
        {"ArtifactName": "other"},
        {"Errors": ["partial"]},
        {"Metadata": None},
    ],
)
def test_bad_report(
    audit: ModuleType, report: dict[str, Any], patch: dict[str, Any]
) -> None:
    """Refuse a mismatched target or a missing inventory."""
    with pytest.raises((ValueError, KeyError)):
        audit.findings(raw=json.dumps(report | patch).encode(), image="image")


@pytest.mark.parametrize(
    "patch",
    [
        {"Class": "secret"},
        {"Packages": []},
        {"Packages": [{}]},
        {"Target": ""},
        {"Type": None},
        {"ExperimentalModifiedFindings": [{}]},
        {"Vulnerabilities": None},
        {"Vulnerabilities": [{}]},
        {"Vulnerabilities": [{"VulnerabilityID": ID}]},
        {"Vulnerabilities": [{"VulnerabilityID": " ", "PkgName": "pkg"}]},
        {
            "Vulnerabilities": [
                {"VulnerabilityID": ID, "PkgName": "pkg", "FixedVersion": None}
            ]
        },
        {
            "Vulnerabilities": [
                {"VulnerabilityID": ID, "PkgName": "pkg", "FixedVersion": 1}
            ]
        },
    ],
)
def test_incomplete_second_result(
    audit: ModuleType, report: dict[str, Any], patch: dict[str, Any]
) -> None:
    """A clean first target cannot excuse a malformed second one."""
    report["Results"].append(report["Results"][0] | patch)
    with pytest.raises((ValueError, KeyError)):
        audit.findings(raw=json.dumps(report).encode(), image="image")


def test_combined_evidence(
    audit: ModuleType,
    report: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Any fix wins across packages and images, and summary text is inert."""
    assert_that(
        audit.findings(raw=json.dumps(report).encode(), image="image")
    ).is_empty()
    report["Results"][0]["Vulnerabilities"] = [
        {"VulnerabilityID": ID, "PkgName": "a"},
        {"VulnerabilityID": "CVE-2026-4321", "PkgName": "pkg", "FixedVersion": ""},
    ]
    first = audit.findings(raw=json.dumps(report).encode(), image="image")
    second = audit.Finding(image="other", package="x|\u0060<img>", fixed="1.1")
    monkeypatch.setattr(audit, "collect", lambda: first + [(ID, second)])
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path / "summary"))
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "output"))
    audit.audit({ID, "CVE-2026-4321", "CVE-2026-4444"})
    summary = (tmp_path / "summary").read_text()
    assert_that(summary).contains(
        f"{ID} | invalid", "CVE-2026-4321 | valid", "CVE-2026-4444 | stale", "1.1"
    )
    assert_that(summary).does_not_contain("x|")
    assert_that((tmp_path / "output").read_text()).is_equal_to(
        "invalid=true\nstale=CVE-2026-4444\n"
    )


def jobs() -> dict[str, Any]:
    """Read the actual reusable and its generated guards."""
    return dict(yaml.safe_load(WORKFLOW.read_text())["jobs"])


def test_scan_is_read_only() -> None:
    """Build and scan steps cannot receive cleanup credentials."""
    scan = jobs()["scan"]
    assert_that(scan["permissions"]).is_equal_to({"contents": "read"})
    assert_that(str(scan)).does_not_contain("RELEASE_APP")
    steps = {step["name"]: step for step in scan["steps"]}
    assert_that(steps["Checkout repository"]["with"]).is_equal_to(
        {"ref": "${{ github.sha }}", "path": "caller", "persist-credentials": False}
    )
    for name in ("Install verified Trivy", "Scan without suppressions"):
        assert_that(steps[name]["if"]).is_equal_to(
            "steps.policy.outputs.needed == 'true'"
        )
    assert_that(steps["Install verified Trivy"]["run"]).contains(
        "sha256sum --check --strict"
    )


def test_cleanup_boundary() -> None:
    """Only explicit trusted cleanup gets a repository-scoped App token."""
    check = jobs()["check"]
    assert_that(check["needs"]).is_equal_to("scan")
    assert_that(check["if"]).does_not_contain("always()")
    assert_that(check["permissions"]).is_equal_to({"contents": "read"})
    steps = {step["name"]: step for step in check["steps"]}
    gate = steps["Determine cleanup eligibility"]["if"]
    assert_that(gate).contains(
        "inputs.auto-prune && !inputs.dry-run", "needs.scan.outputs.stale != ''"
    )
    assert_that(gate).does_not_contain("pull_request")
    token = steps["Create GitHub App installation token"]
    assert_that(token["with"]).does_not_contain("owner")
    assert_that(token["with"]).does_not_contain("repositories")
    for step in (token, steps["Open Trivy cleanup PR"]):
        assert_that(step["if"]).is_equal_to(
            "steps.cleanup-policy.outputs.allowed == 'true'"
        )
    assert_that(steps["Fail on fixable CVEs"]["if"]).is_equal_to(
        "needs.scan.outputs.invalid == 'true'"
    )
    assert_that(steps["Fail on fixable CVEs"]["run"]).contains("exit 1")


@pytest.mark.parametrize(
    ("event", "ref", "allowed"),
    [
        ("schedule", "", True),
        ("push", "refs/heads/main", True),
        ("workflow_dispatch", "refs/heads/Main", False),
        ("push", "refs/tags/main", False),
        ("workflow_dispatch", "refs/heads/topic", False),
    ],
)
def test_exact_branch_gate(event: str, ref: str, allowed: bool, tmp_path: Path) -> None:
    """Shell comparisons preserve the case of the default branch."""
    gate = next(
        step for step in jobs()["check"]["steps"] if step.get("id") == "cleanup-policy"
    )
    output = tmp_path / "output"
    subprocess.run(
        ["bash", "-ec", gate["run"]],
        env={
            **os.environ,
            "GITHUB_EVENT_NAME": event,
            "GITHUB_REF": ref,
            "GITHUB_OUTPUT": str(output),
            "DEFAULT_BRANCH": "main" if event != "schedule" else "",
        },
        check=True,
    )
    assert_that(output.exists()).is_equal_to(allowed)


def test_local_and_remote_scans(
    audit: ModuleType,
    report: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """A local build and every registry image contribute independent evidence."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("BUILD_CONTEXT", ".")
    monkeypatch.setenv("IMAGES", "image\nsecond:latest")
    monkeypatch.setenv("TRIVY_IGNORE_UNFIXED", "true")
    (tmp_path / "Dockerfile").touch()
    commands: list[list[str]] = []

    def record(args: list[str], **kwargs: Any) -> subprocess.CompletedProcess[bytes]:
        """Simulate Trivy against the exact image requested by each call."""
        commands.append(args)
        if args[0] == "trivy":
            assert_that(kwargs["env"]).does_not_contain("TRIVY_IGNORE_UNFIXED")
            assert_that(args).contains(
                "--config=", "--ignorefile=", "--ignore-unfixed=false"
            )
        report["ArtifactName"] = args[-1]
        return subprocess.CompletedProcess(
            args,
            0,
            stdout=json.dumps(report).encode(),
            stderr=b"time\tINFO\tReady\n",
        )

    monkeypatch.setattr(subprocess, "run", record)
    assert_that(audit.collect()).is_empty()
    assert_that([call[0] for call in commands]).is_equal_to(
        ["trivy", "trivy", "docker", "trivy", "docker"]
    )
    assert_that(commands[3]).contains("docker")
    assert_that(commands[3][-1]).is_equal_to(commands[-1][-1])


@pytest.mark.parametrize(
    "diagnostic",
    [b"unexpected", b"time\tWARN\tanalyzer failed", b"time\tERROR\tx\tINFO\ty"],
)
def test_scanner_warnings(
    audit: ModuleType, monkeypatch: pytest.MonkeyPatch, diagnostic: bytes
) -> None:
    """Even a zero exit cannot authorize cleanup after a partial scan."""
    result = subprocess.CompletedProcess(["trivy"], 0, stdout=b"{}", stderr=diagnostic)
    monkeypatch.setattr(subprocess, "run", lambda *args, **kwargs: result)
    with pytest.raises(ValueError, match="diagnostic"):
        audit.scan(image="image", source="remote", cache=".")


def test_os_inventory_missing(audit: ModuleType, report: dict[str, Any]) -> None:
    """A language-only inventory cannot cover a detected operating system."""
    report["Metadata"] = {"OS": {"Family": "debian"}}
    report["Results"][0]["Class"] = "lang-pkgs"
    with pytest.raises(ValueError, match="Detected OS"):
        audit.findings(raw=json.dumps(report).encode(), image="image")


def test_policy_lifecycle(
    audit: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Preflight, scan and cleanup all check the same triggering Git blob."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("CONFIG_PATH", ".trivyignore")
    monkeypatch.setenv("GITHUB_SHA", "revision")
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "output"))
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path / "summary"))
    monkeypatch.setenv("EXPECTED_VERSION", "")
    monkeypatch.setenv("STALE_IDS", ID)
    raw = f"# note\r\n{ID}\r\n".encode()
    path = tmp_path / ".trivyignore"
    path.write_bytes(raw)
    replies = {"rev-parse": b"revision", "ls-tree": b"100644 blob entry", "show": raw}
    monkeypatch.setattr(audit, "git", lambda *args: replies[args[0]])
    monkeypatch.setattr(audit, "collect", list)
    for operation in ("prepare", "scan", "prune"):
        monkeypatch.setattr(audit.sys, "argv", ["audit", operation])
        audit.main()
    assert_that((tmp_path / "output").read_text()).contains(
        "needed=true", f"stale={ID}"
    )
    assert_that(path.read_bytes()).is_equal_to(b"# note\r\n")
    with pytest.raises(ValueError, match="differs"):
        audit.main()

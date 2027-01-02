# SPDX-License-Identifier: MIT
"""Tests for ``scripts/ci/workflows/validate_egress_input_coverage.py`` (#2277).

Every ``reusable-*.yml`` with a ``step-security/harden-runner@`` step declares
``allowed-endpoints`` and ``allowed-endpoints-mode`` (rule A), and each such
step reads ``inputs.allowed-endpoints`` (rule B), except the scorecard job's
``needs.egress-preset`` allowlist. Known gaps sit in an exception list that may
only shrink.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from types import ModuleType

import pytest
from assertpy import assert_that

SCRIPT = "scripts/ci/workflows/validate_egress_input_coverage.py"
LISTED = "scripts/ci/workflows/egress-input-exceptions.txt"
PROJECT_ROOT = Path(__file__).resolve().parents[2]
DECLARES = (
    "on:\n  workflow_call:\n    inputs:\n"
    "      allowed-endpoints:\n        type: string\n        default: ''\n"
    "      allowed-endpoints-mode:\n        type: string\n        default: replace\n"
)
READS = "${{ inputs.allowed-endpoints || 'github.com:443' }}"
FIXED = "${{ fromJSON(env.LGTM_CI_EGRESS_PRESETS)['github-minimal'] }}"
NEEDS = "${{ needs.egress-preset.outputs.allowed-endpoints }}"

# Outside CI the ratchet compares only with an explicit --base-ref.
pytestmark = pytest.mark.usefixtures("no_github_ci")


@pytest.fixture(name="validator", scope="module")
def fixture_validator(load_script: Callable[[str], ModuleType]) -> ModuleType:
    """Load the validator once per module."""
    return load_script(SCRIPT)


def job(
    name: str,
    allowed: str | None,
    needs: str = "",
    output_allowed: str | None = None,
) -> str:
    """Render a job with one harden-runner step allowing ``allowed``."""
    endpoints = f"          allowed-endpoints: {allowed}\n" if allowed else ""
    outputs = (
        f"    outputs:\n      allowed-endpoints: {output_allowed}\n"
        if output_allowed is not None
        else ""
    )
    return (
        f"  {name}:\n"
        + (f"    needs: {needs}\n" if needs else "")
        + outputs
        + "    runs-on: ubuntu-latest\n    steps:\n"
        + "      - uses: step-security/harden-runner@0123 # v2\n"
        + "        with:\n          egress-policy: block\n"
        + endpoints
    )


def write(repo: Path, name: str, *jobs: str, declares: str = DECLARES) -> None:
    """Write ``.github/workflows/<name>`` with the given jobs."""
    path = repo / ".github/workflows" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(declares + "jobs:\n" + "".join(jobs), encoding="utf-8")


def write_exceptions(repo: Path, *lines: str) -> None:
    """Write the exception list under the repository root."""
    path = repo / LISTED
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("# header\n" + "".join(f"{line}\n" for line in lines))


def run(
    validator: ModuleType,
    repo: Path,
    capsys: pytest.CaptureFixture[str],
) -> tuple[int, str]:
    """Run the validator on a repository and return its code and output."""
    code = validator.main(["--repo-root", str(repo)])
    return code, capsys.readouterr().out


def test_covered_workflow_passes(
    validator: ModuleType,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A hardened reusable that declares and reads the inputs passes."""
    write(tmp_path, "reusable-demo.yml", job("build", READS))
    code, out = run(validator, tmp_path, capsys)
    assert_that(code).is_equal_to(0)
    assert_that(out).contains("OK: 0 known exception(s)")


def test_missing_workflow_input_fails(
    validator: ModuleType,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A hardened reusable without `allowed-endpoints-mode` fails rule A."""
    declares = DECLARES.split("      allowed-endpoints-mode:", maxsplit=1)[0]
    write(tmp_path, "reusable-demo.yml", job("build", READS), declares=declares)
    code, out = run(validator, tmp_path, capsys)
    assert_that(code).is_equal_to(1)
    assert_that(out).contains(
        "reusable-demo.yml: does not declare `allowed-endpoints-mode` (rule A)",
    )


def test_workflow_without_harden_runner_is_out_of_scope(
    validator: ModuleType,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A reusable without a harden-runner step needs no egress inputs."""
    text = "on:\n  workflow_call:\njobs:\n  a:\n    runs-on: x\n    steps: []\n"
    path = tmp_path / ".github/workflows/reusable-plain.yml"
    path.parent.mkdir(parents=True)
    path.write_text(text, encoding="utf-8")
    code, _ = run(validator, tmp_path, capsys)
    assert_that(code).is_equal_to(0)


@pytest.mark.parametrize(
    "allowed",
    [
        FIXED,
        None,
        "${{ inputs.allowed-endpoints-mode }}",
        "inputs.allowed-endpoints",
        "${{ 'inputs.allowed-endpoints' }}",
        "inputs.allowed-endpoints ${{ true }}",
    ],
    ids=[
        "fixed-preset",
        "no-key",
        "longer-input-name",
        "not-an-expression",
        "quoted-literal",
        "outside-expression",
    ],
)
def test_harden_step_ignoring_the_input_fails(
    validator: ModuleType,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    allowed: str | None,
) -> None:
    """A job whose harden-runner step does not read the input fails rule B."""
    write(tmp_path, "reusable-demo.yml", job("build", READS), job("report", allowed))
    code, out = run(validator, tmp_path, capsys)
    assert_that(code).is_equal_to(1)
    assert_that(out).contains("reusable-demo.yml: report: harden-runner allows")
    assert_that(out).contains("(rule B)")
    assert_that(out).does_not_contain(": build:")


def test_scorecard_needs_allowlist_passes(
    validator: ModuleType,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The scorecard job may take the allowlist its egress-preset job composed."""
    exported = "${{ steps.decide.outputs.allowed-endpoints }}"
    write(
        tmp_path,
        "reusable-scorecards.yml",
        job("egress-preset", READS, output_allowed=exported),
        job("scorecards", NEEDS, needs="egress-preset"),
    )
    code, _ = run(validator, tmp_path, capsys)
    assert_that(code).is_equal_to(0)


@pytest.mark.parametrize(
    "case",
    [
        (
            "reusable-other.yml",
            READS,
            "egress-preset",
            "${{ steps.d.outputs.allowed-endpoints }}",
        ),
        (
            "reusable-scorecards.yml",
            FIXED,
            "egress-preset",
            "${{ steps.d.outputs.allowed-endpoints }}",
        ),
        (
            "reusable-scorecards.yml",
            READS,
            "",
            "${{ steps.d.outputs.allowed-endpoints }}",
        ),
        ("reusable-scorecards.yml", READS, "egress-preset", None),
        ("reusable-scorecards.yml", READS, "egress-preset", "github.com:443"),
        ("reusable-scorecards.yml", READS, "egress-preset", "${{ 'github.com:443' }}"),
    ],
    ids=[
        "other-workflow",
        "preset-ignores-input",
        "no-needs",
        "missing-output",
        "static-output",
        "quoted-literal-output",
    ],
)
def test_scorecard_waiver_is_narrow(
    validator: ModuleType,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    case: tuple[str, str, str, str | None],
) -> None:
    """The `needs` allowlist passes only in the scorecard workflow, wired up."""
    name, preset, needs, exported = case
    write(
        tmp_path,
        name,
        job("egress-preset", preset, output_allowed=exported),
        job("scorecards", NEEDS, needs=needs),
    )
    code, out = run(validator, tmp_path, capsys)
    assert_that(code).is_equal_to(1)
    assert_that(out).contains(f"{name}: scorecards: harden-runner allows")


def test_listed_gaps_pass(
    validator: ModuleType,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Rule A and rule B gaps with exception entries pass."""
    declares = "on:\n  workflow_call:\n"
    write(tmp_path, "reusable-demo.yml", job("notify", FIXED), declares=declares)
    write_exceptions(
        tmp_path,
        "reusable-demo.yml - fixed reporter",
        "reusable-demo.yml notify fixed reporter",
    )
    code, out = run(validator, tmp_path, capsys)
    assert_that(code).is_equal_to(0)
    assert_that(out).contains("OK: 2 known exception(s)")


def test_stale_exception_fails(
    validator: ModuleType,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """An entry whose gap is fixed fails until it is deleted."""
    write(tmp_path, "reusable-demo.yml", job("notify", READS))
    write_exceptions(tmp_path, "reusable-demo.yml notify fixed reporter")
    code, out = run(validator, tmp_path, capsys)
    assert_that(code).is_equal_to(1)
    assert_that(out).contains("stale entry `reusable-demo.yml notify`; delete it")


def test_entry_for_a_missing_file_is_stale(
    validator: ModuleType,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """An entry naming a workflow that no longer exists is stale."""
    write(tmp_path, "reusable-demo.yml", job("build", READS))
    write_exceptions(tmp_path, "reusable-gone.yml - removed workflow")
    code, out = run(validator, tmp_path, capsys)
    assert_that(code).is_equal_to(1)
    assert_that(out).contains("stale entry `reusable-gone.yml -`")


def test_live_tree_passes(
    validator: ModuleType,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The repository's reusables match the committed exception list exactly."""
    code, out = run(validator, PROJECT_ROOT, capsys)
    assert_that(code).is_equal_to(0)
    assert_that(out).contains("none stale")
    listed = (PROJECT_ROOT / LISTED).read_text(encoding="utf-8")
    assert_that(listed).does_not_contain("reusable-publish-site-comment.yml")
    assert_that(listed).does_not_contain("reusable-scorecards.yml")
    assert_that(out).contains("OK: 2 known exception(s)")


def test_only_the_sbom_validate_jobs_stay_listed() -> None:
    """Every gap but the two SBOM validate jobs (#1960) is closed (#2287)."""
    listed = (PROJECT_ROOT / LISTED).read_text(encoding="utf-8").splitlines()
    keys = [
        " ".join(line.split()[:2])
        for line in listed
        if line.strip() and not line.startswith("#")
    ]
    assert_that(keys).is_equal_to(
        ["reusable-sbom-release-upload.yml validate", "reusable-sbom.yml validate"],
    )

# SPDX-License-Identifier: MIT
"""Default PyPI attestation verification trusts the build reusable (#1226).

Simulated proof, not a live run: a caller layout that builds through
reusable-build-python-dist.yml feeds prepare-pypi-upload's real wiring
(input defaults, the verify step's condition and env) into the real
python-dist.sh, with a fake gh that applies gh's identity rules to recorded
attestations. Nothing talks to GitHub, Sigstore or a package registry.
"""

import hashlib
import os
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path
from types import ModuleType

import pytest
import yaml
from assertpy import assert_that
from workflow_yaml import MISSING, Workflow

PROJECT_ROOT = Path(__file__).resolve().parents[2]
FIXTURE_DIR = PROJECT_ROOT / "tests/fixtures/python/pypi-default-signer"
ACTION = PROJECT_ROOT / ".github/actions/prepare-pypi-upload/action.yml"
SCRIPT = PROJECT_ROOT / "scripts/ci/actions/python-dist.sh"
CALLERS = {
    "fixture": FIXTURE_DIR / "caller.yml",
    "example": PROJECT_ROOT / "examples/publish-python-release.yml",
}
BUILD_JOB = "pypi-build"
UPLOAD_JOB = "pypi-upload"
PREPARE_STEP = "Prepare PyPI upload"
VERIFY_STEP = "Verify build attestations"
CALLER_REPO = "example-org/example-package"
BUILD_SIGNER = "lgtm-hq/lgtm-ci/.github/workflows/reusable-build-python-dist.yml"
CALLER_SIGNER = f"{CALLER_REPO}/.github/workflows/publish.yml"
DIST_FILES = ("pkg-1.0.0-py3-none-any.whl", "pkg-1.0.0.tar.gz")

Evaluator = ModuleType


@pytest.fixture(name="evaluator")
def fixture_evaluator(load_script: Callable[[str], ModuleType]) -> Evaluator:
    """Load the Actions expression evaluator used to resolve the action's wiring."""
    return load_script("tests/helpers/gha_expr.py")


def _build_signer(caller: Workflow) -> str:
    """Return the workflow identity the caller's build job signs with."""
    uses = caller.job_uses(BUILD_JOB)
    assert_that(uses).is_instance_of(str)
    return str(uses).split("@", 1)[0]


def _san(workflow: str, ref: str = "refs/tags/v1.0.0") -> str:
    """Return the certificate SAN GitHub issues to a signing workflow."""
    return f"https://github.com/{workflow}@{ref}"


def _prepare_with(caller: Workflow) -> dict[str, object]:
    """Return the caller's `with:` mapping for prepare-pypi-upload."""
    uses = caller.step_field(PREPARE_STEP, "uses", job=UPLOAD_JOB)
    assert_that(str(uses)).contains("/.github/actions/prepare-pypi-upload@")
    with_map = caller.step_field(PREPARE_STEP, "with", job=UPLOAD_JOB)
    return dict(with_map) if isinstance(with_map, dict) else {}


def _inputs(with_map: dict[str, object]) -> dict[str, str]:
    """Resolve every action input the way the runner does: `with:` or default."""
    declared = yaml.safe_load(ACTION.read_text(encoding="utf-8"))["inputs"]
    return {
        name: str(with_map.get(name, spec.get("default", "")))
        for name, spec in declared.items()
    }


def _verify_env(evaluator: Evaluator, inputs: dict[str, str]) -> dict[str, str] | None:
    """Return the verify step's rendered env, or None when its `if:` skips it."""
    action = Workflow(ACTION)
    context = {f"inputs.{name}": value for name, value in inputs.items()}
    if not evaluator.evaluate(str(action.step_if(VERIFY_STEP)), context):
        return None
    env = action.step_field(VERIFY_STEP, "env")
    assert_that(env).is_instance_of(dict)
    context["github.token"] = "unused"
    # No only-files: the selection step is skipped and its output is empty.
    context["steps.select-dist.outputs.dist-dir"] = ""
    return {
        key: str(evaluator.render(str(value), context)) for key, value in env.items()
    }


def _running_env(evaluator: Evaluator, with_map: dict[str, object]) -> dict[str, str]:
    """Return the verify step's env for `with_map`, failing when the step is skipped."""
    step_env = _verify_env(evaluator, _inputs(with_map))
    if step_env is None:
        pytest.fail("the verify step is skipped for these inputs")
    return step_env


def _install(workspace: Path, ledger: list[tuple[str, str, str]]) -> dict[str, str]:
    """Write dist/, the fake gh and its ledger; return the env that reaches them."""
    dist = workspace / "dist"
    dist.mkdir(exist_ok=True)
    for name in DIST_FILES:
        (dist / name).write_text(name, encoding="utf-8")
    bin_dir = workspace / "bin"
    bin_dir.mkdir(exist_ok=True)
    fake_gh = bin_dir / "gh"
    shutil.copyfile(FIXTURE_DIR / "fake-gh", fake_gh)
    fake_gh.chmod(0o755)
    ledger_file = workspace / "ledger.tsv"
    ledger_file.write_text(
        "".join(f"{name}\t{san}\t{source}\n" for name, san, source in ledger),
        encoding="utf-8",
    )
    calls = workspace / "gh-calls"
    calls.write_text("", encoding="utf-8")
    return {
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "FAKE_GH_LEDGER": str(ledger_file),
        "FAKE_GH_CALLS": str(calls),
    }


def _run_verify(
    workspace: Path,
    step_env: dict[str, str],
    ledger: list[tuple[str, str, str]],
) -> tuple[subprocess.CompletedProcess[str], str, str]:
    """Run python-dist.sh with the step env against a fake gh and ledger."""
    fake_env = _install(workspace, ledger)
    output = workspace / "github-output"
    output.write_text("", encoding="utf-8")
    inherited = {
        key: value for key, value in os.environ.items() if key != "SIGNER_WORKFLOW"
    }
    result = subprocess.run(
        ["bash", str(SCRIPT)],
        cwd=workspace,
        env={
            **inherited,
            **step_env,
            **fake_env,
            "GITHUB_REPOSITORY": CALLER_REPO,
            "GITHUB_OUTPUT": str(output),
            "WORKING_DIRECTORY": ".",
        },
        capture_output=True,
        text=True,
        check=False,
    )
    return (
        result,
        (workspace / "gh-calls").read_text(encoding="utf-8"),
        output.read_text(encoding="utf-8"),
    )


def _ledger(san: str, source: str = CALLER_REPO) -> list[tuple[str, str, str]]:
    """Attest every distribution file with one signer and source repository."""
    return [(name, san, source) for name in DIST_FILES]


@pytest.mark.parametrize("caller_name", sorted(CALLERS))
def test_callers_build_through_reusable_without_signer_override(
    caller_name: str,
) -> None:
    """The fixture and the example build through the reusable and pass no signer."""
    caller = Workflow(CALLERS[caller_name])
    assert_that(_build_signer(caller)).is_equal_to(BUILD_SIGNER)
    with_map = _prepare_with(caller)
    assert_that(with_map.get("require-attestation")).is_equal_to("true")
    assert_that(with_map).does_not_contain("signer-workflow")


def test_fixture_never_publishes() -> None:
    """The fixture caller has no step after the prepare step, so no upload."""
    document = yaml.safe_load(CALLERS["fixture"].read_text(encoding="utf-8"))
    steps = document["jobs"][UPLOAD_JOB]["steps"]
    assert_that([step.get("name") for step in steps]).is_equal_to([PREPARE_STEP])
    assert_that(yaml.safe_dump(document)).does_not_contain("gh-action-pypi-publish")


def test_action_declares_empty_signer_default_and_wires_it() -> None:
    """signer-workflow defaults to empty and reaches the verify step unchanged."""
    action = Workflow(ACTION)
    declared = yaml.safe_load(ACTION.read_text(encoding="utf-8"))["inputs"]
    assert_that(declared["signer-workflow"]["default"]).is_equal_to("")
    assert_that(declared["require-attestation"]["default"]).is_equal_to("true")
    env = action.step_field(VERIFY_STEP, "env")
    assert_that(env).is_instance_of(dict)
    assert_that(env["SIGNER_WORKFLOW"]).is_equal_to("${{ inputs.signer-workflow }}")
    assert_that(env["STEP"]).is_equal_to("verify-attestations")


@pytest.mark.parametrize("caller_name", sorted(CALLERS))
def test_default_signer_verifies_reusable_build(
    caller_name: str, evaluator: Evaluator, workspace: Path
) -> None:
    """A reusable-built artifact verifies with required attestations and no override."""
    caller = Workflow(CALLERS[caller_name])
    step_env = _running_env(evaluator, _prepare_with(caller))
    result, calls, output = _run_verify(
        workspace, step_env, _ledger(_san(_build_signer(caller)))
    )
    assert_that(result.returncode).described_as(result.stderr).is_equal_to(0)
    assert_that(output).contains("attestations-verified=2")
    lines = calls.splitlines()
    assert_that(lines).is_length(len(DIST_FILES))
    for line in lines:
        assert_that(line).ends_with(
            f"--repo {CALLER_REPO} --signer-workflow {BUILD_SIGNER}"
        )
        assert_that(line).does_not_contain("--signer-repo")


def test_repository_only_verification_rejects_reusable_build(
    workspace: Path,
) -> None:
    """The fake gh reproduces #1226: --repo alone rejects the reusable's signature."""
    fake_env = _install(workspace, _ledger(_san(BUILD_SIGNER)))
    base = ["attestation", "verify", f"dist/{DIST_FILES[0]}", "--repo", CALLER_REPO]
    outcomes = [
        subprocess.run(
            [str(workspace / "bin/gh"), *base, *extra],
            cwd=workspace,
            env={**os.environ, **fake_env},
            capture_output=True,
            text=True,
            check=False,
        ).returncode
        for extra in ([], ["--signer-workflow", BUILD_SIGNER])
    ]
    assert_that(outcomes).is_equal_to([1, 0])


@pytest.mark.parametrize("value", ["", " "])
def test_explicit_empty_signer_uses_build_reusable(
    value: str, evaluator: Evaluator, workspace: Path
) -> None:
    """An explicitly empty or blank signer-workflow behaves like the default."""
    step_env = _running_env(
        evaluator, {"require-attestation": "true", "signer-workflow": value}
    )
    result, calls, output = _run_verify(
        workspace, step_env, _ledger(_san(BUILD_SIGNER))
    )
    assert_that(result.returncode).described_as(result.stderr).is_equal_to(0)
    assert_that(output).contains("attestations-verified=2")
    assert_that(calls).contains(f"--signer-workflow {BUILD_SIGNER}")


@pytest.mark.parametrize(
    "value",
    [".github/workflows/publish.yml", CALLER_SIGNER, f"github.com/{CALLER_SIGNER}"],
)
def test_explicit_override_verifies_artifact_attested_elsewhere(
    value: str, evaluator: Evaluator, workspace: Path
) -> None:
    """A nonempty override verifies an artifact signed by that other workflow."""
    step_env = _running_env(
        evaluator, {"require-attestation": "true", "signer-workflow": value}
    )
    result, calls, output = _run_verify(
        workspace, step_env, _ledger(_san(CALLER_SIGNER))
    )
    assert_that(result.returncode).described_as(result.stderr).is_equal_to(0)
    assert_that(output).contains("attestations-verified=2")
    assert_that(calls).does_not_contain(BUILD_SIGNER)


@pytest.mark.parametrize(
    ("signer_value", "signed_by", "source"),
    [
        pytest.param("", CALLER_SIGNER, CALLER_REPO, id="default-vs-caller-workflow"),
        pytest.param(
            "",
            "lgtm-hq/lgtm-ci/.github/workflows/reusable-build-artifact.yml",
            CALLER_REPO,
            id="default-vs-other-lgtm-ci-workflow",
        ),
        pytest.param(
            "",
            "other-org/lgtm-ci/.github/workflows/reusable-build-python-dist.yml",
            CALLER_REPO,
            id="default-vs-copy-under-another-namespace",
        ),
        pytest.param("", BUILD_SIGNER, "other-org/other-package", id="wrong-source"),
        pytest.param(
            CALLER_SIGNER, BUILD_SIGNER, CALLER_REPO, id="override-vs-reusable"
        ),
    ],
)
def test_wrong_signer_or_source_is_rejected(
    signer_value: str,
    signed_by: str,
    source: str,
    evaluator: Evaluator,
    workspace: Path,
) -> None:
    """A signature from any other workflow or source repository fails closed."""
    step_env = _running_env(
        evaluator, {"require-attestation": "true", "signer-workflow": signer_value}
    )
    result, _calls, output = _run_verify(
        workspace, step_env, _ledger(_san(signed_by), source)
    )
    assert_that(result.returncode).is_equal_to(1)
    assert_that(result.stderr).contains(
        "lack a valid attestation; nothing may be uploaded"
    )
    assert_that(output).does_not_contain("attestations-verified=")


CALLER_BUILD = f"{CALLER_REPO}/.github/workflows/build.yml"
CALLER_BUILD_URL = f"https://github.com/{CALLER_BUILD}"
OBJECT_ID = "0123456789abcdef0123456789abcdef01234567"


@pytest.mark.parametrize(
    ("signer_value", "san", "verified"),
    [
        pytest.param(
            "",
            f"https://github.com/{BUILD_SIGNER}.extra.yml@refs/heads/main",
            False,
            id="default-vs-same-prefix-workflow",
        ),
        pytest.param(
            CALLER_BUILD,
            f"{CALLER_BUILD_URL}.extra.yml@refs/heads/main",
            False,
            id="override-vs-same-prefix-workflow",
        ),
        pytest.param(
            ".github/workflows/build.yml",
            f"{CALLER_BUILD_URL}.extra.yml@refs/heads/main",
            False,
            id="caller-local-vs-same-prefix-workflow",
        ),
        pytest.param(
            CALLER_BUILD,
            f"{CALLER_BUILD_URL}@refs/heads/main",
            True,
            id="unpinned-accepts-any-ref",
        ),
        pytest.param(
            f"{CALLER_BUILD}@refs/heads/main",
            f"{CALLER_BUILD_URL}@refs/heads/main",
            True,
            id="ref-pin-exact",
        ),
        pytest.param(
            f"{CALLER_BUILD}@refs/heads/main",
            f"{CALLER_BUILD_URL}@refs/tags/v1.0.0",
            False,
            id="ref-pin-vs-other-ref",
        ),
        pytest.param(
            f"{CALLER_BUILD}@refs/heads/main",
            f"{CALLER_BUILD_URL}@refs/heads/main@refs/heads/attacker",
            False,
            id="ref-pin-vs-appended-ref",
        ),
        pytest.param(
            f"{CALLER_BUILD}@{OBJECT_ID}",
            f"{CALLER_BUILD_URL}@{OBJECT_ID}",
            True,
            id="object-id-pin-exact",
        ),
    ],
)
def test_signer_pin_matches_exact_workflow_and_ref(
    signer_value: str,
    san: str,
    verified: bool,
    evaluator: Evaluator,
    workspace: Path,
) -> None:
    """A pin admits only its own workflow file and, when pinned, only its ref."""
    step_env = _running_env(
        evaluator, {"require-attestation": "true", "signer-workflow": signer_value}
    )
    result, calls, output = _run_verify(workspace, step_env, _ledger(san))
    assert_that(result.returncode).described_as(result.stderr).is_equal_to(
        0 if verified else 1
    )
    assert_that("attestations-verified=2" in output).is_equal_to(verified)
    assert_that(calls.splitlines()).is_length(len(DIST_FILES))


def test_optional_attestation_skips_verification(evaluator: Evaluator) -> None:
    """require-attestation: false still skips the verify step entirely."""
    inputs = _inputs({"require-attestation": "false"})
    assert_that(_verify_env(evaluator, inputs)).is_none()
    outputs = yaml.safe_load(ACTION.read_text(encoding="utf-8"))["outputs"]
    assert_that(outputs["attestations-verified"]["value"]).is_equal_to(
        "${{ steps.verify-attestations.outputs.attestations-verified }}"
    )
    assert_that(Workflow(ACTION).step_field(VERIFY_STEP, "id")).is_not_equal_to(MISSING)


RECOVER = PROJECT_ROOT / "examples/release-recover.yml"
RECOVER_VERIFIER = (
    PROJECT_ROOT / "scripts/ci/release/recover/verify-recovery-artifacts.sh"
)


@pytest.mark.parametrize("job", ["pypi-plan", "recover"])
def test_recovery_example_plan_accepts_reusable_build(
    job: str, workspace: Path
) -> None:
    """The plan verifies python-dist against the workflow that signed it (#1938)."""
    with_map = yaml.safe_load(RECOVER.read_text(encoding="utf-8"))["jobs"][job]["with"]
    build = Workflow(CALLERS["example"])
    fake_env = _install(workspace, _ledger(_san(_build_signer(build))))
    dist = workspace / "dist"
    (dist / "SHA256SUMS").write_text(
        "".join(
            f"{hashlib.sha256((dist / name).read_bytes()).hexdigest()}  {name}\n"
            for name in DIST_FILES
        ),
        encoding="utf-8",
    )
    result = subprocess.run(
        ["bash", str(RECOVER_VERIFIER)],
        cwd=workspace,
        env={
            **os.environ,
            **fake_env,
            "ARTIFACTS_DIR": "dist",
            "CHECKSUMS_FILE": "SHA256SUMS",
            "SIGNER_REPO": with_map["signer-repo"].replace(
                "<owner>/<repo>", CALLER_REPO
            ),
            "SIGNER_WORKFLOW": with_map["signer-workflow"],
            "ATTEST_ATTEMPTS": "1",
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert_that(result.returncode).described_as(result.stderr).is_equal_to(0)


def test_recovery_example_upload_accepts_reusable_build(
    evaluator: Evaluator, workspace: Path
) -> None:
    """resume-pypi verifies with the same signer as both plans (#1938)."""
    jobs = yaml.safe_load(RECOVER.read_text(encoding="utf-8"))["jobs"]
    with_map = Workflow(RECOVER).step_field(PREPARE_STEP, "with", job="resume-pypi")
    assert_that(with_map).is_instance_of(dict)
    signers = {
        jobs["pypi-plan"]["with"]["signer-workflow"],
        jobs["recover"]["with"]["signer-workflow"],
        with_map.get("signer-workflow"),
    }
    assert_that(signers).is_equal_to({BUILD_SIGNER})
    step_env = _running_env(evaluator, with_map)
    result, _calls, output = _run_verify(
        workspace, step_env, _ledger(_san(BUILD_SIGNER))
    )
    assert_that(result.returncode).described_as(result.stderr).is_equal_to(0)
    assert_that(output).contains("attestations-verified=2")

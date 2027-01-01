# SPDX-License-Identifier: MIT
"""Exercise SBOM verification mode resolution, endpoints and the tag check (#1960)."""

import importlib
import json
import subprocess
from pathlib import Path
from types import ModuleType
from unittest.mock import Mock

import pytest
from assertpy import assert_that
from sbom_bundle import COMMIT

ROOT = Path(__file__).resolve().parents[2] / "scripts/ci/actions"


@pytest.fixture(name="mode")
def fixture_mode(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    """Load the mode module as the isolated entry points do, with no visibility."""
    monkeypatch.syspath_prepend(str(ROOT))
    for name in (
        "REPOSITORY_VISIBILITY",
        "REPOSITORY_PRIVATE",
        "ALLOWED_ENDPOINTS",
        "MODE",
        "SIGN",
        "CREATE_ATTESTATION",
        "VERIFICATION",
    ):
        monkeypatch.delenv(name, raising=False)
    return importlib.import_module("sbom_release_mode")


def visible(monkeypatch: pytest.MonkeyPatch, visibility: str, private: str) -> None:
    """Set the repository visibility the workflow passes from the event payload."""
    monkeypatch.setenv("REPOSITORY_VISIBILITY", visibility)
    monkeypatch.setenv("REPOSITORY_PRIVATE", private)


@pytest.mark.parametrize(
    ("visibility", "private", "expected"),
    [
        ("public", "false", "keyless"),
        ("private", "true", "github-attestation"),
        ("internal", "true", "github-attestation"),
    ],
)
def test_auto_follows_confirmed_visibility(
    mode: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    visibility: str,
    private: str,
    expected: str,
) -> None:
    """Only a confirmed public repository resolves auto to public Rekor."""
    visible(monkeypatch, visibility, private)
    assert_that(mode.resolve("auto")).is_equal_to(expected)


@pytest.mark.parametrize(
    ("visibility", "private"),
    [("", ""), ("public", ""), ("", "false"), ("public", "true"), ("private", "false")],
)
def test_auto_fails_closed_on_unknown_or_contradictory_visibility(
    mode: ModuleType, monkeypatch: pytest.MonkeyPatch, visibility: str, private: str
) -> None:
    """Missing or contradictory metadata never falls back to public Rekor."""
    visible(monkeypatch, visibility, private)
    with pytest.raises(mode.CheckError):
        mode.resolve("auto")


@pytest.mark.parametrize("requested", ["none", "", "Keyless", "cosign"])
def test_unknown_modes_are_refused(mode: ModuleType, requested: str) -> None:
    """none was removed: digest is the floor, and nothing unlisted is accepted."""
    with pytest.raises(mode.CheckError):
        mode.resolve(requested)


def test_private_repository_needs_explicit_public_opt_in(
    mode: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """keyless on a private repository fails; keyless-public is the opt-in."""
    visible(monkeypatch, "private", "true")
    with pytest.raises(mode.CheckError):
        mode.resolve("keyless")
    assert_that(mode.resolve("keyless-public")).is_equal_to("keyless-public")


def test_github_attestation_is_refused_for_a_public_repository(
    mode: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A public repository's attestations would go to public Rekor."""
    visible(monkeypatch, "public", "false")
    with pytest.raises(mode.CheckError):
        mode.resolve("github-attestation")
    assert_that(mode.resolve("digest")).is_equal_to("digest")


def test_unsigned_auto_is_digest_and_signed_modes_need_sign(mode: ModuleType) -> None:
    """sign: false records digests only and cannot claim a signing mode."""
    assert_that(mode.resolve("auto", sign=False)).is_equal_to("digest")
    with pytest.raises(mode.CheckError):
        mode.resolve("keyless-public", sign=False)


@pytest.mark.parametrize("verification", ["digest", "github-attestation"])
def test_private_modes_refuse_public_sigstore_endpoints(
    mode: ModuleType, monkeypatch: pytest.MonkeyPatch, verification: str
) -> None:
    """A caller allowlist cannot re-add public Sigstore to a private mode."""
    visible(monkeypatch, "private", "true")
    monkeypatch.setenv("VERIFICATION", verification)
    monkeypatch.setenv("ALLOWED_ENDPOINTS", "github.com:443 rekor.sigstore.dev:443")
    with pytest.raises(mode.CheckError):
        mode.resolve_env()
    monkeypatch.setenv("ALLOWED_ENDPOINTS", "github.com:443")
    assert_that(mode.resolve_env()).is_equal_to(verification)


def test_resolve_writes_the_mode_output(
    mode: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The validate job hands the resolved mode to the signing job."""
    visible(monkeypatch, "internal", "true")
    output = tmp_path / "output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    monkeypatch.setenv("VERIFICATION", "auto")
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    assert_that(mode.main(["x", "resolve"])).is_equal_to(0)
    lines = output.read_text(encoding="utf-8").splitlines()
    assert_that(lines[0]).starts_with("verification-mode<<EOF_")
    assert_that(lines[1:]).is_equal_to(["github-attestation", lines[0].split("<<")[1]])


def test_attest_failure_names_both_remedies(
    mode: ModuleType, capsys: pytest.CaptureFixture[str]
) -> None:
    """A plan or permission failure points to digest and keyless-public."""
    assert_that(mode.main(["x", "attest-failed"])).is_equal_to(1)
    err = capsys.readouterr().err
    assert_that(err.splitlines()).is_length(1)
    assert_that(err).contains("verification: digest", "verification: keyless-public")


@pytest.mark.parametrize(
    "entry",
    [
        "rekor.sigstore.dev.:443",
        "REKOR.SIGSTORE.DEV:443",
        "sigstore.dev:443",
        "*.dev:443",
        "*.sigstore.dev:443",
        "https://github.com:443",
        "github.com/path:443",
        "1.2.3.4:443",
        "[::1]:443",
        "github.com",
        "github.com:",
        "github.com:0443",
        "github.com:70000",
        "github.com:443\t",
        "git\x01hub.com:443",
        "-github.com:443",
        "github..com:443",
        "github.com..:443",
        "gith\u212aub.com:443",
        # Round 2 P2: legacy IPv4 notations the system parser accepts.
        "0x7f.0x1:443",
        "0177.0.0.1:443",
        "0177.1:443",
        "2130706433:443",
        "127.1:443",
        "0x7f.0.0.1:443",
        "1.2.3.0x4:443",
        "0X7F.0X1:443",
        "0x7f.0x1.:443",
    ],
)
def test_private_modes_refuse_ambiguous_or_public_endpoints(
    mode: ModuleType, monkeypatch: pytest.MonkeyPatch, entry: str
) -> None:
    """Only exact DNS host:port entries pass; nothing can re-add public Sigstore."""
    visible(monkeypatch, "private", "true")
    monkeypatch.setenv("VERIFICATION", "github-attestation")
    monkeypatch.setenv("ALLOWED_ENDPOINTS", f"github.com:443 {entry}")
    with pytest.raises(mode.CheckError):
        mode.resolve_env()


def test_private_modes_accept_exact_hosts(
    mode: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Exact names, any case, a trailing dot and newlines all pass.

    Hex-looking labels are fine where the last label is a real top-level domain.
    """
    visible(monkeypatch, "private", "true")
    monkeypatch.setenv("VERIFICATION", "digest")
    monkeypatch.setenv(
        "ALLOWED_ENDPOINTS",
        "github.com:443\nAPI.github.com.:443  mirror.example:8443"
        " 0x7f.example:443 mirror.0xcafe.io.:443",
    )
    assert_that(mode.resolve_env()).is_equal_to("digest")


def test_keyless_modes_leave_endpoints_to_the_caller(
    mode: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A keyless mode already reaches public Sigstore; its list is not narrowed."""
    visible(monkeypatch, "public", "false")
    monkeypatch.setenv("VERIFICATION", "keyless")
    monkeypatch.setenv("ALLOWED_ENDPOINTS", "rekor.sigstore.dev:443")
    assert_that(mode.resolve_env()).is_equal_to("keyless")


@pytest.mark.parametrize(
    "verification",
    ["none", "digest", "github-attestation", "keyless", "keyless-public", "bogus"],
)
def test_report_mode_refuses_any_verification_but_auto(
    mode: ModuleType, monkeypatch: pytest.MonkeyPatch, verification: str
) -> None:
    """Report mode never signs release assets, so it cannot promise a mode."""
    visible(monkeypatch, "public", "false")
    monkeypatch.setenv("MODE", "report")
    monkeypatch.setenv("VERIFICATION", verification)
    with pytest.raises(mode.CheckError):
        mode.resolve_env()


@pytest.mark.parametrize(
    ("event", "attest", "public"),
    [
        (("public", "false"), "true", True),
        (("public", "false"), "false", False),
        (("private", "true"), "true", False),
        (("public", ""), "false", False),
    ],
)
def test_report_mode_reaches_public_sigstore_only_for_a_public_attestation(
    mode: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    event: tuple[str, str],
    attest: str,
    public: bool,
) -> None:
    """A private or unconfirmed report keeps public Sigstore out of its allowlist."""
    visible(monkeypatch, *event)
    monkeypatch.setenv("MODE", "report")
    monkeypatch.setenv("CREATE_ATTESTATION", attest)
    monkeypatch.setenv("ALLOWED_ENDPOINTS", "rekor.sigstore.dev:443")
    if public:
        assert_that(mode.resolve_env()).is_equal_to("")
    else:
        with pytest.raises(mode.CheckError):
            mode.resolve_env()
    monkeypatch.setenv("ALLOWED_ENDPOINTS", "")
    assert_that(mode.resolve_env()).is_equal_to("")


@pytest.mark.parametrize(
    "event",
    [("public", "true"), ("private", "false"), ("public", ""), ("", ""), ("", "true")],
)
def test_report_attestation_refuses_unconfirmed_visibility(
    mode: ModuleType, monkeypatch: pytest.MonkeyPatch, event: tuple[str, str]
) -> None:
    """actions/attest signs publicly on visibility alone, so it never runs unconfirmed.

    Round 2 P1: the validate job used to pass these with the private preset
    while the attest step still chose public Sigstore from `visibility`.
    """
    visible(monkeypatch, *event)
    monkeypatch.setenv("MODE", "report")
    monkeypatch.setenv("CREATE_ATTESTATION", "true")
    with pytest.raises(mode.CheckError):
        mode.resolve_env()
    # Without an attestation there is nothing to sign: report mode still runs.
    monkeypatch.setenv("CREATE_ATTESTATION", "false")
    assert_that(mode.resolve_env()).is_equal_to("")


@pytest.mark.parametrize(
    ("event", "endpoints"),
    [
        (("public", "false"), ""),
        (("private", "true"), "github.com:443"),
        (("internal", "true"), ""),
    ],
)
def test_report_attestation_runs_on_confirmed_visibility(
    mode: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    event: tuple[str, str],
    endpoints: str,
) -> None:
    """A consistent payload still attests in report mode."""
    visible(monkeypatch, *event)
    monkeypatch.setenv("MODE", "report")
    monkeypatch.setenv("CREATE_ATTESTATION", "true")
    monkeypatch.setenv("ALLOWED_ENDPOINTS", endpoints)
    assert_that(mode.resolve_env()).is_equal_to("")


@pytest.mark.parametrize("verification", ["digest", "keyless-public", "keyless"])
def test_an_empty_mode_is_report_mode(
    mode: ModuleType, monkeypatch: pytest.MonkeyPatch, verification: str
) -> None:
    """MODE='' runs the report job, so it gets report-mode validation (Round 2 P2).

    validate-sbom-mode.sh and the sbom job's condition both read an empty mode
    as report; the resolver used to check it as release-assets instead.
    """
    visible(monkeypatch, "public", "false")
    monkeypatch.setenv("MODE", "")
    monkeypatch.setenv("VERIFICATION", verification)
    with pytest.raises(mode.CheckError):
        mode.resolve_env()


def test_an_empty_mode_keeps_public_sigstore_out_of_a_private_report(
    mode: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A private report with MODE='' cannot append a Rekor endpoint."""
    visible(monkeypatch, "private", "true")
    monkeypatch.setenv("MODE", "")
    monkeypatch.setenv("CREATE_ATTESTATION", "true")
    monkeypatch.setenv("ALLOWED_ENDPOINTS", "rekor.sigstore.dev:443")
    with pytest.raises(mode.CheckError):
        mode.resolve_env()
    monkeypatch.setenv("VERIFICATION", "keyless-public")
    with pytest.raises(mode.CheckError):
        mode.resolve_env()
    monkeypatch.delenv("VERIFICATION")
    monkeypatch.setenv("ALLOWED_ENDPOINTS", "")
    assert_that(mode.resolve_env()).is_equal_to("")


def test_an_absent_mode_is_release_assets(
    mode: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The uploader sets no MODE; it keeps resolving a release mode."""
    visible(monkeypatch, "private", "true")
    monkeypatch.setenv("VERIFICATION", "digest")
    assert_that(mode.resolve_env()).is_equal_to("digest")


def test_report_mode_refuses_a_malformed_create_attestation(
    mode: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A flag that is neither true nor false fails closed."""
    monkeypatch.setenv("MODE", "report")
    monkeypatch.setenv("CREATE_ATTESTATION", "yes")
    with pytest.raises(mode.CheckError):
        mode.resolve_env()


def tag_runs(head: str, *, tag: str = "v1.2.3") -> Mock:
    """Return a subprocess.run stub: gh resolves the tag, git reports HEAD."""

    def run(command: list[str], **_: object) -> Mock:
        if command[0].endswith("/run-gh"):
            assert_that(command[2]).ends_with(f"/git/ref/tags/{tag}")
            target = {"type": "commit", "sha": COMMIT}
            body = json.dumps({"ref": f"refs/tags/{tag}", "object": target})
            return Mock(returncode=0, stdout=body.encode(), stderr=b"")
        assert_that(command[:2]).is_equal_to(["git", "rev-parse"])
        return Mock(returncode=0, stdout=f"{head}\n".encode(), stderr=b"")

    return Mock(side_effect=run)


@pytest.mark.parametrize("tag", ["v1.2.3", "refs/tags/v1.2.3"])
def test_check_tag_accepts_the_exact_tag_commit(
    mode: ModuleType, monkeypatch: pytest.MonkeyPatch, tag: str
) -> None:
    """HEAD equal to the commit refs/tags/<tag> names on GitHub passes."""
    monkeypatch.setenv("RELEASE_TAG", tag)
    monkeypatch.setattr(subprocess, "run", tag_runs(COMMIT))
    assert_that(mode.main(["x", "check-tag"])).is_equal_to(0)


def test_check_tag_refuses_a_branch_shadowing_the_tag(
    mode: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A checkout of another commit (a same-named branch) never gets signed."""
    monkeypatch.setenv("RELEASE_TAG", "v1.2.3")
    monkeypatch.setattr(subprocess, "run", tag_runs("c" * 40))
    assert_that(mode.main(["x", "check-tag"])).is_equal_to(1)
    assert_that(capsys.readouterr().err).contains("refusing to scan and sign")


def test_check_tag_refuses_an_invalid_tag(
    mode: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A tag git would refuse fails before any gh call."""
    monkeypatch.setenv("RELEASE_TAG", "-v1")
    run = Mock()
    monkeypatch.setattr(subprocess, "run", run)
    assert_that(mode.main(["x", "check-tag"])).is_equal_to(1)
    run.assert_not_called()

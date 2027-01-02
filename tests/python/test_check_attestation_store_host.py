# SPDX-License-Identifier: MIT
"""Tests for ``scripts/ci/maintenance/check-attestation-store-host.py`` (#1644).

The fixtures are trimmed, synthetic copies of a ``releases/latest`` answer and
an ``attestations/{digest}`` answer for the GitHub CLI; the signed query
strings of the real bundle URLs are replaced with ``sig=REDACTED``.
"""

from __future__ import annotations

import copy
import json
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from assertpy import assert_that

SCRIPT_PATH = "scripts/ci/maintenance/check-attestation-store-host.py"
FIXTURES = Path("attestation-store")
STORE = "tmaproduction.blob.core.windows.net"


@pytest.fixture(name="check")
def fixture_check(load_script: Callable[[str], ModuleType]) -> ModuleType:
    """Load the check without running it."""
    return load_script(SCRIPT_PATH)


@pytest.fixture(name="release")
def fixture_release(fixtures_dir: Path) -> dict[str, Any]:
    """Return a fresh copy of the release fixture."""
    result: dict[str, Any] = json.loads(
        (fixtures_dir / FIXTURES / "release.json").read_text("utf-8"),
    )
    return result


@pytest.fixture(name="answer")
def fixture_answer(fixtures_dir: Path) -> dict[str, Any]:
    """Return a fresh copy of the attestations fixture."""
    result: dict[str, Any] = json.loads(
        (fixtures_dir / FIXTURES / "attestations.json").read_text("utf-8"),
    )
    return result


def _run(
    check: ModuleType,
    release: Any,
    answers: list[Any],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> tuple[int, str, Path]:
    """Run the CLI on documents written to files.

    Returns:
        Exit code, stderr and the issue-body path.
    """
    release_file = tmp_path / "release.json"
    release_file.write_text(json.dumps(release), encoding="utf-8")
    files = []
    for index, document in enumerate(answers):
        path = tmp_path / f"a{index}.json"
        path.write_text(json.dumps(document), encoding="utf-8")
        files.append(str(path))
    body = tmp_path / "body.md"
    code = check.main(
        argv=[
            "--release",
            str(release_file),
            "--issue-body",
            str(body),
            "--attestations",
            *files,
        ],
    )
    return code, capsys.readouterr().err, body


def test_fixture_matches_the_preset(
    check: ModuleType,
    release: dict[str, Any],
    answer: dict[str, Any],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Every bundle_url on the preset host: exit 0, no issue body."""
    code, err, body = _run(check, release, [answer, answer], tmp_path, capsys)

    assert_that(code).is_equal_to(0)
    assert_that(err).contains(STORE, "4 attestation(s), 0 with an inline bundle only")
    assert_that(body.exists()).is_false()


def test_expected_host_comes_from_the_snapshot_group(check: ModuleType) -> None:
    """The expected host is the attestation-store group's one entry, less the port."""
    snapshot = json.loads(check.PRESETS.read_text("utf-8"))

    assert_that(check.PRESETS.name).is_equal_to("presets.json")
    assert_that(snapshot["groups"]["attestation-store"]).is_equal_to([f"{STORE}:443"])
    assert_that(check.expected_host()).is_equal_to(STORE)


def test_another_host_is_a_mismatch_with_a_deterministic_body(
    check: ModuleType,
    release: dict[str, Any],
    answer: dict[str, Any],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A bundle_url elsewhere: exit 1, both hosts listed, no signed query."""
    moved = copy.deepcopy(answer)
    moved["attestations"][1][
        "bundle_url"
    ] = "https://elsewhere.example/a.json?sig=SECRET"

    code, err, body = _run(check, release, [moved], tmp_path, capsys)
    first = body.read_text("utf-8")
    release["tag_name"] = "v9.9.9"
    _run(check, release, [moved], tmp_path, capsys)

    assert_that(code).is_equal_to(1)
    assert_that(err).contains("elsewhere.example").does_not_contain("SECRET")
    assert_that(first).starts_with(check.ISSUE_MARKER)
    assert_that(first).contains(f"- `{STORE}`", "- `elsewhere.example`")
    assert_that(first).does_not_contain("SECRET").does_not_contain("v2.105.0")
    assert_that(body.read_text("utf-8")).is_equal_to(first)


def test_inline_bundles_only_is_a_mismatch(
    check: ModuleType,
    release: dict[str, Any],
    answer: dict[str, Any],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """No bundle_url at all means the host is unneeded: exit 1."""
    for attestation in answer["attestations"]:
        attestation["bundle_url"] = None
        attestation["bundle"] = {"mediaType": "application/vnd.dev.sigstore.bundle"}

    code, _, body = _run(check, release, [answer], tmp_path, capsys)

    assert_that(code).is_equal_to(1)
    assert_that(body.read_text("utf-8")).contains(check.INLINE_ONLY)


def test_inline_bundles_beside_urls_on_the_host_match(
    check: ModuleType,
    release: dict[str, Any],
    answer: dict[str, Any],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """One inline bundle and one bundle_url on the host: no drift, exit 0."""
    answer["attestations"][0]["bundle_url"] = None
    answer["attestations"][0]["bundle"] = {
        "mediaType": "application/vnd.dev.sigstore.bundle.v0.3+json",
    }

    code, err, body = _run(check, release, [answer], tmp_path, capsys)

    assert_that(code).is_equal_to(0)
    assert_that(err).contains("2 attestation(s), 1 with an inline bundle only")
    assert_that(body.exists()).is_false()


@pytest.mark.parametrize(
    ("document", "message"),
    [
        pytest.param([], "not a JSON object", id="not-an-object"),
        pytest.param({}, "no `attestations` list", id="no-list"),
        pytest.param({"attestations": ["x"]}, "not an object", id="bad-entry"),
        pytest.param(
            {"attestations": [{"bundle_url": 5}]},
            "not a string",
            id="non-string-url",
        ),
        pytest.param(
            {
                "attestations": [
                    {"bundle_url": "http://tmaproduction.blob.core.windows.net/a"}
                ]
            },
            "not an https URL",
            id="plain-http",
        ),
        pytest.param({"attestations": []}, "no attestation found", id="empty"),
        pytest.param(
            {"attestations": [{}]},
            "neither bundle_url nor bundle",
            id="no-bundle-data",
        ),
        pytest.param(
            {"attestations": [{"bundle_url": None, "bundle": None}]},
            "neither bundle_url nor bundle",
            id="null-bundle-data",
        ),
        pytest.param(
            {"attestations": [{"bundle_url": "", "bundle": {"x": 1}}]},
            "neither bundle_url nor bundle",
            id="not-a-sigstore-bundle",
        ),
        pytest.param(
            {"attestations": [{"bundle_url": "https://bad_host.example/a"}]},
            "not a plain DNS name",
            id="underscore-host",
        ),
        pytest.param(
            {"attestations": [{"bundle_url": "https://10.0.0.1/a"}]},
            "not a plain DNS name",
            id="ip-address",
        ),
        pytest.param(
            {"attestations": [{"bundle_url": f"https://{STORE}:8443/a"}]},
            "not a plain DNS name on port 443",
            id="other-port",
        ),
        pytest.param(
            {"attestations": [{"bundle_url": "https://[::1/a"}]},
            "not a parseable URL",
            id="unparseable",
        ),
    ],
)
def test_unrecognised_answers_fail_closed(
    check: ModuleType,
    document: Any,
    message: str,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """An answer the check cannot trust is an error (2), never a mismatch."""
    release = {"tag_name": "v1.0.0", "assets": []}

    code, err, body = _run(check, release, [document], tmp_path, capsys)

    assert_that(code).is_equal_to(2)
    assert_that(err).contains(message)
    assert_that(err).does_not_contain("/a")
    assert_that(body.exists()).is_false()


@pytest.mark.parametrize(
    "release_document",
    [
        pytest.param({}, id="no-tag"),
        pytest.param({"tag_name": "v1", "assets": None}, id="no-assets"),
    ],
)
def test_unrecognised_release_fails_closed(
    check: ModuleType,
    release_document: dict[str, Any],
    answer: dict[str, Any],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A release document the check cannot read is an error (2)."""
    code, _, _ = _run(check, release_document, [answer], tmp_path, capsys)

    assert_that(code).is_equal_to(2)


def _snapshot(tmp_path: Path, store: list[str]) -> Path:
    """Write a presets.json whose attestation-store group lists ``store``."""
    presets = tmp_path / "presets.json"
    presets.write_text(
        json.dumps({"groups": {"attestation-store": store}}),
        encoding="utf-8",
    )
    return presets


def test_a_group_with_two_hosts_fails_closed(check: ModuleType, tmp_path: Path) -> None:
    """A snapshot whose attestation-store group lists two hosts is an error."""
    presets = _snapshot(tmp_path, ["a.example:443", "b.example:443"])

    assert_that(check.expected_host).raises(check.StoreCheckError).when_called_with(
        presets,
    ).contains("2 hosts, not 1")


def test_a_preset_host_that_is_no_dns_name_fails_closed(
    check: ModuleType,
    tmp_path: Path,
) -> None:
    """A snapshot whose one host is not a plain DNS name is an error."""
    presets = _snapshot(tmp_path, ["*.example:443"])

    assert_that(check.expected_host).raises(check.StoreCheckError).when_called_with(
        presets,
    ).contains("lists '*.example:443'")


def test_a_missing_or_empty_group_fails_closed(
    check: ModuleType,
    tmp_path: Path,
) -> None:
    """A snapshot without the group, or with an empty one, is an error."""
    missing = tmp_path / "missing.json"
    missing.write_text(json.dumps({"groups": {}}), encoding="utf-8")

    assert_that(check.expected_host).raises(check.StoreCheckError).when_called_with(
        missing,
    ).contains("reading the presets failed", "has no group attestation-store")
    assert_that(check.expected_host).raises(check.StoreCheckError).when_called_with(
        _snapshot(tmp_path, []),
    ).contains("not a non-empty list")
    assert_that(check.expected_host).raises(check.StoreCheckError).when_called_with(
        tmp_path / "absent.json",
    ).contains("could not read")


def test_usage_error_is_exit_two(check: ModuleType) -> None:
    """A missing required argument exits 2, never 1."""
    assert_that(check.main(argv=["--release", "x.json"])).is_equal_to(2)

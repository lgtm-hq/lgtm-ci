# SPDX-License-Identifier: MIT
"""Tests for ``scripts/ci/lib/apt_pin.py`` (#1993).

ai-skills run 51021784443 failed on an AWS runner whose
``/etc/apt/apt-mirrors.txt`` named a regional EC2 mirror and the Canonical
hosts on :443, none of them in the job's block-mode allow list. These tests
prove the pinned list names only allowed hosts, in the helper's order, and
that nothing is pinned without proof of block mode.
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from pathlib import Path
from types import ModuleType

import pytest
from assertpy import assert_that

PIN_PATH = "scripts/ci/lib/apt_pin.py"
# /etc/apt/apt-mirrors.txt on the AWS us-west-2 runner of run 51021784443,
# reconstructed from the order apt tried the hosts.
AWS_LIST = (
    "http://us-west-2.ec2.archive.ubuntu.com/ubuntu/\tpriority:1\n"
    "https://archive.ubuntu.com/ubuntu/\tpriority:2\n"
    "https://security.ubuntu.com/ubuntu/\tpriority:3\n"
)
AZURE_LIST = "http://azure.archive.ubuntu.com/ubuntu/\tpriority:1\n"
# The allow list of the failing job (reusable-site-quality, test-allowed-endpoints).
SITE_ENDPOINTS = (
    "github.com:443 archive.ubuntu.com:80 security.ubuntu.com:80"
    " azure.archive.ubuntu.com:80 azure.archive.ubuntu.com:443"
    " packages.microsoft.com:443"
)
PLAYWRIGHT_ENDPOINTS = (
    "archive.ubuntu.com:80 archive.ubuntu.com:443 azure.archive.ubuntu.com:80"
    " security.ubuntu.com:80 security.ubuntu.com:443"
)


@pytest.fixture(name="pin")
def fixture_pin(load_script: Callable[[str], ModuleType]) -> ModuleType:
    """Load ``apt_pin`` without running anything."""
    return load_script(PIN_PATH)


def _agent(tmp_path: Path, policy: str = "block", endpoints: str = "") -> Path:
    """Write a harden-runner agent configuration and return its path."""
    path = tmp_path / "agent.json"
    data = {"egress_policy": policy, "allowed_endpoints": endpoints}
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def test_aws_list_is_pinned_to_the_allowed_hosts(
    pin: ModuleType, tmp_path: Path
) -> None:
    """The failing runner's list becomes the two allowed :80 hosts."""
    data, line = pin.plan(
        AWS_LIST, _agent(tmp_path, endpoints=SITE_ENDPOINTS), "x86_64"
    )
    assert_that(data).is_not_none()
    assert_that(pin.mirror_uris(data.decode())).is_equal_to(
        [
            "http://azure.archive.ubuntu.com/ubuntu",
            "http://archive.ubuntu.com/ubuntu",
        ],
    )
    assert_that(line).contains("us-west-2.ec2.archive.ubuntu.com")


def test_every_line_carries_a_priority(pin: ModuleType, tmp_path: Path) -> None:
    """apt orders equal priorities at random, so each line has its own."""
    config = _agent(tmp_path, endpoints=PLAYWRIGHT_ENDPOINTS)
    data, _ = pin.plan(AWS_LIST, config, "x86_64")
    lines = [ln for ln in data.decode().splitlines() if not ln.startswith("#")]
    assert_that(lines).is_equal_to(
        [
            "https://archive.ubuntu.com/ubuntu\tpriority:1",
            "http://azure.archive.ubuntu.com/ubuntu\tpriority:2",
            "http://archive.ubuntu.com/ubuntu\tpriority:3",
        ],
    )


def test_no_disallowed_host_is_ever_listed(pin: ModuleType, tmp_path: Path) -> None:
    """Only exact allowed host:port pairs reach the list."""
    config = _agent(tmp_path, endpoints="azure.archive.ubuntu.com:80 github.com:443")
    data, _ = pin.plan(AWS_LIST, config, "x86_64")
    assert_that(pin.mirror_uris(data.decode())).is_equal_to(
        ["http://azure.archive.ubuntu.com/ubuntu"],
    )


def test_a_list_already_pinned_is_left_alone(pin: ModuleType, tmp_path: Path) -> None:
    """A second run in the same job writes nothing."""
    config = _agent(tmp_path, endpoints=SITE_ENDPOINTS)
    data, _ = pin.plan(AWS_LIST, config, "x86_64")
    again, line = pin.plan(data.decode(), config, "x86_64")
    assert_that(again).is_none()
    assert_that(line).starts_with("apt mirror list already names")


def test_an_azure_list_still_gains_the_allowed_fallback(
    pin: ModuleType,
    tmp_path: Path,
) -> None:
    """Azure runners keep their mirror first and get the other allowed host."""
    data, _ = pin.plan(AZURE_LIST, _agent(tmp_path, endpoints=SITE_ENDPOINTS), "x86_64")
    assert_that(pin.mirror_uris(data.decode())[0]).is_equal_to(
        "http://azure.archive.ubuntu.com/ubuntu",
    )


@pytest.mark.parametrize(
    ("policy", "endpoints", "machine", "reason"),
    [
        ("audit", SITE_ENDPOINTS, "x86_64", "egress enforcement not proven"),
        ("block", "github.com:443", "x86_64", "allows no target archive host"),
        ("block", SITE_ENDPOINTS, "aarch64", "ports sources left as they are"),
    ],
)
def test_nothing_is_pinned_without_proof(
    pin: ModuleType,
    tmp_path: Path,
    policy: str,
    endpoints: str,
    machine: str,
    reason: str,
) -> None:
    """Audit mode, no archive host, or an arm64 runner leaves the list alone."""
    data, line = pin.plan(AWS_LIST, _agent(tmp_path, policy, endpoints), machine)
    assert_that(data).is_none()
    assert_that(line).contains(reason)


def test_missing_agent_config_pins_nothing(pin: ModuleType, tmp_path: Path) -> None:
    """Without harden-runner the image's list stays."""
    data, line = pin.plan(AWS_LIST, tmp_path / "absent.json", "x86_64")
    assert_that(data).is_none()
    assert_that(line).contains("no harden-runner config")


def test_mirror_uris_skips_comments_blanks_and_tags(pin: ModuleType) -> None:
    """Only the URI of each entry line counts."""
    text = "# header\n\nhttp://a.example/ubuntu\tpriority:1\n  \n"
    assert_that(pin.mirror_uris(text)).is_equal_to(["http://a.example/ubuntu"])


def _run(
    pin: ModuleType,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    mirror: Path,
    endpoints: str = SITE_ENDPOINTS,
) -> tuple[int, Path]:
    """Run ``main`` against test hooks and return its code and output path."""
    monkeypatch.setenv(
        "LGTM_CI_APT_EGRESS_CONFIG", str(_agent(tmp_path, endpoints=endpoints))
    )
    monkeypatch.setenv("LGTM_CI_APT_MACHINE", "x86_64")
    output = tmp_path / "out.txt"
    code = pin.main(["--mirror-file", str(mirror), "--output", str(output)])
    return code, output


def test_main_writes_the_list_and_exits_zero(
    pin: ModuleType,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A due pin writes ``--output`` and logs one ``[apt]`` line."""
    mirror = tmp_path / "apt-mirrors.txt"
    mirror.write_text(AWS_LIST, encoding="utf-8")
    code, output = _run(pin, tmp_path, monkeypatch, mirror)
    assert_that(code).is_equal_to(pin.EXIT_PIN)
    assert_that(output.read_text(encoding="utf-8")).contains("azure.archive.ubuntu.com")
    assert_that(capsys.readouterr().out).starts_with("[apt] pinned the apt mirror list")


def test_main_exits_three_when_nothing_is_due(
    pin: ModuleType,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """No archive host allowed: no output file, exit 3."""
    mirror = tmp_path / "apt-mirrors.txt"
    mirror.write_text(AWS_LIST, encoding="utf-8")
    code, output = _run(pin, tmp_path, monkeypatch, mirror, endpoints="github.com:443")
    assert_that(code).is_equal_to(pin.EXIT_UNCHANGED)
    assert_that(output.exists()).is_false()


def test_main_refuses_a_symlinked_mirror_file(
    pin: ModuleType,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A symlink is not followed; the list is left as it is."""
    real = tmp_path / "real.txt"
    real.write_text(AWS_LIST, encoding="utf-8")
    link = tmp_path / "apt-mirrors.txt"
    os.symlink(real, link)
    code, output = _run(pin, tmp_path, monkeypatch, link)
    assert_that(code).is_equal_to(pin.EXIT_UNCHANGED)
    assert_that(output.exists()).is_false()
    assert_that(capsys.readouterr().out).contains("cannot read it")


def test_main_refuses_an_oversized_mirror_file(
    pin: ModuleType,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A list larger than the cap is not read whole."""
    mirror = tmp_path / "apt-mirrors.txt"
    mirror.write_bytes(b"#" * (pin.MAX_MIRROR_FILE_BYTES + 1))
    code, _ = _run(pin, tmp_path, monkeypatch, mirror)
    assert_that(code).is_equal_to(pin.EXIT_UNCHANGED)


def test_main_reports_usage_errors(pin: ModuleType) -> None:
    """A missing required argument is a usage error."""
    assert_that(pin.main(["--output", "x"])).is_equal_to(pin.EXIT_USAGE)

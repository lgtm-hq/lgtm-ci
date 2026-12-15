# SPDX-License-Identifier: MIT
"""Check both action entry points with only synthetic environment variables."""

import json
import os
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest
from assertpy import assert_that

ACTIONS = Path(__file__).resolve().parents[3] / "scripts/ci/actions"


def run_action(
    platform: str, inputs: dict[str, str]
) -> subprocess.CompletedProcess[str]:
    """Run the actual shell wrapper with the interpreter running pytest."""
    return subprocess.run(
        ["bash", str(ACTIONS / f"notify-{platform}.sh")],
        env={"PATH": os.environ["PATH"], "PYTHON": sys.executable, **inputs},
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.parametrize("platform", ["slack", "discord"])
@pytest.mark.parametrize(
    ("changes", "error"),
    [
        ({"STATUS": ""}, "STATUS is required"),
        ({"TITLE": ""}, "TITLE is required"),
        ({"STATUS": "bogus"}, "invalid status 'bogus'"),
        ({}, "WEBHOOK_URL is required"),
        ({"FIELDS": "oops", "DRY_RUN": "true"}, "invalid fields line"),
    ],
)
def test_invalid_inputs(
    inputs: dict[str, str], platform: str, changes: dict[str, str], error: str
) -> None:
    """Missing inputs, unsupported statuses and malformed fields fail early."""
    result = run_action(platform=platform, inputs=inputs | changes)
    assert_that(result.returncode).is_equal_to(1)
    assert_that(result.stderr).contains(error)
    assert_that(result.stdout).is_empty()


@pytest.mark.parametrize("platform", ["slack", "discord"])
def test_dry_run(inputs: dict[str, str], platform: str, tmp_path: Path) -> None:
    """The wrappers render valid failure JSON and append delivered=false."""
    path = tmp_path / "output"
    path.write_text("before=yes\n", encoding="utf-8")
    inputs.update(
        DRY_RUN="true",
        GITHUB_OUTPUT=str(path),
        STATUS="failure",
        MESSAGE="broke",
        FIELDS="Environment: production\nVersion=1.2.3",
    )
    result = run_action(platform=platform, inputs=inputs)
    assert_that(result.returncode).is_zero()
    assert_that(result.stderr).contains("dry-run enabled")
    assert_that(path.read_text(encoding="utf-8")).is_equal_to(
        "before=yes\ndelivered=false\n"
    )
    body = json.loads(result.stdout)
    link = "https://github.com/test-org/test-repo/actions/runs/12345"
    if platform == "slack":
        card = body["attachments"][0]
        assert_that(card["color"]).is_equal_to("#cf222e")
        assert_that(card["blocks"][2]["fields"]).is_length(2)
        assert_that(card["blocks"][-1]["elements"][0]["text"]).contains(
            link, "test-org/test-repo", "test-user"
        )
    else:
        embed = body["embeds"][0]
        assert_that(embed["color"]).is_equal_to(13574702)
        assert_that(embed["description"]).is_equal_to("broke")
        assert_that(embed["url"]).is_equal_to(link)
        assert_that([field["name"] for field in embed["fields"]]).is_equal_to(
            ["Environment", "Version", "Repository", "Ref", "Actor"]
        )


@pytest.mark.parametrize("platform", ["slack", "discord"])
def test_dry_run_flag(
    cli: ModuleType, platform: str, output: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The CLI flag skips delivery even when a URL is configured."""
    monkeypatch.setenv("WEBHOOK_URL", "https://example.invalid/")
    monkeypatch.setattr(cli.deliver, "send", lambda **_: pytest.fail("unexpected POST"))
    assert_that(cli.main(["--platform", platform, "--dry-run"])).is_zero()
    assert_that(output.read_text(encoding="utf-8")).is_equal_to("delivered=false\n")

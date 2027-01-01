# SPDX-License-Identifier: MIT
"""Only a documented name loosens a check; no other variable of a job does (#2207)."""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml
from assertpy import assert_that
from publisher_run import PROJECT_ROOT

ACTIONS = PROJECT_ROOT / ".github/actions"
SCRIPTS = PROJECT_ROOT / "scripts/ci"
DOCUMENTED = "LGTM_CI_ALLOW_UNVERIFIED"
GUARD = "Refuse a diverging tooling-ref"
#: The steps that guard something, and what a job must not decide about them.
GUARDS = {
    ("checkout-and-harden", GUARD): ("TOOLING_DIR",),
    ("checkout-and-harden", "Pin apt mirrors to allowed hosts"): (
        "APT_MIRROR_FILE",
        "APT_PIN_TEST_MODE",
        "LGTM_CI_APT_EGRESS_CONFIG",
        "LGTM_CI_APT_MACHINE",
    ),
}


def _step(action: str, name: str) -> dict[str, Any]:
    """Return a step of an action."""
    text = (ACTIONS / action / "action.yml").read_text("utf-8")
    steps = yaml.safe_load(text)["runs"]["steps"]
    (found,) = [step for step in steps if step.get("name") == name]
    return dict(found)


def test_one_name_allows_an_unverified_download() -> None:
    """A second name would be a switch that nobody can look up."""
    names = set()
    for path in SCRIPTS.rglob("*"):
        if path.suffix in (".sh", ".py"):
            text = path.read_text("utf-8")
            names.update(re.findall(r"\b[A-Z_]*UNVERIFIED\b", text))
    assert_that(names).is_equal_to({DOCUMENTED})
    pins = PROJECT_ROOT / "docs/contract/supplier-pins.md"
    assert_that(pins.read_text("utf-8")).contains(DOCUMENTED)


@pytest.mark.parametrize("guard", GUARDS, ids=": ".join)
def test_a_guard_sets_its_own_names(guard: tuple[str, str]) -> None:
    """The step's ``env:`` wins over the variables of the caller's job."""
    env = _step(*guard)["env"]
    assert_that({name: env.get(name) for name in GUARDS[guard]}).is_equal_to(
        dict.fromkeys(GUARDS[guard], "")
    )


def _commit(folder: Path, text: str) -> str:
    """Make a repository with one commit and return its name."""
    folder.mkdir(parents=True)
    (folder / "file").write_text(text, "utf-8")
    who = ["-c", "user.name=a", "-c", "user.email=a@example.com"]
    quiet = ["-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null"]
    for words in (["init", "-q"], ["add", "."], [*who, *quiet, "commit", "-qm", "a"]):
        subprocess.run(["git", *words], cwd=folder, check=True, capture_output=True)
    done = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=folder, check=True, capture_output=True
    )
    return done.stdout.decode().strip()


@pytest.mark.parametrize("same", [True, False], ids=["the same", "another"])
def test_the_checkout_itself_is_compared(tmp_path: Path, same: bool) -> None:
    """Whatever variables the job has."""
    used = _commit(tmp_path / ".lgtm-ci-tooling", "used")
    other = _commit(tmp_path / "other", "other")
    step = {name: str(value) for name, value in _step(*[*GUARDS][0])["env"].items()}
    step |= {
        "TOOLING_REF_OVERRIDE": "a-branch",
        "WORKFLOW_SHA": used if same else other,
        "ALLOW_DIVERGENCE": "false",
    }
    job = {"PATH": os.environ["PATH"], "TOOLING_DIR": "other"}
    done = subprocess.run(
        ["bash", str(ACTIONS / "checkout-and-harden/check-tooling-ref-divergence.sh")],
        cwd=tmp_path,
        env=job | step,
        capture_output=True,
        text=True,
        check=False,
    )
    assert_that(done.returncode).described_as(done.stdout).is_equal_to(int(not same))

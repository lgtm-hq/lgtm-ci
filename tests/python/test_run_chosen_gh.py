# SPDX-License-Identifier: MIT
"""The launcher for the scripts whose callers may name another gh (#2183)."""

from __future__ import annotations

from pathlib import Path

import pytest
from assertpy import assert_that
from gh_recorder import Recorder

ROOT = Path(__file__).resolve().parents[2]
CI = ROOT / "scripts/ci"
BASH_UNDER_TEST = "scripts/ci/lib/github/run-chosen-gh"
RUN_GH = str(CI / "lib/github/run-gh")
SERVERS = ("https://github.com", "https://acme.ghe.com", "https://git.example.com")


@pytest.fixture(name="gh")
def fixture_gh(tmp_path: Path) -> Recorder:
    """Return the stand-in for ``gh``."""
    return Recorder(tmp_path)


@pytest.mark.parametrize("server", SERVERS)
def test_only_the_scripts_that_had_it_take_another_gh(
    gh: Recorder, server: str
) -> None:
    """Everywhere else ``GH_CMD`` means nothing, as before."""
    gh.program("other", "#!/bin/sh\necho other $GH_HOST $*\n")
    env = {"GH_CMD": "other", "chosen_gh": "other", "GITHUB_SERVER_URL": server}
    assert_that(gh.run(RUN_GH, "api", "x", **env)).is_length(1)
    chosen = str(ROOT / BASH_UNDER_TEST)
    assert_that(gh.run(chosen, "api", "x y", **env)).is_empty()
    host = "" if server == SERVERS[0] else server[8:]
    assert_that(gh.said.split()).is_equal_to(f"other {host} api x y".split())
    del env["GH_CMD"]
    assert_that(gh.run(chosen, "api", "x y", **env)[0].words).is_equal_to(
        ["api", "x y"]
    )
    readers = {
        path.name
        for path in CI.rglob("*.sh")
        if "run-chosen-gh" in path.read_text("utf-8")
    }
    assert_that(readers).is_equal_to(
        {
            "detect-channels.sh",
            "download-artifacts.sh",
            "record-recovery.sh",
            "redispatch-homebrew.sh",
            "resolve-tag.sh",
            "verify-artifacts.sh",
            "verify-recovery-artifacts.sh",
        }
    )

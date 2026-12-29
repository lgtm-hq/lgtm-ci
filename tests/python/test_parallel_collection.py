# SPDX-License-Identifier: MIT
"""A parallel run must collect every test that a serial run collects (#2089).

pytest-xdist compares its workers with each other only. A test that every
worker leaves out, because of an environment variable for example, would
disappear without a failure.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from collections import Counter
from pathlib import Path

import pytest
from assertpy import assert_that

# A child process with the first two would think it is a worker, or would read
# options twice. Measuring a second collection only costs time.
DROPPED_ENV = ("PYTEST_XDIST_", "PYTEST_ADDOPTS", "COVERAGE_PROCESS_")


def run_pytest(cwd: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    """Run pytest in a child process that does not know it has a parent run."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(DROPPED_ENV)}
    return subprocess.run(
        [sys.executable, "-m", "pytest", *arguments],
        env=env,
        cwd=cwd,
        text=True,
        capture_output=True,
        check=False,
        timeout=300,
    )


def selection(config: pytest.Config) -> list[str]:
    """Return the options and paths that decide which tests this run collects."""
    options = config.option
    chosen = ["-k", options.keyword, "-m", options.markexpr]
    if config.getoption("lf", default=False):
        chosen.append("--lf")
    for name in ("ignore", "ignore_glob", "deselect"):
        for value in getattr(options, name) or ():
            chosen.append(f"--{name.replace('_', '-')}={value}")
    return [*chosen, *config.args]


def test_this_run_collects_what_a_serial_run_collects(
    request: pytest.FixtureRequest,
) -> None:
    """Each worker holds the whole collection, so any one of them can compare."""
    config = request.config
    serial = run_pytest(
        config.invocation_params.dir,
        *("-n", "0", "--collect-only", "-q", "--color=no", "--disable-warnings"),
        *selection(config),
    )

    assert_that(serial.returncode).described_as(serial.stdout + serial.stderr).is_zero()
    expected = Counter(line for line in serial.stdout.splitlines() if "::" in line)
    collected = Counter(item.nodeid for item in request.session.items)
    assert_that(expected - collected).described_as("missing here").is_empty()
    assert_that(collected - expected).described_as("only here").is_empty()


@pytest.mark.parametrize(("workers", "code"), [("0", 0), ("2", 1)])
def test_a_test_that_every_worker_drops_is_reported(
    tmp_path: Path, workers: str, code: int
) -> None:
    """The comparison above fails when only the workers leave a test out."""
    shutil.copy(__file__, tmp_path / "test_compare.py")
    (tmp_path / "test_sample.py").write_text(
        "import os\n"
        "def test_kept(): pass\n"
        "if 'PYTEST_XDIST_WORKER' not in os.environ:\n"
        "    def test_dropped(): pass\n",
        encoding="utf-8",
    )

    result = run_pytest(
        tmp_path, "-n", workers, "-p", "no:cacheprovider", "-k", "serial or sample"
    )

    assert_that(result.returncode).described_as(result.stdout).is_equal_to(code)
    if code:
        assert_that(result.stdout).contains("missing here", "::test_dropped")

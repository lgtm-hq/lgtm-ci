# SPDX-License-Identifier: MIT
"""Tests for scripts/ci/lib/testing/pytest_junit_probe.py (#1833).

Each test runs the probe with this environment's real pytest against a
throwaway project, as ``run-pytest.sh`` does with the caller's pytest.
"""

import json
import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from assertpy import assert_that

PROJECT_ROOT = Path(__file__).resolve().parents[2]
PROBE = PROJECT_ROOT / "scripts/ci/lib/testing/pytest_junit_probe.py"


@pytest.fixture(name="project")
def fixture_project(tmp_path: Path) -> Path:
    """Return a project with one test file and no pytest configuration."""
    root = tmp_path / "project"
    (root / "tests").mkdir(parents=True)
    (root / "tests/test_a.py").write_text("def test_a():\n    pass\n", encoding="utf-8")
    return root


def _probe(
    project: Path,
    *args: str,
    env: dict[str, str] | None = None,
) -> tuple[int, dict[str, Any] | None]:
    """Run the probe in ``project`` and return its status and answer."""
    out = project.parent / "probe.json"
    out.unlink(missing_ok=True)
    child_env = {
        key: value
        for key, value in os.environ.items()
        if key not in {"PYTEST_ADDOPTS", "PYTHONPATH"}
    }
    child_env.update(env or {})
    completed = subprocess.run(
        [sys.executable, "-I", str(PROBE), str(out), *args],
        cwd=project,
        env=child_env,
        capture_output=True,
        text=True,
        check=False,
    )
    answer = json.loads(out.read_text(encoding="utf-8")) if out.exists() else None
    return completed.returncode, answer


def test_no_junit_option_answers_none(project: Path) -> None:
    """Without a --junitxml anywhere the run may add its own."""
    assert_that(_probe(project, "tests")).is_equal_to((0, {"state": "none"}))


@pytest.mark.parametrize(
    "args",
    [
        ("--junitxml=out/r.xml",),
        ("--junitxml", "out/r.xml"),
        ("--junit-xml=out/r.xml",),
        ("--junit-xml", "out/r.xml"),
    ],
)
def test_command_line_option_answers_the_callers_file(
    project: Path,
    args: tuple[str, ...],
) -> None:
    """Every spelling pytest accepts is found, as an absolute path."""
    expected = {"state": "caller", "path": str((project / "out/r.xml").resolve())}
    assert_that(_probe(project, "tests", *args)).is_equal_to((0, expected))


def test_pytest_addopts_is_read(project: Path) -> None:
    """The option can come from PYTEST_ADDOPTS, with variables expanded."""
    env = {"PYTEST_ADDOPTS": "--junitxml=$REPORTS/env.xml", "REPORTS": "/tmp/reports"}
    expected = {"state": "caller", "path": "/tmp/reports/env.xml"}
    assert_that(_probe(project, "tests", env=env)).is_equal_to((0, expected))


@pytest.mark.parametrize(
    ("name", "text"),
    [
        ("pytest.ini", "[pytest]\naddopts = --junitxml=ini.xml\n"),
        (
            "pyproject.toml",
            '[tool.pytest.ini_options]\naddopts = "--junitxml=ini.xml"\n',
        ),
        ("tox.ini", "[pytest]\naddopts = --junitxml=ini.xml\n"),
        ("setup.cfg", "[tool:pytest]\naddopts = --junitxml=ini.xml\n"),
    ],
)
def test_configuration_file_addopts_is_read(
    project: Path,
    name: str,
    text: str,
) -> None:
    """The option in the addopts of the file pytest picks is the caller's."""
    (project / name).write_text(text, encoding="utf-8")
    expected = {"state": "caller", "path": str((project / "ini.xml").resolve())}
    assert_that(_probe(project, "tests")).is_equal_to((0, expected))


def test_explicit_config_file_is_read(project: Path) -> None:
    """A -c configuration file outside the search path is honoured."""
    (project / "ci").mkdir()
    (project / "ci/pytest-ci.ini").write_text(
        "[pytest]\naddopts = --junitxml=from-c.xml\n",
        encoding="utf-8",
    )
    expected = {"state": "caller", "path": str((project / "from-c.xml").resolve())}
    assert_that(_probe(project, "-c", "ci/pytest-ci.ini", "tests")).is_equal_to(
        (0, expected),
    )


def test_overridden_addopts_drops_the_files_option(project: Path) -> None:
    """-o addopts= replaces the file's addopts, so no report is asked for."""
    (project / "pytest.ini").write_text(
        "[pytest]\naddopts = --junitxml=ini.xml\n",
        encoding="utf-8",
    )
    assert_that(_probe(project, "-o", "addopts=", "tests")).is_equal_to(
        (0, {"state": "none"}),
    )


def test_disabled_plugin_answers_unavailable(project: Path) -> None:
    """With -p no:junitxml pytest has no --junitxml option to add."""
    assert_that(_probe(project, "-p", "no:junitxml", "tests")).is_equal_to(
        (0, {"state": "unavailable"}),
    )


def test_usage_error_writes_nothing(project: Path) -> None:
    """Arguments pytest refuses give pytest's status and no answer."""
    status, answer = _probe(project, "--no-such-option", "tests")
    assert_that(status).is_equal_to(4)
    assert_that(answer).is_none()


def test_probe_runs_no_test(project: Path) -> None:
    """pytest stops after parsing: no test, fixture or configure hook runs."""
    marker = project.parent / "ran"
    (project / "tests/conftest.py").write_text(
        "from pathlib import Path\n"
        f"MARK = Path({str(marker)!r})\n"
        "def pytest_configure(config):\n"
        "    MARK.write_text('configure')\n",
        encoding="utf-8",
    )
    (project / "tests/test_a.py").write_text(
        "from pathlib import Path\n"
        "def test_a():\n"
        f"    Path({str(marker)!r}).write_text('test')\n",
        encoding="utf-8",
    )
    assert_that(_probe(project, "tests")).is_equal_to((0, {"state": "none"}))
    assert_that(marker.exists()).is_false()


def test_pythonpath_is_put_back_for_conftest_imports(project: Path) -> None:
    """A conftest importing from PYTHONPATH loads although -I ignores it."""
    lib = project.parent / "lib"
    lib.mkdir()
    (lib / "helper_mod.py").write_text("VALUE = 1\n", encoding="utf-8")
    (project / "tests/conftest.py").write_text("import helper_mod\n", encoding="utf-8")
    status, answer = _probe(project, "tests", env={"PYTHONPATH": str(lib)})
    assert_that((status, answer)).is_equal_to((0, {"state": "none"}))
    assert_that(_probe(project, "tests")[0]).is_not_equal_to(0)


def test_missing_out_file_argument_is_a_usage_error() -> None:
    """With no OUT_FILE the probe exits 2 without starting pytest."""
    completed = subprocess.run(
        [sys.executable, "-I", str(PROBE)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert_that(completed.returncode).is_equal_to(2)
    assert_that(completed.stderr).contains("usage:")


@pytest.fixture(name="probe_module")
def fixture_probe_module(load_script: Callable[[str], ModuleType]) -> ModuleType:
    """Return the probe loaded as a module."""
    return load_script("scripts/ci/lib/testing/pytest_junit_probe.py")


def test_log_xml_path_matches_pytest(
    probe_module: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """The path is resolved the way pytest's LogXML resolves it."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HOME", "/home/u")
    monkeypatch.setenv("SUB", "s")
    assert_that(probe_module.log_xml_path("a/../$SUB/r.xml")).is_equal_to(
        str(tmp_path / "s/r.xml"),
    )
    assert_that(probe_module.log_xml_path("~/r.xml")).is_equal_to("/home/u/r.xml")


def test_unanswered_probe_writes_nothing(
    probe_module: ModuleType,
    tmp_path: Path,
) -> None:
    """A probe pytest never reached reports that it has no answer."""
    out = tmp_path / "out.json"
    assert_that(probe_module.Probe().write(str(out))).is_false()
    assert_that(out.exists()).is_false()

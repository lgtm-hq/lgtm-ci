# SPDX-License-Identifier: MIT
"""Tests for scripts/ci/lib/testing/pytest_junit_plan.py (#1833).

The plan decides from text alone whether run-pytest adds its own JUnit
report; any mention of JUnit settings, or any file it cannot read, means
nothing is added.
"""

import json
import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType

import pytest
from assertpy import assert_that

PROJECT_ROOT = Path(__file__).resolve().parents[2]
PLAN = PROJECT_ROOT / "scripts/ci/lib/testing/pytest_junit_plan.py"
ADD = {"plan": "add"}
IN_ARGUMENTS = {"plan": "none", "why": "JUnit settings in the arguments"}


@pytest.fixture(name="module")
def fixture_module(load_script: Callable[[str], ModuleType]) -> ModuleType:
    """Return the plan script loaded as a module."""
    return load_script("scripts/ci/lib/testing/pytest_junit_plan.py")


@pytest.fixture(name="project")
def fixture_project(tmp_path: Path) -> Path:
    """Return a project directory with a tests directory, nested two deep."""
    root = tmp_path / "repo" / "project"
    (root / "tests").mkdir(parents=True)
    return root


def _plan(
    module: ModuleType,
    project: Path,
    *args: str,
    addopts: str = "",
) -> dict[str, str]:
    """Return the plan for ``args`` run in ``project``."""
    result: dict[str, str] = module.plan(list(args), addopts, project)
    return result


def _caller(path: Path) -> dict[str, str]:
    """Return the plan that reads the caller's report at ``path``."""
    return {"plan": "caller", "path": str(path)}


def test_nothing_mentioned_adds_the_report(module: ModuleType, project: Path) -> None:
    """Without any JUnit text the run adds its own report."""
    (project / "pyproject.toml").write_text("[tool.pytest.ini_options]\n", "utf-8")
    assert_that(_plan(module, project, "tests", "-x")).is_equal_to(ADD)


@pytest.mark.parametrize(
    "args",
    [
        ("--junitxml=out/r.xml",),
        ("--junitxml", "out/r.xml"),
        ("--junit-xml=out/r.xml",),
        ("--junit-xml", "out/r.xml"),
    ],
)
def test_command_line_option_gives_the_callers_path(
    module: ModuleType,
    project: Path,
    args: tuple[str, ...],
) -> None:
    """Every spelling pytest accepts is read as the caller's report."""
    expected = _caller(project / "out/r.xml")
    assert_that(_plan(module, project, "tests", *args)).is_equal_to(expected)


def test_last_option_wins_after_pytest_addopts(
    module: ModuleType,
    project: Path,
) -> None:
    """PYTEST_ADDOPTS comes first, so a command-line option overrides it."""
    result = _plan(
        module,
        project,
        "--junitxml=cli.xml",
        addopts="--junitxml=env.xml",
    )
    assert_that(result).is_equal_to(_caller(project / "cli.xml"))


def test_pytest_addopts_path_is_expanded(
    module: ModuleType,
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Variables and ``~`` expand as pytest's LogXML expands them."""
    monkeypatch.setenv("REPORTS", "/r")
    monkeypatch.setenv("HOME", "/home/u")
    assert_that(
        _plan(module, project, addopts="--junitxml=$REPORTS/a/../env.xml"),
    ).is_equal_to(_caller(Path("/r/env.xml")))
    assert_that(_plan(module, project, "--junitxml=~/h.xml")).is_equal_to(
        _caller(Path("/home/u/h.xml")),
    )


def test_argfiles_are_read_one_argument_per_line(
    module: ModuleType,
    project: Path,
) -> None:
    """An option in an @argfile, nested or not, is the caller's."""
    (project / "inner.txt").write_text("--junitxml\nnested.xml\n", "utf-8")
    (project / "outer.txt").write_text("tests\n@inner.txt\n", "utf-8")
    assert_that(_plan(module, project, "@outer.txt")).is_equal_to(
        _caller(project / "nested.xml"),
    )


@pytest.mark.parametrize(
    "args",
    [
        ("@missing.txt",),
        ("-c", "missing.ini"),
    ],
)
def test_unreadable_file_adds_nothing(
    module: ModuleType,
    project: Path,
    args: tuple[str, ...],
) -> None:
    """A named file that cannot be read is a doubt."""
    result = _plan(module, project, *args)
    assert_that(result["plan"]).is_equal_to("none")
    assert_that(result["why"]).contains("cannot be read")


def test_argfile_loop_adds_nothing(module: ModuleType, project: Path) -> None:
    """An argfile that names itself stops at the depth limit."""
    (project / "loop.txt").write_text("@loop.txt\n", "utf-8")
    result = _plan(module, project, "@loop.txt")
    assert_that(result["plan"]).is_equal_to("none")
    assert_that(result["why"]).contains("nests more than")


@pytest.mark.parametrize(
    "name",
    [
        "pytest.ini",
        ".pytest.ini",
        "pyproject.toml",
        "tox.ini",
        "setup.cfg",
        "pytest.toml",
        ".pytest.toml",
    ],
)
@pytest.mark.parametrize("where", [".", "..", "tests"])
def test_configuration_file_mention_adds_nothing(
    module: ModuleType,
    project: Path,
    name: str,
    where: str,
) -> None:
    """A mention in any configuration file pytest may read is a doubt."""
    config = project / where / name
    config.write_text("[pytest]\naddopts = --junitxml=cfg.xml\n", "utf-8")
    expected = {"plan": "none", "why": f"JUnit settings in {config.resolve()}"}
    assert_that(_plan(module, project, "tests")).is_equal_to(expected)


@pytest.mark.parametrize(
    "form",
    [
        ("-c", "ci/p.ini"),
        ("-cci/p.ini",),
        ("--config-file=ci/p.ini",),
        ("-qc", "ci/p.ini"),
        ("-qcci/p.ini",),
        ("-qvc=ci/p.ini",),
        ("-xsllqc", "ci/p.ini"),
    ],
)
def test_explicit_config_file_is_read(
    module: ModuleType,
    project: Path,
    form: tuple[str, ...],
) -> None:
    """The -c file is read wherever it lives."""
    (project / "ci").mkdir()
    (project / "ci/p.ini").write_text("[pytest]\njunit_family = xunit2\n", "utf-8")
    result = _plan(module, project, *form, "tests")
    assert_that(result["plan"]).is_equal_to("none")
    assert_that(result["why"]).ends_with("ci/p.ini")


@pytest.mark.parametrize(
    "args",
    [
        ("-qrcustom.ini",),
        ("-kcustom.ini",),
        ("-ac", "custom.ini"),
        ("--", "-qc", "custom.ini"),
    ],
)
def test_only_short_flags_can_precede_config(
    module: ModuleType, project: Path, args: tuple[str, ...]
) -> None:
    """A value, unknown flag or path containing c does not select a config."""
    (project / "custom.ini").write_text("[pytest]\njunit_family=xunit2\n", "utf-8")
    assert_that(_plan(module, project, *args)).is_equal_to(ADD)


@pytest.mark.parametrize(
    ("name", "config"),
    [
        ("pytest.ini", "[pytest]\naddopts = @af"),
        ("setup.cfg", "[tool:pytest]\naddopts =\n    -q\n    @af"),
        ("pyproject.toml", '[tool.pytest.ini_options]\naddopts = "@af"'),
        ("pyproject.toml", '[tool.pytest]\naddopts = ["-q", "@af"]'),
        ("pytest.toml", '[pytest]\naddopts = [\n  "@af",\n]'),
    ],
)
def test_config_argfiles_are_expanded_from_the_run_directory(
    module: ModuleType, project: Path, name: str, config: str
) -> None:
    """Nested config argfiles can supply JUnit settings or be unreadable."""
    path = project.parent / name
    path.write_text(config, encoding="utf-8")
    (project / "af").write_text("@inner file\n", encoding="utf-8")
    inner = project / "inner file"
    result = _plan(module, project, "tests")
    assert_that(result["plan"]).is_equal_to("none")
    assert_that(result["why"]).contains("inner file cannot be read")
    inner.write_text("--junitxml=c.xml\n", encoding="utf-8")
    expected = {"plan": "none", "why": f"JUnit settings in {path.resolve()}"}
    assert_that(_plan(module, project, "tests")).is_equal_to(expected)
    inner.write_text("-x\n", encoding="utf-8")
    assert_that(_plan(module, project, "tests")).is_equal_to(ADD)


@pytest.mark.parametrize(
    "args",
    [
        ("-p", "no:junitxml"),
        ("-o", "junit_family=xunit2"),
        ("tests", "--junitxml"),
        ("--junitxml=a.xml", "-o", "junit_family=xunit1"),
    ],
)
def test_other_mentions_in_the_arguments_add_nothing(
    module: ModuleType,
    project: Path,
    args: tuple[str, ...],
) -> None:
    """A mention that is not a plain --junitxml option leaves the path unknown."""
    assert_that(_plan(module, project, *args)).is_equal_to(IN_ARGUMENTS)


@pytest.mark.parametrize(
    "args",
    [
        ("-o", "addopts=--junitxml=x.xml"),
        ("-o", "addopts=@af"),
        ("-oaddopts=@af",),
        ("--override-ini", "addopts=@af"),
        ("--override-ini=addopts=@af",),
        ("-o", "addopts=-q"),
    ],
)
def test_an_addopts_override_adds_nothing(
    module: ModuleType,
    project: Path,
    args: tuple[str, ...],
) -> None:
    """``-o addopts=...`` is a second command line: it may name a report."""
    (project / "af").write_text("--junitxml=c.xml\n", encoding="utf-8")

    result = _plan(module, project, *args)

    assert_that(result["plan"]).is_equal_to("none")
    assert_that(result["why"]).contains("addopts override")


def test_an_addopts_override_in_the_environment_adds_nothing(
    module: ModuleType,
    project: Path,
) -> None:
    """The same override through PYTEST_ADDOPTS."""
    result = _plan(module, project, "tests", addopts="-o addopts=@af")

    assert_that(result["plan"]).is_equal_to("none")


@pytest.mark.parametrize(
    "args",
    [
        ("-o", "junit_suite_name=addopts"),
        ("tests", "--", "-o", "addopts=@af"),
        ("-o", "xfail_strict=true"),
    ],
)
def test_other_overrides_still_add_the_report(
    module: ModuleType,
    project: Path,
    args: tuple[str, ...],
) -> None:
    """Only a key named addopts counts, and only before ``--``."""
    assert_that(_plan(module, project, *args)).is_equal_to(ADD)


def test_unbalanced_pytest_addopts_adds_nothing(
    module: ModuleType,
    project: Path,
) -> None:
    """PYTEST_ADDOPTS that shlex cannot split is a doubt."""
    result = _plan(module, project, addopts="'unbalanced")
    assert_that(result["plan"]).is_equal_to("none")


def test_path_with_a_line_break_is_not_read(
    module: ModuleType,
    project: Path,
) -> None:
    """A path that cannot travel as a step output is not passed on."""
    assert_that(_plan(module, project, "--junitxml=a\nb.xml")).is_equal_to(
        IN_ARGUMENTS,
    )


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads any file")
def test_unreadable_configuration_file_adds_nothing(
    module: ModuleType,
    project: Path,
) -> None:
    """A configuration file that exists but cannot be read is a doubt."""
    config = project / "setup.cfg"
    config.write_text("[tool:pytest]\n", "utf-8")
    config.chmod(0)
    try:
        result = _plan(module, project, "tests")
    finally:
        config.chmod(0o600)
    assert_that(result["plan"]).is_equal_to("none")
    assert_that(result["why"]).contains("cannot be read")


def test_oversized_file_adds_nothing(
    module: ModuleType,
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A configuration file over the size limit is a doubt, never half-read."""
    (project / "tox.ini").write_text("x" * 64, "utf-8")
    monkeypatch.setattr(module, "MAX_FILE_BYTES", 16)
    result = _plan(module, project, "tests")
    assert_that(result["why"]).contains("too large")


def test_printable_replaces_control_characters(module: ModuleType) -> None:
    """A reason never carries a line break or escape into the log."""
    assert_that(module.printable("a\nb\r\x1b[0m\x7f")).is_equal_to("a?b??[0m?")


def test_command_line_prints_one_json_line(project: Path) -> None:
    """Run as a script it reads PYTEST_ADDOPTS and the working directory."""
    env = {**os.environ, "PYTEST_ADDOPTS": "--junitxml=env.xml"}
    env.pop("PYTHONPATH", None)
    completed = subprocess.run(
        [sys.executable, "-I", str(PLAN), "tests"],
        cwd=project,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    expected = _caller(project.resolve() / "env.xml")
    assert_that(json.loads(completed.stdout)).is_equal_to(expected)


def test_command_line_reason_is_printable(tmp_path: Path) -> None:
    """The printed reason has its control characters replaced."""
    project = tmp_path / "a\nb"
    project.mkdir()
    (project / "pytest.ini").write_text("[pytest]\njunit_family = xunit1\n", "utf-8")
    completed = subprocess.run(
        [sys.executable, "-I", str(PLAN)],
        cwd=project,
        capture_output=True,
        text=True,
        check=True,
    )
    assert_that(json.loads(completed.stdout)["why"]).contains("a?b")


@pytest.mark.parametrize(
    ("args", "expected"),
    [
        (("--", "--junitxml=x.xml"), IN_ARGUMENTS),
        (("--junitxml=a.xml", "--", "--junitxml=x.xml"), "a.xml"),
        (("tests", "--", "odd-path"), ADD),
    ],
    ids=["only-after", "before-and-after", "no-mention"],
)
def test_nothing_after_double_dash_is_an_option(
    module: ModuleType,
    project: Path,
    args: tuple[str, ...],
    expected: dict[str, str] | str,
) -> None:
    """After ``--`` pytest reads ``--junitxml=x`` as a path, never as the report."""
    if isinstance(expected, str):
        expected = _caller(project / expected)
    assert_that(_plan(module, project, *args)).is_equal_to(expected)


def test_rootdir_is_not_a_configuration_search_start(
    module: ModuleType,
    project: Path,
) -> None:
    """pytest does not read --rootdir's ini file, so neither does the check.

    ``test_pytest_junit_family.py`` pins that pytest behaviour with a real run.
    """
    (project / "sub").mkdir()
    (project / "sub/pytest.ini").write_text(
        "[pytest]\naddopts = --junitxml=from-sub.xml\n",
        encoding="utf-8",
    )
    assert_that(_plan(module, project, "--rootdir=sub", "tests")).is_equal_to(ADD)

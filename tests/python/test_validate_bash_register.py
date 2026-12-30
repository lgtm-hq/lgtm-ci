# SPDX-License-Identifier: MIT
"""Tests for the register of untested Bash and the rule behind it (#1424).

``scripts/ci/quality/validate_bash_register.py`` fails on Bash under
``scripts/ci`` that is neither tested nor listed with a reason, and on a
listed file that is more than glue. No CI job of its own runs it:
:func:`test_repository_passes` does, in the Python test jobs.
"""

from __future__ import annotations

import subprocess
from collections.abc import Callable
from pathlib import Path
from types import ModuleType

import pytest
from assertpy import assert_that

ROOT = Path(__file__).resolve().parents[2]
SHELL_CHECK = ROOT / "scripts/ci/quality/validate-script-test-coverage.sh"
REGISTER = "scripts/ci/quality/script-test-coverage-allowlist.txt"
GLUE = "scripts/ci/actions/glue.sh"
BATS = "tests/bats/test_glue.bats"
PYTEST = "tests/python/test_glue.py"
ENTRY = "actions/glue.sh # runs one command\n"
Tree = dict[str, str]


@pytest.fixture(name="check", scope="module")
def fixture_check(load_script: Callable[[str], ModuleType]) -> ModuleType:
    """Load the check once per module."""
    return load_script("scripts/ci/quality/validate_bash_register.py")


@pytest.fixture(name="run")
def fixture_run(
    check: ModuleType,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> Callable[[Tree], tuple[int, str]]:
    """Return a function that runs the check on a made-up tree."""

    def run(tree: Tree) -> tuple[int, str]:
        """Write the files, then return the exit code and what was printed."""
        for name, text in {REGISTER: "", "tests/keep": "", **tree}.items():
            path = tmp_path / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        code = check.main(["--repo-root", str(tmp_path)])
        printed = capsys.readouterr()
        return code, printed.out + printed.err

    return run


def test_repository_passes(check: ModuleType) -> None:
    """Every Bash file in this repository is tested or listed as glue."""
    offences, _ = check.check(repo=ROOT, register=ROOT / REGISTER)
    assert_that([offence.render() for offence in offences]).is_empty()


def test_rule_is_written_and_linked() -> None:
    """The source standard states the rule and the governance page links to it."""
    standard = (ROOT / "docs/source-standard.md").read_text(encoding="utf-8")
    governance = (ROOT / "docs/governance.md").read_text(encoding="utf-8")
    assert_that(standard).contains("\n## Which language new logic belongs in\n")
    link = "source-standard.md#which-language-new-logic-belongs-in"
    assert_that(governance).contains(link)


@pytest.mark.parametrize(
    "tree",
    [
        {GLUE: "", BATS: "run scripts/ci/actions/glue.sh"},
        {GLUE: "", PYTEST: 'BASH_UNDER_TEST = "scripts/ci/actions/glue.sh"\n'},
        {GLUE: "make\n", REGISTER: f"# comment\n\n{ENTRY}"},
        {
            "scripts/ci/lib/a/x.sh": "",
            "scripts/ci/lib/b/x.sh": "",
            BATS: "a/x.sh b/x.sh",
        },
    ],
    ids=["bats", "pytest", "listed", "shared name with folder"],
)
def test_tested_or_listed_bash_passes(
    run: Callable[[Tree], tuple[int, str]],
    tree: Tree,
) -> None:
    """A test that names or declares the file, or an entry, is enough."""
    assert_that(run(tree)[0]).is_equal_to(0)


@pytest.mark.parametrize(
    ("tree", "file", "rule"),
    [
        ({GLUE: ""}, GLUE, "untested-script"),
        ({"scripts/ci/lib/x.sh": ""}, "scripts/ci/lib/x.sh", "untested-script"),
        ({GLUE: "", BATS: "other-glue.sh glue.shell"}, GLUE, "untested-script"),
        ({GLUE: "", PYTEST: f"# {GLUE}\n"}, GLUE, "untested-script"),
        (
            {"scripts/ci/a/x.sh": "", "scripts/ci/lib/x.sh": "", BATS: "a/x.sh"},
            "scripts/ci/lib/x.sh",
            "untested-script",
        ),
        ({GLUE: "", REGISTER: "actions/glue.sh\n"}, REGISTER, "register-format"),
        ({GLUE: "", REGISTER: "actions/glue.sh # \n"}, REGISTER, "register-format"),
        ({GLUE: "", REGISTER: ENTRY * 2}, REGISTER, "register-duplicate"),
        ({GLUE: "", BATS: "glue.sh", REGISTER: ENTRY}, REGISTER, "register-stale"),
        ({"scripts/ci/x": "", REGISTER: ENTRY}, REGISTER, "register-stale"),
        ({GLUE: "make\n" * 51, REGISTER: ENTRY}, GLUE, "register-logic"),
    ],
)
def test_offence_names_the_file_and_the_rule(
    run: Callable[[Tree], tuple[int, str]],
    tree: Tree,
    file: str,
    rule: str,
) -> None:
    """Each way to break the rule fails once, with the file and the rule."""
    code, printed = run(tree)
    assert_that(code).is_equal_to(1)
    offences = printed.splitlines()[1:]
    assert_that(offences).is_length(1)
    assert_that(offences[0]).starts_with(f"{file}:").contains(f"[{rule}]")


@pytest.mark.parametrize(
    ("line", "finding"),
    [
        ("jq -r .a data.json", "calls jq"),
        ("x=$(/usr/bin/jq . <f)", "calls jq"),
        ("gh api path --jq .name", "calls jq"),
        ("bundle --version | awk '{print $3}'", "awk"),
        ("gawk -F: \\\n  '{print $1}' f", "awk"),
        ("python3 -c 'print(1)'", "Python"),
        ("uv run python -I -c 'print(1)'", "Python"),
        ("python3 -X dev -Ic 'print(1)'", "Python"),
        ('"${PYTHON:-python3}" -c "print(1)"', "Python"),
        ('"$PYTHON" - <<EOF', "Python"),
        ("python3 >out <<'EOF'", "Python"),
        ("x=$(echo 'print(1)' | python3)", "Python"),
    ],
)
def test_logic_in_a_listed_file_is_found(
    check: ModuleType,
    line: str,
    finding: str,
) -> None:
    """The finding names the line the command starts on."""
    found = check.logic(f"#!/usr/bin/env bash\n{line}\n")
    assert_that(found).is_length(1)
    assert_that(found[0][0]).is_equal_to(2)
    assert_that(found[0][1]).contains(finding)


@pytest.mark.parametrize(
    "line",
    [
        "# jq, awk '{print}' and python3 -c in a comment",
        "bash jq.sh my.jq",
        "awk -f report.awk data",
        "python3 scripts/ci/tool.py -c config",
        'python3 -I "$tool" <<<"$data"',
        "python3 -m compileall .",
        "python3 -Im pytest -c pytest.ini",
        "command -v python3 >/dev/null",
        "bash setup-python.sh -c",
    ],
)
def test_glue_is_not_logic(check: ModuleType, line: str) -> None:
    """Calling a script file, in any language, is what glue is for."""
    assert_that(check.logic(f"{line}\n" * check.LIMIT)).is_empty()


@pytest.mark.parametrize("missing", ["scripts/ci", "tests", REGISTER])
def test_missing_input_fails(
    check: ModuleType,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    missing: str,
) -> None:
    """A wrong root or register is an error, never an empty success."""
    for directory in {"scripts/ci", "tests"} - {missing}:
        (tmp_path / directory).mkdir(parents=True)
    assert_that(check.main(["--repo-root", str(tmp_path)])).is_equal_to(1)
    assert_that(capsys.readouterr().err).contains(missing)


@pytest.mark.parametrize(
    "tree",
    [
        {GLUE: ""},
        {GLUE: "", "tests/notes.txt": "glue.sh"},
        {GLUE: "", PYTEST: f"# {GLUE}\n"},
        {GLUE: "", BATS: "glue.sh", REGISTER: ENTRY},
        {"scripts/ci/x": "", REGISTER: ENTRY},
        {"scripts/ci/lib/x.sh": "", REGISTER: "lib/x.sh # reason\n", BATS: "x.sh"},
    ],
)
def test_check_fails_where_the_shell_check_fails(
    run: Callable[[Tree], tuple[int, str]],
    tmp_path: Path,
    tree: Tree,
) -> None:
    """Where the older shell check fails with good reason, this one fails too."""
    code, _ = run(tree)
    env = {
        "PATH": "/usr/bin:/bin",
        "LC_ALL": "C",
        "REPO_ROOT": str(tmp_path),
        "ALLOWLIST_FILE": str(tmp_path / REGISTER),
    }
    argv = ["bash", str(SHELL_CHECK)]
    shell = subprocess.run(
        argv, env=env, capture_output=True, check=False
    )  # noqa: S603
    assert_that([shell.returncode, code]).is_equal_to([1, 1])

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


def shell_check(root: Path) -> int:
    """Return the exit code of the older shell check on a made-up tree."""
    env = {
        "PATH": "/usr/bin:/bin",
        "LC_ALL": "C",
        "REPO_ROOT": str(root),
        "ALLOWLIST_FILE": str(root / REGISTER),
    }
    argv = ["bash", str(SHELL_CHECK)]
    done = subprocess.run(argv, env=env, capture_output=True, check=False)  # noqa: S603
    return done.returncode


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
        ({GLUE: "", BATS: "glue.sh:443"}, GLUE, "untested-script"),
        ({GLUE: "", BATS: "https://glue.sh"}, GLUE, "untested-script"),
        ({GLUE: "", BATS: "https://example.invalid/glue.sh"}, GLUE, "untested-script"),
        ({"scripts/ci/lib/x.sh": ""}, "scripts/ci/lib/x.sh", "untested-script"),
        ({"scripts/ci/x": "#!/bin/sh\n"}, "scripts/ci/x", "untested-script"),
        ({"scripts/ci/x.SH": ""}, "scripts/ci/x.SH", "untested-script"),
        ({"scripts/ci/x": "", REGISTER: "x # gone\n"}, REGISTER, "register-stale"),
        ({"scripts/ci/x.zsh": ""}, "scripts/ci/x.zsh", "untested-script"),
        (
            {"scripts/ci/x.sh.in": "#!/bin/sh\n"},
            "scripts/ci/x.sh.in",
            "untested-script",
        ),
        (
            {GLUE: "", BATS: "my-glue.sh glue.shell glue.sh.bak glue.sh.in"},
            GLUE,
            "untested-script",
        ),
        ({GLUE: "", PYTEST: f"BASH_UNDER_TEST = '{GLUE}'\n"}, GLUE, "untested-script"),
        (
            {
                "scripts/ci/actions/docker/x.sh": "",
                "scripts/ci/lib/docker/x.sh": "",
                BATS: "docker/x.sh, then lib/docker/x.sh.",
            },
            "scripts/ci/actions/docker/x.sh",
            "untested-script",
        ),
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
    "line",
    [
        "jq -r .a data.json",
        "gh api path --jq .name",
        'x="$(command -v jq)"',
        "# Title $(jq -r .title f)",
        "awk '{print $1}' f # -f",
        "awk '{print \" -f \"}' f",
        "gawk -F: '{print $1}' f",
        "awk -f report.awk -e 'BEGIN {}'",
        "awk -f - f",
        "python3 -c 'print(1)'",
        "python3 2>&1 -c 'print(1)'",
        "python3<<'EOF'",
        "python3<<<'print(1)'",
        "echo 'print(1)' | /usr/bin/python3",
        "echo 'print(1)' | uv run python3",
        "python3 tool.py | python3",
        '"$PYTHON" "$program"',
        "jq . \\",
    ],
)
def test_logic_in_a_listed_file_is_found(check: ModuleType, line: str) -> None:
    """A mention of jq, awk or Python is reported once, on its line."""
    found = check.logic(f"#!/usr/bin/env bash\n{line}\n")
    assert_that([number for number, _ in found]).is_equal_to([2])


@pytest.mark.parametrize(
    "line",
    [
        "# jq, awk '{print}' and python3 -c in a comment",
        "awk -f report.awk data",
        'awk -f "$DIR/report.awk" <data',
        "python3 scripts/ci/tool.py -c config",
        'python3 -I "${DIR}/python_tool.py" <<<"$data"',
        "x=$(python3 tool.py)",
        "command -v awk >/dev/null",
        "command -v jq >/dev/null 2>&1 || exit 1",
        "command -v python3 &>/dev/null",
    ],
)
def test_plain_forms_are_glue(check: ModuleType, line: str) -> None:
    """Running a script file and looking for a tool are allowed by name."""
    assert_that(check.logic(f"{line}\n" * check.LIMIT)).is_empty()


def test_bash_by_first_line_can_be_listed(
    run: Callable[[Tree], tuple[int, str]],
    tmp_path: Path,
) -> None:
    """An entry for glue that is not named ``.sh`` passes both checks."""
    tree = {"scripts/ci/x": "#!/bin/sh\nmake\n", REGISTER: "x # runs one command\n"}
    assert_that(run(tree)[0]).is_equal_to(0)
    assert_that(shell_check(tmp_path)).is_equal_to(0)


def test_messages_name_the_register_in_use(
    check: ModuleType,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """With --register, the advice names that file and not the default."""
    for directory in ("scripts/ci", "tests"):
        (tmp_path / directory).mkdir(parents=True)
    (tmp_path / "scripts/ci/glue.sh").touch()
    (tmp_path / "other.txt").touch()
    argv = ["--repo-root", str(tmp_path), "--register", str(tmp_path / "other.txt")]
    assert_that(check.main(argv)).is_equal_to(1)
    printed = capsys.readouterr().out
    assert_that(printed).contains("in other.txt").does_not_contain(REGISTER)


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
    ],
)
def test_check_fails_where_the_shell_check_fails(
    run: Callable[[Tree], tuple[int, str]],
    tmp_path: Path,
    tree: Tree,
) -> None:
    """Where the older shell check fails with good reason, this one fails too."""
    code, _ = run(tree)
    assert_that([shell_check(tmp_path), code]).is_equal_to([1, 1])


@pytest.mark.parametrize(
    ("command", "shell"),
    [
        ("/bin/sh -eu", True),
        ("/usr/bin/env bash", True),
        ("/usr/bin/env -S bash -eu", True),
        ("/usr/bin/env -S -u HOME LANG=C /bin/dash", True),
        ("/bin/busybox sh", True),
        ("/bin/bash-static", True),
        ("/opt/bin/bash-5.2", True),
        ("/usr/bin/ksh93", True),
        ("/usr/bin/env --split-string=bash -eu", True),
        ("/usr/bin/env -S 'bash -eu'", True),
        ("/usr/bin/env -Sbash", True),
        ("/usr/bin/sudo -u root bash", True),
        ("/usr/bin/env -S sudo -E bash", True),
        ("/usr/bin/env -S FOO='a b' bash", True),
        ("/usr/bin/env -S PYTHON=python3 bash", True),
        ("/usr/bin/env -SPYTHON=/usr/bin/python3 bash -eu", True),
        ("/usr/bin/env -S SHELL=/bin/sh python3", False),
        ("/usr/bin/sudo -g wheel bash", True),
        ("/usr/bin/env -S nice -n 5 stdbuf -oL bash", True),
        ("/usr/bin/git-bash", True),
        ("/opt/bash/bin/python3.12", False),
        ("/usr/bin/env -S sudo python3 bash", False),
        ("/usr/bin/shfmt", False),
        ("/usr/bin/env", False),
        ("/usr/bin/env -S uv run --with sh --script", False),
        ("/usr/bin/env -S python3 bash", False),
        ("/usr/bin/python3 /tmp/bash", False),
    ],
)
def test_shell_interpreter(check: ModuleType, command: str, shell: bool) -> None:
    """Only the interpreter decides, even for an env command with options."""
    assert_that(check.is_bash("job", f"#!{command}".encode())).is_equal_to(shell)

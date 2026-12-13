# SPDX-License-Identifier: MIT
"""Tests for the source-standard check (#1626).

``scripts/ci/quality/validate_source_standard.py`` fails on a module, class or
function under ``scripts/ci`` without a docstring and on a module over 400
lines that ``module-length-exceptions.txt`` does not list; the list may only
shrink against the base revision. The CI job ``🐍 Source Standard`` runs it on
the repository; so does :func:`test_repository_passes`.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType

import pytest
from assertpy import assert_that

ROOT = Path(__file__).resolve().parents[2]
SCRIPT_PATH = "scripts/ci/quality/validate_source_standard.py"
DOCUMENTED = '"""A module."""\n'
LIST = "scripts/ci/quality/module-length-exceptions.txt"
ENTRY = "scripts/ci/big.py split planned in #1626\n"
OK = "OK: CI source meets the source standard"


@pytest.fixture(name="check", scope="module")
def fixture_check(load_script: Callable[[str], ModuleType]) -> ModuleType:
    """Load the check once per module."""
    return load_script(SCRIPT_PATH)


@pytest.fixture(name="repo")
def fixture_repo(tmp_path: Path) -> Path:
    """Return a scratch repository: one documented module, an empty list."""
    (tmp_path / "scripts" / "ci" / "quality").mkdir(parents=True)
    write(tmp_path, "ok.py", DOCUMENTED)
    listing(tmp_path, "# comment\n")
    return tmp_path


@pytest.fixture(autouse=True)
def _no_ci(monkeypatch: pytest.MonkeyPatch) -> None:
    """Run every test as outside GitHub Actions unless it says otherwise."""
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("GITHUB_EVENT_NAME", raising=False)


def test_shell_module_imports_in_isolation() -> None:
    """Load the shell scanner by path without preloading its sibling module."""
    source = (
        "import importlib.util; "
        "spec = importlib.util.spec_from_file_location('shell', "
        f"{str(ROOT / 'scripts/ci/quality/standard_shell.py')!r}); "
        "module = importlib.util.module_from_spec(spec); "
        "spec.loader.exec_module(module); "
        "assert list(module.escape_lines('echo -e text')) == [1]"
    )
    result = subprocess.run(
        [sys.executable, "-I", "-c", source],
        capture_output=True,
        text=True,
        check=False,
    )
    assert_that(result.returncode).described_as(result.stderr).is_zero()


@pytest.mark.parametrize(
    ("character", "expected"),
    [("ß", b"\x03\x9f"), ("?", b"\x7f"), ("a", b"\x01"), ("1", b"\x11")],
)
def test_ansi_control_bytes(
    load_script: Callable[[str], ModuleType], character: str, expected: bytes
) -> None:
    """Decode control escapes using Bash byte semantics, including UTF-8 tails."""
    words = load_script("scripts/ci/quality/standard_shell_words.py")
    # Inspect the byte decoder directly; scanner results alone cannot expose its bytes.
    decoded, cursor = words._ansi_quote(  # pylint: disable=protected-access
        f"$'\\c{character}'", 0
    )
    assert_that(decoded.encode("utf-8", errors="surrogateescape")).is_equal_to(expected)
    assert_that(cursor).is_equal_to(6)


def test_ansi_unicode_control_keeps_following_lines(
    check: ModuleType, repo: Path
) -> None:
    """Keep scanning offences after a valid non-ASCII control escape."""
    write(repo, "control.sh", "echo $'\\cß' x\necho -e text\nprintf '%b' \"$value\"\n")
    assert_that([item.line for item in check.shell_offences(repo, [])]).is_equal_to(
        [2, 3]
    )


@pytest.mark.parametrize(
    ("command", "lines"),
    [
        ('coproc echo -e "$message"', [1]),
        ('coproc { echo -e "$message"; }', [1]),
        ('coproc worker { echo -e "$message"; }', [1]),
        ('coproc worker {\n printf "%b" "$message";\n}', [2]),
        ('coproc (echo -e "$message")', [1]),
        ('coproc worker (echo -e "$message")', [1]),
        ('coproc echo -E "$message"', []),
        ('log_info coproc worker { echo -e "$message"; }', []),
        ('"coproc" echo -e "$message"', []),
        ('coproc "worker" { echo -e "$message"; }', [1]),
        ('printf -vresult "%b" "$message"', [1]),
        ('printf -v result "%b" "$message"', [1]),
        ('printf -vresult -- "%b" "$message"', [1]),
        ('printf -v result -- "%b" "$message"', [1]),
        ('printf -vresult "%s" "$message"', []),
        ('printf -vresult "%b" literal', []),
        ('printf -- -vresult "%b" "$message"', []),
        ('printf -- -v result "%b" "$message"', []),
    ],
)
def test_coproc_and_printf_destinations(
    check: ModuleType, repo: Path, command: str, lines: list[int]
) -> None:
    """Scan executable coprocess bodies and printf formats after destinations."""
    write(repo, "coprocess.sh", command + "\n")
    assert_that([item.line for item in check.shell_offences(repo, [])]).is_equal_to(
        lines
    )


def write(repo: Path, name: str, text: str) -> None:
    """Write a module ``name`` under the scratch repository's scripts/ci."""
    (repo / "scripts" / "ci" / name).write_text(text, encoding="utf-8")


def listing(repo: Path, text: str) -> None:
    """Write the scratch repository's exception list."""
    (repo / LIST).write_text(text, encoding="utf-8")


def run(check: ModuleType, repo: Path, *extra: str) -> int:
    """Run the check's ``main`` on a scratch repository and its list."""
    arguments = ["--repo-root", str(repo), "--exceptions", str(repo / LIST)]
    code: int = check.main([*arguments, *extra])
    return code


def long_module(lines: int) -> str:
    """Return a documented module of exactly ``lines`` lines."""
    return DOCUMENTED + "X = 1\n" * (lines - 1)


def git(repo: Path, *args: str) -> None:
    """Run git in the scratch repository, failing the test on an error."""
    subprocess.run(  # noqa: S603 - fixed argv
        ["git", "-C", str(repo), *args],  # noqa: S607 - git from PATH
        check=True,
        capture_output=True,
    )


def commit_all(repo: Path, message: str) -> None:
    """Commit everything in the scratch repository."""
    git(repo, "add", "-A")
    identity = ["-c", "user.name=test", "-c", "user.email=test@example.invalid"]
    unsigned = ["-c", "commit.gpgsign=false"]
    git(repo, *identity, *unsigned, "commit", "--quiet", "-m", message)


def test_repository_passes(
    check: ModuleType,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The repository's own scripts/ci source meets the standard."""
    assert_that(check.main(["--repo-root", str(ROOT), "--summary"])).is_equal_to(0)
    assert_that(capsys.readouterr().out).contains("missing-docstring: 0")


def test_scratch_repository_passes(check: ModuleType, repo: Path) -> None:
    """A repository with documented short modules and an empty list passes."""
    assert_that(run(check, repo)).is_equal_to(0)


def test_every_definition_needs_a_docstring(
    check: ModuleType,
    repo: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Module, class, nested, async and dunder definitions all count."""
    source = (
        "class Public:\n"
        "    def __repr__(self) -> str:\n"
        "        return ''\n"
        "\n"
        "def _private() -> None:\n"
        '    """Documented."""\n'
        "\n"
        "    def nested() -> None:\n"
        "        pass\n"
        "\n"
        "async def waiting() -> None:\n"
        "    pass\n"
    )
    write(repo, "bad.py", source)
    assert_that(run(check, repo)).is_equal_to(1)
    out = capsys.readouterr().out
    prefix = "scripts/ci/bad.py"
    assert_that(out).contains(
        f"{prefix}:1: [missing-docstring] module has no docstring",
        f"{prefix}:1: [missing-docstring] class Public has no docstring",
        f"{prefix}:2: [missing-docstring] function __repr__ has no docstring",
        f"{prefix}:8: [missing-docstring] function nested has no docstring",
        f"{prefix}:11: [missing-docstring] function waiting has no docstring",
    )
    assert_that(out).does_not_contain("_private has no docstring")


def test_init_is_documented_by_its_class(check: ModuleType, repo: Path) -> None:
    """``__init__`` needs no docstring of its own (pydoclint DOC301 forbids one)."""
    source = (
        '"""A module."""\n'
        "class Public:\n"
        '    """A class."""\n'
        "\n"
        "    def __init__(self) -> None:\n"
        "        self.x = 1\n"
    )
    write(repo, "init.py", source)
    assert_that(run(check, repo)).is_equal_to(0)


@pytest.mark.parametrize(
    "docstring",
    [pytest.param('""""""', id="empty"), pytest.param('"""   """', id="blank")],
)
def test_blank_docstring_counts_as_missing(
    check: ModuleType,
    repo: Path,
    capsys: pytest.CaptureFixture[str],
    docstring: str,
) -> None:
    """An empty or whitespace-only docstring documents nothing."""
    source = f'"""A module."""\ndef blank() -> None:\n    {docstring}\n'
    write(repo, "blank.py", source)
    assert_that(run(check, repo)).is_equal_to(1)
    assert_that(capsys.readouterr().out).contains(
        "scripts/ci/blank.py:2: [missing-docstring] function blank has no docstring",
    )


def test_init_outside_a_class_needs_a_docstring(
    check: ModuleType,
    repo: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Only a constructor is documented by its class; a module function is not."""
    source = '"""A module."""\ndef __init__() -> None:\n    pass\n'
    write(repo, "loose.py", source)
    assert_that(run(check, repo)).is_equal_to(1)
    assert_that(capsys.readouterr().out).contains(
        "scripts/ci/loose.py:2: [missing-docstring] function __init__ has no docstring",
    )


def test_module_at_the_limit_passes(check: ModuleType, repo: Path) -> None:
    """A module of exactly 400 lines needs no exception entry."""
    write(repo, "edge.py", long_module(400))
    assert_that(run(check, repo)).is_equal_to(0)


def test_unlisted_long_module_fails(
    check: ModuleType,
    repo: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A module of 401 lines that the list does not name fails."""
    write(repo, "big.py", long_module(401))
    assert_that(run(check, repo)).is_equal_to(1)
    what = "401 lines, over the 400-line limit and not listed"
    assert_that(capsys.readouterr().out).contains(
        f"scripts/ci/big.py:1: [module-length] {what}",
    )


def test_listed_long_module_passes(check: ModuleType, repo: Path) -> None:
    """A long module listed with a reason passes."""
    write(repo, "big.py", long_module(500))
    listing(repo, ENTRY)
    assert_that(run(check, repo)).is_equal_to(0)


@pytest.mark.parametrize("lines", [400, 0], ids=["shrunk", "gone"])
def test_stale_entry_fails(
    check: ModuleType,
    repo: Path,
    capsys: pytest.CaptureFixture[str],
    lines: int,
) -> None:
    """An entry whose module now fits, or is gone, fails until it is removed."""
    if lines:
        write(repo, "big.py", long_module(lines))
    listing(repo, ENTRY)
    assert_that(run(check, repo)).is_equal_to(1)
    assert_that(capsys.readouterr().out).contains(
        "scripts/ci/big.py: stale exception entry",
        "remove the entry",
    )


@pytest.mark.parametrize(
    ("text", "error"),
    [
        ("scripts/ci/big.py\n", "expected 'scripts/ci/<path>.py reason'"),
        ("other/big.py some reason\n", "expected 'scripts/ci/<path>.py reason'"),
        ("scripts/ci/a.py one\nscripts/ci/a.py two\n", "duplicate entry"),
    ],
    ids=["no-reason", "outside-scripts-ci", "duplicate"],
)
def test_bad_list_line_fails(check: ModuleType, text: str, error: str) -> None:
    """A list line without a reason, outside scripts/ci or repeated is an error."""
    _, errors = check.parse_exceptions(text)
    assert_that(errors).is_length(1)
    assert_that(errors[0]).contains(error)


def test_reason_may_hold_a_hash(check: ModuleType) -> None:
    """Only lines starting with # are comments; a reason keeps its issue number."""
    listed, errors = check.parse_exceptions(f"# head\n{ENTRY}")
    assert_that(errors).is_empty()
    assert_that(listed).is_equal_to({"scripts/ci/big.py": "split planned in #1626"})


def test_unparsable_module_fails(
    check: ModuleType,
    repo: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A module that does not parse or decode is an error, never skipped."""
    write(repo, "broken.py", "def (:\n")
    (repo / "scripts" / "ci" / "latin.py").write_bytes(b'"""calf\xe9"""\n')
    (repo / "scripts" / "ci" / "nul.py").write_bytes(b'"""A module."""\nx = 1\x00\n')
    assert_that(run(check, repo)).is_equal_to(1)
    assert_that(capsys.readouterr().out).contains(
        "scripts/ci/broken.py:1: does not parse",
        "scripts/ci/latin.py:1: does not read",
        "scripts/ci/nul.py:",
    )


def test_missing_source_tree_fails(
    check: ModuleType,
    tmp_path: Path,
    repo: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A repository root without scripts/ci is an error."""
    empty = tmp_path / "empty"
    empty.mkdir()
    code = check.main(["--repo-root", str(empty), "--exceptions", str(repo / LIST)])
    assert_that(code).is_equal_to(1)
    assert_that(capsys.readouterr().out).contains("no such directory")


def test_unreadable_list_fails(
    check: ModuleType,
    repo: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A missing exception list is an error."""
    (repo / LIST).unlink()
    assert_that(run(check, repo)).is_equal_to(1)
    assert_that(capsys.readouterr().out).contains(
        "ERROR: cannot read the exception list",
    )


def test_ratchet_fails_on_new_entry(
    check: ModuleType,
    repo: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """An entry the base list does not have fails, even for a long module."""
    write(repo, "big.py", long_module(500))
    listing(repo, ENTRY)
    base = tmp_path / "base.txt"
    base.write_text("# empty\n", encoding="utf-8")
    assert_that(run(check, repo, "--base-exceptions", str(base))).is_equal_to(1)
    assert_that(capsys.readouterr().out).contains(
        "The exception list grew against the base exception list",
        "scripts/ci/big.py: new exception entry",
    )


def test_ratchet_allows_removed_entry_and_new_reason(
    check: ModuleType,
    repo: Path,
    tmp_path: Path,
) -> None:
    """Dropping an entry or rewording a reason is allowed."""
    write(repo, "big.py", long_module(500))
    listing(repo, "scripts/ci/big.py a better reason\n")
    base = tmp_path / "base.txt"
    base.write_text("scripts/ci/big.py old\nscripts/ci/gone.py old\n", encoding="utf-8")
    assert_that(run(check, repo, "--base-exceptions", str(base))).is_equal_to(0)


def test_bad_base_line_fails(check: ModuleType, repo: Path, tmp_path: Path) -> None:
    """A malformed base list is an error, not an empty base."""
    base = tmp_path / "base.txt"
    base.write_text("not-a-path\n", encoding="utf-8")
    assert_that(run(check, repo, "--base-exceptions", str(base))).is_equal_to(1)


@pytest.fixture(name="history")
def fixture_history(repo: Path) -> Path:
    """Return the scratch repository as a git repository with no commit yet."""
    if shutil.which("git") is None:
        pytest.skip("git is not installed")
    git(repo, "init", "--quiet")
    return repo


def test_base_ref_before_the_check_establishes_the_list(
    check: ModuleType,
    history: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A base without the script predates the check: the first list is allowed."""
    (history / LIST).unlink()
    commit_all(history, "base")
    write(history, "big.py", long_module(500))
    listing(history, ENTRY)
    assert_that(run(check, history, "--base-ref", "HEAD")).is_equal_to(0)
    assert_that(capsys.readouterr().out).contains("which predates the check")


def test_base_ref_with_script_and_no_list_allows_nothing(
    check: ModuleType,
    history: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A base that has the script but no list allows no entry."""
    (history / LIST).unlink()
    (history / SCRIPT_PATH).write_text(DOCUMENTED, encoding="utf-8")
    commit_all(history, "base")
    write(history, "big.py", long_module(500))
    listing(history, ENTRY)
    assert_that(run(check, history, "--base-ref", "HEAD")).is_equal_to(1)
    assert_that(capsys.readouterr().out).contains("which has no exception list")


def test_base_ref_reads_the_base_list(check: ModuleType, history: Path) -> None:
    """The base list is read from the base revision with git."""
    write(history, "big.py", long_module(500))
    listing(history, ENTRY)
    commit_all(history, "base")
    assert_that(run(check, history, "--base-ref", "HEAD")).is_equal_to(0)


def test_missing_base_ref_fails(
    check: ModuleType,
    history: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A base revision that is not in the checkout is an error."""
    commit_all(history, "base")
    assert_that(run(check, history, "--base-ref", "HEAD^1")).is_equal_to(1)
    assert_that(capsys.readouterr().out).contains(
        "base revision HEAD^1 is not available",
    )


def test_pull_request_in_actions_reads_the_merge_parent(
    check: ModuleType,
    history: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """In a GitHub Actions pull_request run the base is HEAD^1."""
    commit_all(history, "base")
    write(history, "big.py", long_module(500))
    listing(history, ENTRY)
    commit_all(history, "head")
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("GITHUB_EVENT_NAME", "pull_request")
    assert_that(run(check, history)).is_equal_to(1)
    assert_that(capsys.readouterr().out).contains(
        "The exception list grew against the exception list of HEAD^1",
    )


def test_push_in_actions_skips_the_ratchet(
    check: ModuleType,
    repo: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A push run skips the ratchet: the pull request already ran it."""
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("GITHUB_EVENT_NAME", "push")
    assert_that(run(check, repo)).is_equal_to(0)
    assert_that(capsys.readouterr().out).contains(
        "a push, which the pull request already ratcheted",
    )


def test_summary_counts_each_rule(
    check: ModuleType,
    repo: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """--summary prints the docstring count and the long and listed modules."""
    write(repo, "big.py", long_module(500))
    listing(repo, ENTRY)
    assert_that(run(check, repo, "--summary")).is_equal_to(0)
    assert_that(capsys.readouterr().out).contains(
        "missing-docstring: 0",
        "module-length: 1 modules over 400 lines, 1 listed",
    )


def test_script_runs_as_a_file(repo: Path) -> None:
    """The script runs directly on the standard library alone, as CI runs it."""
    script = str(ROOT / SCRIPT_PATH)
    arguments = ["--repo-root", str(repo), "--exceptions", str(repo / LIST)]
    result = subprocess.run(  # noqa: S603 - fixed argv
        ["python3", "-I", script, *arguments],  # noqa: S607 - python3 from PATH
        capture_output=True,
        text=True,
        check=False,
    )
    assert_that(result.returncode).is_equal_to(0)
    assert_that(result.stdout).contains(OK)


@pytest.mark.parametrize(
    ("name", "command"),
    [
        ("scripts/ci/x.sh", 'echo -e "$message"'),
        ("scripts/ci/bootstrap/install.sh.in", "true && echo -ne text"),
        ("scripts/ci/bootstrap/mint.yml", "  run: echo -n -e text"),
        (".github/actions/test/guard.sh", "echo \\\n  -e text"),
    ],
)
def test_escape_interpreting_echo_fails(
    check: ModuleType,
    repo: Path,
    capsys: pytest.CaptureFixture[str],
    name: str,
    command: str,
) -> None:
    """Reject escape interpretation in scripts and inline block sources."""
    path = repo / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"#!/bin/bash\n{command}\n", encoding="utf-8")
    assert_that(run(check, repo, "--summary")).is_equal_to(1)
    assert_that(capsys.readouterr().out).contains(
        f"{name}:2: [echo-escapes]",
        "echo-escapes: 1",
    )


def test_literal_output_passes(check: ModuleType, repo: Path) -> None:
    """Allow comments, plain echo and fixed printf formats."""
    write(repo, "ok.sh", "# echo -e is forbidden\necho -n x\nprintf '%s\\n' x\n")
    assert_that(run(check, repo)).is_equal_to(0)


@pytest.mark.parametrize(
    "command",
    [
        "/bin/echo -e x",
        'true || ./tools/echo "-ne" x',
        "shopt -s xpg_echo",
        "shopt -s extglob xpg_echo",
        "shopt -sq xpg_echo",
        "shopt -qs xpg_echo",
        "shopt -sp xpg_echo",
        "printf '%b' \"'$value'\"",
        '''printf '%b' "$message"''',
        '''printf -v result "%s %b" text "${value}"''',
        '''printf '%b' literal "$next"''',
        '''printf '%b[%s]%b %s\\n' "$colour" INFO "$reset" "$message"''',
        "cat <<EOF\necho -e ignored\nEOF\n/bin/echo -e x",
        "cat <<<word\n/bin/echo -e x",
    ],
)
def test_escape_commands_fail(check: ModuleType, repo: Path, command: str) -> None:
    """Reject explicit commands that interpret escapes in variable data."""
    write(repo, "bad.sh", command + "\n")
    offences = check.shell_offences(repo, [])
    assert_that([item.line for item in offences]).is_equal_to([command.count("\n") + 1])


@pytest.mark.parametrize(
    "command",
    [
        'log_info "use echo -e here"',
        "log_info 'use echo -e here'",
        "echo ok # echo -e text",
        "cat <<'EOF'\necho -e text\nEOF",
        'cat <<-"EOF"\n\t/bin/echo -e x\n\tshopt -s xpg_echo\n\tEOF',
        "/bin/echo -E text",
        "/bin/myecho -e x",
        "shopt -u xpg_echo",
        "shopt -q xpg_echo",
        "shopt -uq xpg_echo",
        "shopt -so xpg_echo",
        "shopt -os xpg_echo",
        "shopt -s extglob",
        '''printf '%s' "$value"''',
        '''printf '%%b %s' "$value"''',
        '''printf '%b %s' '\\n' "$message"''',
        "printf '%b' '$message'",
        "printf '%b' \"'\\$value'\"",
        """printf '%b' '"$value"'""",
        '''printf '%b' "\\$message"''',
        '''log_info "shopt -s xpg_echo or printf '%b' $value"''',
    ],
)
def test_escape_mentions_pass(check: ModuleType, repo: Path, command: str) -> None:
    """Skip quoted examples, comments, heredocs and literal arguments."""
    write(repo, "ok.sh", command + "\n")
    assert_that(run(check, repo)).is_equal_to(0)


@pytest.mark.parametrize(
    ("command", "lines"),
    [
        ('result="$(echo -e "$message")"', [1]),
        ('log_info "prefix $(echo -e "$message") suffix"', [1]),
        ('result="$(printf \'%s\' "$(echo -e "$message")")"', [1]),
        ('ec\\\nho -e "$message"', [1]),
        ('echo -\\\nne "$message"', [1]),
        ('true\nresult="$(\necho -e "$message"\n)"', [3]),
        ('ec\\\nho ok\necho -e "$message"', [3]),
        ("# don't\nec\\\nho -e msg", [2]),
        ("cat <<EOF\ndon't\nEOF\nec\\\nho -e msg", [4]),
        ("# ignore " + "\\\n" + "echo -e msg", [2]),
        ('echo "# don\'t"\nec\\\nho -e msg', [2]),
        ("echo word#don't\nec\\\nho -e msg", []),
        ("cat <<EOF\n'\\\necho -e msg\nEOF\nec\\\nho -e msg", [5]),
        ('# don\'t\nresult="$(ec\\\nho -e msg)"', [2]),
        ("log_info '$(echo -e x)'", []),
        ("'ec\\\nho' -e text", []),
        ("echo " + "\\" * 2 + "\n-e text", []),
        ('log_info "\\$(echo -e x)"', []),
        ('# result="$(echo -e x)"', []),
        ('cat <<EOF\nresult="$(echo -e x)"\nEOF', []),
        ('log_info "literal echo -e text"', []),
        ('result="$(echo -E "$message")"', []),
    ],
)
def test_nested_escape_commands_and_continuations(
    check: ModuleType, repo: Path, command: str, lines: list[int]
) -> None:
    """Find executed substitutions and joined tokens at physical source lines."""
    write(repo, "nested.sh", command + "\n")
    assert_that([item.line for item in check.shell_offences(repo, [])]).is_equal_to(
        lines
    )


@pytest.mark.parametrize(
    ("command", "lines"),
    [
        ('>log echo -e "$message"', [1]),
        ('env -i /bin/echo -e "$message"', [1]),
        ('sudo -n /bin/echo -e "$message"', [1]),
        ('sudo -u user -- /bin/echo -e "$message"', [1]),
        ('sudo --user user -n /bin/echo -e "$message"', [1]),
        ('env -u FOO -- FOO="1" /bin/echo -e "$message"', [1]),
        ('FOO=1 env -i sudo -u user -- /bin/echo -e "$message"', [1]),
        ('env -i FOO=1 /bin/echo -E "$message"', []),
        ('log_info env -i /bin/echo -e "$message"', []),
        ('env -u echo /bin/echo -E "$message"', []),
        ('sudo -u echo /bin/echo -E "$message"', []),
        ('env -- "FOO=1" echo -e text', [1]),
        ('echo >&2 -e "$message"', [1]),
        ("echo 2>/dev/null -e test", [1]),
        ("echo 2>>log -ne test", [1]),
        ("echo <>log -e test", [1]),
        ("echo >|log -e test", [1]),
        ("echo {log}>out -e test", [1]),
        ("echo 0<&3 -e test", [1]),
        ("echo &>log -e test", [1]),
        ('>log printf "%b" "$message"', [1]),
        ('printf "%b" 2>/dev/null "$message"', [1]),
        ('printf -v result >log "%s %b" text "$message"', [1]),
        ("shopt 2>/dev/null -s xpg_echo", [1]),
        (">log shopt -s xpg_echo", [1]),
        ('echo >"$(printf "%s" "$(echo -e test)")" ok', [1]),
        ("echo > >(echo -e test) ok", [1]),
        ("cat <(echo -e test)", [1]),
        ("echo 2<<EOF -e test\nignored\nEOF", [1]),
        ('echo <<<"data" -e test', [1]),
        ("echo >log ok; echo -e test", [1]),
        ("echo >log ok\necho -e test", [2]),
        ("echo >log ok && echo -e test", [1]),
        ("echo >log ok | echo -e test", [1]),
        ('echo >"echo -e test" ok', []),
        ("echo >'$(echo -e test)' ok", []),
        ('echo ">log" -e test', []),
        ('echo ">" -e test', []),
        ("echo \\>log -e test", []),
        ("echo 2 >log -e test", []),
        ("echo literal2>log -e test", []),
        ('printf "%b %s" >log literal "$message"', []),
        ('printf "%s %b" "$message" >log literal', []),
        ('printf "%s" >log "$message"', []),
        ("shopt >log -u xpg_echo", []),
        ("echo >log; shopt -q xpg_echo", []),
        ("cat 2<<EOF\necho -e ignored\nEOF", []),
        ('echo > >(printf "%s" "$message") ok', []),
        ('log_info "literal >(echo -e test)"', []),
    ],
)
def test_shell_redirections_preserve_commands(
    check: ModuleType, repo: Path, command: str, lines: list[int]
) -> None:
    """Exclude redirection syntax while retaining arguments and executed targets."""
    write(repo, "redirect.sh", command + "\n")
    assert_that([item.line for item in check.shell_offences(repo, [])]).is_equal_to(
        lines
    )


@pytest.mark.parametrize(
    ("command", "lines"),
    [
        ("x=$(\n  # don't\n  echo -e msg\n)\necho -e after", [3, 5]),
        ('x="$(\n  # don\'t\n  echo -e msg\n)"\necho -e after', [3, 5]),
        (
            "x=$(cat <<EOF\ndon't\necho -e ignored\nEOF\necho -e msg\n)\necho -e after",
            [5, 7],
        ),
        (
            "x=\"$(cat <<EOF\ndon't\necho -e ignored\nEOF\n"
            'echo -e msg\n)"\necho -e after',
            [5, 7],
        ),
        ('x="$(\n if ((1)); then printf \'%s\' "don\'t"; fi\n)"\nec\\\nho -e msg', [4]),
        ('x="$(printf "%s" word#don\'t)"\necho -e ignored', []),
        ('x="$(printf "%s" word\\ #don\'t)"\necho -e ignored', []),
    ],
)
def test_substitution_comments_and_parentheses(
    check: ModuleType, repo: Path, command: str, lines: list[int]
) -> None:
    """Keep substitution comments, heredocs and parentheses in their own scope."""
    write(repo, "substitution.sh", command + "\n")
    assert_that([item.line for item in check.shell_offences(repo, [])]).is_equal_to(
        lines
    )


@pytest.mark.parametrize(
    "source",
    [
        "scripts/ci/actions/external-canary.sh",
        "scripts/ci/actions/run-bats-tests.sh",
        "scripts/ci/actions/ghcr-cleanup.sh",
        "scripts/ci/lib/python.sh",
        "scripts/ci/maintenance/prune-build-staging-tags.sh",
    ],
)
def test_real_script_escape_sentinel(
    check: ModuleType, repo: Path, source: str
) -> None:
    """Detect forbidden output after real scripts' nested shell constructs."""
    script = (ROOT / source).read_text(encoding="utf-8") + "\nec\\\nho -e sentinel\n"
    write(repo, "canary.sh", script)
    assert_that([item.line for item in check.shell_offences(repo, [])]).contains(
        script.count("\n") - 1
    )


@pytest.mark.parametrize(
    ("command", "lines"),
    [
        ('e""cho -e "$message"', [1]),
        ("'ec'\"ho\" -'n'\"e\" text", [1]),
        (r"\echo \-e text", [1]),
        ('pri""ntf "%""b" "$message"', [1]),
        ("printf '%''b' \"$message\"", [1]),
        ('printf "-""v" result "-""-" "%""b" "$message"', [1]),
        ('sh""opt -"s" xpg_"echo"', [1]),
        ('result="`echo -e "$message"`"', [1]),
        ("printf '%b' \"`cat message.txt`\"", [1]),
        ("printf '%b' '`cat message.txt`'", []),
        (r'printf "%b" "\`cat message.txt\`"', []),
        ('echo `date`\nresult="`echo -e "$message"`"', [2]),
        ("echo `date`\n# see `foo`; echo -e fake", []),
        (r'result="`echo \"-e\" \"$message\"`"', [1]),
        ('result="`echo \\"don\'t\\"`"\nec\\\nho -e msg', [2]),
        ("result=\"`printf '%b' \\$message`\"", [1]),
        (r'result="`printf \"%b\" \"\\\$message\"`"', []),
        (r"result=`echo \"-e\" msg`", []),
        (r'result="`echo \`echo -e msg\``"', [1]),
        ('true\nresult="`\necho \\"-e\\" msg\n`"', [3]),
        ('"if" echo -e text', []),
        ('"FOO=1" echo -e text', []),
        ('FOO""=1 echo -e text', []),
        ('FOO="1" echo -e text', [1]),
        ('result="$(echo `echo -e text`)"', [1]),
        ('result="`# echo -e ignored\necho -e text`"', [2]),
        ("result=\"`printf '%b' '$message'`\"", []),
        ('log_info "prefix `echo -e "$message"` suffix"', [1]),
        ('true\nresult="`\ne""cho -e "$message"\n`"', [3]),
        ('result="`ec\\\nho -e "$message"`"', [1]),
        ('result="`echo -E "$message"`"\necho -e next', [2]),
        ('printf "%""b" \'$message\'', []),
        ('printf "%""b" "\\$message"', []),
        ('printf "%""s" "$message"', []),
        ('echo "e""cho -e text"', []),
        ('echo "\\`echo -e text\\`"', []),
        ("echo '`echo -e text`'", []),
        ('# result="`echo -e "$message"`"', []),
        ('cat <<EOF\nresult="`echo -e "$message"`"\nEOF', []),
        (r'"ec\ho" -e text', []),
        (r"'ec\ho' -e text", []),
        ('printf "%""b %s" literal "$message"', []),
    ],
)
def test_shell_quote_fragments_and_backticks(
    check: ModuleType, repo: Path, command: str, lines: list[int]
) -> None:
    """Normalize shell syntax without interpreting quoted data as commands."""
    write(repo, "fragments.sh", command + "\n")
    assert_that([item.line for item in check.shell_offences(repo, [])]).is_equal_to(
        lines
    )


@pytest.mark.parametrize(
    ("command", "lines"),
    [
        ('function log { echo -e "$*"; }', [1]),
        ('function log-info { echo -e "$*"; }', [1]),
        ('function log.info { echo -e "$*"; }', [1]),
        ('function log::info { echo -e "$*"; }', [1]),
        ('function log { printf "%b" "$*"; }', [1]),
        ("function log { shopt -s xpg_echo; }", [1]),
        ('function log() { echo -e "$*"; }', [1]),
        ('log() { echo -e "$*"; }', [1]),
        ('function log\n{ echo -e "$*"; }', [2]),
        ('true\nfunction log { ec\\\nho -e "$*"; }', [2]),
        ('function log {\n echo -e "$*";\n}', [2]),
        ('function log { echo -E "$*"; }', []),
        ('function log { printf "%s" "$*"; }', []),
        ("function log { shopt -u xpg_echo; }", []),
        ('log_info function log { echo -e "$*"; }', []),
        ('"function" log { echo -e "$*"; }', []),
        ('function "log" { echo -e "$*"; }', []),
        ('function "log-info" { echo -e "$*"; }', []),
        ("function 'log.info' { echo -e text; }", []),
        ('function log::"info" { echo -e "$*"; }', []),
        ('function log\\-info { echo -e "$*"; }', []),
        ('log_info function log-info { echo -e "$*"; }', []),
        ('function log.info extra { echo -e "$*"; }', []),
        ('log_info "function log::info { echo -e text; }"', []),
        ('function log "{" echo -e "$*"; }', []),
        ('function log extra { echo -e "$*"; }', []),
        ('log_info "function log { echo -e text; }"', []),
    ],
)
def test_shell_function_declarations(
    check: ModuleType, repo: Path, command: str, lines: list[int]
) -> None:
    """Recognize function bodies while keeping ordinary arguments literal."""
    write(repo, "functions.sh", command + "\n")
    assert_that([item.line for item in check.shell_offences(repo, [])]).is_equal_to(
        lines
    )


@pytest.mark.parametrize(
    ("command", "lines"),
    [
        ('command -p echo -e "$message"', [1]),
        ('exec -c /bin/echo -e "$message"', [1]),
        ('exec -l /bin/echo -e "$message"', [1]),
        ('exec -cl /bin/echo -e "$message"', [1]),
        ('exec -a name /bin/echo -e "$message"', [1]),
        ('exec -aname /bin/echo -e "$message"', [1]),
        ('exec -cla name /bin/echo -e "$message"', [1]),
        ('exec -claname /bin/echo -e "$message"', [1]),
        ('exec -a echo /bin/echo -E "$message"', []),
        ('exec -aecho printf "%s" "$message"', []),
        ('exec -cla echo printf "%s" "$message"', []),
        ('exec -a echo -e "$message"', []),
        ("exec -cla echo", []),
        ('time -p echo -e "$message"', [1]),
        ('time -- echo -e "$message"', [1]),
        ('time -p -- echo -e "$message"', [1]),
        ('time -p echo -E "$message"', []),
        ("env -i time -p command -p exec -cla echo /bin/echo -e text", [1]),
        ("time -p command -v echo -e text", []),
        ("exec -c command -V echo -e text", []),
        ('command -- echo -e "$message"', [1]),
        ('command -p -- echo -e "$message"', [1]),
        ('command -p builtin echo -e "$message"', [1]),
        ("env -i command -p sudo -n command -- echo -e text", [1]),
        ("command -p env -i echo -E text", []),
        ("command -v echo -e text", []),
        ("command -V echo -e text", []),
        ("command -pv echo -e text", []),
        ("command -Vp echo -e text", []),
        ("command -p -v echo -e text", []),
        ("env -i command -pV echo -e text", []),
        ("command -- command -v echo -e text", []),
        ("command -v echo\necho -e text", [2]),
        ("x=$(echo `true`#foo)\necho -e sentinel", [2]),
        ("time FOO=1 echo -e text", [1]),
        ("echo $'-e' \"$message\"", [1]),
        (r"echo $'\x2de' text", [1]),
        (r"echo $'\055e' text", [1]),
        (r"$'\x65cho' -e text", [1]),
        (r"ec$'ho' -$'e' text", [1]),
        ("printf $'%b' \"$message\"", [1]),
        ("printf $'\\x25b' \"$message\"", [1]),
        ("echo $'-E' \"$message\"", []),
        (r"echo $'\x02de' text", []),
        (r"echo $'\x2d65' text", []),
        (r"echo '$\x2de' text", []),
        ("echo \"$'-e'\" text", []),
        (r"echo $'it\'s' -e text", []),
        ("printf '%b' $'$value'", []),
        (r"printf '%b' $'it\'s $value'", []),
        ("time ! echo -e text", [1]),
        ("time { echo -e text; }", [1]),
        ("time -p FOO=1 echo -e text", [1]),
        ('FOO="a\nb" echo -e text', [2]),
        ('env "FOO=a\nb" echo -e text', [1]),
        ('x="$(echo "(( ")"\ncat <<EOF\necho -e example\nEOF', []),
        (
            'echo "$(printf "%s" "(( " ; cat <<EOF\ndon\'t\nEOF\n)"\nec\\\nho -e after',
            [5],
        ),
        ("x=$(echo $(true)#foo)\necho -e sentinel", [2]),
        ("x=$(echo $((1+1))#foo)\necho -e sentinel", [2]),
        ("x=$(echo <(true)#foo)\necho -e sentinel", [2]),
        ("cat <<'END'_TEXT\necho -e example\nEND_TEXT\necho -e after", [4]),
        ('cat <<END"_TEXT"\necho -e example\nEND_TEXT\nec\\\nho -e after', [4]),
        ("cat <<END\\ \necho -e example\nEND \necho -e after", [4]),
        ("cat <<E\\ND_TEXT\necho -e example\nEND_TEXT\necho -e after", [4]),
        ("cat <<'END'\\ TEXT\necho -e example\nEND TEXT\necho -e after", [4]),
        ('cat 3<<-EN"D"\n\techo -e example\n\tEND\necho -e after', [4]),
        ('cat <<"E\\q"\necho -e example\nE\\q\necho -e after', [4]),
        ("cat <<''\necho -e example\n\necho -e after", [4]),
        ("cat <<'' <<''\necho -e one\n\necho -e two\n\necho -e after\n", [6]),
        ("cat <<A'B' <<C\\D\necho -e one\nAB\necho -e two\nCD\necho -e after", [6]),
        (
            "x=\"$(cat <<EN'D'\necho -e example\nEND\n"
            'echo -e inner\n)"\necho -e after',
            [4, 6],
        ),
        ('echo "(("\ncat <<END\necho -e example\nEND\necho -e after', [5]),
        ("cat <<<END\necho -e after\nEND", [2]),
        ("((n << END))\necho -e after\nEND", [2]),
        ("x=$((n << END))\necho -e after\nEND", [2]),
    ],
)
def test_command_options_and_complete_heredoc_words(
    check: ModuleType, repo: Path, command: str, lines: list[int]
) -> None:
    """Keep introspection and literal bodies separate from executed commands."""
    write(repo, "words.sh", command + "\n")
    assert_that([item.line for item in check.shell_offences(repo, [])]).is_equal_to(
        lines
    )

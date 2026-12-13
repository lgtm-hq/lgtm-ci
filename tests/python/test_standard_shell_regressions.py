# SPDX-License-Identifier: MIT
"""Regression tests for shell array data, control quotes and command prefixes."""

from collections.abc import Callable
from pathlib import Path
from types import ModuleType

import pytest
from assertpy import assert_that


@pytest.fixture(name="check", scope="module")
def fixture_check(load_script: Callable[[str], ModuleType]) -> ModuleType:
    """Load the source validator for shell offence collection."""
    return load_script("scripts/ci/quality/validate_source_standard.py")


@pytest.fixture(name="repo")
def fixture_repo(tmp_path: Path) -> Path:
    """Create a script directory for shell regression fixtures."""
    (tmp_path / "scripts" / "ci").mkdir(parents=True)
    return tmp_path


def write(repo: Path, name: str, text: str) -> None:
    """Write shell source beneath the fixture's CI directory."""
    (repo / "scripts" / "ci" / name).write_text(text, encoding="utf-8")


@pytest.mark.parametrize(
    ("command", "lines"),
    [
        ("""printf '%(foo) %b' "$data" """, [1]),
        ("""printf '%(%b)x' "$data" """, [1]),
        ("""printf '%(unclosed %b' "$data" """, [1]),
        ("""printf '%((%b)T %s' "$data" literal""", [1]),
        ("""printf '%*(foo)x %b' 5 "$data" """, [1]),
        ("""printf '%*(foo)x %b' "$data" literal""", []),
        ("""printf '%(%(%b)T)x' "$data" """, []),
        ("""printf '%(%(%b)T)x %b' -1 "$data" """, [1]),
        ('''printf '%(year)T %s %b' -1 literal "$data"''', [1]),
        ('''printf '%(%Y-%m-%d)T %s %b' -1 literal "$data"''', [1]),
        ('''printf '%((%b) %Y)T %s %b' -1 literal "$data"''', [1]),
        ('''printf '%(%*b)T %s %b' -1 literal "$data"''', [1]),
        ('''printf '%(%b)T %s' -1 "$data"''', []),
        ("""printf '%((%b) %Y)T %s %b' -1 "$data" literal""", []),
        ("""printf '%(year)T %s %b' -1 literal '$data' """, []),
        ('''printf '%(year)T %s %b' -1 literal literal -1 literal "$data"''', [1]),
        ("""printf '%%(%b)T %s' "$data" literal""", [1]),
        ('''printf '%10(%Y)T %*.*s %b' -1 4 2 literal "$data"''', [1]),
        ("""printf '%10(%Y)T %*.*s %b' -1 4 2 "$data" literal""", []),
        ('''printf '%*.*(%Y)T %s %b' 10 2 -1 literal "$data"''', [1]),
        ("""printf '%*.*(%Y)T %s %b' 10 2 -1 "$data" literal""", []),
    ],
)
def test_printf_date_format_operands(
    check: ModuleType, repo: Path, command: str, lines: list[int]
) -> None:
    """Keep date directives opaque while pairing escape conversions with data."""
    write(repo, "dates.sh", command + "\n")
    assert_that([item.line for item in check.shell_offences(repo, [])]).is_equal_to(
        lines
    )


@pytest.mark.parametrize(
    ("command", "lines"),
    [
        (r"args=(echo -e 'hello\n')", []),
        ("args+=(echo -e text)", []),
        ("declare -a args=(echo -e text)", []),
        ("args=(\n echo -e text\n printf '%b' \"$value\"\n)", []),
        ("args=('$(echo -e text)' '`echo -e text`' '<(echo -e text)')", []),
        ('args=("$(echo -e text)")', [1]),
        ('args+=(\n "$(echo -e text)"\n)', [2]),
        ("declare -a args=(`echo -e text`)", [1]),
        ("args=(<(echo -e text) >(echo -e text))", [1, 1]),
        ('args=("$(args=(echo -e literal); echo -e text)")', [1]),
        ("args=(\n # ) echo -e literal\n echo -e text\n)\necho -e text", [5]),
        ("args=(echo -e literal); echo -e text", [1]),
        ("args=(\n echo -e literal\n)\nec\\\nho -e text", [4]),
        ("(echo -e text)", [1]),
        ("args=(echo -e literal)\n(echo -e text)", [2]),
    ],
)
def test_array_literals_and_executable_substitutions(
    check: ModuleType, repo: Path, command: str, lines: list[int]
) -> None:
    """Skip array data while retaining executed substitutions and physical lines."""
    write(repo, "arrays.sh", command + "\n")
    assert_that([item.line for item in check.shell_offences(repo, [])]).is_equal_to(
        lines
    )


@pytest.mark.parametrize(
    ("literal", "expected"),
    [(r"$'\c\\'", b"\x1c"), (r"$'\c'", b"\\c"), (r"$'\c\''", b"\x1c'")],
)
def test_ansi_control_quote_boundaries(
    load_script: Callable[[str], ModuleType], literal: str, expected: bytes
) -> None:
    """Bound control decoding to the quote body and retain following commands."""
    words = load_script("scripts/ci/quality/standard_shell_words.py")
    decoded, cursor = words._ansi_quote(  # pylint: disable=protected-access
        literal + "\necho -e bad", 0
    )
    assert_that(decoded.encode("utf-8", errors="surrogateescape")).is_equal_to(expected)
    assert_that(cursor).is_equal_to(len(literal))
    shell = load_script("scripts/ci/quality/standard_shell.py")
    assert_that(
        list(shell.escape_lines("echo " + literal + "\necho -e bad"))
    ).is_equal_to([2])


@pytest.mark.parametrize(
    ("command", "lines"),
    [
        ('coproc FOO=1 echo -e "$message"', [1]),
        ('coproc FOO=1 BAR=2 printf "%b" "$message"', [1]),
        ('coproc FOO=1 command echo -e "$message"', [1]),
        ('coproc "worker" "{" echo -e "$message"; }', []),
        ('function "worker" { echo -e "$message"; }', []),
        ('printf -va -vb "%b" "$message"', [1]),
        ('printf -v a -vb -v c -- "%b" "$message"', [1]),
        ('printf -- -va -vb "%b" "$message"', []),
        ('printf -va -- -vb "%b" "$message"', []),
    ],
)
def test_coproc_assignments_and_repeated_printf_destinations(
    check: ModuleType, repo: Path, command: str, lines: list[int]
) -> None:
    """Scan assignments after coproc and repeated printf destination options."""
    write(repo, "destinations.sh", command + "\n")
    assert_that([item.line for item in check.shell_offences(repo, [])]).is_equal_to(
        lines
    )


@pytest.mark.parametrize(
    ("command", "lines"),
    [
        ("((echo -e))", []),
        ("n=$((echo -e))", []),
        ("for ((echo -e; 0; i++)); do :; done", []),
        ('echo "$((echo -e))"', []),
        ("((n=(echo -e)))", []),
        ("n=$((1 + $((echo -e))))", []),
        ("((n=$(echo -e 3)))", [1]),
        ("n=$((1 + $(echo -e 3)))", [1]),
        ("((n=`echo -e 3`))", [1]),
        ("n=$((1 + $(( $(echo -e 3) ))))", [1]),
        ("for ((n=$(echo -e 3); 0; i++)); do echo -e body; done", [1, 1]),
        ("((echo -e)); echo -e after", [1]),
        ("n=$((echo -e))\n(echo -e after)", [2]),
        ("((n=$(\necho -e 3\n)))\nec\\\nho -e after", [2, 4]),
        ("((n << END))\ncat <<END\necho -e ignored\nEND\necho -e after", [5]),
        ("((n=$(cat <<END\necho -e ignored\nEND\necho -e 3\n)))", [4]),
        ("( (echo -e real) )", [1]),
        ("n=$( (echo -e real) )", [1]),
    ],
)
def test_arithmetic_operands_and_executable_substitutions(
    check: ModuleType, repo: Path, command: str, lines: list[int]
) -> None:
    """Skip arithmetic data while scanning substitutions and following commands."""
    write(repo, "arithmetic.sh", command + "\n")
    assert_that([item.line for item in check.shell_offences(repo, [])]).is_equal_to(
        lines
    )


@pytest.mark.parametrize(
    ("command", "lines"),
    [
        ('value="$(case x in x) echo -e hi;; esac)"', [1]),
        ('value="$(case x in a|x) echo -e hi;; *) :;; esac)"', [1]),
        ('value="$(case x in (x) echo -e hi;; esac)"', [1]),
        ('value="$(case x in a) :;; x) echo -e hi;; esac)"', [1]),
        ('value="$(case x in x) :; echo -e hi; esac)"', [1]),
        ('value="$(case x in x) echo "$(echo -e hi)";; esac)"', [1]),
        ('value="$(case x in x) case y in y) echo -e hi;; esac;; esac)"', [1]),
        ('value="$(case "x" in x) echo -e hi;; esac)"', [1]),
        ("value=\"$(case $'x' in x) echo -e hi;; esac)\"", [1]),
        ("value=$(case x in x) echo -e hi;; esac)", [1]),
        ("cat <(case x in x) echo -e hi;; esac)", [1]),
        ('value="$(case case in\ncase) echo -e hi;; esac)"', [2]),
        ('value="$(echo case; echo -e hi)"', [1]),
        ('value="$(case x in "echo -e") :;; esac)"', []),
        ('value="$(echo case x in)"\necho -e after', [2]),
        ('value="$(case x in x) echo case;; esac)"; echo -e after', [1]),
        ('value="$(case x in x) echo -e hi;; esac)"\nec\\\nho -e after', [1, 2]),
        ('value="$(case x in x)\n echo -e hi\n ;;\nesac)"\necho -e after', [2, 5]),
        (
            "value=\"$(case x in x) printf '%s' "
            "'case x in x) echo -e hi;; esac';; esac)\"",
            [],
        ),
    ],
)
def test_case_pattern_parentheses_in_substitutions(
    check: ModuleType, repo: Path, command: str, lines: list[int]
) -> None:
    """Keep case arms inside substitutions without losing real scope closers."""
    write(repo, "case.sh", command + "\n")
    assert_that([item.line for item in check.shell_offences(repo, [])]).is_equal_to(
        lines
    )


@pytest.mark.parametrize(
    "data",
    [
        "args=(case x in x)",
        "args=(\n case\n foo\n in\n bar\n)",
        "(( case + x + in ))",
        'echo "$(( case + in ))"',
        "((n=(case + in)))",
        'args=("$(case x in x) echo -e hit;; esac)")',
        "args=(<(case x in x) echo -e hit;; esac))",
        "args=(>(case x in x) echo -e hit;; esac))",
        'echo "$(( $(case x in x) echo -e hit;; esac) ))"',
    ],
)
def test_case_words_in_data_preserve_following_commands(
    load_script: Callable[[str], ModuleType], data: str
) -> None:
    """Treat case words as data while retaining executable substitution arms."""
    shell = load_script("scripts/ci/quality/standard_shell.py")
    expected = [1] if "echo -e hit" in data else []
    following = data.count("\n") + 2
    assert_that(
        list(shell.escape_lines(data + "\necho -e after\nec\\\nho -e after"))
    ).is_equal_to([*expected, following, following + 1])


@pytest.mark.parametrize("operand", ["n=", "n=(", "n=$((1 + "])
def test_arithmetic_substitution_heredoc_preserves_continuations(
    load_script: Callable[[str], ModuleType], operand: str
) -> None:
    """Use the innermost executable scope for heredocs inside arithmetic."""
    shell = load_script("scripts/ci/quality/standard_shell.py")
    closing = ")" if operand == "n=(" else "))" if operand.startswith("n=$") else ""
    text = (
        "(("
        + operand
        + "$(cat <<END\ndon't\nEND\necho -e 3\n)"
        + closing
        + "))\nec\\\nho -e after"
    )
    assert_that(list(shell.escape_lines(text))).is_equal_to([4, 6])


@pytest.mark.parametrize("operand", ["a<(b<<1)", "a>(b<<1)", "n=(b<<1)", "n=(case+in)"])
@pytest.mark.parametrize(
    "wrapper",
    ["(({operand}))", 'x="$(({operand}))"', "for (({operand};0;)); do :; done"],
)
def test_arithmetic_grouping_keeps_following_continuations(
    load_script: Callable[[str], ModuleType], operand: str, wrapper: str
) -> None:
    """Keep comparisons and assignments inside arithmetic grouping."""
    shell = load_script("scripts/ci/quality/standard_shell.py")
    text = wrapper.format(operand=operand) + "\nec\\\nho -e hit\n1\nec\\\nho -e after"
    assert_that(list(shell.escape_lines(text))).is_equal_to([2, 5])


@pytest.mark.parametrize(
    "wrapper", ['x="$( {body})"', "cat <( {body} )", "cat >( {body} )"]
)
@pytest.mark.parametrize(
    "data",
    [
        "((case + in))",
        "args=(case x in x)",
        "args+=(case x in x)",
        "((n=(case+in)))",
        'args=("$(case x in x) echo -e nested;; esac)")',
        "((n=$(case x in x) echo -e nested;; esac)))",
    ],
)
def test_nested_inert_groups_preserve_executable_scopes(
    load_script: Callable[[str], ModuleType], wrapper: str, data: str
) -> None:
    """Ignore data grammar while retaining nested commands and scope closers."""
    shell = load_script("scripts/ci/quality/standard_shell.py")
    text = wrapper.format(body=data + "; echo -e hit") + "\nec\\\nho -e after"
    expected = [1, 1, 2] if "nested" in data else [1, 2]
    assert_that(list(shell.escape_lines(text))).is_equal_to(expected)

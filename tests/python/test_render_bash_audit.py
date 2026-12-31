# SPDX-License-Identifier: MIT
"""Tests for the table with one decision per shell script (#1427).

``scripts/ci/quality/render_bash_audit.py`` keeps ``docs/internal/bash-audit.md``.
No CI job of its own runs the check: :func:`test_repository_page_is_complete`
does, in the Python test jobs.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from types import ModuleType

import pytest
from assertpy import assert_that

PAGE = "docs/internal/bash-audit.md"
DURATIONS = ".github/shell-bats-durations.json"
REGISTER = "scripts/ci/quality/script-test-coverage-allowlist.txt"
ALPHA = "scripts/ci/actions/alpha.sh"
BETA = "scripts/ci/actions/beta.sh"
GLUE = "scripts/ci/release/glue.sh"
STAYS = "Parses a list. Its path has to stay."


class Tree:
    """A made-up repository: three scripts, their tests and recorded seconds."""

    def __init__(
        self,
        root: Path,
        audit: ModuleType,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        self.root = root
        self._audit = audit
        self._capsys = capsys
        seconds = {
            "tests/bats/test_alpha.bats": 2.5,
            "tests/bats/test_both.bats": 4.0,
        }
        self.write(ALPHA, "#!/usr/bin/env bash\n# comment\n\njq . file\n")
        self.write(BETA, "#!/usr/bin/env bash\ntrue\n")
        self.write(GLUE, "#!/usr/bin/env bash\ntrue\ntrue\n")
        self.write(REGISTER, "release/glue.sh # runs one command\n")
        self.write(DURATIONS, json.dumps({"sha": "0123456789", "durations": seconds}))
        self.write("tests/bats/test_alpha.bats", "run alpha.sh\n")
        self.write("tests/bats/test_both.bats", "run alpha.sh\nrun actions/beta.sh\n")

    def write(self, name: str, text: str) -> None:
        """Write one file of the repository."""
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def run(self, mode: str) -> tuple[int, str]:
        """Return the exit code and everything that was printed."""
        code = self._audit.main([mode, "--repo-root", str(self.root)])
        printed = self._capsys.readouterr()
        return code, printed.out + printed.err

    @property
    def page(self) -> str:
        """Return the page as it is now."""
        return (self.root / PAGE).read_text(encoding="utf-8")

    def cells(self, script: str) -> list[str]:
        """Return the cells of a script's row, without the script."""
        row = next(line for line in self.page.splitlines() if f"/{script})" in line)
        return [cell.strip() for cell in row.split("|")[2:-1]]

    def decide(self, script: str, decision: str, reason: str) -> None:
        """Write a decision into a row by hand."""
        lines = self.page.splitlines()
        for number, line in enumerate(lines):
            if f"/{script})" in line:
                cells = line.split("|")
                cells[-3:-1] = [f" {decision} ", f" {reason} "]
                lines[number] = "|".join(cells)
        self.write(PAGE, "\n".join(lines) + "\n")


@pytest.fixture(name="audit", scope="module")
def fixture_audit(load_script: Callable[[str], ModuleType]) -> ModuleType:
    """Load the script once per module."""
    return load_script("scripts/ci/quality/render_bash_audit.py")


@pytest.fixture(name="new")
def fixture_new(
    audit: ModuleType,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> Tree:
    """Return a repository without the page."""
    return Tree(root=tmp_path, audit=audit, capsys=capsys)


@pytest.fixture(name="tree")
def fixture_tree(new: Tree) -> Tree:
    """Return a repository whose page is complete."""
    new.run("--write")
    new.decide(ALPHA, "port", STAYS)
    new.decide(BETA, "keep", "Runs one command.")
    assert_that(new.run("--write")[0]).is_equal_to(0)
    return new


def test_repository_page_is_complete(audit: ModuleType) -> None:
    """Every shell script here has a decision, and the page fits its rows."""
    assert_that(audit.main(["--check"])).is_equal_to(0)


def test_first_page_asks_for_decisions(new: Tree) -> None:
    """A new page has every script, and fails until a person has decided."""
    code, printed = new.run("--write")
    assert_that(code).is_equal_to(1)
    assert_that(printed).contains(f"{ALPHA}: needs a decision")
    assert_that(printed).contains(f"{BETA}: needs a decision")
    assert_that(printed).does_not_contain(f"{GLUE}:")


def test_row_shows_lines_tests_and_seconds(tree: Tree) -> None:
    """Seconds of a test file with several scripts are marked as shared."""
    alpha = tree.cells(ALPHA)
    assert_that(alpha[:2]).is_equal_to(["4", "2.5, 4.0 shared"])
    assert_that(alpha[2]).is_equal_to("`test_alpha.bats`, `test_both.bats` (2 scripts)")
    assert_that(tree.cells(BETA)[1]).is_equal_to("4.0 shared")
    assert_that(tree.cells(GLUE)[1:3]).is_equal_to(["-", "none"])


def test_pytest_module_counts_without_seconds(tree: Tree) -> None:
    """A pytest module that declares a script is its test; no seconds exist."""
    tree.write("tests/bats/test_both.bats", "run alpha.sh\n")
    tree.write("tests/python/test_beta.py", f'BASH_UNDER_TEST = "{BETA}"\n')
    tree.run("--write")
    assert_that(tree.cells(BETA)[1:3]).is_equal_to(["not recorded", "`test_beta.py`"])


def test_long_test_list_is_cut(tree: Tree) -> None:
    """Only the first test files are named; the others are counted."""
    for number in range(6):
        tree.write(f"tests/bats/test_more_{number}.bats", "run beta.sh\n")
    tree.run("--write")
    assert_that(tree.cells(BETA)[2]).ends_with(", 2 more")


def test_same_name_in_two_folders_is_told_apart(tree: Tree) -> None:
    """Two test files with one name are two tests, so each shows its folder."""
    for name in ("unit", "integration"):
        tree.write(f"tests/bats/{name}/test_twin.bats", "run beta.sh\n")
    tree.run("--write")
    assert_that(tree.cells(BETA)[2]).contains(
        "`unit/test_twin.bats`", "`integration/test_twin.bats`"
    )


def test_decisions_survive_a_new_write(tree: Tree) -> None:
    """Changed numbers are written; the cells written by hand stay."""
    tree.write(ALPHA, "#!/usr/bin/env bash\n")
    assert_that(tree.run("--write")[0]).is_equal_to(0)
    alpha = tree.cells(ALPHA)
    assert_that([alpha[0], *alpha[3:]]).is_equal_to(["1", "port", STAYS])


def test_remaining_lines_come_from_the_rows(tree: Tree) -> None:
    """Scripts that stay count in full, a path that stays counts ten lines."""
    text = " ".join(tree.page.split())
    assert_that(text).contains("**About 15 of 9 lines", "5 lines in the scripts")
    tree.decide(ALPHA, "port", "Parses a list.")
    tree.run("--write")
    assert_that(tree.page).contains("**About 5 of 9 lines of Bash")


def test_changed_numbers_alone_pass(tree: Tree) -> None:
    """An edit of a script does not force an edit of the page."""
    tree.write(ALPHA, "#!/usr/bin/env bash\n")
    assert_that(tree.run("--check")[0]).is_equal_to(0)


def test_new_script_is_noticed(tree: Tree) -> None:
    """A script without a row fails, also after a write."""
    path = "scripts/examples/new.sh"
    tree.write(path, "true\n")
    code, printed = tree.run("--check")
    assert_that(code).is_equal_to(1)
    assert_that(printed).contains(f"{path}: no row")
    code, printed = tree.run("--write")
    assert_that(code).is_equal_to(1)
    assert_that(printed).contains(f"{path}: needs a decision")


def test_removed_script_is_noticed(tree: Tree) -> None:
    """A row without a script fails until the page is written again."""
    (tree.root / BETA).unlink()
    code, printed = tree.run("--check")
    assert_that(code).is_equal_to(1)
    assert_that(printed).contains(f"{BETA}: the script is gone")
    assert_that(tree.run("--write")[0]).is_equal_to(0)
    assert_that(tree.page).does_not_contain(BETA)


@pytest.mark.parametrize(
    ("decision", "reason", "message"),
    [
        ("later", "Not sure.", "needs a decision"),
        ("keep", "", "needs a decision"),
        ("glue", "Runs one command.", "disagree"),
    ],
)
def test_bad_decision_fails(
    tree: Tree,
    decision: str,
    reason: str,
    message: str,
) -> None:
    """An unknown word, no reason, or glue outside the register fails."""
    tree.decide(BETA, decision, reason)
    code, printed = tree.run("--check")
    assert_that(code).is_equal_to(1)
    assert_that(printed).contains(f"{BETA}: ").contains(message)


def test_register_owns_the_glue_rows(tree: Tree) -> None:
    """Reasons come from the register; a script that leaves it is named."""
    assert_that(tree.cells(GLUE)[3:]).is_equal_to(["glue", "runs one command"])
    tree.write(REGISTER, "release/glue.sh # runs one other command\n")
    assert_that(tree.run("--check")[1]).contains("differs from the register")
    tree.write(REGISTER, "")
    printed = tree.run("--check")[1]
    assert_that(printed).contains(f"{GLUE}: glue and", "disagree")
    assert_that(tree.run("--write")[1]).contains(f"{GLUE}: glue and", "disagree")


@pytest.mark.parametrize(
    ("old", "new_text"),
    [("About 15 of 9", "About 3 of 9"), ("0123456", "fedcba! ")],
)
def test_edited_text_fails(tree: Tree, old: str, new_text: str) -> None:
    """Totals and generated text cannot be changed by hand."""
    tree.write(PAGE, tree.page.replace(old, new_text))
    code, printed = tree.run("--check")
    assert_that(code).is_equal_to(1)
    assert_that(printed).contains("do not match the rows")


def test_second_row_fails(tree: Tree) -> None:
    """A script has one row only."""
    row = next(line for line in tree.page.splitlines() if f"/{BETA})" in line)
    tree.write(PAGE, tree.page.replace(row, f"{row}\n{row}"))
    assert_that(tree.run("--check")[1]).contains(f"{BETA}: two rows")
    before = tree.page
    assert_that(tree.run("--write")[1]).contains("two rows; keep one")
    assert_that(tree.page).is_equal_to(before)


def test_unreadable_row_loses_nothing(tree: Tree) -> None:
    """A ``|`` in a reason stops the write before the page is replaced."""
    tree.decide(BETA, "keep", "Runs a | b.")
    before = tree.page
    code, printed = tree.run("--write")
    assert_that(code).is_equal_to(1)
    assert_that(printed).contains(f"unreadable row for {BETA}")
    assert_that(tree.page).is_equal_to(before)


def test_space_at_the_end_of_a_row_loses_nothing(tree: Tree) -> None:
    """The row is read as if the space were not there."""
    before = tree.page
    tree.write(PAGE, before.replace(f"{STAYS} |", f"{STAYS} |  "))
    assert_that(tree.run("--write")[0]).is_equal_to(0)
    assert_that(tree.page).is_equal_to(before)


@pytest.mark.parametrize("leading", [False, True])
def test_broken_row_stops_the_write(tree: Tree, leading: bool) -> None:
    """A row without its first or last ``|`` is named, and the page stays as it is."""
    lines = [
        (
            (line.lstrip("| ") if leading else line.rstrip("|"))
            if f"/{BETA})" in line
            else line
        )
        for line in tree.page.splitlines()
    ]
    tree.write(PAGE, "\n".join(lines) + "\n")
    before = tree.page
    code, printed = tree.run("--write")
    assert_that(code).is_equal_to(1)
    assert_that(printed).contains("unreadable row", "beta.sh")
    assert_that(tree.page).is_equal_to(before)


def test_glue_outside_the_register_is_kept_and_named(tree: Tree) -> None:
    """The words of the person stay; the register needs the script too."""
    tree.decide(BETA, "glue", "Runs one command.")
    code, printed = tree.run("--write")
    assert_that(code).is_equal_to(1)
    assert_that(printed).contains(f"{BETA}: glue and {REGISTER} disagree")
    assert_that(tree.cells(BETA)[-1]).is_equal_to("Runs one command.")


def test_bar_in_a_register_reason_stops_the_write(tree: Tree) -> None:
    """It would end the cell, and nobody could read the page again."""
    tree.write(REGISTER, "release/glue.sh # runs a | b\n")
    before = tree.page
    assert_that(tree.run("--write")[1]).contains("no | in the reason")
    assert_that(tree.page).is_equal_to(before)


def test_check_without_a_page_fails(new: Tree) -> None:
    """A missing page is an error, not a pass."""
    code, printed = new.run("--check")
    assert_that(code).is_equal_to(1)
    assert_that(printed).starts_with("ERROR:")

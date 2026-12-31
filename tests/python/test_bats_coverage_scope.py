# SPDX-License-Identifier: MIT
"""Which files a shell coverage run measures, and what it says of the others (#2178)."""

from __future__ import annotations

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
SCRIPT = "scripts/ci/actions/bats_coverage_scope.py"
BASH = "#!/usr/bin/env bash\necho x\n"
#: Every kind of file kcov 44 took for a shell script, or missed (measured).
TREE = {
    "a.sh": BASH,
    "a.sh.py": "#!/usr/bin/env python3\nprint('sh')\n",
    "my.pyramid.sh": BASH,
    "split": "#!/usr/bin/env -S bash -e\necho x\n",
    "job": BASH,
    "colours.bash": "red() {\n  echo red\n}\n",
    "hinted": "# shellcheck shell=bash\necho x\n",
    "posix.sh": "#!/bin/sh\necho x\n",
    "dashed": "#!/bin/dash\necho x\n",
    "prompt.zsh": "colors\n",
    "k.sh": "#!/usr/bin/env ksh\necho x\n",
    "odd.sh": "#!/usr/bin/env python3\nprint(1)\n",
    "made.sh.in": "#!/usr/bin/env bash\necho @X@\n",
    "bare": "echo no ending and no first line\n",
    "tool.py": '"""Shows a thing."""\n',
    "README.md": "# How to share\n",
    "conf.yaml": "# shared\nkey: value\n",
    "data.json": '{"shell": 1}\n',
    "app.js": "// shows\n",
    "tests/helper.sh": BASH,
    "bats-core/run.sh": BASH,
}
SCRIPTS = {
    **dict.fromkeys(["a.sh", "colours.bash", "hinted", "job"], "bash"),
    **{"dashed": "sh", "my.pyramid.sh": "bash", "posix.sh": "sh", "split": "bash"},
}
OTHERS = ["k.sh", "odd.sh", "prompt.zsh"]


@pytest.fixture(name="mod")
def fixture_mod(load_script: Callable[[str], ModuleType]) -> ModuleType:
    """Load the script as a module."""
    return load_script(SCRIPT)


@pytest.fixture(name="repo")
def fixture_repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Return a checkout whose folder ``lib`` holds the tree."""
    # As in a job: the names in a report start at the checkout.
    root = tmp_path.resolve() / "bats-repo"
    lay(root / "lib", TREE)
    monkeypatch.setenv("GITHUB_WORKSPACE", str(root))
    return root


def lay(folder: Path, files: dict[str, str]) -> None:
    """Write files into a folder."""
    for name, text in files.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(text, encoding="utf-8")


def run(repo: Path, **env: str) -> subprocess.CompletedProcess[str]:
    """Run the script as ``run-bats-tests.sh`` does."""
    return subprocess.run(
        [sys.executable, "-I", str(PROJECT_ROOT / SCRIPT)],
        cwd=repo,
        env={"PATH": os.environ["PATH"], "GITHUB_WORKSPACE": str(repo), **env},
        capture_output=True,
        text=True,
        check=False,
    )


def test_exactly_the_bash_scripts_are_measured(mod: ModuleType, repo: Path) -> None:
    """Letters in a text make no script, and a script needs no ending."""
    (repo / "lib/link.sh").symlink_to("a.sh")
    scope = mod.scope_of(mod.places("lib", repo))
    lib = f"{repo}/lib/"
    named = {path.removeprefix(lib): shell for path, shell in scope.scripts.items()}
    assert_that(named).is_equal_to(SCRIPTS)
    assert_that([path.removeprefix(lib) for path in scope.others]).is_equal_to(OTHERS)
    assert_that(mod.kcov_args(scope)).is_equal_to(
        [
            f"--bash-parse-files-in-dir={repo}/lib",
            f"--include-path={','.join(f'{lib}{name}' for name in sorted(SCRIPTS))}",
        ]
    )


def test_a_single_file_is_looked_for_in_its_folder(mod: ModuleType, repo: Path) -> None:
    """kcov only walks folders, so it would miss a file that no test runs."""
    scope = mod.scope_of(mod.places(" ./lib/a.sh , lib/split,lib/split/", repo))
    assert_that(scope.places).is_equal_to([f"{repo}/lib"])
    assert_that(list(scope.scripts)).is_equal_to(
        [f"{repo}/lib/a.sh", f"{repo}/lib/split"]
    )


def test_every_folder_goes_to_kcov_in_one_list(mod: ModuleType, repo: Path) -> None:
    """kcov takes the last of two equal options, so the others would be lost (#1450)."""
    lay(repo, {"bin-lib/b.sh": BASH, "src/shell/s.sh": BASH})
    listed = "src/shell, ./bin-lib/ ,lib/a.sh"
    assert_that(mod.kcov_args(mod.scope_of(mod.places(listed, repo)))).is_equal_to(
        [
            f"--bash-parse-files-in-dir={repo}/src/shell,{repo}/bin-lib,{repo}/lib",
            f"--include-path={repo}/bin-lib/b.sh,{repo}/lib/a.sh,{repo}/src/shell/s.sh",
        ]
    )


@pytest.mark.parametrize("name", ["lib/alias", "linked", "linked/a.sh"])
def test_a_link_is_left_out_however_it_is_named(repo: Path, name: str) -> None:
    """A walk leaves links out, so naming one must not bring in what it leads to."""
    lay(repo, {"other/normal.sh": BASH})
    (repo / "lib/alias").symlink_to("../other/normal.sh")
    (repo / "linked").symlink_to("lib")
    done = run(repo, COVERAGE_INCLUDE_PATHS=f"lib/a.sh,{name}")
    assert_that(done.returncode).described_as(done.stderr).is_equal_to(0)
    assert_that(done.stderr).contains("::warning::", f"behind one, skipped: {name}")
    assert_that(list(json.loads(done.stdout)["scripts"])).is_equal_to(
        [f"{repo}/lib/a.sh"]
    )


@pytest.mark.parametrize("bad", ["../outside", "/etc", "lib/../..", ".."])
def test_a_path_out_of_the_checkout_stops(repo: Path, bad: str) -> None:
    """Two dots inside a name are no way out."""
    done = run(repo, COVERAGE_INCLUDE_PATHS=f"lib,{bad}")
    assert_that(done.returncode).is_equal_to(1)
    assert_that(done.stdout).is_empty()
    assert_that(done.stderr).contains("::error::", f"without '..' segments, got: {bad}")
    fine = run(repo, COVERAGE_INCLUDE_PATHS="lib,foo..bar")
    assert_that(fine.returncode).is_equal_to(0)
    assert_that(fine.stderr).contains("::warning::", "skipped: foo..bar")


def test_no_path_at_all_stops_and_names_them(repo: Path) -> None:
    """Also with the default, which is this library's own folder."""
    done = run(repo, COVERAGE_INCLUDE_PATHS="nope/lib,other")
    assert_that(done.returncode).is_equal_to(1)
    assert_that(done.stderr).contains("exist in the checkout (nope/lib other)")
    assert_that(run(repo).stderr).contains("(scripts/ci/lib)", "coverage-include-path")


def test_a_comma_in_a_name_stops(repo: Path) -> None:
    """kcov would split it into two files that are not there."""
    lay(repo, {"lib/x,y.md": "text\n"})
    assert_that(run(repo, COVERAGE_INCLUDE_PATHS="lib").returncode).is_equal_to(0)
    lay(repo, {"lib/x,y.sh": BASH})
    done = run(repo, COVERAGE_INCLUDE_PATHS="lib")
    assert_that(done.returncode).is_equal_to(1)
    assert_that(done.stderr).contains("::error::lib/x,y.sh has a comma in its name")


def test_a_list_that_is_too_long_stops(mod: ModuleType) -> None:
    """It is never cut: one byte less than the limit passes, the limit does not."""
    option = len("--include-path=")
    fits = "/" + "a" * (mod.LONGEST - option - 2)
    mod.check(mod.Scope(places=["/"], scripts={fits: "bash"}), "fail")
    with pytest.raises(mod.Stop, match="takes 131072 for one argument"):
        mod.check(mod.Scope(places=["/"], scripts={f"{fits}a": "bash"}), "fail")


def test_nothing_to_measure_follows_the_callers_choice(repo: Path) -> None:
    """Without a script there is no figure; kcov must not choose files itself then."""
    lay(repo, {"docs/README.md": "a shell\n", "docs/x.zsh": "x\n"})
    done = run(repo, COVERAGE_INCLUDE_PATHS="docs", COVERAGE_ON_EMPTY="fail")
    assert_that(done.returncode).is_equal_to(1)
    assert_that(done.stderr).contains(
        "no Bash script to measure in docs (1 for another"
    )
    given = {"COVERAGE_ON_EMPTY": "not-applicable"}
    allowed = run(repo, COVERAGE_INCLUDE_PATHS="docs", **given)
    assert_that(allowed.returncode).described_as(allowed.stderr).is_equal_to(0)
    assert_that(json.loads(allowed.stdout)["scripts"]).is_empty()


def test_without_a_script_kcov_gets_no_open_list(mod: ModuleType) -> None:
    """An empty include path would measure every file kcov meets."""
    args = mod.kcov_args(mod.Scope(places=["/r/lib"]))
    assert_that(args).contains(f"--include-path={os.devnull}")


@pytest.mark.parametrize(
    ("name", "hits", "why"),
    [
        ("a.sh", None, None),  # kcov saw it: it has no line to run
        ("a.sh", {2: 0}, None),
        ("colours.bash", None, "unseen"),
        ("colours.bash", {2: 0}, None),  # a test loaded it
        ("hinted", None, None),  # "shellcheck" holds the letters
        ("posix.sh", {2: 0}, "sh-not-followed"),
        ("posix.sh", {2: 1}, None),
        ("prompt.zsh", None, "other-shell"),
    ],
)
def test_what_has_no_true_figure_is_named(
    mod: ModuleType, repo: Path, name: str, hits: dict[int, int] | None, why: str | None
) -> None:
    """A file with a figure is not named, and an untested Bash script has one: 0%."""
    scope = mod.scope_of(mod.places(f"lib/{name}", repo))
    found = mod.not_measured(scope, {f"{repo}/lib/{name}": hits} if hits else {})
    expected = [{"file": f"lib/{name}", "why": why}] if why else []
    assert_that(found).is_equal_to(expected)


def test_a_script_without_code_is_not_missed(mod: ModuleType, repo: Path) -> None:
    """There is nothing in it that could be measured."""
    lay(repo, {"lib/later.bash": "# to do\n\n  # more\n"})
    scope = mod.scope_of(mod.places("lib/later.bash", repo))
    assert_that(mod.not_measured(scope, {})).is_empty()


@pytest.mark.parametrize(
    ("path", "text", "kind"),
    [
        ("a.SH", b"", "BASH"),
        ("a.zsh", b"#!/bin/bash\n", "BASH"),
        ("a.sh", b"# shellcheck shell=dash\n", "SH"),
        ("a.sh", b"# shellcheck shell=ksh\n", "OTHER"),
        ("a.sh", b"#!/bin/busybox sh\n", "SH"),
        ("a", b"#!/usr/bin/env -S sudo -E bash\n", "BASH"),
        ("a", b"#!/bin/rbash\n", "BASH"),
        ("a", b"#!/usr/bin/env rbash\n", "BASH"),
        ("a", b"#!/bin/rksh\n", "OTHER"),
        ("a", b"#!/usr/bin/rsh\n", None),
        ("a.bash.in", b"", "TEMPLATE"),
        ("a.in", b"#!/bin/zsh\n", "TEMPLATE"),
        ("a.md", b"# shellcheck shell=bash\n", None),
        ("a.in", b"text\n", None),
        ("a", b"#!/usr/bin/env python3\n# shellcheck shell=bash\n", None),
    ],
)
def test_the_kind_of_a_shell_file(
    mod: ModuleType, path: str, text: bytes, kind: str | None
) -> None:
    """The first line says it, then shellcheck's comment, then the ending."""
    found: Any = mod.shell_of(path, text)
    assert_that(found.name if found else None).is_equal_to(kind)

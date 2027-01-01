# SPDX-License-Identifier: MIT
"""The canary reads its own repository with one fetch for each commit (#2231)."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from assertpy import assert_that

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/ci/canary/own_files.py"
#: git itself, which finds the address of the repository in a folder.
GIT = """#!{python}
import os, sys
from pathlib import Path

here = Path(__file__).parent
words = [str(here / "origin") if w.startswith("https://") else w for w in sys.argv[1:]]
with (here / "asked").open("a") as log:
    log.write(" ".join(sys.argv[3:]) + "\\n")
fails = here / "fails"
if "fetch" in words and fails.exists() and (left := int(fails.read_text())):
    fails.write_text(str(left - 1))
    sys.exit("fatal: unable to access: error: 502")
if "fetch" in words and not os.environ["GIT_CONFIG_VALUE_0"].startswith("AUTH"):
    sys.exit("fatal: no login")
os.environ["GIT_ALLOW_PROTOCOL"] = "file"
os.execv({git!r}, ["git", *words])
"""


class Canary:
    """A repository with two commits, and the folder of one run."""

    def __init__(self, root: Path) -> None:
        self.root, self.folder = root, root / "copy"
        #: What the job has set besides.
        self.job: dict[str, str] = {}
        self.folder.mkdir()
        self.git = str(shutil.which("git"))
        (root / "git").write_text(GIT.format(python=sys.executable, git=self.git))
        (root / "git").chmod(0o755)
        origin = root / "origin"
        (origin / "actions/one").mkdir(parents=True)
        self.make("init", "-q", "-b", "main")
        self.make("config", "uploadpack.allowAnySHA1InWant", "true")
        (origin / "actions/one/action.yml").write_text("name: one\n")
        self.first = self.commit("first")
        (origin / "late.yml").write_text("name: late\n")
        self.commit("second")

    def make(self, *words: str) -> str:
        """Run git in the repository."""
        who = ["-c", "user.name=x", "-c", "user.email=x@example.invalid"]
        command = [self.git, "-C", str(self.root / "origin"), *who, *words]
        done = subprocess.run(command, check=True, capture_output=True, text=True)
        return done.stdout.strip()

    def commit(self, words: str) -> str:
        """Commit everything and return the commit."""
        self.make("add", "-A")
        self.make("-c", "commit.gpgsign=false", "commit", "-q", "-m", words)
        return self.make("rev-parse", "HEAD")

    def ask(self, *words: str) -> tuple[int, str, str]:
        """Ask one question; return the exit code, the answer and the errors."""
        env = {
            "PATH": f"{self.root}{os.pathsep}{os.environ['PATH']}",
            "HOME": str(self.root),
            "GH_TOKEN": "token-of-this-run",
            "GITHUB_REPOSITORY": "octo-org/octo-repo",
            "CANARY_WRITE_RETRY_SECONDS": "0",
        } | self.job
        done = subprocess.run(
            [sys.executable, "-I", str(SCRIPT), str(self.folder), *words],
            env=env,
            check=False,
            capture_output=True,
            text=True,
        )
        return done.returncode, done.stdout, done.stderr

    def fetches(self) -> list[str]:
        """Return the fetches so far."""
        lines = (self.root / "asked").read_text().splitlines()
        return [line for line in lines if line.startswith("fetch")]


@pytest.fixture(name="canary")
def fixture_canary(tmp_path: Path) -> Canary:
    """Return a run that has asked nothing yet."""
    return Canary(tmp_path)


def test_many_questions_take_one_fetch_for_each_commit(canary: Canary) -> None:
    """A file, a folder, one that came later, and the text."""
    first = canary.first
    for _ in range(3):
        for path in ("actions/one", "actions/one/action.yml"):
            assert_that(canary.ask("state", first, path)[1]).is_equal_to("present\n")
        assert_that(canary.ask("state", first, "late.yml")[1]).is_equal_to("absent\n")
        assert_that(canary.ask("state", "main", "late.yml")[1]).is_equal_to("present\n")
    assert_that(canary.ask("show", "main", "late.yml")[1]).is_equal_to("name: late\n")
    assert_that(canary.fetches()).is_length(2)
    assert_that(canary.fetches()[0]).contains("https://github.com/octo-org/octo-repo")


def test_a_tag_does_not_stand_in_for_the_branch(canary: Canary) -> None:
    """Git alone would take the tag first."""
    canary.make("update-ref", "refs/tags/main", canary.first)
    assert_that(canary.ask("state", "main", "late.yml")[1]).is_equal_to("present\n")


def test_a_repository_of_the_job_is_not_touched(canary: Canary) -> None:
    """An inherited GIT_DIR made it fetch into the checkout, and not into its folder."""
    other = canary.root / "checkout"
    subprocess.run([canary.git, "init", "-q", str(other)], check=True)
    before = sorted(str(path) for path in other.rglob("*"))
    canary.job = {"GIT_DIR": str(other / ".git"), "GIT_WORK_TREE": str(other)}
    assert_that(canary.ask("state", "main", "late.yml")[1]).is_equal_to("present\n")
    assert_that(sorted(str(path) for path in other.rglob("*"))).is_equal_to(before)
    assert_that((canary.folder / "HEAD").is_file()).is_true()


@pytest.mark.parametrize(("fails", "code"), [(1, 0), (2, 1)])
def test_without_an_answer_nothing_reads_as_absent(
    canary: Canary, fails: int, code: int
) -> None:
    """One more try, and then it fails; the next question asks again."""
    (canary.root / "fails").write_text(str(fails))
    found, said, error = canary.ask("state", "main", "nothing")
    assert_that(found).is_equal_to(code)
    assert_that(said).is_equal_to("" if code else "absent\n")
    assert_that(error).does_not_contain("token-of-this-run")
    assert_that(canary.ask("state", "main", "late.yml")[1]).is_equal_to("present\n")


def test_a_file_that_is_not_there_is_not_shown(canary: Canary) -> None:
    """It is no empty file."""
    assert_that(canary.ask("show", canary.first, "late.yml")[0]).is_equal_to(1)


def test_the_canary_watches_every_file_this_helper_uses() -> None:
    """A pull request that changes one must not excuse its own failure."""
    gate = (ROOT / "scripts/ci/canary/prepare-gate.sh").read_text("utf-8")
    listed = gate.partition("CANARY_PREPARE_GATE_WATCHED=(")[2].partition("\n)")[0]
    watched = listed.split()
    lib = ROOT / "scripts/ci/lib"
    todo, used = [SCRIPT], set()
    while todo:
        text = todo.pop().read_text("utf-8")
        names = re.findall(r'import_module\("(\w+)"\)|^from (\w+) import', text, re.M)
        names += re.findall(r"^import (\w+)()$", text, re.M)
        for name in {one or other for one, other in names}:
            for path in (lib / f"{name}.py", lib / f"github/{name}.py"):
                if path.is_file() and path not in used:
                    used.add(path)
                    todo.append(path)
    found = {str(path.relative_to(ROOT)) for path in used}
    assert_that(found).contains("scripts/ci/lib/github/gh_launcher.py")
    assert_that(found - set(watched)).is_empty()

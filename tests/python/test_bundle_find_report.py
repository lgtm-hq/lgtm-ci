# SPDX-License-Identifier: MIT
"""A site takes reports from trusted runs of its own repository alone."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from assertpy import assert_that

SCRIPT = Path(__file__).resolve().parents[2] / "scripts/ci/lib/bundle/find_report.py"
SHA = "c" * 40
OWN = {"id": 1, "full_name": "octo-org/site"}
RUN = {
    "id": 10,
    "name": "CI - Tests",
    "path": ".github/workflows/tests.yml",
    "event": "push",
    "conclusion": "success",
    "head_branch": "main",
    "head_sha": SHA,
    "repository": OWN,
    "head_repository": OWN,
}
FLOW = {"id": 7, "name": "CI - Tests", "path": ".github/workflows/tests.yml"}
FORK = {"id": 2, "full_name": "octo-fork/site"}
FAILED = RUN | {"id": 99, "conclusion": "failure"}
#: GitHub: lists by page, runs by event. Every run has the report, unless it is said.
GH = """#!{python}
import json, re, sys
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

here = Path(__file__).parent
asked = urlsplit(sys.argv[2])
with (here / "asked").open("a") as log:
    log.write(asked.path + "?" + asked.query + "\\n")
known = json.loads((here / "known.json").read_text())
query = {{key: value[0] for key, value in parse_qs(asked.query).items()}}
if run := re.search(r"/runs/(\\d+)/artifacts$", asked.path):
    key = "artifacts"
    own = {{"id": int(run[1]) + 1000, "name": "html", "expired": False}}
    entries = known["artifacts"].get(run[1], [own])
elif asked.path.endswith("/workflows"):
    key, entries = "workflows", known["workflows"]
else:
    key = "workflow_runs"
    entries = [one for one in known["runs"] if one["event"] == query["event"]]
if entries is None:
    sys.exit(1)
size, page = int(query["per_page"]), int(query["page"])
print(json.dumps({{key: entries[(page - 1) * size : page * size]}}))
"""
COMMIT, BRANCH = ("--commit", SHA), ("--commit", "d" * 40, "--branch", "main")
WAYS = pytest.mark.parametrize("way", [COMMIT, BRANCH], ids=["commit", "branch"])


class GitHub:
    """What GitHub knows, and the search in it."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.known: dict[str, Any] = {"artifacts": {}, "workflows": [FLOW], "runs": []}
        self.number = "1"
        program = root / "gh"
        program.write_text(GH.format(python=sys.executable))
        program.chmod(0o755)

    def find(self, runs: list[dict[str, Any]], *more: str) -> str:
        """Return the run that was found, or what went wrong."""
        found = self.answer(runs, *more)
        return found if found.startswith("failed: ") else found.partition(" ")[0]

    def answer(self, runs: list[dict[str, Any]], *more: str) -> str:
        """Return the run, the artifact and the search."""
        self.known["runs"] = runs
        (self.root / "known.json").write_text(json.dumps(self.known))
        fixed = ("--workflow", "CI - Tests", "--artifact", "html")
        gh = ("--gh", str(self.root / "gh"))
        env = {
            "GITHUB_REPOSITORY": "octo-org/site",
            "GITHUB_REPOSITORY_ID": self.number,
            "PATH": "/usr/bin:/bin",
        }
        done = subprocess.run(
            [sys.executable, "-I", str(SCRIPT), *fixed, *gh, *more],
            env=env,
            check=False,
            capture_output=True,
            text=True,
        )
        if done.returncode:
            return f"failed: {done.stderr.strip()}"
        return done.stdout.strip()

    def asked(self) -> list[str]:
        """Return the requests."""
        return (self.root / "asked").read_text().splitlines()


@pytest.fixture(name="github")
def fixture_github(tmp_path: Path) -> GitHub:
    """Return a GitHub that knows one workflow."""
    return GitHub(tmp_path)


@WAYS
@pytest.mark.parametrize(
    "other",
    [
        {"event": "pull_request", "head_repository": FORK},
        {"event": "pull_request"},
        {"event": "pull_request_target"},
        {"event": "workflow_run"},
        {"event": "merge_group"},
        {"head_repository": FORK},
        {"head_repository": None},
        {"head_repository": {"id": 2, "full_name": "octo-org/site"}},
        {"head_repository": {"id": 1, "full_name": "octo-org/other"}},
        {"head_repository": {"id": True, "full_name": "octo-org/site"}},
        {"head_repository": {"full_name": "octo-org/site"}},
        {"repository": FORK, "head_repository": FORK},
        {"event": None},
    ],
)
def test_a_run_from_elsewhere_is_never_taken(
    github: GitHub, way: tuple[str, ...], other: dict[str, Any]
) -> None:
    """Also when it is newer and everything else fits."""
    newer = RUN | {"id": 99} | other
    for require in ("true", "false"):
        more = (*way, "--require-success", require)
        assert_that(github.find([newer], *more)).is_empty()
        assert_that(github.find([newer, RUN], *more)).is_equal_to("10")


@WAYS
@pytest.mark.parametrize("number", ["", "0", "7", "-1", "one", "1.0"])
def test_the_ids_are_those_of_the_runner(
    github: GitHub, way: tuple[str, ...], number: str
) -> None:
    """A name can change hands, and then both ids of the answer are another one."""
    github.number = number
    assert_that(github.find([RUN], *way)).is_empty()
    other = {"id": 7, "full_name": "octo-org/site"}
    taken = RUN | {"repository": other, "head_repository": other}
    github.number = "1"
    assert_that(github.find([taken], *way)).is_empty()


@WAYS
def test_a_push_comes_first(github: GitHub, way: tuple[str, ...]) -> None:
    """Then a run by hand, then one by the clock; the newest of each."""
    by_hand = RUN | {"id": 30, "event": "workflow_dispatch"}
    clock = RUN | {"id": 40, "event": "schedule"}
    runs = [clock, by_hand, RUN, RUN | {"id": 5}]
    for wanted, event in (("10", "push"), ("30", "workflow_dispatch"), ("40", "")):
        assert_that(github.find(runs, *way)).is_equal_to(wanted)
        runs = [run for run in runs if run["event"] != event]


@WAYS
@pytest.mark.parametrize(
    "without",
    [
        [],
        [{"id": 1, "name": "html", "expired": True}],
        [{"id": 1, "name": "html"}],
        [{"id": 1, "name": "HTML", "expired": False}],
    ],
)
def test_the_run_has_the_report(
    github: GitHub, way: tuple[str, ...], without: list[dict[str, Any]]
) -> None:
    """Else the next one is asked: an older push, and then the next event."""
    older = RUN | {"id": 5}
    by_hand = RUN | {"id": 30, "event": "workflow_dispatch"}
    github.known["artifacts"] = {"10": without}
    assert_that(github.find([by_hand, RUN, older], *way)).is_equal_to("5")
    github.known["artifacts"]["5"] = without
    assert_that(github.find([by_hand, RUN, older], *way)).is_equal_to("30")
    github.known["artifacts"]["30"] = without
    assert_that(github.find([by_hand, RUN, older], *way)).is_empty()


@WAYS
def test_every_list_is_read_to_its_end(github: GitHub, way: tuple[str, ...]) -> None:
    """Runs, workflows and artifacts, before another event is asked."""
    other = {"id": 1, "name": "Other", "path": ".github/workflows/other.yml"}
    github.known["workflows"] = [other] * 250 + [FLOW]
    wrong = {"id": 1, "name": "other", "expired": False}
    right = {"id": 2, "name": "html", "expired": False}
    github.known["artifacts"] = {"10": [wrong] * 150 + [right]}
    by_hand = RUN | {"id": 30, "event": "workflow_dispatch"}
    runs = [by_hand, *[FAILED] * 250, RUN]
    assert_that(github.find(runs, *way)).is_equal_to("10")
    runs_asked = [line for line in github.asked() if "/runs?" in line]
    assert_that([one for one in runs_asked if "event=push" not in one]).is_length(
        0 if way == COMMIT else 2  # the commit has no run by any event
    )


def test_the_search_has_an_end(github: GitHub) -> None:
    """A hundred runs of an event without the report, and a thousand entries."""
    runs = [RUN | {"id": number} for number in range(1, 251)]
    github.known["artifacts"] = {str(run["id"]): [] for run in runs}
    assert_that(github.find(runs, *COMMIT)).is_empty()
    assert_that([x for x in github.asked() if "/artifacts" in x]).is_length(100)
    (github.root / "asked").unlink()
    assert_that(github.find([FAILED] * 1_500, *COMMIT)).is_empty()
    assert_that([x for x in github.asked() if "event=push" in x]).is_length(10)


def _upload(number: int, created: object) -> dict[str, Any]:
    """Return an artifact with the report."""
    return {"id": number, "name": "html", "expired": False, "created_at": created}


@WAYS
def test_the_newest_upload_counts_and_not_the_largest_id(
    github: GitHub, way: tuple[str, ...]
) -> None:
    """A job that ran again leaves both, in any order, and ids can go down."""
    old, new = _upload(900, "2027-01-01T08:00:00Z"), _upload(
        800, "2027-01-02T08:00:00Z"
    )
    word = "commit" if way == COMMIT else "branch"
    for uploads in ([new, old], [old, new]):
        github.known["artifacts"] = {"10": uploads}
        assert_that(github.answer([RUN], *way)).is_equal_to(f"10 800 {word}")
    github.known["artifacts"] = {"10": [new | {"expired": True}, old]}
    assert_that(github.answer([RUN], *way)).is_equal_to(f"10 900 {word}")


@pytest.mark.parametrize("created", [None, "", "yesterday", 5, "2027-01-01T08:00:00Z"])
def test_two_uploads_without_a_clear_newest_end_the_search(
    github: GitHub, created: object
) -> None:
    """A missing date, or the same one twice. An older run does not stand in."""
    old = _upload(900, "2027-01-01T08:00:00Z")
    github.known["artifacts"] = {"10": [_upload(800, created), old]}
    said = "failed: Run 10 has 2 artifacts html, none clearly newest"
    by_hand = RUN | {"id": 30, "event": "workflow_dispatch"}
    for runs in ([RUN], [RUN, RUN | {"id": 5}], [RUN, by_hand]):
        assert_that(github.answer(runs, *COMMIT)).is_equal_to(said)
    github.known["artifacts"] = {"10": [_upload(800, created)]}
    assert_that(github.answer([RUN], *COMMIT)).is_equal_to("10 800 commit")


def test_no_answer_is_no_older_report(github: GitHub) -> None:
    """Nobody knows then whether the newest run has it."""
    github.known["artifacts"] = {"10": None}
    found = github.find([RUN, RUN | {"id": 5}], *COMMIT)
    assert_that(found).starts_with("failed: GitHub did not answer")


@pytest.mark.parametrize(
    ("other", "way"),
    [
        ({"head_sha": "d" * 40}, COMMIT),
        ({"name": "Other", "path": ".github/workflows/other.yml"}, COMMIT),
        ({"head_branch": "next"}, BRANCH),
        ({"conclusion": "failure"}, COMMIT),
        ({"conclusion": None}, BRANCH),
    ],
)
def test_the_run_is_the_wanted_one(
    github: GitHub, other: dict[str, Any], way: tuple[str, ...]
) -> None:
    """Its commit or branch, its workflow and its result."""
    assert_that(github.find([RUN | other], *way)).is_empty()


def test_a_failed_run_counts_when_the_manifest_says_so(github: GitHub) -> None:
    """One that is not finished never does; the file name works as the name does."""
    more = (*COMMIT, "--require-success", "false", "--workflow", "Tests")
    for result in ("failure", "cancelled", "timed_out"):
        runs = [RUN | {"conclusion": result}]
        assert_that(github.find(runs, *more)).is_equal_to("10")
    assert_that(github.find([RUN | {"conclusion": None}], *more)).is_empty()


def test_a_workflow_that_is_not_there_has_no_runs(github: GitHub) -> None:
    """The commit is asked all the same."""
    github.known["workflows"] = []
    assert_that(github.find([RUN], *BRANCH)).is_empty()

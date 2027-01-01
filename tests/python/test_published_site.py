# SPDX-License-Identifier: MIT
"""An older build does not replace a newer site, and none waits in vain (#2203)."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from assertpy import assert_that
from publisher_run import PROJECT_ROOT, load, render, string
from workflow_run import Scene, Stand

SCRIPT = PROJECT_ROOT / "scripts/ci/actions/published_site.py"
OUTER, PUBLISHER = "reusable-deploy-site-with-reports.yml", "reusable-deploy-pages.yml"
OLD, MIDDLE, NEW = "a" * 40, "b" * 40, "c" * 40
OWN = {"id": 1, "full_name": "octo-org/octo-repo"}
FORK = {"id": 2, "full_name": "octo-fork/octo-repo"}
DEPLOY = "Deploy to GitHub Pages"
ADVICE = (
    "Start a new deployment for the latest commit on this branch. If no run exists for "
    "it, use Run workflow on the branch or trigger the workflow that builds the site."
)
#: A called job has the name of its caller in front.
JOB = f"pages / Publish / {DEPLOY}"
#: GitHub: the runs of the workflow, their jobs, the tip, and the order of the commits.
GH = """#!{python}
import json, sys
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

here = Path(__file__).parent
known = json.loads((here / "known.json").read_text())
asked = urlsplit(sys.argv[2])
path = asked.path.removeprefix("repos/octo-org/octo-repo/")
query = dict(parse_qsl(asked.query))
with (here / "asked").open("a") as log:
    log.write(path + "\\n")
if known["silent"] and path.startswith(known["silent"]):
    sys.exit("gh: no answer (HTTP 503)")
size, page = int(query.get("per_page", 30)), int(query.get("page", 1))
part = slice((page - 1) * size, page * size)
if path == "git/ref/heads/main":
    print(json.dumps({{"object": {{"sha": known["tip"]}}}}))
elif path == "actions/runs/500":
    print(json.dumps({{"id": 500, "workflow_id": 7}}))
elif path == "actions/workflows/7/runs":
    runs = [run for run in known["runs"] if run["head_branch"] == query.get("branch")]
    print(json.dumps({{"workflow_runs": runs[:1000][part]}}))
elif path.endswith("/jobs"):
    if query.get("filter") != "all":
        sys.exit("gh: the earlier attempts are missing")
    print(json.dumps({{"jobs": known["jobs"].get(path.split("/")[2], [])[part]}}))
elif path.startswith("compare/"):
    if known["compared"] is not None:
        sys.exit(print(json.dumps(known["compared"])))
    one, other = path.removeprefix("compare/").split("...")
    order = known["order"]
    if one not in order or other not in order:
        sys.exit("gh: Not Found (HTTP 404)")
    ahead = order.index(other) - order.index(one)
    print(json.dumps({{"status": "ahead" if ahead > 0 else "behind"}}))
else:
    sys.exit("gh: unexpected " + path)
"""


def at(day: int) -> str:
    """Return the time of a day as GitHub writes it."""
    return f"{datetime(2027, 1, 1, 9) + timedelta(days=day):%Y-%m-%dT%H:%M:%SZ}"


class GitHub:
    """The runs of one workflow that publishes a site."""

    def __init__(self, root: Path) -> None:
        self.root = root
        program = root / "gh"
        program.write_text(GH.format(python=sys.executable))
        program.chmod(0o755)
        self.known: dict[str, Any] = {
            "runs": [],
            "jobs": {},
            "order": [OLD, MIDDLE, NEW],
            "tip": NEW,
            "silent": "",
            "compared": None,
        }

    def run(self, day: int, *attempts: tuple[int, str | None], **more: Any) -> None:
        """Add a run; each attempt says on which day it has published which commit.

        None is a deployment of an older version, which does not say its commit.
        """
        number = 9000 - len(self.known["runs"])
        last = max([day, *(one for one, _ in attempts)])
        made = {"id": number, "event": "push", "conclusion": "success"}
        made |= {"repository": OWN, "head_repository": OWN}
        made |= {"head_branch": "main", "created_at": at(day), "updated_at": at(last)}
        self.known["runs"].append(made | more)
        jobs = [{"name": "build", "steps": [{"name": "x", "conclusion": "success"}]}]
        for when, commit in attempts:
            steps = [self.step(DEPLOY, when)]
            if commit is not None:
                steps.append(self.step(f"Published {commit}", when))
            jobs.append({"name": JOB, "steps": steps})
        self.known["jobs"][str(number)] = jobs

    @staticmethod
    def step(name: str, day: int, conclusion: str = "success") -> dict[str, Any]:
        """Return a step as GitHub lists it."""
        return {"name": name, "conclusion": conclusion, "completed_at": at(day)}

    def ask(self, built: str, **env: str) -> tuple[str, str]:
        """Return "publish", "overtaken" or "unclear", and the page."""
        (self.root / "known.json").write_text(json.dumps(self.known))
        given = {
            "PATH": f"{self.root}{os.pathsep}{os.environ['PATH']}",
            "HOME": str(self.root),
            "GITHUB_REPOSITORY": "octo-org/octo-repo",
            "GITHUB_REPOSITORY_ID": "1",
            "GITHUB_RUN_ID": "500",
            "GITHUB_OUTPUT": str(self.root / "out"),
            "GITHUB_STEP_SUMMARY": str(self.root / "page"),
            "BUILT_COMMIT": built,
            "BRANCH": "main",
        } | env
        for name in ("out", "page", "asked"):
            (self.root / name).write_text("")
        done = subprocess.run(
            [sys.executable, "-I", str(SCRIPT)],
            env=given,
            check=False,
            capture_output=True,
            text=True,
        )
        assert_that(done.returncode).described_as(done.stderr).is_zero()
        skip = (self.root / "out").read_text().strip().removeprefix("skip=") == "true"
        page = (self.root / "page").read_text()
        assert_that(page.splitlines()).is_length(int(skip))
        if not skip:
            return "publish", page
        clear = "A newer commit is published already" in page
        return "overtaken" if clear else "unclear", page

    def asked(self) -> list[str]:
        """Return the paths that were asked for."""
        return (self.root / "asked").read_text().splitlines()


@pytest.fixture(name="github")
def fixture_github(tmp_path: Path) -> GitHub:
    """Return a GitHub whose workflow never ran."""
    return GitHub(tmp_path)


def test_the_tip_is_published_and_nothing_else_is_asked(github: GitHub) -> None:
    """Also when nobody could tell what is on the site."""
    github.run(1, (1, None))
    assert_that(github.ask(NEW)[0]).is_equal_to("publish")
    assert_that(github.asked()).is_equal_to(["git/ref/heads/main"])


@pytest.mark.parametrize(
    ("there", "built", "want"),
    [
        (NEW, OLD, "overtaken"),
        (NEW, MIDDLE, "overtaken"),
        (MIDDLE, OLD, "overtaken"),
        (MIDDLE, MIDDLE, "publish"),
        (OLD, MIDDLE, "publish"),
        ("d" * 40, MIDDLE, "unclear"),
        ("", MIDDLE, "publish"),
        (None, MIDDLE, "unclear"),
    ],
)
def test_the_last_deployment_decides_for_another_commit(
    github: GitHub, there: str | None, built: str, want: str
) -> None:
    """That a newer commit exists is no reason; it may never start a deployment."""
    github.run(1, *([] if there == "" else [(1, there)]))
    found, page = github.ask(built)
    assert_that(found).is_equal_to(want)
    if want == "unclear":
        assert_that(page).contains("⚠️", ADVICE)


def test_a_lost_or_older_deployment_is_no_reason_to_go_back(github: GitHub) -> None:
    """The newest one does not say its commit, and the one before it is not asked."""
    github.run(2, (2, None))
    github.run(1, (1, OLD))
    assert_that(github.ask(MIDDLE)[0]).is_equal_to("unclear")


def test_the_time_of_the_deployment_counts_and_not_that_of_the_run(
    github: GitHub,
) -> None:
    """An older run that was started again has published last."""
    github.run(3, (3, OLD))
    github.run(1, (1, None), (5, NEW))
    assert_that(github.ask(MIDDLE)[0]).is_equal_to("overtaken")


def test_an_earlier_attempt_counts_although_the_last_one_failed(
    github: GitHub,
) -> None:
    """All jobs were run again and the build failed; the site is still there."""
    github.run(2, (2, NEW), conclusion="failure", run_attempt=2)
    assert_that(github.ask(MIDDLE)[0]).is_equal_to("overtaken")


def test_a_deployment_that_failed_is_none(github: GitHub) -> None:
    """And neither is a name without one."""
    github.run(2)
    failed = [github.step(DEPLOY, 2, "failure"), github.step(f"Published {NEW}", 2)]
    github.known["jobs"]["9000"] = [{"name": JOB, "steps": failed}]
    github.run(1, (1, OLD))
    assert_that(github.ask(MIDDLE)[0]).is_equal_to("publish")


@pytest.mark.parametrize(
    "more",
    [
        {"event": "pull_request"},
        {"event": "pull_request", "head_repository": FORK},
        {"event": "issue_comment"},
        {"head_repository": FORK},
        {"head_repository": None},
    ],
)
def test_a_run_from_elsewhere_counts_for_nothing(
    github: GitHub, more: dict[str, Any]
) -> None:
    """Neither as a deployment nor for the limit."""
    for _ in range(120):
        github.run(9, (9, NEW), **more)
    github.run(1, (1, OLD))
    assert_that(github.ask(MIDDLE)[0]).is_equal_to("publish")


def test_only_what_can_change_the_answer_is_read(github: GitHub) -> None:
    """The newest run has published; those before it are left alone."""
    for day in range(20, 0, -1):
        github.run(day, (day, NEW))
    assert_that(github.ask(MIDDLE)[0]).is_equal_to("overtaken")
    assert_that([one for one in github.asked() if "/jobs" in one]).is_length(1)


def test_the_whole_question_has_a_budget(github: GitHub) -> None:
    """Many runs that published nothing, and then nobody can tell."""
    for _ in range(40):
        github.run(2)
    github.run(1, (1, OLD))
    found, page = github.ask(MIDDLE)
    assert_that(found).is_equal_to("unclear")
    assert_that(page).contains("30 requests")
    assert_that(github.asked()).is_length(30)


@pytest.mark.parametrize("quiet", [150, 997, 998, 2000])
def test_a_list_cut_short_is_no_answer(github: GitHub, quiet: int) -> None:
    """The run that published last was created first, and started again."""
    github.run(50, (50, OLD))
    for _ in range(quiet):
        github.run(49)
    github.run(48, (48, None), (60, NEW))
    want = "overtaken" if quiet < 998 else "unclear"
    assert_that(github.ask(MIDDLE)[0]).is_equal_to(want)
    assert_that(len(github.asked())).is_less_than_or_equal_to(30)


@pytest.mark.parametrize(("there", "want"), [(NEW, "overtaken"), (OLD, "publish")])
def test_an_old_and_busy_repository_gets_its_answer(
    github: GitHub, there: str, want: str
) -> None:
    """No run that is older than GitHub starts one again can have published since."""
    github.run(900, (900, there))
    for number in range(3000):
        github.run(899 - number // 10)
    assert_that(github.ask(MIDDLE)[0]).is_equal_to(want)
    assert_that(len(github.asked())).is_less_than(13)


@pytest.mark.parametrize(("jobs", "want"), [(250, "overtaken"), (4000, "unclear")])
def test_every_job_of_a_run_is_read_or_nobody_can_tell(
    github: GitHub, jobs: int, want: str
) -> None:
    """A large matrix, and many attempts; a job that was skipped has no steps."""
    github.run(2, (1, OLD), (2, NEW))
    last = github.known["jobs"]["9000"].pop()
    many = [{"name": "test", "steps": []} for _ in range(jobs)]
    github.known["jobs"]["9000"] += [*many, last]
    assert_that(github.ask(MIDDLE)[0]).is_equal_to(want)


def test_a_run_on_another_branch_is_not_asked(github: GitHub) -> None:
    """Runs of other branches do not fill the list."""
    for _ in range(1200):
        github.run(9, (9, NEW), head_branch="feature")
    github.run(1, (1, OLD))
    assert_that(github.ask(MIDDLE)[0]).is_equal_to("publish")
    assert_that(github.asked()).is_length(5)


@pytest.mark.parametrize("wrong", ["before", "later", "failed", "job", "no call"])
def test_a_commit_counts_only_right_behind_the_deployment(
    github: GitHub, wrong: str
) -> None:
    """And only in the job of the publisher; else the deployment has none."""
    github.run(1, (1, NEW))
    job = github.known["jobs"]["9000"][1]
    deployed, named = job["steps"]
    other = github.step("Say how it ended", 1)
    if wrong == "before":
        job["steps"] = [named, deployed]
    elif wrong == "later":
        job["steps"] = [deployed, other, named]
    elif wrong == "failed":
        named["conclusion"] = "failure"
    else:
        job["name"] = "pages / build" if wrong == "job" else DEPLOY
    assert_that(github.ask(MIDDLE)[0]).is_equal_to("unclear")


@pytest.mark.parametrize("said", [{}, {"status": None}, {"status": "new word"}])
def test_an_unknown_comparison_is_no_answer(
    github: GitHub, said: dict[str, Any]
) -> None:
    """Only the words that GitHub documents decide."""
    github.run(1, (1, NEW))
    github.known["compared"] = said
    assert_that(github.ask(MIDDLE)[0]).is_equal_to("unclear")


@pytest.mark.parametrize(
    "silent", ["git/ref", "actions/runs/500", "actions/workflows", "actions/runs/9000"]
)
def test_without_an_answer_the_site_stays(github: GitHub, silent: str) -> None:
    """A yellow line and no red job."""
    github.run(1, (1, OLD))
    github.known["silent"] = silent
    found, page = github.ask(MIDDLE)
    assert_that(found).is_equal_to("unclear")
    assert_that(page).contains("GitHub did not answer")


def test_a_comparison_without_an_answer_is_unclear_too(github: GitHub) -> None:
    """Only "not found" means another line."""
    github.run(1, (1, NEW))
    github.known["silent"] = "compare"
    assert_that(github.ask(MIDDLE)[0]).is_equal_to("unclear")


def test_without_the_id_of_the_repository_nobody_can_tell(github: GitHub) -> None:
    """No run could be trusted."""
    github.run(1, (1, OLD))
    found, _ = github.ask(MIDDLE, GITHUB_REPOSITORY_ID="")
    assert_that(found).is_equal_to("unclear")


def test_the_advice_helps_where_the_newest_run_does_not(github: GitHub) -> None:
    """A path filter left the last commit without a run; a run for it publishes."""
    for _ in range(40):
        github.run(2)
    found, page = github.ask(MIDDLE)
    assert_that(found).is_equal_to("unclear")
    assert_that(page).contains(ADVICE)
    assert_that(github.ask(NEW)[0]).is_equal_to("publish")
    assert_that(github.asked()).is_length(1)
    guide = (PROJECT_ROOT / "docs/pages-publishing.md").read_text("utf-8")
    assert_that(" ".join(guide.split())).contains(ADVICE)


def test_a_run_that_is_skipped_builds_and_publishes_nothing(tmp_path: Path) -> None:
    """It is green; only the steps that set the job up have run."""
    scene = Scene(tmp_path, OUTER, build_command="make", bundle_manifest="{}")
    scene.context |= {
        "github.event_name": "push",
        "github.ref_type": "branch",
        "github.ref_name": "main",
    }
    newer = Stand(outputs={"skip": "true"})
    done = scene.job("build", {"Ask whether a newer site is published": newer})
    if done is None:
        raise AssertionError("the job was skipped")
    assert_that(done.result).is_equal_to("success")
    built = ("Setup Node.js", "Install dependencies", "Build site")
    for name in (*built, "Bundle workflow artifacts", "Prepare and upload artifact"):
        assert_that(done.steps[name]).described_as(name).is_equal_to("skipped")
    condition = load(OUTER)["jobs"]["deploy"]["if"]
    assert_that(condition).is_equal_to("needs.build.outputs.skip != 'true'")


@pytest.mark.parametrize(
    ("commit", "said"), [(NEW, f"Published {NEW}"), ("", "Published a site whose")]
)
def test_the_publisher_names_the_commit_right_after_the_deployment(
    commit: str, said: str
) -> None:
    """In the words the search reads, and only after a success."""
    job = load(PUBLISHER)["jobs"]["deploy"]
    assert_that(job["name"]).is_equal_to(DEPLOY)
    steps = job["steps"]
    names = [str(step.get("name")) for step in steps]
    place = names.index(DEPLOY) + 1
    context = {"steps.look.outputs.commit": commit}
    name = string(render(names[place], context))
    assert_that(name).starts_with(said)
    assert_that(steps[place]["if"]).contains("steps.deployment.outcome == 'success'")
    found = re.fullmatch(r"Published ([0-9a-f]{40})", name)
    assert_that(bool(found)).is_equal_to(bool(commit))


@pytest.mark.parametrize("given", ["main", "a" * 39, f"{NEW} x", "$(id)"])
def test_only_a_full_commit_gets_into_the_name(tmp_path: Path, given: str) -> None:
    """Whatever a caller hands over."""
    scene = Scene(tmp_path, PUBLISHER, site_commit=given)
    scene.context |= {
        "github.event_name": "push",
        "github.event.pull_request.head.sha": None,
        "github.event.repository.visibility": "public",
    }
    look = "Look who could read the site"
    done = scene.job("deploy", {DEPLOY: Stand(), look: Stand(real=True)})
    if done is None:
        raise AssertionError("the job was skipped")
    assert_that(done.context.get("steps.look.outputs.commit", "")).is_empty()

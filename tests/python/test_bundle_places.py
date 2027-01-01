# SPDX-License-Identifier: MIT
"""Reports of the same run on a site, and never two for one folder (#2203)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest
from assertpy import assert_that

ROOT = Path(__file__).resolve().parents[2]
BUNDLE = ROOT / "scripts/ci/actions/bundle-workflow-artifacts.sh"
PYTEST = ROOT / "scripts/ci/actions/run-pytest.sh"
#: GitHub for the bundle step: the runs of a commit, the artifacts of a run, a ZIP.
GH = """#!{python}
import json, sys
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

here = Path(__file__).parent
asked = urlsplit(next((word for word in sys.argv if word.startswith("repos/")), ""))
with (here / "asked").open("a") as log:
    log.write(asked.path + "?" + asked.query + "\\n")
store = json.loads((here / "store.json").read_text())
parts = asked.path.split("/")
if parts[-1] == "zip":
    sys.stdout.buffer.write((here / f"{{parts[-2]}}.zip").read_bytes())
elif parts[-1] == "artifacts":
    name = parse_qs(asked.query)["name"][0]
    want = [parts[-2], name]
    found = [one for one in store if [str(one["run"]), one["name"]] == want]
    found = [one | {{"expired": False}} for one in found]
    print(json.dumps({{"artifacts": found}}))
elif parts[-1] == "runs":
    own = {{"id": 1, "full_name": "octo-org/octo-repo"}}
    run = {{"id": 5, "name": "Tests", "path": "x/tests.yml", "conclusion": "success"}}
    run |= {{"event": "push", "head_sha": "c" * 40}}
    run |= {{"repository": own, "head_repository": own}}
    print(json.dumps({{"workflow_runs": [run]}}))
"""


class Run:
    """A run with artifacts, and a site that was built in it."""

    def __init__(self, root: Path) -> None:
        self.root, self.tools = root, root / "bin"
        self.tools.mkdir()
        self.site = root / "site"
        program = self.tools / "gh"
        program.write_text(GH.format(python=sys.executable))
        program.chmod(0o755)
        self.store: list[dict[str, object]] = []

    def upload(self, name: str, run: int, **files: str) -> None:
        """Keep an artifact of a run."""
        number = len(self.store) + 1
        with zipfile.ZipFile(self.tools / f"{number}.zip", "w") as archive:
            for path, text in files.items():
                archive.writestr(path.replace("_", "."), text)
        self.store.append({"id": number, "run": run, "name": name})

    def bundle(self, *entries: dict[str, object]) -> subprocess.CompletedProcess[str]:
        """Run the step of the action as run 9."""
        (self.tools / "store.json").write_text(json.dumps(self.store))
        env = {
            "PATH": f"{self.tools}{os.pathsep}{os.environ['PATH']}",
            "HOME": str(self.root),
            "TMPDIR": str(self.root),
            "COMMIT_SHA": "c" * 40,
            "SITE_ROOT": str(self.site),
            "GITHUB_REPOSITORY": "octo-org/octo-repo",
            "GITHUB_REPOSITORY_ID": "1",
            "GITHUB_RUN_ID": "9",
            "ARTIFACT_BUNDLE_MANIFEST": json.dumps({"bundles": entries}),
        }
        return subprocess.run(
            ["bash", str(BUNDLE)], env=env, check=False, capture_output=True, text=True
        )

    def pages(self) -> dict[str, str]:
        """Return every file of the site."""
        found = (path for path in self.site.rglob("*") if path.is_file())
        return {p.relative_to(self.site).as_posix(): p.read_text() for p in found}


@pytest.fixture(name="run")
def fixture_run(tmp_path: Path) -> Run:
    """Return a run without artifacts."""
    return Run(tmp_path)


def test_a_report_of_this_run_needs_no_workflow(run: Run) -> None:
    """Beside one of another run, and also without a site of the project."""
    run.upload("my coverage", 9, index_html="this run")
    run.upload("my coverage", 5, index_html="another run")
    done = run.bundle(
        {"artifact": "my coverage", "dest": "coverage"},
        {"artifact": "my coverage", "dest": "old", "workflow": "Tests"},
    )
    assert_that(done.returncode).described_as(done.stderr + done.stdout).is_zero()
    want = {"coverage/index.html": "this run", "old/index.html": "another run"}
    assert_that(run.pages()).is_equal_to(want)
    asked = (run.tools / "asked").read_text()
    assert_that(asked).contains("runs/9/artifacts?name=my+coverage")


def test_a_report_that_is_not_in_this_run_is_said(run: Run) -> None:
    """The run of another workflow is not searched for it."""
    run.upload("coverage", 5, index_html="another run")
    done = run.bundle({"id": "py", "artifact": "coverage", "dest": "coverage"})
    assert_that(done.returncode).is_zero()
    assert_that(done.stdout + done.stderr).contains("for this run that has coverage")
    assert_that((run.tools / "asked").read_text()).does_not_contain("head_sha")


@pytest.mark.parametrize(
    "other", ["coverage", "coverage/", "./coverage", "x/../coverage"]
)
def test_two_reports_for_one_folder_stop_before_any_download(
    run: Run, other: str
) -> None:
    """However the folder is written, and also when the bundle is not strict."""
    run.upload("a", 9, index_html="a")
    done = run.bundle(
        {"id": "python", "artifact": "a", "dest": "coverage"},
        {"id": "node", "artifact": "a", "dest": other},
    )
    assert_that(done.returncode).is_equal_to(1)
    assert_that(done.stdout).contains("::error title=🌐 Site::Two reports would be in")
    assert_that(done.stdout).contains("python and node both go into coverage")
    assert_that((run.tools / "asked").exists()).is_false()


def test_a_report_does_not_replace_a_page(run: Run) -> None:
    """Neither one of the project nor one of another report."""
    (run.site / "coverage").mkdir(parents=True)
    (run.site / "coverage/index.html").write_text("a page about coverage")
    run.upload("a", 9, index_html="a", other_html="b")
    done = run.bundle({"artifact": "a", "dest": "coverage"})
    assert_that(done.returncode).is_equal_to(1)
    assert_that(done.stdout).contains("would replace files of the site: index.html")
    want = {"coverage/index.html": "a page about coverage"}
    assert_that(run.pages()).is_equal_to(want)


def test_reports_in_neighbouring_folders_are_fine(run: Run) -> None:
    """One inside the other too, as long as no file is in both."""
    run.upload("a", 9, index_html="a")
    done = run.bundle(
        {"artifact": "a", "dest": "reports"},
        {"artifact": "a", "dest": "reports/python"},
    )
    assert_that(done.returncode).described_as(done.stdout + done.stderr).is_zero()
    want = {"reports/index.html": "a", "reports/python/index.html": "a"}
    assert_that(run.pages()).is_equal_to(want)


def test_python_coverage_can_be_pages(tmp_path: Path) -> None:
    """A real run: the pages to publish, and the figures for the record."""
    tools = tmp_path / "bin"
    tools.mkdir()
    uv = tools / "uv"
    # "uv run --frozen pytest …", without the plugin for the results: it is not here.
    lines = [
        "#!/bin/bash",
        "shift 2; words=()",
        'for word; do [[ "$word" == --json-report* ]] || words+=("$word"); done',
        f'exec {sys.executable} -m "${{words[@]}}"',
    ]
    uv.write_text("\n".join(lines) + "\n")
    uv.chmod(0o755)
    project = tmp_path / "project"
    (project / "tests").mkdir(parents=True)
    (project / "thing.py").write_text("def one():\n    return 1\n")
    (project / "tests/test_thing.py").write_text(
        "import thing\n\ndef test_one():\n    assert thing.one() == 1\n"
    )
    env = {
        "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}",
        "HOME": str(tmp_path),
        "PYTHONPATH": str(project),
        "RUNNER_TEMP": str(tmp_path),
        "GITHUB_OUTPUT": str(tmp_path / "out"),
        "STEP": "run",
        "COVERAGE": "true",
        "COVERAGE_FORMAT": "html",
        "WORKING_DIRECTORY": str(project),
    }
    done = subprocess.run(
        ["bash", str(PYTEST)], env=env, check=False, capture_output=True, text=True
    )
    assert_that(done.returncode).described_as(done.stdout + done.stderr).is_zero()
    said = (tmp_path / "out").read_text().splitlines()
    assert_that(said).contains("coverage-file=coverage.json", "coverage-report=htmlcov")
    assert_that((project / "htmlcov/index.html").is_file()).is_true()


@pytest.mark.parametrize(
    "bad_dest",
    [42, None, "coverage\n"],
)
def test_non_string_or_multiline_dest_is_rejected_before_download(
    run: Run, bad_dest: object
) -> None:
    """Manifest dest types must match what shell extraction expects."""
    run.upload("a", 9, index_html="a")
    done = run.bundle(
        {"id": "one", "artifact": "a", "dest": bad_dest},
        {"id": "two", "artifact": "a", "dest": "42"},
    )
    assert_that(done.returncode).is_equal_to(1)
    assert_that((run.tools / "asked").exists()).is_false()


def test_file_and_directory_collisions_are_rejected(run: Run) -> None:
    """A report folder cannot collide with an existing site file."""
    run.site.mkdir(parents=True)
    (run.site / "coverage").write_text("not a folder")
    run.upload("a", 9, index_html="a")
    done = run.bundle({"artifact": "a", "dest": "coverage/sub"})
    assert_that(done.returncode).is_equal_to(1)
    assert_that(done.stdout).contains("would replace files of the site")
    assert_that((run.site / "coverage").read_text()).is_equal_to("not a folder")


def test_python_html_coverage_clears_stale_dir_and_requires_index(
    tmp_path: Path,
) -> None:
    """Stale htmlcov/ files are wiped and missing index.html does not fall back."""
    tools = tmp_path / "bin"
    tools.mkdir()
    uv = tools / "uv"
    uv.write_text("#!/bin/bash\necho '{}' > coverage.json\n")
    uv.chmod(0o755)
    project = tmp_path / "project"
    (project / "htmlcov").mkdir(parents=True)
    (project / "htmlcov/stale.html").write_text("old secret")
    env = {
        "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}",
        "HOME": str(tmp_path),
        "RUNNER_TEMP": str(tmp_path),
        "GITHUB_OUTPUT": str(tmp_path / "out"),
        "STEP": "run",
        "COVERAGE": "true",
        "COVERAGE_FORMAT": "html",
        "WORKING_DIRECTORY": str(project),
    }
    done = subprocess.run(
        ["bash", str(PYTEST)], env=env, check=False, capture_output=True, text=True
    )
    assert_that(done.returncode).described_as(done.stdout + done.stderr).is_zero()
    assert_that((project / "htmlcov").exists()).is_false()
    said = (tmp_path / "out").read_text().splitlines()
    assert_that(said).contains("coverage-file=coverage.json")
    report_lines = [line for line in said if line.startswith("coverage-report=")]
    assert_that(report_lines).is_empty()

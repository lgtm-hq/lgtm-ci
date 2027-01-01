# SPDX-License-Identifier: MIT
"""Run the jobs of a workflow or the steps of an action as a runner does (#2123).

A ``Scene`` is one workflow run: its artifacts, its pages and what each job needs from
another. Its jobs are walked step by step in the order of the file. Conditions,
environments, names, patterns and outputs are those of the file, evaluated with
``gha_expr``; nothing of them is repeated here, so a workflow that drifts from the
commands fails.

- A step whose ``run:`` calls the report commands is executed as it stands, in a
  workspace that holds the tooling where the workflow checks it out, and of it only
  the folders the workflow takes (``tooling_checkout``).
- Uploads and downloads of artifacts work on a store of this run, by the real names
  and patterns, and the script that collects results reads that store as it stands.
- Everything a test cannot run (set-up, checkouts, the test tool) is a stand-in:
  it succeeds and says nothing, or does what the test says in ``stands``.
"""

from __future__ import annotations

import fnmatch
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import publisher_run as base
import tooling_checkout
import yaml
from artifact_store import Store
from report_run import command

TOOLING = tooling_checkout.TOOLING
COMMANDS = "results_report.py"
#: Every name that a report can read.
NAMES = frozenset({*command.PLACES}.union(*command.inputs.KNOWN.values()))
WAIT = "wait-for-artifacts.sh"
POSTER = "post-pr-comment.sh"
COMMENT = "Publish test summary from file"
#: Scripts that run as they stand.
SCRIPTS = (
    "assert-required-check.sh",
    "collect-coverage.sh",
    "coverage_download.py",
    "generate-coverage-badge.sh",
    "make-results-download-dir.sh",
    "merge-playwright-reports.sh",
    "pages_site.py",
    "pr_title.py",
    "prepare-semantic-pr-lists.sh",
    "prepare-junit-download.sh",
    "stage-node-coverage.sh",
    WAIT,
)
#: The action every record goes through; its steps run as they stand.
UPLOADER = "upload-test-record"
SHORT = "GITHUB_STEP_SUMMARY"
STAMPED = 1_767_000_000


def matches(pattern: str, name: str) -> bool:
    """Tell whether minimatch, with which the download action compares, says yes.

    Of its longer forms only the ones in our workflows are known: lists in braces and
    ``!(a|b)`` at the end of a pattern.
    """
    for one in base.expand_braces(pattern):
        head, denied, rest = one.partition("!(")
        if not denied:
            if fnmatch.fnmatchcase(name, one):
                return True
            continue
        tail = name.removeprefix(head)
        words = rest.removesuffix(")").split("|")
        if name.startswith(head) and not any(
            fnmatch.fnmatchcase(tail, word) for word in words
        ):
            return True
    return False


@dataclass
class Stand:
    """What a step does that no test can run."""

    outcome: str = "success"
    outputs: Mapping[str, str] = field(default_factory=dict)
    #: Lays down the files the step leaves in the workspace.
    does: Callable[[Path], object] | None = None
    #: Execute the step's own command after all, whatever it calls.
    real: bool = False


@dataclass
class Done:
    """What is left of a job: its result, steps, outputs, page and log."""

    result: str
    steps: dict[str, str]
    outputs: dict[str, str]
    page: str
    log: str
    context: dict[str, Any]
    workspace: Path


def publish_alone(
    root: Path,
    workflow: str,
    stands: Mapping[str, Stand],
    given: Mapping[str, Any],
    store: Store | None = None,
) -> tuple[Done, dict[str, str]]:
    """Run a publisher of one job; return it and the inputs of the step that posts.

    Args:
        root: A folder of the test.
        workflow: The file name of the publisher.
        stands: What takes the place of its steps.
        given: The inputs, as ``inputs.<name>``.
        store: The artifacts of the run.
    """
    scene = Scene(root, workflow)
    scene.context |= {"github.event.pull_request.number": 7.0} | dict(given)
    scene.store = store if store is not None else scene.store
    (name,) = scene.job_names()
    done = scene.job(name, stands)
    if done is None:
        raise AssertionError("the job was skipped")
    (posts,) = [
        one
        for one in base.load(workflow)["jobs"][name]["steps"]
        if "post-pr-comment" in one.get("uses", "")
    ]
    told = posts["with"].items()
    return done, {
        key: base.string(base.render(value, done.context)) for key, value in told
    }


class Scene:
    """One workflow run with the artifacts all its jobs share."""

    #: The variables of the caller's job.
    callers: Mapping[str, str] = dict.fromkeys(NAMES, "of the caller's job")

    def __init__(self, root: Path, workflow: str, **inputs: Any) -> None:
        self.root = root
        self.workflow = workflow
        self.store = Store()
        self.comment: str | None = None
        self.posted: dict[str, str] = {}
        self.jobs = 0
        given = {f"inputs.{name.replace('_', '-')}": v for name, v in inputs.items()}
        self.context = base.facade_context(workflow, given) | {
            "job.workflow_sha": "abc",
            "job.workflow_repository": "octo-org/tooling",
        }
        self._environment(base.load(workflow), self.context)

    def job(
        self,
        name: str,
        stands: Mapping[str, Stand] | None = None,
        **matrix: Any,
    ) -> Done | None:
        """Run a job; None when its condition skips it.

        ``matrix`` holds the values of its matrix, and ``_index`` its place there.
        """
        job = base.load(self.workflow)["jobs"][name]
        if not base.admitted(job.get("if"), self.context):
            self.context[f"needs.{name}.result"] = "skipped"
            return None
        self.jobs += 1
        own = dict(self.context)
        own |= {
            f"matrix.{k.replace('_', '-')}": v
            for k, v in matrix.items()
            if k != "_index"
        }
        own["strategy.job-index"] = float(matrix.get("_index", 0))
        self._environment(job, own)
        done = self._enter(f"{self.jobs}-{name}", own)
        self._walk(done, job["steps"], stands or {})
        self._needs(name, job, done)
        return done

    @staticmethod
    def _environment(holder: Mapping[str, Any], context: dict[str, Any]) -> None:
        """Make the ``env:`` of a workflow or a job known to its expressions."""
        for key, value in (holder.get("env") or {}).items():
            context[f"env.{key}"] = base.string(base.render(value, context))

    def _needs(self, name: str, job: Mapping[str, Any], done: Done) -> None:
        """Keep what later jobs see; one failed job of a matrix fails them all."""
        for key, value in (job.get("outputs") or {}).items():
            text = base.string(base.render(value, done.context))
            done.outputs[key] = text
            if text:
                self.context[f"needs.{name}.outputs.{key}"] = text
        before = self.context.get(f"needs.{name}.result", "success")
        worst = done.result if before in ("success", "skipped") else before
        self.context[f"needs.{name}.result"] = worst

    def job_names(self) -> list[str]:
        """Return the jobs of the workflow."""
        return list(base.load(self.workflow)["jobs"])

    def publish(self, name: str = "publish-test-summary") -> Done | None:
        """Run the workflow that posts, called as this workflow calls it."""
        job = base.load(self.workflow)["jobs"][name]
        if not base.admitted(job.get("if"), self.context):
            return None
        return self.post(base.publisher_inputs(job, self.context))

    def post(
        self,
        inputs: Mapping[str, Any],
        before: Callable[[Path], object] | None = None,
    ) -> Done:
        """Run the workflow that posts with these inputs."""
        self.jobs += 1
        context = dict(base.PULL_REQUEST) | {"job.workflow_sha": "abc"} | dict(inputs)
        context["github.run_attempt"] = self.context["github.run_attempt"]
        self._environment(base.load(base.PUBLISHER), context)
        job = base.load(base.PUBLISHER)["jobs"]["publish-test-summary"]
        self._environment(job, context)
        done = self._enter(f"{self.jobs}-publish", context, before)
        self._walk(done, job["steps"], {})
        return done

    def action(
        self,
        which: str,
        stands: Mapping[str, Stand] | None = None,
        before: Callable[[Path], object] | None = None,
        /,
        **inputs: str,
    ) -> Done:
        """Run the steps of a composite action; ``before`` lays down files for it."""
        path = base.PROJECT_ROOT / ".github/actions" / which / "action.yml"
        document = yaml.safe_load(path.read_text("utf-8"))
        given = {k.replace("_", "-"): v for k, v in inputs.items()}
        unknown = set(given) - set(document["inputs"])
        if unknown:
            raise base.WiringError(f"{which} has no input {sorted(unknown)}")
        context = dict(base.PULL_REQUEST)
        context["github.run_attempt"] = self.context["github.run_attempt"]
        for key, spec in document["inputs"].items():
            context[f"inputs.{key}"] = given.get(key, str(spec.get("default", "")))
        self.jobs += 1
        done = self._enter(f"{self.jobs}-{which}", context, before)
        self._walk(done, document["runs"]["steps"], stands or {}, path.parent)
        for key, spec in document.get("outputs", {}).items():
            value = base.render(spec["value"], done.context)
            done.outputs[key] = base.string(value)
        return done

    def _enter(
        self,
        folder: str,
        context: dict[str, Any],
        before: Callable[[Path], object] | None = None,
    ) -> Done:
        """Give a job a workspace of its own; ``before`` lays down files in it."""
        place = self.root / folder
        workspace, temp = place / "work", place / "temp"
        workspace.mkdir(parents=True)
        temp.mkdir()
        if before:
            before(workspace)
        context |= {
            "runner.temp": str(temp),
            "github.workspace": str(workspace),
            "github.token": "of-the-job",
            "job.status": "success",
            "job.check_run_id": float(90 + self.jobs),
        }
        return Done("success", {}, {}, "", "", context, workspace)

    def _walk(
        self,
        done: Done,
        steps: Sequence[Mapping[str, Any]],
        stands: Mapping[str, Stand],
        action: Path | None = None,
        first: int = 0,
    ) -> None:
        """Walk the steps of a job in its workspace and keep what they leave."""
        unknown = set(stands) - {step.get("name") for step in steps}
        if unknown:
            folder = done.workspace.parent.name
            raise base.WiringError(f"{folder} has no step {sorted(unknown)}")
        for number, step in enumerate(steps, first):
            self._step(step, done, stands, number, action)
        page = Path(done.context["runner.temp"]) / "page.md"
        done.page = page.read_text("utf-8") if page.is_file() else ""
        done.result = str(done.context["job.status"])

    def _step(
        self,
        step: Mapping[str, Any],
        done: Done,
        stands: Mapping[str, Stand],
        number: int,
        action: Path | None,
    ) -> None:
        """Run or stand in for one step and keep its outcome."""
        name, context = str(step.get("name")), done.context
        outcome, outputs = "skipped", dict[str, str]()
        if base.admitted(step.get("if"), context):
            stand = stands.get(name)
            if stand and stand.real:
                outcome, outputs = self._command(step, done, number, action)
            elif stand:
                outcome, outputs = stand.outcome, dict(stand.outputs)
                if stand.does:
                    stand.does(done.workspace)
            else:
                outcome, outputs = self._real(step, done, number, action)
        done.steps[name] = outcome
        if "id" in step:
            context[f"steps.{step['id']}.outcome"] = outcome
            context |= {
                f"steps.{step['id']}.outputs.{k}": v for k, v in outputs.items()
            }
        ended = outcome in ("failure", "cancelled")
        if ended and str(step.get("continue-on-error")) != "True":
            context["job.status"] = outcome

    def _real(
        self,
        step: Mapping[str, Any],
        done: Done,
        number: int,
        action: Path | None,
    ) -> tuple[str, dict[str, str]]:
        """Do what a step says, where it is ours or about an artifact."""
        uses, run = str(step.get("uses", "")), str(step.get("run", ""))
        if "uses" in step:
            return self._used(step, done, number, uses)
        known = (POSTER, COMMANDS, *SCRIPTS)
        if not any(word in run for word in known) and not run.startswith("echo"):
            return "failure" if run.strip() == "exit 1" else "success", {}
        env = self._rendered(step.get("env"), done)
        if POSTER in run:
            return self._poster(step, env, done), {}
        return self._command(step, done, number, action)

    def _command(
        self,
        step: Mapping[str, Any],
        done: Done,
        number: int,
        action: Path | None,
    ) -> tuple[str, dict[str, str]]:
        """Execute what a step runs, with its environment and in its folder."""
        env = self._rendered(step.get("env"), done)
        folder = base.string(
            base.render(step.get("working-directory", "."), done.context)
        )
        if action:
            env["GITHUB_ACTION_PATH"] = str(action)
        return self._execute(str(step["run"]), env, done, number, folder)

    def _used(
        self, step: Mapping[str, Any], done: Done, number: int, uses: str
    ) -> tuple[str, dict[str, str]]:
        """Do what an action does that is ours or about an artifact."""
        if (folders := tooling_checkout.wanted(step)) is not None:
            (done.workspace / TOOLING).unlink(missing_ok=True)
            (done.workspace / TOOLING).symlink_to(tooling_checkout.laid(folders))
            return "success", {}
        if uses.startswith("./") and not (done.workspace / uses).is_dir():
            raise base.WiringError(f"{uses} is not in the checkout of the job")
        if uses.endswith(UPLOADER):
            return self._nested(step, done, number), {}
        if "-artifact@" not in uses:
            return "success", {}
        options = self._rendered(step.get("with"), done)
        if "/upload-" in uses:
            before = len(self.store.sent)
            outcome = self._upload(options, done.workspace)
            number = len(self.store.sent)
            link = f"https://github.com/octo-org/octo-repo/{len(self.store)}"
            sent = outcome == "success" and number > before
            ids = {"artifact-url": link, "artifact-id": str(number)}
            return outcome, ids if sent else {}
        return self._download(options, done.workspace), {}

    def _nested(self, step: Mapping[str, Any], done: Done, number: int) -> str:
        """Run the action that uploads a record, in the job it is used in."""
        folder = (done.workspace / str(step["uses"])).resolve()
        document = yaml.safe_load((folder / "action.yml").read_text("utf-8"))
        own = ("steps.", "inputs.")
        context = {k: v for k, v in done.context.items() if not k.startswith(own)}
        for name, value in self._rendered(step.get("with"), done).items():
            context[f"inputs.{name}"] = value
        context["job.status"] = "success"
        inner = Done("success", {}, {}, "", "", context, done.workspace)
        self._walk(inner, document["runs"]["steps"], {}, folder, first=100 * number)
        done.log += inner.log
        return inner.result

    @staticmethod
    def _rendered(values: Mapping[str, Any] | None, done: Done) -> dict[str, str]:
        """Return the values of a step as the runner hands them over."""
        return {
            key: base.string(base.render(value, done.context))
            for key, value in (values or {}).items()
        }

    def _execute(
        self,
        run: str,
        env: dict[str, str],
        done: Done,
        number: int,
        folder: str,
    ) -> tuple[str, dict[str, str]]:
        """Execute the command of a step in the workspace."""
        temp = Path(done.context["runner.temp"])
        output = temp / f"output-{number}"
        tooling = (done.workspace / TOOLING).resolve()
        tooling = tooling if tooling.is_dir() else base.PROJECT_ROOT
        output.touch()  # as the runner does
        path = f"{Path(sys.executable).parent}{os.pathsep}{os.environ['PATH']}"
        if WAIT in run:
            path = self.store.install(temp / "bin") + path
        given = env | base.github_environment(done.workspace, output)
        if COMMANDS in run:
            given = {**self.callers, **given}  # what the step sets wins (#2207)
        given |= {
            "PATH": path,
            "HOME": self.callers.get("HOME", str(temp)),
            "RUNNER_TEMP": str(temp),
            SHORT: str(temp / "page.md"),
            "SCRIPTS_DIR": str(tooling / "scripts"),
            "GITHUB_RUN_ATTEMPT": str(self.context["github.run_attempt"]),
        }
        os.utime(Path(given["GITHUB_EVENT_PATH"]).parent, (STAMPED, STAMPED))
        found = subprocess.run(
            ["bash", "-eo", "pipefail", "-c", run],
            cwd=done.workspace / folder,
            env=given,
            capture_output=True,
            text=True,
            check=False,
        )
        done.log += found.stdout + found.stderr
        outcome = "failure" if found.returncode else "success"
        return outcome, base.read_outputs(output)

    def _upload(self, options: Mapping[str, str], workspace: Path) -> str:
        """Put files into the store under the name the workflow gives them."""
        sources = [
            workspace / line.strip()
            for line in options["path"].splitlines()
            if line.strip()
        ]
        there = [path for path in sources if path.exists()]
        if not there:
            wrong = options.get("if-no-files-found") == "error"
            return "failure" if wrong else "success"
        name = options["name"]
        store = self.root / "store"
        store.mkdir(exist_ok=True)
        number = len(list(store.iterdir()))
        target = store / f"{number}-{name.replace('/', '_')}"
        target.mkdir(parents=True)
        for path in there:
            if path.is_dir():
                # GitHub's upload leaves hidden files out unless it is told otherwise.
                shutil.copytree(
                    path,
                    target,
                    dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns(".*"),
                )
            else:
                shutil.copy2(path, target / path.name)
        self.store.upload(name, target, overwrite=options.get("overwrite") == "true")
        return "success"

    def matching(self, pattern: str) -> list[str]:
        """Return the artifacts a pattern of the download action finds."""
        literal = re.sub(r"\\(.)", r"\1", pattern)  # one that means a single name
        if literal != pattern:
            return [name for name in self.store if name == literal]
        return [name for name in self.store if matches(pattern, name)]

    def _download(self, options: Mapping[str, str], workspace: Path) -> str:
        """Lay artifacts down as the action does; a name that is missing fails it."""
        target = workspace / options.get("path", ".")
        if number := options.get("artifact-ids"):  # a single one, laid down flat
            sent = self.store.sent.get(number)
            if sent is None or sent not in self.store.values():
                return "failure"
            shutil.copytree(sent, target, dirs_exist_ok=True)
            return "success"
        if options.get("name"):  # with an empty one the action takes all there are
            found = [name for name in self.store if name == options["name"]]
            if not found:
                return "failure"
        else:
            found = self.matching(options.get("pattern", "*"))
        flat = len(found) == 1 or options.get("merge-multiple") == "true"
        for name in found:
            place = target if flat else target / name
            shutil.copytree(self.store[name], place, dirs_exist_ok=True)
        return "success"

    def _poster(
        self, step: Mapping[str, Any], env: Mapping[str, str], done: Done
    ) -> str:
        """Keep the comment the poster is given."""
        if env.get("STEP") == "load-file":
            path = done.workspace / env["COMMENT_FILE"]
            self.comment = path.read_text("utf-8")
        if step.get("name") == COMMENT:
            self.posted = dict(env)
        return "success"

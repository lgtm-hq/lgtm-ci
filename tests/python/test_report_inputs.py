# SPDX-License-Identifier: MIT
"""A report is made of the inputs that its step names, and of nothing else (#2207)."""

from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
from collections.abc import Iterator, Mapping
from itertools import groupby, takewhile
from pathlib import Path
from typing import Any

import pytest
import report_run as run
import yaml
from assertpy import assert_that
from report import given, inputs
from workflow_run import Scene

ROOT = run.report_build.ROOT
COMMAND = "results_report.py"
GATE = ROOT / "scripts/ci/actions/assert-required-check.sh"
RUNNERS = run.samples.RUNNERS
RECORD = "TN:\nSF:{}\nDA:1,{}\nLF:1\nLH:{}\nend_of_record\n"


def _calls(text: str) -> list[list[str]]:
    """Return what follows each start of the command, split as a shell does."""
    lexer = shlex.shlex(text, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    found: list[list[str]] = []
    inside = False
    for word in lexer:
        if word.endswith(COMMAND):
            found.append([])
            inside = True
        elif set(word) <= set("();<>|&") and word:
            inside = False
        elif inside:
            found[-1].append(word)
    return found


def _steps() -> Iterator[Any]:
    """Return every step of our workflows and actions that starts the command."""
    for path in sorted((ROOT / ".github").rglob("*.y*ml")):
        whole = yaml.safe_load(path.read_text("utf-8")) or {}
        jobs = whole.get("jobs") or {"action": whole.get("runs") or {}}
        for name, job in jobs.items():
            for step in job.get("steps") or []:
                if COMMAND in str(step.get("run", "")):
                    title = f"{path.parent.name}/{path.name} {name}: {step['name']}"
                    yield pytest.param(job, step, id=title)


STEPS = list(_steps())


def test_there_are_steps() -> None:
    """The next tests would pass without any."""
    assert_that(len(STEPS)).is_greater_than(80)


@pytest.mark.parametrize(("job", "step"), STEPS)
def test_a_step_names_what_it_sets(
    job: Mapping[str, Any], step: Mapping[str, Any]
) -> None:
    """Its list is written out and equals the names in its own ``env``."""
    assert_that(step["run"].strip()).does_not_contain("\n")
    calls = _calls(step["run"])
    assert_that(calls).is_length(step["run"].count(COMMAND))
    for call in calls:
        names = list(step.get("env") or {})
        assert_that(call[1:]).is_equal_to(["--inputs", " ".join(names)])
        known = inputs.KNOWN[call[0]] | {*run.command.PLACES}
        assert_that(set(names) - known).is_empty()
    # Scripts that do not know the switch stop here, and then the job has to fail.
    for part in (job, step):
        assert_that(part).does_not_contain_key("continue-on-error")


@pytest.mark.parametrize(("_job", "step"), STEPS)
def test_no_value_comes_from_a_variable_of_the_job(
    _job: Mapping[str, Any], step: Mapping[str, Any]
) -> None:
    """Not from the context ``env`` either, in which a job can put what it likes."""
    for value in [*(step.get("env") or {}).values(), step.get("if", "")]:
        assert_that(re.findall(r"(?<![\w.-])env\s*[.\[]", str(value))).is_empty()


def _started(line: str) -> list[tuple[set[str], list[str]]]:
    """Return what each start on a line of a script sets for itself, and its words."""
    while "$(" in line:  # a command inside a value is no part of this one
        shorter = re.sub(r"\$\([^()]*\)", "x", line)
        assert_that(shorter).is_not_equal_to(line)
        line = shorter
    lexer = shlex.shlex(line, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    found: list[tuple[set[str], list[str]]] = []
    for ends, words in groupby(
        lexer, lambda word: bool(word) and set(word) <= set("();<>|&")
    ):
        command = [] if ends else list(words)
        at = next((i for i, one in enumerate(command) if one.endswith(COMMAND)), None)
        if at is None:
            continue
        own = takewhile(
            re.compile(r"\w+=").match, command[command.index("python3") - 1 :: -1]
        )
        names = {word.partition("=")[0] for word in own}
        found.append((names - {*given.RUNNER}, command[at + 1 :]))
    return found


def _faults(line: str) -> list[str]:
    """Return the starts whose own list is not what they set."""
    wrong = []
    for own, words in _started(line):
        listed = (
            words[2].split() if words[1:2] == ["--inputs"] and len(words) == 3 else None
        )
        if listed is None or {*listed} != own or len(listed) != len(own):
            wrong.append(f"sets {sorted(own)}, and its words are {words}")
    return wrong


def test_a_script_sets_and_names_all_that_its_report_reads() -> None:
    """Right at the command: a script has the variables of the job, too."""
    starts = 0
    for folder in (ROOT / "scripts", ROOT / ".github"):
        for path in sorted(folder.rglob("*.sh")):
            for line in path.read_text("utf-8").replace("\\\n", " ").splitlines():
                if COMMAND in line and not line.lstrip().startswith("#"):
                    assert_that(_faults(line)).described_as(path.name).is_empty()
                    assert_that(_started(line)).is_length(line.count(COMMAND))
                    starts += 1
    assert_that(starts).is_greater_than(1)


GOOD = 'COVERAGE_FILES="$f" GITHUB_OUTPUT="" python3 -I "$d/results_report.py" coverage'


@pytest.mark.parametrize(
    ("line", "faults"),
    [
        (f'{GOOD} --inputs "COVERAGE_FILES"', 0),
        (f'if ! {GOOD} --inputs "COVERAGE_FILES"; then', 0),
        ('python3 -I "$d/results_report.py" start --inputs ""', 0),
        (f'{GOOD} --inputs ""', 1),
        (GOOD, 1),
        (f'{GOOD} --inputs "COVERAGE_FILES TOOL"', 1),
        (f'TOOL=x {GOOD} --inputs "COVERAGE_FILES"', 1),
        (
            f'{GOOD} --inputs "COVERAGE_FILES"; python3 -I '
            '"$d/results_report.py" coverage --inputs "COVERAGE_FILES"',
            1,
        ),
    ],
)
def test_the_check_of_scripts_sees_each_start(line: str, faults: int) -> None:
    """What one start sets is not set for the next one on the same line."""
    assert_that(_faults(line)).is_length(faults)


def test_no_other_python_starts_it() -> None:
    """It would need a list, and a place in the test above. One only reads workflows."""
    others = [
        path.name
        for path in (ROOT / "scripts").rglob("*.py")
        if "results_report" in path.read_text("utf-8") and path.name != COMMAND
    ]
    assert_that(others).is_equal_to(["own_inputs.py"])


@pytest.mark.parametrize("name", sorted(set().union(*inputs.KNOWN.values())))
def test_each_input_is_documented(name: str) -> None:
    """Whoever writes a list looks for its names on that page."""
    page = ROOT / "docs/contract/results-v2-commands.md"
    others = "THRESHOLD_(?:BRANCHES|FUNCTIONS|STATEMENTS)"
    family = re.sub(others, "THRESHOLD_LINES", name)
    assert_that(page.read_text("utf-8")).contains(f"`{family}`")


# --- the list -----------------------------------------------------------------------
def test_only_what_is_listed_counts(capsys: pytest.CaptureFixture[str]) -> None:
    """With the runner's own names. The log names the rest, without its value."""
    env = {"PASSED": "true", "RESULT": "secret", "CI": "true", "GITHUB_RUN_ID": "42"}
    found = inputs.read("gate", env, "PASSED")
    assert_that(found.env).is_equal_to({"PASSED": "true", "GITHUB_RUN_ID": "42"})
    said = capsys.readouterr().out
    assert_that(said).is_equal_to(
        "RESULT is set, but not in --inputs, so it is not used\n"
    )


def test_an_empty_list_is_a_list() -> None:
    """A step without inputs takes none from the job. Without a list it does."""
    env = {"RESULT_NAME": "a:b"}
    assert_that(inputs.read("start", env, "").env).is_empty()
    assert_that(run.command.main(["start", "--inputs", ""], env)).is_equal_to(0)
    assert_that(run.command.main(["start"], env)).is_equal_to(2)


@pytest.mark.parametrize(
    ("arguments", "says"),
    [
        (["gate", "--inputs", "PASSED RESULT"], "RESULT is in --inputs"),
        (["gate", "--inputs", "PASSED TOOL"], "gate has no input called 'TOOL'"),
        (["gate", "--inputs"], "Only --inputs and a list may follow"),
        (["gate", "--inputs", "PASSED", "RESULT"], "Only --inputs and a list"),
        (["gate", "--inputs=PASSED"], "Only --inputs and a list may follow"),
        (["gate", "--names", "PASSED"], "Only --inputs and a list may follow"),
        ([], "name one command"),
    ],
)
def test_a_wrong_list_stops_the_command(
    capsys: pytest.CaptureFixture[str], arguments: list[str], says: str
) -> None:
    """Also one with a name that is not set; an empty value is a value."""
    assert_that(run.command.main(arguments, {"PASSED": "true"})).is_equal_to(2)
    assert_that(capsys.readouterr().out).contains(says)
    both = {"PASSED": "true", "RESULT": ""}
    listed = ["gate", "--inputs", "PASSED RESULT"]
    assert_that(run.command.main(listed, both)).is_equal_to(0)


def test_a_name_that_is_in_no_list_cannot_be_read() -> None:
    """Else a step could not give it, and only the job would."""
    for listed in (None, ""):
        found = inputs.read("gate", {"TOOL": "x"}, listed)
        with pytest.raises(LookupError, match="TOOL"):
            found.text("TOOL")
        assert_that(found.text("HOME")).is_empty()
        with pytest.raises(LookupError, match="TOOL"):
            found.but(TOOL="y").raw("TOOL")


def test_a_start_without_a_list_is_as_before(tmp_path: Path) -> None:
    """Steps of others go on, and the page says what the list is good for."""
    flow = run.Workflow(tmp_path)
    flow.write_case(RUNNERS / "pytest" / "passed")
    assert_that(flow.report()).contains("All tests passed")


# --- what reviews found -------------------------------------------------------------
JUNK = "of the caller's job"
#: A value that the command takes, where a text alone would only stop it.
VALID = {
    "COVERAGE_FORMAT": "lcov",
    "COVERAGE_FROM": "elsewhere",
    "COVERAGE_NAME": "good.info",
    "COVERAGE_THRESHOLD_LINES": "0",
    "FLAKY_TESTS": "fail",
    "MATRIX_JSON": '["3", "4"]',
    "MATRIX_KEY": "v",
    "ONLY_MEASURED": "true",
    "RESULT_NAME": "other",
    "SHARD_TOTAL": "2",
    "TESTS_FAILED": "0",
    "TESTS_PASSED": "9",
    "TESTS_ROOT": "/other",
}


@pytest.mark.parametrize("name", sorted(inputs.KNOWN["coverage"]))
def test_a_job_cannot_change_a_figure_of_coverage(tmp_path: Path, name: str) -> None:
    """Of two files with one name, 50% stays 50%, and 80% is not met."""
    flow = run.Workflow(tmp_path)
    two = RECORD.format("src/a.py", 1, 1) + RECORD.format("/other/src/a.py", 0, 0)
    (tmp_path / "two.info").write_text(two)
    for folder in (tmp_path, tmp_path / "elsewhere"):
        folder.mkdir(exist_ok=True)
        (folder / "good.info").write_text(RECORD.format("src/b.py", 1, 1))
    own = {"COVERAGE_FILES": "two.info", "COVERAGE_THRESHOLD": "80"}
    github = {k: v for k, v in flow.env.items() if k in given.RUNNER}
    for value in (JUNK, VALID.get(name, "1")):
        (tmp_path / "outputs").write_text("")
        listed = ["coverage", "--inputs", " ".join(own)]
        code = run.command.main(listed, {name: value, **github, **own})
        told = (code, flow.outputs()["coverage-percent"], flow.outputs()["passed"])
        assert_that(told).described_as(value).is_equal_to((1, "50", "false"))


PLAYWRIGHT = RUNNERS / "playwright" / "flaky" / "playwright-report.json"
JOBS: list[dict[str, str]] = [
    {"RESULT_NAME": "other"},
    {"ACTION_KEY": "node", "ACTION_VALUE": "20"},
    {"TESTS_ROOT": "/other", "ONLY_MEASURED": "true", "STRICT": "true"},
    {"COMMENT_OUTPUT": "legacy.md", "COVERAGE_NAME": "good.info"},
    {"TMPDIR": "playwright-comment"},
    {"HOME": "playwright-comment"},
]


@pytest.mark.parametrize("own", JOBS, ids=" ".join)
def test_a_job_cannot_change_a_played_action(
    tmp_path: Path, own: dict[str, str]
) -> None:
    """Two steps hand a record on, and the second one checks whose it is."""
    scene = Scene(tmp_path, "reusable-test-e2e.yml", package_manager="npm")
    scene.callers = {**scene.callers, **own}

    def lay(workspace: Path) -> None:
        """Leave the report of a real run."""
        shutil.copy(PLAYWRIGHT, workspace / "report.json")
        two = RECORD.format("src/a.py", 1, 1) + RECORD.format("/other/src/a.py", 0, 0)
        (workspace / "two.info").write_text(two)

    done = scene.action(
        "generate-playwright-comment", None, lay, results_path="report.json"
    )
    assert_that(done.outputs).contains_entry({"success": "true"}, {"total-tests": "2"})
    judged = scene.action(
        "check-coverage-threshold", None, lay, coverage_file="two.info", threshold="80"
    )
    assert_that(judged.outputs).contains_entry({"passed": "false"})
    assert_that(judged.result).is_equal_to("failure")


def test_a_failed_test_that_is_not_listed_is_named(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The command cannot know whose it is, so the log says that it was left out."""
    flow = run.Workflow(tmp_path)
    env = {k: v for k, v in flow.env.items() if k in given.RUNNER}
    env |= {"TOOL": "x", "TESTS_PASSED": "1", "TESTS_FAILED": "1"}
    run.command.main(["report", "--inputs", "TOOL TESTS_PASSED"], env)
    assert_that(capsys.readouterr().out).contains("TESTS_FAILED is set, but not in")
    run.command.main(["report", "--inputs", "TOOL TESTS_PASSED TESTS_FAILED"], env)
    assert_that(flow.outputs()["passed"]).is_equal_to("false")


def test_the_required_check_keeps_its_count_and_its_list(tmp_path: Path) -> None:
    """A lost result is red, whatever else the job has; a folder can have any name."""
    flow = run.Workflow(tmp_path)
    flow.write_case(RUNNERS / "pytest" / "passed", "one")
    folder = tmp_path / "a = b"
    (tmp_path / "records").rename(folder)
    whole, short = tmp_path / "whole.json", tmp_path / "short.json"
    whole.write_text('[{"name": "one"}, {"name": "gone"}]')
    short.write_text('[{"name": "one"}]')
    noise = dict.fromkeys(set().union(*inputs.KNOWN.values()), JUNK)
    env = noise | {k: v for k, v in flow.env.items() if k in given.RUNNER}
    env |= {"PATH": os.environ["PATH"], "UPSTREAM_RESULT": "success"}

    def gate(**own: str) -> int:
        """Return the exit code of the real script."""
        done = subprocess.run(
            ["bash", str(GATE)],
            env=env | {"RESULTS_DIR": str(folder)} | own,
            cwd=tmp_path,
            capture_output=True,
            check=False,
        )
        return done.returncode

    good = {"EXPECTED_COUNT": "1", "RESULTS_LIST": str(short)}
    assert_that(gate(**good)).is_equal_to(0)
    assert_that(gate(**good | {"EXPECTED_COUNT": "2"})).is_equal_to(1)
    assert_that(gate(**good | {"RESULTS_LIST": str(whole)})).is_equal_to(1)

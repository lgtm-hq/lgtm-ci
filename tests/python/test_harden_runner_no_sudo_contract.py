# SPDX-License-Identifier: MIT
"""The job that runs caller code gets no sudo and no containers (#1770).

``version-update-hook`` in ``reusable-release-version-pr.yml`` runs the
caller's ``version-update-script`` and, with the toolchain inputs, third-party
install code. With sudo or the Docker socket, code there could stop
harden-runner's egress agent or forge the files the end-of-job recheck reads.
So its harden-runner step sets ``disable-sudo-and-containers: true``:

- as a YAML literal ``true``: no expression, no input, no quoted string, and
  no YAML 1.1 spelling (``yes``, ``on``) that GitHub's parser reads as text;
- on a harden step whose only ``if:`` is the platform gate, so no input can
  skip the step either.

:data:`NO_SUDO_JOBS` are the jobs that set the option, the list
``docs/workflow-contract.md`` states; a job added to or dropped from it fails
here until the list and the docs say so. Its verify and recheck steps prove
the removal at run time (``DISABLE_SUDO_AND_CONTAINERS``, pinned in
``test_harden_runner_verify_contract.py``).

Why no other job of the workflow needs the option: they execute only pinned
remote actions, the tooling checked out from the workflow's own repository,
generated blocks and shell builtins, and take the hook's diff as an artifact
outside the workspace (``tooling_only_problems``). That the tooling scripts
and actions themselves run none of the caller's files is not proven here; it
rests on reading them (the #849 trust split, and the isolated cargo and pip
runs of ``rust.sh`` and ``python.sh`` with their own tests).
"""

from __future__ import annotations

import re
import shlex
from collections.abc import Callable, Collection, Iterator
from types import ModuleType
from typing import Any

import pytest
from assertpy import assert_that
from harden_runner_publishers import WORKFLOWS, Step, load, workflow_paths
from test_harden_runner_verify_contract import HARDEN, NO_SUDO_INPUT, PLATFORM_IF

WORKFLOW = "reusable-release-version-pr.yml"
# The script that runs the caller's version-update-script.
HOOK_RUNNER = ".lgtm-ci-tooling/scripts/ci/release/run-version-update-hook.sh"
NO_SUDO_JOBS = frozenset({(WORKFLOW, "version-update-hook")})
OPTION_LINE = re.compile(rf"^[ \t]*{NO_SUDO_INPUT}:(.*)$", re.MULTILINE)

# What the workflow's other jobs may execute (tooling_only_problems).
REGISTRY = "scripts/ci/bootstrap/inline_block_registry.py"
INLINE_BEGIN = "# lgtm-ci-inline:begin "
TOOLING_DIR = ".lgtm-ci-tooling"
TOOLING = f"{TOOLING_DIR}/scripts/"
TOOLING_REPOSITORY = "${{ job.workflow_repository || 'lgtm-hq/lgtm-ci' }}"
RUNNER_TEMP = "${{ runner.temp }}"
PINNED_ACTION = re.compile(r"^[\w.-]+/[\w./-]+@[0-9a-f]{40}$")
SHA = "0" * 40
BUILTINS = frozenset({"echo", "printf", "exit", "[["})
INTERPRETERS = frozenset({"bash", "python3"})
SEPARATORS = frozenset({";", "&&", "||", "|", "&", "{", "}", "(", ")"})
# A variable in a tooling path must be a literal choice between script names.
SCRIPT_CHOICE = re.compile(r"&& '[\w.-]+\.sh' \|\| '[\w.-]+\.sh' \}\}$")


def _jobs() -> Iterator[tuple[str, str, list[Step]]]:
    """Yield ``(workflow, job id, steps)`` for every workflow or example job."""
    for path in workflow_paths():
        for job_id, job in (load(path).get("jobs") or {}).items():
            yield path.name, str(job_id), job.get("steps") or []


def _harden(steps: list[Step]) -> list[Step]:
    return [step for step in steps if str(step.get("uses", "")).startswith(HARDEN)]


def no_sudo_problems(steps: list[Step]) -> list[str]:
    """Return why a job's harden step does not always remove sudo and containers.

    Args:
        steps: The job's steps.

    Returns:
        Problems; empty when the job's one harden step sets the option to the
        parsed boolean ``true`` and has no ``if:`` but the platform gate.
    """
    harden = _harden(steps)
    if len(harden) != 1:
        return [f"{len(harden)} harden-runner steps, expected one"]
    step = harden[0]
    problems: list[str] = []
    options: dict[str, Any] = step.get("with") or {}
    if NO_SUDO_INPUT not in options:
        problems.append(f"harden step does not set {NO_SUDO_INPUT}")
    elif options[NO_SUDO_INPUT] is not True:
        problems.append(
            f"{NO_SUDO_INPUT} is {options[NO_SUDO_INPUT]!r}, not the literal true",
        )
    if step.get("if") != PLATFORM_IF:
        problems.append(f"harden step if: {step.get('if')!r} is not the platform gate")
    return problems


def test_only_the_pinned_jobs_run_the_hook_script() -> None:
    """Only the listed jobs call the script that runs the caller's hook."""
    runners = {
        (workflow, job_id)
        for workflow, job_id, steps in _jobs()
        if any(HOOK_RUNNER in str(step.get("run", "")) for step in steps)
    }
    assert_that(runners).is_equal_to(set(NO_SUDO_JOBS))


def test_hook_job_always_removes_sudo_and_containers() -> None:
    """The hook job's harden step sets the option, unconditionally."""
    jobs = {(workflow, job_id): steps for workflow, job_id, steps in _jobs()}
    problems = {key: no_sudo_problems(jobs[key]) for key in NO_SUDO_JOBS}
    assert_that({key: found for key, found in problems.items() if found}).is_empty()


def test_only_the_pinned_jobs_set_the_option() -> None:
    """The docs' list of jobs with the option is complete."""
    setting = {
        (workflow, job_id)
        for workflow, job_id, steps in _jobs()
        for step in _harden(steps)
        if NO_SUDO_INPUT in (step.get("with") or {})
    }
    assert_that(setting).is_equal_to(set(NO_SUDO_JOBS))


def test_option_is_written_as_a_literal_true() -> None:
    """Every occurrence in the files is ``true`` itself, one per listed job.

    PyYAML reads ``yes`` and ``on`` as ``True``; GitHub's YAML 1.2 parser
    passes them on as text, which harden-runner rejects. The source line is
    therefore checked as written.
    """
    values = [
        match.group(1).split("#", 1)[0].strip()
        for path in workflow_paths()
        for match in OPTION_LINE.finditer(path.read_text(encoding="utf-8"))
    ]
    assert_that(values).is_equal_to(["true"] * len(NO_SUDO_JOBS))


def test_no_input_controls_the_option() -> None:
    """The reusable has no input that could name, carry or skip the option."""
    document: dict[Any, Any] = load(WORKFLOWS / WORKFLOW)
    triggers = document.get("on") or document.get(True) or {}
    inputs = (triggers.get("workflow_call") or {}).get("inputs") or {}
    assert_that([name for name in inputs if "sudo" in name]).is_empty()


PINNED_OPTIONS: dict[str, Any] = {"egress-policy": "block", NO_SUDO_INPUT: True}
# The platform gate plus an input: an input could then skip the harden step.
GATED = f"({PLATFORM_IF}) && inputs.harden"


def tooling_only_problems(steps: list[Step], blocks: Collection[str]) -> list[str]:
    """Return every way one job could execute something but lgtm-ci's own code.

    Args:
        steps: The job's steps.
        blocks: The names of the generated inline blocks.

    Returns:
        Problems; empty when the job only uses actions pinned by commit (never
        a local ``./`` action, which could come from the caller's checkout),
        checks the tooling out from the workflow's own repository, downloads
        artifacts outside the workspace, and runs generated blocks, shell
        builtins (:data:`BUILTINS`) and scripts under :data:`TOOLING`.
    """
    problems: list[str] = []
    for index, step in enumerate(steps):
        where = f"step {index} {step.get('name', '')!r}"
        if "uses" in step:
            problems += [f"{where}: {p}" for p in _uses_problems(step)]
        if "run" in step:
            problems += [f"{where}: {p}" for p in _run_problems(step, blocks)]
    return problems


def _uses_problems(step: Step) -> list[str]:
    uses = str(step["uses"])
    options: dict[str, Any] = step.get("with") or {}
    if not PINNED_ACTION.match(uses):
        return [f"uses {uses!r} is not a remote action pinned by commit"]
    action = uses.split("@", 1)[0]
    path = str(options.get("path", ""))
    problems: list[str] = []
    repository = options.get("repository")
    tooling = action == "actions/checkout" and path.startswith(TOOLING_DIR)
    if tooling and repository != TOOLING_REPOSITORY:
        problems.append(f"tooling checkout from {repository!r}")
    if action == "actions/download-artifact" and not path.startswith(RUNNER_TEMP):
        problems.append(f"artifact downloaded to {path!r}, inside the workspace")
    return problems


def _run_problems(step: Step, blocks: Collection[str]) -> list[str]:
    run = str(step["run"])
    first = run.splitlines()[0] if run else ""
    if first.startswith(INLINE_BEGIN):
        name = first.removeprefix(INLINE_BEGIN).strip()
        return [] if name in blocks else [f"unknown generated block {name!r}"]
    if "${{" in run:
        return ["run interpolates an expression"]
    problems: list[str] = []
    for command in _commands(run):
        word = command[1] if command[0] in INTERPRETERS and len(command) > 1 else ""
        word = word or command[0]
        if command[0] in BUILTINS:
            continue
        if not word.startswith(TOOLING) or ".." in word.split("/"):
            problems.append(f"runs {word!r}, not a builtin or a tooling script")
            continue
        for variable in re.findall(r"\$\{?(\w+)\}?", word):
            choice = SCRIPT_CHOICE.search(str((step.get("env") or {}).get(variable)))
            if choice is None:
                problems.append(f"{word!r} takes ${variable} from more than a choice")
    return problems


def _commands(run: str) -> list[list[str]]:
    """Split a ``run:`` body into simple commands, as words."""
    lexer = shlex.shlex(run.replace("\n", " ; "), posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    commands: list[list[str]] = [[]]
    for token in lexer:
        if token in SEPARATORS:
            commands.append([])
        else:
            commands[-1].append(token)
    return [command for command in commands if command]


@pytest.fixture(name="blocks")
def fixture_blocks(load_script: Callable[[str], ModuleType]) -> frozenset[str]:
    """Return the generated inline block names of the registry."""
    return frozenset(load_script(REGISTRY).BLOCKS)


def test_other_jobs_run_only_lgtm_ci_tooling(blocks: frozenset[str]) -> None:
    """The workflow's other jobs execute nothing the caller wrote.

    Proven here: they run only pinned remote actions, the tooling checked out
    from the workflow's own repository, generated blocks and builtins, and
    take the hook's diff as an artifact outside the workspace. Not proven
    here: that the tooling scripts and actions they run execute none of the
    caller's files. That rests on reading them (the #849 trust split; the
    isolated cargo and pip runs in ``rust.sh`` and ``python.sh``, with their
    own tests).
    """
    document = load(WORKFLOWS / WORKFLOW)
    problems = {
        job_id: found
        for job_id, job in document["jobs"].items()
        if (WORKFLOW, job_id) not in NO_SUDO_JOBS
        for found in [tooling_only_problems(job.get("steps") or [], blocks)]
        if found
    }
    assert_that(set(document["jobs"]) - {j for _w, j in NO_SUDO_JOBS}).is_equal_to(
        {"prepare", "version-pr", "report-release-failure"},
    )
    assert_that(problems).is_empty()


@pytest.mark.parametrize(
    ("step", "expected"),
    [
        pytest.param(
            {"uses": "./.github/actions/build"},
            "uses './.github/actions/build' is not a remote action pinned by commit",
            id="local-action",
        ),
        pytest.param(
            {"uses": "actions/checkout@v7"},
            "uses 'actions/checkout@v7' is not a remote action pinned by commit",
            id="tag",
        ),
        pytest.param(
            {
                "uses": f"actions/checkout@{SHA}",
                "with": {"path": TOOLING_DIR, "repository": "${{ github.repository }}"},
            },
            "tooling checkout from '${{ github.repository }}'",
            id="tooling-from-caller",
        ),
        pytest.param(
            {"uses": f"actions/download-artifact@{SHA}", "with": {"path": "hook"}},
            "artifact downloaded to 'hook', inside the workspace",
            id="artifact-in-workspace",
        ),
        pytest.param(
            {"run": "./scripts/build.sh"},
            "runs './scripts/build.sh', not a builtin or a tooling script",
            id="caller-script",
        ),
        pytest.param(
            {"run": '[[ -n "${X}" ]] || { echo no; make release; }'},
            "runs 'make', not a builtin or a tooling script",
            id="after-a-builtin",
        ),
        pytest.param(
            {"run": "bash .lgtm-ci-tooling/scripts/../../release.sh"},
            "runs '.lgtm-ci-tooling/scripts/../../release.sh', not a builtin or a"
            " tooling script",
            id="dot-dot",
        ),
        pytest.param(
            {"run": "echo ${{ inputs.command }}"},
            "run interpolates an expression",
            id="expression",
        ),
        pytest.param(
            {"run": "# lgtm-ci-inline:begin caller-block\nmake"},
            "unknown generated block 'caller-block'",
            id="unknown-block",
        ),
        pytest.param(
            {
                "run": '".lgtm-ci-tooling/scripts/ci/release/${SCRIPT}"',
                "env": {"SCRIPT": "${{ inputs.script }}"},
            },
            "'.lgtm-ci-tooling/scripts/ci/release/${SCRIPT}' takes $SCRIPT from more"
            " than a choice",
            id="variable-script",
        ),
    ],
)
def test_a_step_that_could_run_caller_code_is_reported(
    step: Step,
    expected: str,
    blocks: frozenset[str],
) -> None:
    """Each way to execute something but lgtm-ci tooling is caught."""
    assert_that(tooling_only_problems([step], blocks)).is_equal_to(
        [f"step 0 '': {expected}"],
    )


def test_tooling_steps_pass(blocks: frozenset[str]) -> None:
    """The shapes the workflow uses are accepted."""
    steps: list[Step] = [
        {"uses": f"actions/checkout@{SHA}"},
        {
            "uses": f"actions/checkout@{SHA}",
            "with": {"path": TOOLING_DIR, "repository": TOOLING_REPOSITORY},
        },
        {
            "uses": f"actions/download-artifact@{SHA}",
            "with": {"path": "${{ runner.temp }}/changes"},
        },
        {"run": f"{INLINE_BEGIN}verify-harden-runner-agent\n..."},
        {"run": '[[ "${A}" == "${B}" ]] || { echo "${C}"; exit 1; }'},
        {"run": "python3 .lgtm-ci-tooling/scripts/ci/release/check.py"},
        {
            "run": '".lgtm-ci-tooling/scripts/ci/release/${SCRIPT}"',
            "env": {"SCRIPT": "${{ inputs.x && 'a.sh' || 'b.sh' }}"},
        },
    ]
    assert_that(tooling_only_problems(steps, blocks)).is_empty()


def _hook_steps(
    options: dict[str, Any] | None = None,
    condition: str = PLATFORM_IF,
) -> list[Step]:
    """Return a hook job: its harden step, then the step that runs the hook.

    Args:
        options: The harden step's ``with:``; the pinned shape when omitted.
        condition: The harden step's ``if:``.

    Returns:
        The two steps.
    """
    harden: Step = {
        "name": "Harden runner",
        "if": condition,
        "uses": f"{HARDEN}0123",
        "with": PINNED_OPTIONS if options is None else options,
    }
    return [harden, {"name": "Run hook", "run": HOOK_RUNNER}]


def test_the_pinned_shape_passes() -> None:
    """The literal option on a platform-gated harden step has no problem."""
    assert_that(no_sudo_problems(_hook_steps())).is_empty()


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        pytest.param(
            {"options": {"egress-policy": "block"}},
            f"harden step does not set {NO_SUDO_INPUT}",
            id="removed",
        ),
        pytest.param(
            {"options": {NO_SUDO_INPUT: "${{ inputs.no-sudo }}"}},
            f"{NO_SUDO_INPUT} is '${{{{ inputs.no-sudo }}}}', not the literal true",
            id="expression",
        ),
        pytest.param(
            {"options": {NO_SUDO_INPUT: "true"}},
            f"{NO_SUDO_INPUT} is 'true', not the literal true",
            id="quoted-string",
        ),
        pytest.param(
            {"options": {NO_SUDO_INPUT: False}},
            f"{NO_SUDO_INPUT} is False, not the literal true",
            id="false",
        ),
        pytest.param(
            {"condition": GATED},
            f"harden step if: {GATED!r} is not the platform gate",
            id="conditional-step",
        ),
    ],
)
def test_a_weakened_option_fails(changes: dict[str, Any], expected: str) -> None:
    """Removing the option, or making it or its step conditional, is reported."""
    assert_that(no_sudo_problems(_hook_steps(**changes))).is_equal_to([expected])


def test_a_job_without_one_harden_step_fails() -> None:
    """No harden step, or two, cannot carry the option reliably."""
    run: Step = {"name": "Run hook", "run": HOOK_RUNNER}
    assert_that(no_sudo_problems([run])).is_equal_to(
        ["0 harden-runner steps, expected one"],
    )
    twice = [*_hook_steps()[:1], *_hook_steps()]
    assert_that(no_sudo_problems(twice)).is_equal_to(
        ["2 harden-runner steps, expected one"],
    )

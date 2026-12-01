# SPDX-License-Identifier: MIT
"""Tests for ``scripts/ci/workflows/validate_comment_input_forwarding.py``.

A reusable workflow that posts through the ``post-pr-comment`` action or
``post-pr-comment.sh`` (``STEP: post``), or calls a workflow that declares
the input, must declare it and pass it on at every such step or call; the
action must declare it and set the poster's variable. That holds for
``comment-fields`` (``COMMENT_FIELDS``, #1677) and ``comment-legacy-marker``
(``LEGACY_MARKER``, #1777): every case below runs for each. Each miss is one
line naming the file (and the step or job line); the run exits 1.
"""

from __future__ import annotations

import runpy
import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from assertpy import assert_that

SCRIPT = "scripts/ci/workflows/validate_comment_input_forwarding.py"
ACTION = ".github/actions/post-pr-comment/action.yml"
LEGACY = "comment-legacy-marker"
CALL_INPUTS = "on:\n  workflow_call:\n    inputs:\n"
PROJECT_ROOT = Path(__file__).resolve().parents[2]
SPECS = (
    ("comment-fields", "COMMENT_FIELDS"),
    ("comment-legacy-marker", "LEGACY_MARKER"),
)
POST_RUN = "        run: bash .lgtm-ci-tooling/scripts/ci/actions/post-pr-comment.sh\n"
SHA = "0123456789abcdef0123456789abcdef01234567"
LIST_ITEM_STEP = (
    "on: workflow_call\n"
    "jobs:\n  post:\n    steps:\n"
    "      - uses: ./.lgtm-ci-tooling/.github/actions/post-pr-comment\n"
    "        with:\n          marker: probe\n"
)


class Fixtures:
    """Workflow and action texts for one input (name and poster variable)."""

    def __init__(self, name: str, variable: str) -> None:
        self.name = name
        self.variable = variable
        self.declares = CALL_INPUTS + f"      {name}:\n        type: string\n"
        self.forward_with = f"          {name}: ${{{{ inputs.{name} }}}}\n"
        self.forward_env = f"          {variable}: ${{{{ inputs.{name} }}}}\n"

    @property
    def action(self) -> str:
        """The post-pr-comment action, declaring and passing the input."""
        return (
            f"inputs:\n  {self.name}:\n    default: ''\nruns:\n  steps:\n"
            "    - name: Post comment\n      env:\n" + self.forward_env[2:]
        )

    @property
    def script_miss(self) -> str:
        """The violation of a poster script step without the variable."""
        return f"post-pr-comment.sh post step does not set {self.variable}"

    @property
    def call_miss(self) -> str:
        """The violation of a wrapper call without the input."""
        return f"call to reusable-publish-a.yml does not forward {self.name}"

    @property
    def step_miss(self) -> str:
        """The violation of an action step without the input."""
        return f"post-pr-comment step does not pass {self.name}"

    def action_publisher(
        self,
        declares: str | None = None,
        forward: str | None = None,
    ) -> str:
        """A publisher posting through the action."""
        return (
            (self.declares if declares is None else declares)
            + "jobs:\n  publish:\n    steps:\n"
            + "      - name: Post\n"
            + "        uses: ./.lgtm-ci-tooling/.github/actions/post-pr-comment\n"
            + "        with:\n          marker: m\n"
            + (self.forward_with if forward is None else forward)
        )

    def script_publisher(self, forward: str | None = None) -> str:
        """A publisher running the poster script: pr-number, then post."""
        return (
            self.declares
            + "jobs:\n  publish:\n    steps:\n"
            + "      - name: Detect\n        env:\n          STEP: pr-number\n"
            + POST_RUN
            + "      - name: Post\n        env:\n          STEP: post\n"
            + (self.forward_env if forward is None else forward)
            + POST_RUN
        )

    def wrapper(
        self,
        callee: str,
        declares: str | None = None,
        forward: bool = True,
    ) -> str:
        """A wrapper calling ``callee`` as a job."""
        text = (self.declares if declares is None else declares) + "jobs:\n  publish:\n"
        text += f"    uses: ./.github/workflows/{callee}\n"
        text += "    with:\n      comment-marker: m\n"
        if forward:
            text += f"      {self.name}: ${{{{ inputs.{self.name} }}}}\n"
        return text

    def composite(self, *, declares: bool, forward: bool) -> str:
        """A composite action that wraps the poster."""
        text = "name: wrap\ninputs:\n"
        if declares:
            text += f"  {self.name}:\n    default: ''\n"
        text += "runs:\n  using: composite\n  steps:\n"
        text += "    - uses: ./.github/actions/post-pr-comment\n"
        text += "      with:\n        marker: m\n"
        if forward:
            text += f"        {self.name}: ${{{{ inputs.{self.name} }}}}\n"
        return text


@pytest.fixture(name="validator", scope="module")
def fixture_validator(load_script: Callable[[str], ModuleType]) -> ModuleType:
    """Load the validator once per module."""
    return load_script(SCRIPT)


@pytest.fixture(name="fx", params=SPECS, ids=[name for name, _ in SPECS])
def fixture_fx(request: pytest.FixtureRequest) -> Fixtures:
    """The fixture texts for one checked input."""
    return Fixtures(*request.param)


@pytest.fixture(name="check")
def fixture_check(validator: ModuleType, fx: Fixtures) -> Callable[[Path], list[str]]:
    """Run the validator for the input under test; return its violations."""
    spec = next(spec for spec in validator.INPUTS if spec.name == fx.name)

    def run(root: Path) -> list[str]:
        found: list[str] = validator.violations(root, spec)[0]
        return found

    return run


def make_repo(tmp_path: Path, files: dict[str, str], action: str) -> Path:
    """Write the action and workflow files into a fresh repository root."""
    action_dir = tmp_path / ".github" / "actions" / "post-pr-comment"
    action_dir.mkdir(parents=True)
    (action_dir / "action.yml").write_text(action, encoding="utf-8")
    workflows = tmp_path / ".github" / "workflows"
    workflows.mkdir(parents=True)
    for name, text in files.items():
        (workflows / name).write_text(text, encoding="utf-8")
    return tmp_path


def test_the_inputs_checked(validator: ModuleType) -> None:
    """Both comment inputs are checked, each with the poster's variable."""
    pairs = [(spec.name, spec.variable) for spec in validator.INPUTS]

    assert_that(pairs).is_equal_to(list(SPECS))


def test_conforming_repository_passes(
    check: Callable[[Path], list[str]],
    fx: Fixtures,
    tmp_path: Path,
) -> None:
    """Both publisher kinds and a wrapper that declare and pass the input pass."""
    root = make_repo(
        tmp_path,
        {
            "reusable-publish-a.yml": fx.action_publisher(),
            "reusable-publish-b.yml": fx.script_publisher(),
            "reusable-test.yml": fx.wrapper("reusable-publish-a.yml"),
        },
        fx.action,
    )

    assert_that(check(root)).is_empty()


Files = Callable[[Fixtures], dict[str, str]]
Expected = Callable[[Fixtures], list[str]]
CASES: list[tuple[str, Files, Expected]]
CASES = [
    (
        "action-step-without-forward",
        lambda fx: {"reusable-publish-a.yml": fx.action_publisher(forward="")},
        lambda fx: [f"reusable-publish-a.yml:9: {fx.step_miss}"],
    ),
    (
        "action-publisher-without-input",
        lambda fx: {
            "reusable-publish-a.yml": fx.action_publisher(
                declares="on: workflow_call\n",
            ),
        },
        lambda fx: [f"reusable-publish-a.yml: does not declare {fx.name}"],
    ),
    (
        "script-post-step-without-env",
        lambda fx: {"reusable-publish-b.yml": fx.script_publisher(forward="")},
        lambda fx: [f"reusable-publish-b.yml:13: {fx.script_miss}"],
    ),
    (
        "wrapper-without-forward",
        lambda fx: {
            "reusable-publish-a.yml": fx.action_publisher(),
            "reusable-test.yml": fx.wrapper("reusable-publish-a.yml", forward=False),
        },
        lambda fx: [f"reusable-test.yml:7: {fx.call_miss}"],
    ),
    (
        "wrapper-without-input",
        lambda fx: {
            "reusable-publish-a.yml": fx.action_publisher(),
            "reusable-test.yml": fx.wrapper(
                "reusable-publish-a.yml",
                declares="on: workflow_call\n",
            ),
        },
        lambda fx: [f"reusable-test.yml: does not declare {fx.name}"],
    ),
]


@pytest.mark.parametrize(
    ("files", "expected"),
    [pytest.param(files, expected, id=name) for name, files, expected in CASES],
)
def test_each_miss_is_named(
    check: Callable[[Path], list[str]],
    fx: Fixtures,
    tmp_path: Path,
    files: Callable[[Fixtures], dict[str, str]],
    expected: Callable[[Fixtures], list[str]],
) -> None:
    """A step, call or declaration that is missing is one line."""
    root = make_repo(tmp_path, files(fx), fx.action)

    assert_that(check(root)).is_equal_to(expected(fx))


def test_pr_number_and_read_steps_need_no_forward(
    check: Callable[[Path], list[str]],
    fx: Fixtures,
    tmp_path: Path,
) -> None:
    """Only the post step of the script carries the input."""
    files = {"reusable-publish-b.yml": fx.script_publisher()}
    root = make_repo(tmp_path, files, fx.action)

    assert_that(check(root)).is_empty()


def test_calls_to_workflows_without_the_input_are_ignored(
    check: Callable[[Path], list[str]],
    fx: Fixtures,
    tmp_path: Path,
) -> None:
    """Calls to workflows that do not post, and callers, are not checked."""
    root = make_repo(
        tmp_path,
        {
            "reusable-publish-a.yml": fx.action_publisher(),
            "reusable-other.yml": "on: workflow_call\njobs: {}\n",
            "reusable-calls-other.yml": fx.wrapper(
                "reusable-other.yml",
                declares="on: workflow_call\n",
                forward=False,
            ),
            "ci.yml": fx.wrapper(
                "reusable-publish-a.yml",
                declares="on: push\n",
                forward=False,
            ),
        },
        fx.action,
    )

    assert_that(check(root)).is_empty()


@pytest.mark.parametrize("miss", ["declaration", "variable"])
def test_the_action_must_take_and_pass_the_input(
    check: Callable[[Path], list[str]],
    fx: Fixtures,
    tmp_path: Path,
    miss: str,
) -> None:
    """The action declares the input and sets the poster's variable."""
    if miss == "declaration":
        action = fx.action.replace(f"  {fx.name}:\n", "  other:\n")
        expected = f"action.yml: does not declare {fx.name}"
    else:
        action = fx.action.replace(f"{fx.variable}:", "OTHER:")
        expected = f"does not pass {fx.name} to its post step as {fx.variable}"
    files = {"reusable-publish-a.yml": fx.action_publisher()}
    root = make_repo(tmp_path, files, action)

    assert_that("\n".join(check(root))).contains(expected)


def test_list_item_uses_is_a_poster(
    check: Callable[[Path], list[str]],
    fx: Fixtures,
    tmp_path: Path,
) -> None:
    """``- uses:`` as the first key of a step is found (Sol's fixture)."""
    root = make_repo(tmp_path, {"reusable-publish-x.yml": LIST_ITEM_STEP}, fx.action)

    assert_that(check(root)).is_equal_to(
        [
            f"reusable-publish-x.yml: does not declare {fx.name}",
            f"reusable-publish-x.yml:5: {fx.step_miss}",
        ],
    )


@pytest.mark.parametrize(
    "uses",
    [
        f"./.lgtm-ci-tooling/.github/actions/post-pr-comment@{SHA}",
        f"lgtm-hq/lgtm-ci/.github/actions/post-pr-comment@{SHA} # v1.2.3",
    ],
)
def test_pinned_action_spellings_are_found(
    check: Callable[[Path], list[str]],
    fx: Fixtures,
    tmp_path: Path,
    uses: str,
) -> None:
    """A pinned ``@<sha>`` and a trailing comment are the same poster."""
    text = fx.declares + LIST_ITEM_STEP.split("\n", 1)[1].replace(
        "./.lgtm-ci-tooling/.github/actions/post-pr-comment",
        uses,
    )
    missing = make_repo(
        tmp_path / "missing",
        {"reusable-publish-x.yml": text},
        fx.action,
    )
    forwarded_line = fx.forward_with.rstrip("\n") + " # forwarded\n"
    forwarded = make_repo(
        tmp_path / "ok",
        {"reusable-publish-x.yml": text + forwarded_line},
        fx.action,
    )

    assert_that(check(missing)).is_not_empty()
    assert_that(check(forwarded)).is_empty()


def test_script_without_step_posts_by_default(
    check: Callable[[Path], list[str]],
    fx: Fixtures,
    tmp_path: Path,
) -> None:
    """``post-pr-comment.sh`` with no STEP posts, so it must set the variable."""
    text = (
        fx.declares
        + "jobs:\n  publish:\n    steps:\n"
        + "      - name: Post\n"
        + "        run: bash .lgtm-ci-tooling/scripts/ci/actions/post-pr-comment.sh\n"
    )
    root = make_repo(tmp_path, {"reusable-publish-x.yml": text}, fx.action)

    assert_that(check(root)).contains(f"reusable-publish-x.yml:9: {fx.script_miss}")


def test_read_file_step_needs_no_forward(
    check: Callable[[Path], list[str]],
    fx: Fixtures,
    tmp_path: Path,
) -> None:
    """A STEP other than post reads or detects; it posts nothing."""
    text = fx.script_publisher().replace(
        "          STEP: pr-number\n",
        "          STEP: read-file # load the body\n",
    )
    root = make_repo(tmp_path, {"reusable-publish-b.yml": text}, fx.action)

    assert_that(check(root)).is_empty()


def test_pinned_workflow_call_is_a_wrapper(
    check: Callable[[Path], list[str]],
    fx: Fixtures,
    tmp_path: Path,
) -> None:
    """A call pinned as owner/repo/.github/workflows/x.yml@sha is checked too."""
    caller = (
        "on: workflow_call\njobs:\n  publish:\n"
        "    uses: lgtm-hq/lgtm-ci/.github/workflows/"
        f"reusable-publish-a.yml@{SHA} # v1\n"
    )
    root = make_repo(
        tmp_path,
        {"reusable-publish-a.yml": fx.action_publisher(), "reusable-test.yml": caller},
        fx.action,
    )

    assert_that(check(root)).contains(
        f"reusable-test.yml: does not declare {fx.name}",
        f"reusable-test.yml:3: {fx.call_miss}",
    )


@pytest.mark.parametrize("conforms", [True, False])
def test_composite_actions_are_scanned(
    check: Callable[[Path], list[str]],
    fx: Fixtures,
    tmp_path: Path,
    conforms: bool,
) -> None:
    """A composite action wrapping the poster declares and passes the input."""
    files = {"reusable-publish-a.yml": fx.action_publisher()}
    root = make_repo(tmp_path, files, fx.action)
    wrap = root / ".github" / "actions" / "wrap"
    wrap.mkdir()
    (wrap / "action.yml").write_text(
        fx.composite(declares=conforms, forward=conforms),
        encoding="utf-8",
    )
    expected: list[Any] = []
    if not conforms:
        expected = [
            f"actions/wrap/action.yml: does not declare {fx.name}",
            f"actions/wrap/action.yml:6: {fx.step_miss}",
        ]

    assert_that(check(root)).is_equal_to(expected)


def test_main_checks_every_input(
    validator: ModuleType,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    """A repository that forwards only comment-fields fails on the legacy marker."""
    fields = Fixtures(*SPECS[0])
    root = make_repo(
        tmp_path,
        {"reusable-publish-a.yml": fields.action_publisher()},
        fields.action,
    )

    assert_that(validator.main(root)).is_equal_to(1)
    assert_that(capsys.readouterr().out.splitlines()).is_equal_to(
        [
            f"{ACTION}: does not declare {LEGACY}",
            f"{ACTION}: does not pass {LEGACY} to its post step as LEGACY_MARKER",
            f"reusable-publish-a.yml: does not declare {LEGACY}",
            f"reusable-publish-a.yml:9: post-pr-comment step does not pass {LEGACY}",
        ],
    )


def test_no_poster_is_an_error(
    validator: ModuleType,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    """Without any posting workflow the check would be vacuous."""
    both = "".join(Fixtures(*spec).action for spec in SPECS)
    root = make_repo(tmp_path, {"reusable-x.yml": "on: workflow_call\n"}, both)

    assert_that(validator.main(root)).is_equal_to(1)
    assert_that(capsys.readouterr().out).contains(
        "no reusable workflow posts a comment",
    )


def test_the_repository_conforms(validator: ModuleType) -> None:
    """Every poster and wrapper in this repository takes and passes both inputs."""
    assert_that(validator.main(PROJECT_ROOT)).is_equal_to(0)


def test_runs_as_a_script(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    """Run as ``__main__``, the validator exits with ``main``'s status."""
    fields = Fixtures(*SPECS[0])
    root = make_repo(
        tmp_path,
        {"reusable-publish-a.yml": fields.action_publisher(forward="")},
        fields.action,
    )
    monkeypatch.setattr(sys, "argv", ["validate.py", str(root)])

    with pytest.raises(SystemExit) as exc_info:
        runpy.run_path(str(PROJECT_ROOT / SCRIPT), run_name="__main__")

    assert_that(exc_info.value.code).is_equal_to(1)
    assert_that(capsys.readouterr().out).contains("does not pass comment-fields")

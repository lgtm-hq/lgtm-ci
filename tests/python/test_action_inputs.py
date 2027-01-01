# SPDX-License-Identifier: MIT
"""No variable of a caller's job reaches a script of our actions by accident (#2207)."""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

import action_inputs as inputs
import pytest
from assertpy import assert_that

STEPS = list(inputs.steps())
RULE = inputs.PROJECT_ROOT / "docs/source-standard.md"
EXPORTERS = (
    "export-action-scripts-dir.sh",
    "resolve-scripts-dir.sh",
    "stage-action-tooling.sh",
)
MAIN = """#!/usr/bin/env bash
source "$(dirname "$0")/lib.sh"
: "${COMMON:=1}"
case "$STEP" in
one)
	: "${ONLY_ONE:=x}"
	helper
	;;
two) echo "$NEVER_GIVEN" ;;
three)
	GIVEN=1 bash "$DIR/other.sh"
	;;
nested)
	case "$KIND" in
	a)
		echo "${FIRST_ARM:-}"
		;;
	b) echo b ;;
	esac
	echo "${AFTER_NESTED:-}"
	;;
indirect) by_name "IN_A_STRING:x" CALLED_WITH ;;
python)
	py=python3
	"$py" -I "$DIR/tool.py" --env BY_FLAG
	;;
held)
	tool="$DIR/other.sh"
	"$tool"
	cp "$DIR/copied.sh" /tmp
	;;
late)
	echo "$LATE, waiting for $MESSAGE"
	LATE=1
	;;
child) STEP="two" "$DIR/main.sh" ;;
quick-cache) echo "$QUICK" ;;
slow-cache) echo "$SLOW" ;;
pair) echo "${LGTM_CI_PAIR=${PAIR:-x}} ${LGTM_CI_ALONE:-}" ;;
asked) [[ -v ONLY_ASKED ]] && echo yes ;;
lost) by_letter x ;;
child-gone) bash "$DIR/no-child.sh" ;;
gone) source "$DIR/gone.sh" ;;
esac
"""
LIBRARY = """
helper() {
	local OWN="a" LATER
	LATER=b
	echo "${DEEP:-} $OWN $LATER" # ${COMMENT:-}
	awk '{ print $AWK }' <<<"$1"
}
unused() {
	source "$DIR/gone.sh"
	echo "${UNUSED:-}"
}
by_name() {
	local one
	for one in "ALSO_HERE:y" "$@"; do
		echo "${!one-false}"
	done
}
by_letter() {
	local one="$1"
	echo "${!one}"
}
export -f helper unused
"""
OTHER = """
echo "${GIVEN:-}"
STATE="${STATE:-old}"
FIXED=1
echo "${FIXED:-}"
cat <<EOF
it's ${IN_TEXT:-}
EOF
python3 -I "$DIR/tool.py"
"""
TOOL = """
import os
NAMED = "BY_CONSTANT"
os.environ.get("FROM_PYTHON")
os.environ["IN_BRACKETS"]
os.environ["WRITTEN"] = "x"
"ASKED_FOR" in os.environ
options = os.environ
options.get("BY_ANOTHER_NAME")
options.get("LGTM_CI_BEHIND", options.get("BEHIND"))
"""
#: What tool.py takes.
OF_TOOL = {"FROM_PYTHON", "IN_BRACKETS", "ASKED_FOR", "BY_ANOTHER_NAME", "BEHIND"}
#: What a script may not do, because nobody could say what it reads.
UNCLEAR = {
    "lost": "by_letter reads a variable whose name is not written there",
    "gone": "gone.sh.*, which is not there",
    "child-gone": "no-child.sh, which is not there",
}


def _title(step: tuple[str, Mapping[str, Any]]) -> str:
    """Return the name of a step for the name of its test."""
    return f"{step[0]}: {step[1].get('name')}"


@pytest.mark.parametrize("step", STEPS, ids=_title)
def test_a_step_sets_every_name_that_its_script_reads(
    step: tuple[str, Mapping[str, Any]],
) -> None:
    """An empty value is enough; it means the default, as for a name nobody set."""
    names = inputs.of_step(*step)
    advice = f"set {', '.join(sorted(names))} in the env of this step, empty if need be"
    assert_that(names).described_as(advice).is_empty()


@pytest.mark.parametrize("name", sorted(inputs.FOR_CALLERS))
def test_the_exceptions_are_documented(name: str) -> None:
    """A caller can look up which variables of the job do reach us."""
    assert_that(RULE.read_text("utf-8")).contains(f"`{name}`")


@pytest.mark.parametrize("action", sorted({action for action, _ in STEPS}))
def test_the_folder_of_the_scripts_is_ours(action: str) -> None:
    """A step of the same action exports ``SCRIPTS_DIR`` before one uses it."""
    exported = False
    for step in (step for owner, step in STEPS if owner == action):
        run = str(step["run"])
        if "SCRIPTS_DIR" in run and "SCRIPTS_DIR" not in (step.get("env") or {}):
            assert_that(exported).described_as(str(step.get("name"))).is_true()
        exported |= any(script in run for script in EXPORTERS)


#: An assignment, and no text that looks like one.
WRITES = re.compile(r"(?:^|[;&|]|\b(?:export|local|readonly)\b)\s*([A-Z_]+)\+?=", re.M)
#: An input of egress-audit that its script does not read.
UNUSED = {"FAIL_ON_VIOLATION"}


@pytest.fixture(name="scripts")
def _scripts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Let the reader see four made-up scripts and nothing else."""
    made = {"main.sh": MAIN, "lib.sh": LIBRARY, "other.sh": OTHER, "tool.py": TOOL}
    made["copied.sh"] = 'echo "$COPIED"\n'
    files = {}
    for name, text in made.items():
        files[f"made-up/{name}"] = tmp_path / name
        files[f"made-up/{name}"].write_text(text, "utf-8")
    monkeypatch.setattr(inputs, "FILES", files)
    caches = (inputs.parts, inputs.resolve, inputs.of_python, inputs.of_script)
    for one in caches:
        one.cache_clear()
    yield
    for one in caches:
        one.cache_clear()


@pytest.mark.usefixtures("scripts")
@pytest.mark.parametrize(
    ("stage", "names"),
    [
        ("one", {"ONLY_ONE", "DEEP"}),
        ("two", {"NEVER_GIVEN"}),
        ("three", {"DIR", "STATE", "IN_TEXT", *OF_TOOL}),
        # A branch goes on after the end of a branch inside it.
        ("nested", {"KIND", "FIRST_ARM", "AFTER_NESTED"}),
        # Every name that is written where the variable could get it from.
        ("indirect", {"ALSO_HERE", "IN_A_STRING", "CALLED_WITH"}),
        ("python", {"DIR", "BY_FLAG", *OF_TOOL}),
        # A script in a variable is started; one that is only copied is not.
        ("held", {"DIR", "GIVEN", "STATE", "IN_TEXT", *OF_TOOL}),
        # Read before it gets a value; "for" in a message gives none.
        ("late", {"LATE", "MESSAGE"}),
        ("child", {"DIR", "NEVER_GIVEN"}),
        ("asked", {"ONLY_ASKED"}),
        # Ours is not set, so the plain one counts.
        ("pair", {"PAIR"}),
        # An expression can be any of the branches that fit.
        ("${{ inputs.kind }}-cache", {"QUICK", "SLOW"}),
    ],
)
def test_the_reader_follows_what_a_step_runs(stage: str, names: set[str]) -> None:
    """Its branch, the functions it calls, and the scripts it starts."""
    found = inputs.of_step("made-up", {"run": "bash main.sh", "env": {"STEP": stage}})
    assert_that(found).is_equal_to(names | {"COMMON"})


@pytest.mark.usefixtures("scripts")
@pytest.mark.parametrize("stage", UNCLEAR)
def test_what_the_reader_cannot_follow_is_an_error(stage: str) -> None:
    """It never passes for a step that reads nothing."""
    with pytest.raises(inputs.Lost, match=UNCLEAR[stage]):
        inputs.of_step("made-up", {"run": "bash main.sh", "env": {"STEP": stage}})


@pytest.mark.parametrize("step", STEPS, ids=_title)
def test_the_reader_sees_every_name_that_a_step_sets(
    step: tuple[str, Mapping[str, Any]],
) -> None:
    """Take all names away, and it asks for each of them; so it misses none of them."""
    action, whole = step
    env = dict(whole.get("env") or {})
    if inputs.REPORT in whole["run"]:
        return
    left = {name: env[name] for name in env if name == "STEP"}
    found = inputs.of_step(action, {**whole, "env": left})
    # One of ours without a plain name behind it is no risk, so it is not asked for.
    names = {name for name in {*env} - {*left} if not name.startswith(inputs.OURS)}
    names |= {
        name.removeprefix(inputs.OURS)
        for name in inputs.with_plain(action, whole) & {*env}
    }
    unseen = {name for name in names - found if not inputs.SAFE.match(name)}
    assert_that(unseen - inputs.FOR_CALLERS - UNUSED).is_empty()


@pytest.mark.parametrize("name", [one for one in inputs.REVIEWED if "." in one])
def test_a_reviewed_file_is_still_there(name: str) -> None:
    """An entry for a file that is gone would excuse the next one of that name."""
    assert_that(inputs.FILES).contains_key(name)


@pytest.mark.usefixtures("scripts")
@pytest.mark.parametrize("name", ["PAIR", "LGTM_CI_PAIR"])
def test_a_step_sets_our_own_name_or_the_plain_one(name: str) -> None:
    """With ours the plain one is not read; with the plain one the step has set it."""
    step = {"run": "bash main.sh", "env": {"STEP": "pair", "COMMON": "", name: ""}}
    assert_that(inputs.of_step("made-up", step)).is_empty()


@pytest.mark.parametrize("step", STEPS, ids=_title)
def test_our_own_name_has_the_default_of_the_script(
    step: tuple[str, Mapping[str, Any]],
) -> None:
    """A step that sets one for nothing else must not change what the script does.

    Only for a default that stands in the script's own Bash, in the form of the docs.
    One that is read in Python, by the name in another variable, or in a script that
    is started in turn is not compared.
    """
    action, whole = step
    known = inputs.defaults(action, whole)
    for name, value in (whole.get("env") or {}).items():
        if name in known and "inputs." not in str(value):
            given = str(value).replace("${{ runner.temp }}", "${RUNNER_TEMP:-/tmp}")
            assert_that(known[name]).described_as(name).contains(given)


@pytest.mark.parametrize("name", [one for one in inputs.FILES if one.endswith(".sh")])
def test_a_script_leaves_the_plain_name_alone(name: str) -> None:
    """Writing to it would change what the caller's tests and builds see."""
    text = inputs.bare(inputs.FILES[name].read_text("utf-8"))
    behind = {match[1] for match in inputs.PAIR.finditer(text)}
    written = {match[1] for match in WRITES.finditer(text)}
    assert_that(behind & written).is_empty()


def test_a_library_does_not_keep_what_it_read() -> None:
    """Who sources one may set the plain name later, or for one call only."""
    kept = {
        f"{path.name}: {found}"
        for path in (inputs.PROJECT_ROOT / "scripts/ci/lib").rglob("*.sh")
        for found in re.findall(r"LGTM_CI_\w+:?=\$\{", path.read_text("utf-8"))
    }
    assert_that(kept).is_empty()


@pytest.mark.usefixtures("scripts")
def test_a_name_in_the_env_of_the_step_is_safe() -> None:
    """Whatever its value is."""
    env = {"STEP": "two", "COMMON": "", "NEVER_GIVEN": "${{ inputs.x }}"}
    step = {"run": "bash main.sh", "env": env}
    assert_that(inputs.of_step("made-up", step)).is_empty()


@pytest.mark.usefixtures("scripts")
def test_a_script_that_is_not_there_is_an_error() -> None:
    """The reader never passes a step that it could not read."""
    with pytest.raises(LookupError, match=r"no gone\.sh"):
        inputs.of_step("made-up", {"run": "bash gone.sh"})

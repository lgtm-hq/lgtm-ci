# SPDX-License-Identifier: MIT
"""What may reach any App token mint through the environment (#1630).

Covers ``app_mint_ambient.py`` on copies of the real workflows: each App mint
that is not the generated tooling one is widened in every way the rule names,
and each must be refused.
"""

from __future__ import annotations

import shutil
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import yaml
from assertpy import assert_that
from tooling_app_tree import ROOT, VALIDATOR, is_mint, pinned, workflow_files
from workflow_fixtures import workflow_document

WORKFLOWS = ROOT / ".github" / "workflows"
MINT = "actions/create-github-app-token"
WIDENED = {"INPUT_PERMISSION-ADMINISTRATION": "write"}
COMPOSITE = ".github/actions/checkout-and-harden"
Workflow = dict[str, Any]


def read(name: str) -> Workflow:
    """Parse one real workflow, with its ``on`` key as text."""
    loaded = workflow_document((WORKFLOWS / name).read_text(encoding="utf-8"))
    # PyYAML reads the bare `on` key as the boolean True.
    return {"on" if key is True else key: value for key, value in loaded.items()}


def app_mints() -> list[tuple[str, str, int]]:
    """Return the file, job and step index of every App mint but the tooling ones."""
    return [
        (path.name, name, index)
        for path in workflow_files(WORKFLOWS)
        for name, job in read(path.name)["jobs"].items()
        for index, step in enumerate(job.get("steps") or [])
        if is_mint(step) and step.get("id") != "tooling-app-token"
    ]


MINTS = app_mints()
Check = Callable[[str, Workflow], str]


def mint_of(name: str) -> tuple[str, int]:
    """Return the job and step index of the first App mint of one workflow."""
    return next((job, index) for file, job, index in MINTS if file == name)


@pytest.fixture(name="validator")
def fixture_validator(load_script: Callable[[str], ModuleType]) -> ModuleType:
    """Load the validator, which loads the App rules beside it."""
    return load_script(VALIDATOR)


@pytest.fixture(name="repository")
def fixture_repository(tmp_path: Path) -> Path:
    """Return a scratch repository with the real scripts and no workflow."""
    (tmp_path / ".github" / "workflows").mkdir(parents=True)
    (tmp_path / "scripts").symlink_to(ROOT / "scripts")
    return tmp_path


@pytest.fixture(name="check")
def fixture_check(validator: ModuleType, repository: Path) -> Check:
    """Return a function that writes a workflow and returns its violations."""

    def run(name: str, document: Workflow) -> str:
        path = repository / ".github" / "workflows" / name
        dumper = getattr(yaml, "CSafeDumper", yaml.SafeDumper)
        path.write_text(
            yaml.dump(document, Dumper=dumper, sort_keys=False), encoding="utf-8"
        )
        checked = validator.WorkflowCheck(path)
        validator.app_mints.check_app_mints(checked)
        return "\n".join(finding.render() for finding in checked.findings)

    return run


def set_workflow_env(document: Workflow, job: Workflow, index: int) -> None:
    """Widen the mint from the workflow ``env:``."""
    del job, index
    document.setdefault("env", {}).update(WIDENED)


def set_job_env(document: Workflow, job: Workflow, index: int) -> None:
    """Widen the mint from the job ``env:``."""
    del document, index
    job.setdefault("env", {}).update(WIDENED)


def set_mint_env(document: Workflow, job: Workflow, index: int) -> None:
    """Widen the mint from its own ``env:``."""
    del document
    job["steps"][index]["env"] = dict(WIDENED)


def set_container(document: Workflow, job: Workflow, index: int) -> None:
    """Widen the mint from a job container."""
    del document, index
    job["container"] = {"image": "example.invalid/image", "env": dict(WIDENED)}


def set_services(document: Workflow, job: Workflow, index: int) -> None:
    """Start a service container beside the mint."""
    del document, index
    job["services"] = {"db": {"image": "example.invalid/image"}}


def set_defaults(document: Workflow, job: Workflow, index: int) -> None:
    """Change the shell of the steps before the mint."""
    del job, index
    document["defaults"] = {"run": {"shell": "bash startup.sh {0}"}}


def set_job_defaults(document: Workflow, job: Workflow, index: int) -> None:
    """Change the shell of the minting job's steps."""
    del document, index
    job["defaults"] = {"run": {"shell": "bash startup.sh {0}"}}


def set_github_env(document: Workflow, job: Workflow, index: int) -> None:
    """Widen the mint from an earlier step."""
    del document
    run = 'echo "INPUT_PERMISSION-ADMINISTRATION=write" >> "$GITHUB_ENV"\n'
    job["steps"].insert(index, {"name": "Early", "run": run})


def set_tag(document: Workflow, job: Workflow, index: int) -> None:
    """Pin the mint at a tag."""
    del document
    job["steps"][index]["uses"] = f"{MINT}@v1"


@pytest.mark.parametrize("place", MINTS, ids=str)
@pytest.mark.parametrize(
    ("widen", "expected"),
    [
        (set_workflow_env, "workflow `env:` may not set `INPUT_PERMISSION-"),
        (set_job_env, "env may not set `INPUT_PERMISSION-"),
        (set_mint_env, "runs up to an App token mint: it sets `env`"),
        (set_container, "may not set `container:`"),
        (set_services, "may not set `services:`"),
        (set_defaults, "the workflow sets `defaults.run`"),
        (set_job_defaults, "sets `defaults.run`"),
        (set_github_env, "step `Early` runs up to an App token mint: its `run:`"),
        (set_tag, f"it uses `{MINT}@v1`, but before the mint"),
    ],
)
def test_widened_mint_is_refused(
    check: Check,
    place: tuple[str, str, int],
    widen: Callable[[Workflow, Workflow, int], None],
    expected: str,
) -> None:
    """Every App mint passes as shipped and is refused once widened."""
    name, job, index = place
    document = read(name)
    assert_that(check(name, document)).is_empty()

    widen(document, document["jobs"][job], index)

    assert_that(check(name, document)).contains(expected)


RESPELLED = [
    f"{MINT}/",
    "actions//create-github-app-token",
    "actions\\create-github-app-token",
    "/actions/create-github-app-token",
    f"{MINT}/.",
    "Actions/Create-GitHub-App-Token",
]


@pytest.mark.parametrize("name", RESPELLED)
def test_respelled_mint_is_still_a_mint(check: Check, name: str) -> None:
    """The runner resolves these to the minting action, so the job is held."""
    document = read(GOVERNOR)
    job, index = mint_of(GOVERNOR)
    steps = document["jobs"][job]["steps"]
    steps[index]["uses"] = f"{name}@{pinned(MINT).partition('@')[2]}"
    steps.insert(index, {"name": "Early", "run": "./anything.sh"})

    found = check(GOVERNOR, document)

    assert_that(found).contains("step `Early` runs up to an App token mint")
    assert_that(found).contains("is not spelled as listed in")


GOVERNOR = "runner-governor.yml"
AUTO_MERGE = "release-auto-merge.yml"
REUSABLE = "reusable-ai-review.yml"
AUTO_TAG = "reusable-release-auto-tag.yml"
VERSION_PR = "reusable-release-version-pr.yml"
SCAN = "duplication-scan.yml"
ACTIONS = ".lgtm-ci-tooling/scripts/ci/actions"
OWN = "bash scripts/ci/runners/install-blacksmith.sh"
REVIEW = f"{ACTIONS}/run-ai-review.sh"
INSTALL = {
    "STEP": "install",
    "LINTRO_VERSION": "",
    "PYTHON_VERSION": "",
    "VENV_DIR": "",
}
NOT_KNOWN = "its `run:` is not exactly a block, script or call listed in"
KEYS = "its `env:` keys are not exactly"
# Variables that no exact list holds: each could run code or redirect a step.
NEVER = [
    "ACTIONS_ALLOW_UNSECURE_COMMANDS",
    "BASH_ENV",
    "GIT_CONFIG_COUNT",
    "GIT_CONFIG_GLOBAL",
    "INPUT_PERMISSION-CONTENTS",
    "LINTRO_BIN",
    "NODE_OPTIONS",
    "NPM_CONFIG_REGISTRY",
    "OPENSSL_CONF",
    "PYTHONPATH",
]


def used(action: str, **inputs: str) -> Workflow:
    """Return a step that uses an action at the pin the workflows use."""
    texts = (path.read_text(encoding="utf-8") for path in workflow_files(WORKFLOWS))
    lines = (line.strip() for text in texts for line in text.splitlines())
    uses = next(line for line in lines if line.startswith(f"uses: {action}@"))
    names = {name.replace("_", "-"): value for name, value in inputs.items()}
    return {"uses": uses.split()[1], "with": names}


def governor_mint(**inputs: str) -> Workflow:
    """Return a mint under the governor's step id, with its listed scope."""
    return {"id": "token", **used(MINT, owner="lgtm-hq", **inputs)}


@pytest.mark.parametrize(
    ("name", "step", "expected"),
    [
        (GOVERNOR, {"run": OWN}, ""),
        (REUSABLE, {"run": REVIEW, "env": INSTALL}, ""),
        (REUSABLE, used("actions/setup-node", node_version="26"), ""),
        # The caller's file, not the tooling's.
        (REUSABLE, {"run": OWN}, "no earlier step always checks out"),
        (
            GOVERNOR,
            {"run": f"bash {ACTIONS}/warn-tooling-ref-override.sh"},
            "no earlier",
        ),
        # Scripts that run other code, and calls that are not the listed one.
        (GOVERNOR, {"run": "bash scripts/ci/actions/run-command.sh"}, NOT_KNOWN),
        (REUSABLE, {"run": f"{ACTIONS}/run-caller-script.sh"}, NOT_KNOWN),
        (REUSABLE, {"run": f"bash {ACTIONS}/deploy-pages.sh"}, NOT_KNOWN),
        (REUSABLE, {"run": REVIEW}, NOT_KNOWN),
        (REUSABLE, {"run": REVIEW, "env": {"STEP": "run"}}, NOT_KNOWN),
        (GOVERNOR, {"run": f"{OWN} && ./more.sh"}, NOT_KNOWN),
        (GOVERNOR, {"run": f"{OWN} --flag"}, NOT_KNOWN),
        (GOVERNOR, {"run": "# lgtm-ci-inline:begin evil\n"}, NOT_KNOWN),
        *((GOVERNOR, {"run": OWN, "env": {key: "x"}}, KEYS) for key in NEVER),
        *((REUSABLE, {"run": REVIEW, "env": {**INSTALL, k: "x"}}, KEYS) for k in NEVER),
        (GOVERNOR, {"run": OWN, "env": "${{ x }}"}, KEYS),
        (GOVERNOR, {"run": OWN, "shell": "python"}, "`shell:` is not `bash`"),
        (GOVERNOR, {"run": OWN, "working-directory": "x"}, "`working-directory`"),
        # Actions: listed, spelled exactly, pinned, with reviewed inputs.
        (GOVERNOR, {"uses": "./.github/actions/x"}, "not spelled as listed in"),
        (GOVERNOR, {"uses": f"./.lgtm-ci-tooling/{COMPOSITE}"}, "no earlier step"),
        (REUSABLE, {"uses": "actions/setup-node@main"}, "must be pinned at the full"),
        (REUSABLE, {"uses": "actions/setup-node@v6"}, "must be pinned at the full"),
        (GOVERNOR, {"uses": f"{MINT}@main"}, "must be pinned at the full commit"),
        (REUSABLE, used("actions/setup-node", registry_url="x"), "`registry-url`"),
        (REUSABLE, used("astral-sh/setup-uv", python_version="3"), "`python-version`"),
        (REUSABLE, used("actions/download-artifact"), "it does not set `path:"),
        (REUSABLE, used("actions/download-artifact", path="scripts"), "`path` is not"),
        (
            REUSABLE,
            used("actions/download-artifact", path=".lgtm-ci-tooling"),
            "`path` is not",
        ),
        (GOVERNOR, used("actions/checkout", repository="o/r"), "`repository`"),
        (GOVERNOR, used("actions/checkout", ref="main"), "`ref`"),
        (REUSABLE, used("actions/checkout", ref="main"), "`ref` is not exactly"),
        (GOVERNOR, governor_mint(github_api_url="x"), "`github-api-url`"),
        (GOVERNOR, governor_mint(permission_pull_requests="read"), ""),
        *(
            (
                GOVERNOR,
                {**governor_mint(), "with": {"owner": "lgtm-hq", key: "write"}},
                f"the input `{key}`",
            )
            for key in (
                "permission-${{ inputs.x }}",
                "permission-Contents",
                "permission-contents x",
                "permission-",
            )
        ),
        (
            GOVERNOR,
            {**used(MINT), "with": "${{ x }}"},
            "`with:` is not a plain mapping",
        ),
    ],
)
def test_step_before_a_mint(
    check: Check,
    name: str,
    step: Workflow,
    expected: str,
) -> None:
    """Only an exactly reviewed step runs before a mint."""
    document = read(name)
    job, index = mint_of(name)
    document["jobs"][job]["steps"].insert(index, {"name": "Early", **step})

    found = check(name, document)

    if expected:
        assert_that(found).contains("[app-mint] step `Early`", expected)
    else:
        assert_that(found).is_empty()


@pytest.mark.parametrize("name", [GOVERNOR, AUTO_MERGE, REUSABLE])
def test_composite_with_a_ref_is_refused(check: Check, name: str) -> None:
    """A commit after the local action does not make it a pinned remote one."""
    document = read(name)
    job, index = mint_of(name)
    uses = f"./.lgtm-ci-tooling/{COMPOSITE}@{'a' * 40}"
    document["jobs"][job]["steps"].insert(index, {"name": "Early", "uses": uses})

    assert_that(check(name, document)).contains(
        "[app-mint] step `Early`",
        f"it uses `{uses}`, which is not spelled as listed in",
    )


def test_unreviewed_generated_blocks_are_refused(
    check: Check,
    validator: ModuleType,
) -> None:
    """A generated block passes only when it is on a reviewed list."""
    ambient = validator.app.ambient
    listed = {*ambient.PRE_MINT_BLOCKS, *validator.app_mints.MORE_BLOCKS}
    others = sorted(set(ambient.sync_inline_blocks.BLOCKS) - listed)
    assert_that(others).contains("verify-extract-hook-tooling")

    for block in others:
        document = read(GOVERNOR)
        job, index = mint_of(GOVERNOR)
        step = {"name": block, "run": ambient.block_text(block)}
        document["jobs"][job]["steps"].insert(index, step)
        assert_that(check(GOVERNOR, document)).contains(f"step `{block}`", NOT_KNOWN)


def drop(steps: list[Workflow], at: int) -> None:
    """Remove the checkout."""
    del steps[at]


def skip(steps: list[Workflow], at: int) -> None:
    """Make the checkout conditional."""
    steps[at]["if"] = "inputs.x"


def replace(steps: list[Workflow], at: int) -> None:
    """Check the caller out over it."""
    steps.insert(at + 1, used("actions/checkout"))


@pytest.mark.parametrize(
    ("name", "checkout", "change"),
    [
        (GOVERNOR, "Checkout governor", drop),
        (GOVERNOR, "Checkout governor", skip),
        (AUTO_TAG, "Checkout lgtm-ci bootstrap tooling", drop),
        (AUTO_TAG, "Checkout lgtm-ci bootstrap tooling", skip),
        (AUTO_TAG, "Checkout lgtm-ci bootstrap tooling", replace),
    ],
)
def test_script_needs_its_checkout(
    check: Check,
    name: str,
    checkout: str,
    change: Callable[[list[Workflow], int], None],
) -> None:
    """A listed script is refused without the checkout it is read from."""
    document = read(name)
    steps = document["jobs"][mint_of(name)[0]]["steps"]
    change(steps, [step.get("name") for step in steps].index(checkout))

    assert_that(check(name, document)).contains("no earlier step always checks out")


def test_tooling_checkout_at_another_ref_is_refused(check: Check) -> None:
    """The tooling the scripts come from is at the ref every reusable uses."""
    document = read(REUSABLE)
    steps = document["jobs"][mint_of(REUSABLE)[0]]["steps"]
    checkout = next(s for s in steps if s.get("name") == "Checkout lgtm-ci tooling")
    checkout["with"]["ref"] = "${{ github.head_ref }}"

    assert_that(check(REUSABLE, document)).contains("its `ref` is not one of")


@pytest.mark.parametrize(
    ("name", "value", "expected"),
    [
        ("tooling-ref", "${{ github.head_ref }}", "`tooling-ref` is not exactly"),
        ("tooling-repository", "o/r", "`tooling-repository` is not exactly"),
        ("tooling-ref-allow-divergence", "true", "-divergence` is not exactly"),
        ("sparse-checkout-extra", "x", "`sparse-checkout-extra` is not exactly"),
        ("unknown", "x", "it sets the input `unknown`"),
        ("tooling-ref", None, "it does not set `tooling-ref:`"),
        ("tooling-ref-override", None, "it does not set `tooling-ref-override:`"),
        ("tooling-ref-allow-divergence", None, "it does not set `tooling-ref-allow"),
        ("workflow-sha", None, "it does not set `workflow-sha:`"),
    ],
)
@pytest.mark.parametrize("workflow", [REUSABLE, "reusable-trivyignore-check.yml"])
def test_composite_with_other_inputs_is_refused(
    check: Check,
    workflow: str,
    name: str,
    value: str | None,
    expected: str,
) -> None:
    """``checkout-and-harden`` takes exactly the inputs every reusable gives it."""
    document = read(workflow)
    steps = document["jobs"][mint_of(workflow)[0]]["steps"]
    inputs = next(s for s in steps if s.get("uses", "").endswith(COMPOSITE))["with"]
    inputs.pop(name, None)
    if value is not None:
        inputs[name] = value

    found = check(workflow, document)

    assert_that(found).contains("[app-mint] step `", expected)


def test_script_is_read_from_the_validated_repository(
    check: Check,
    repository: Path,
) -> None:
    """A bare script is the validated repository's file, not the tooling's."""
    script = repository / "scripts/ci/runners/install-blacksmith.sh"
    (repository / "scripts").unlink()
    assert_that(check(GOVERNOR, read(GOVERNOR))).contains("is not in the checkout")

    script.parent.mkdir(parents=True)
    script.write_text('echo "A=b" >>"$GITHUB_ENV"\n', encoding="utf-8")

    assert_that(check(GOVERNOR, read(GOVERNOR))).contains(
        "`scripts/ci/runners/install-blacksmith.sh` can write GITHUB_ENV",
    )


@pytest.mark.parametrize(
    "file",
    [
        f"{COMPOSITE}/action.yml",
        f"{COMPOSITE}/require-tooling-ref.sh",
        "scripts/ci/actions/pin-apt-mirrors.sh",
    ],
)
def test_composite_that_exports_is_refused(
    check: Check,
    validator: ModuleType,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    file: str,
) -> None:
    """The composite, its helpers and the scripts it calls are read too."""
    tooling = tmp_path / "tooling"
    shutil.copytree(ROOT / COMPOSITE, tooling / COMPOSITE)
    shutil.copytree(ROOT / "scripts" / "ci", tooling / "scripts" / "ci")
    monkeypatch.setattr(validator.app.ambient, "SOURCE_ROOT", tooling)
    assert_that(check(REUSABLE, read(REUSABLE))).is_empty()

    with (tooling / file).open("a", encoding="utf-8") as handle:
        handle.write("# GITHUB_ENV\n")

    assert_that(check(REUSABLE, read(REUSABLE))).contains(
        "step `Checkout and harden`",
        f"`{file}` can write GITHUB_ENV",
    )


def test_steps_between_two_mints_are_held(check: Check) -> None:
    """Every mint of a job is found, and the steps up to the last are held."""
    document = read(GOVERNOR)
    job, index = mint_of(GOVERNOR)
    steps = document["jobs"][job]["steps"]
    steps.insert(index + 1, dict(steps[index]))
    assert_that(check(GOVERNOR, document)).is_empty()

    steps.insert(index + 1, {"name": "Early", "run": "./anything.sh"})

    assert_that(check(GOVERNOR, document)).contains("step `Early`", NOT_KNOWN)


def test_job_that_does_not_mint_keeps_its_defaults(check: Check) -> None:
    """``defaults.run`` of a sibling job never reaches the mint."""
    document = read(SCAN)
    minting = {job for file, job, _ in MINTS if file == SCAN}
    others = [job for job in document["jobs"] if job not in minting]
    assert_that(others).is_not_empty()
    for job in others:
        document["jobs"][job]["defaults"] = {"run": {"shell": "bash"}}

    assert_that(check(SCAN, document)).is_empty()


def test_every_listed_call_is_used(validator: ModuleType) -> None:
    """No reviewed entry outlives the step it was reviewed for."""
    steps = [
        step
        for name, job, index in MINTS
        for step in read(name)["jobs"][job]["steps"][: index + 1]
    ]
    runs = {(s.get("run"), (s.get("env") or {}).get("STEP", "")) for s in steps}
    actions = {str(step.get("uses", "")).partition("@")[0] for step in steps}
    mints = validator.app_mints

    assert_that(set(mints.PRE_MINT_CALLS) - runs).is_empty()
    assert_that(set(mints.MORE_SCRIPTS) - {run for run, _ in runs}).is_empty()
    assert_that(set(mints.ACTIONS) - actions).is_empty()
    scripts = {mints.SCRIPT.findall(run)[0] for run, _ in mints.PRE_MINT_CALLS}
    assert_that(scripts).is_length(9)


def validated(validator: ModuleType, repository: Path) -> list[str]:
    """Return the violations the entry point reports for a scratch repository."""
    findings, _ = validator.validate(
        workflows_dir=repository / ".github" / "workflows",
        actions_dir=ROOT / ".github" / "actions",
    )
    return [finding.render() for finding in findings]


def test_validator_covers_a_workflow_that_cannot_be_called(
    check: Check,
    validator: ModuleType,
    repository: Path,
) -> None:
    """The entry point applies the rule to a workflow without ``workflow_call``."""
    document = read(GOVERNOR)
    document["env"].update(WIDENED)
    check(GOVERNOR, document)

    found = validated(validator, repository)

    assert_that(found).is_length(1)
    assert_that(found[0]).contains(GOVERNOR, "may not set `INPUT_PERMISSION-")


@pytest.mark.parametrize(
    ("old", "new", "problem"),
    [
        ("\njobs:\n", "\nenv:\n  A: b\njobs:\n", "key `env` is repeated"),
        ("\njobs:\n", "\njobs: {}\njobs:\n", "key `jobs` is repeated"),
        (f"uses: {MINT}@", f"uses: x/y@v1\n        uses: {MINT}@", "key `uses` is"),
        ("\njobs:\n", "\nx: &x {}\njobs:\n  <<: *x\n", "merge keys (`<<`)"),
    ],
)
def test_ambiguous_yaml_is_refused_in_any_workflow(
    validator: ModuleType,
    repository: Path,
    old: str,
    new: str,
    problem: str,
) -> None:
    """A repeated or merge key cannot hide what the runner reads."""
    text = (WORKFLOWS / GOVERNOR).read_text(encoding="utf-8")
    assert_that(text).contains(old)
    path = repository / ".github" / "workflows" / GOVERNOR
    path.write_text(text.replace(old, new, 1), encoding="utf-8")

    assert_that("\n".join(validated(validator, repository))).contains("[yaml]", problem)


@pytest.mark.parametrize("change", [set_github_env, set_container, set_tag])
def test_one_problem_is_reported_once(
    check: Check,
    validator: ModuleType,
    repository: Path,
    change: Callable[[Workflow, Workflow, int], None],
) -> None:
    """A job with both kinds of mint gets one finding, not one per rule."""
    document = read(VERSION_PR)
    check(VERSION_PR, document)
    before = validated(validator, repository)
    change(document, document["jobs"]["version-pr"], VERSION_PR_MINT)
    check(VERSION_PR, document)

    added = [line for line in validated(validator, repository) if line not in before]

    assert_that([line for line in added if "[app" in line]).is_length(1)


VERSION_PR_MINT = next(
    index for file, job, index in MINTS if (file, job) == (VERSION_PR, "version-pr")
)


SCOPE_INPUTS = ("owner", "repositories")
# What a mint may not give for either input, besides leaving a listed one out.
OTHER_VALUES = [
    "",
    "*",
    "other",
    "lgtm-hq,other",
    "lgtm-ci-consumer-fixture\nother",
    "${{ inputs.scope }}",
    "${{github.repository_owner}}",
    "${{ github.repository_owner }} ",
    "${{ github.event.repository.name }},other",
    ["lgtm-hq"],
    {"name": "lgtm-hq"},
    None,
]


@pytest.mark.parametrize("place", MINTS, ids=str)
@pytest.mark.parametrize("name", SCOPE_INPUTS)
def test_other_repository_scope_is_refused(
    check: Check,
    place: tuple[str, str, int],
    name: str,
) -> None:
    """Every mint is refused once ``owner`` or ``repositories`` changes (#2049)."""
    file, job, index = place
    document = read(file)
    inputs = document["jobs"][job]["steps"][index]["with"]
    listed = name in inputs

    for value in OTHER_VALUES:
        inputs[name] = value
        expected = (
            f"its input `{name}` is not" if listed else f"sets the input `{name}`"
        )
        assert_that(check(file, document)).described_as(repr(value)).contains(expected)

    del inputs[name]
    if listed:
        assert_that(check(file, document)).contains(f"it does not set `{name}:`")
    else:
        assert_that(check(file, document)).is_empty()


@pytest.mark.parametrize("name", ["Owner", "REPOSITORIES", "owner ", " repositories"])
@pytest.mark.parametrize("workflow", ["reusable-ai-review.yml", GOVERNOR])
def test_respelled_scope_input_is_refused(
    check: Check,
    workflow: str,
    name: str,
) -> None:
    """The runner ignores the case of an input name, so no other spelling passes."""
    document = read(workflow)
    job, index = mint_of(workflow)
    document["jobs"][job]["steps"][index]["with"][name] = "lgtm-hq"

    assert_that(check(workflow, document)).contains(f"it sets the input `{name}`")


@pytest.mark.parametrize("place", MINTS, ids=str)
def test_unlisted_mint_is_refused(check: Check, place: tuple[str, str, int]) -> None:
    """A scope is listed for one file, job and step id, and for no other."""
    file, job, index = place
    unlisted = "are not listed in MINT_SCOPES in"

    assert_that(check(f"copy-{file}", read(file))).contains(unlisted)

    document = read(file)
    document["jobs"]["other"] = document["jobs"].pop(job)
    assert_that(check(file, document)).contains(unlisted)

    for step_id in ("other", "tooling-app-target", None):
        document = read(file)
        step = document["jobs"][job]["steps"][index]
        step.pop("id")
        if step_id is not None:
            step["id"] = step_id
        assert_that(check(file, document)).contains(unlisted)


def test_tooling_scope_needs_a_generated_mint(check: Check) -> None:
    """The tooling mint's scope is not open to a workflow that cannot be called."""
    document = read(GOVERNOR)
    job, index = mint_of(GOVERNOR)
    document["jobs"][job]["steps"][index]["id"] = "tooling-app-token"

    assert_that(check(GOVERNOR, document)).contains("are not listed in MINT_SCOPES in")


@pytest.mark.parametrize("name", SCOPE_INPUTS)
def test_tooling_mint_before_another_mint_keeps_its_scope(
    check: Check,
    name: str,
) -> None:
    """A generated tooling mint before an App mint is held to its own scope."""
    document = read(REUSABLE)
    steps = document["jobs"][mint_of(REUSABLE)[0]]["steps"]
    tooling = next(step for step in steps if step.get("id") == "tooling-app-token")
    tooling["with"][name] = "other"

    assert_that(check(REUSABLE, document)).contains(
        f"its input `{name}` is not exactly"
    )


def test_scopes_match_the_shipped_mints(validator: ModuleType) -> None:
    """Each shipped mint has one entry, and no entry outlives its mint."""
    shipped = {}
    for file, job, index in MINTS:
        step = read(file)["jobs"][job]["steps"][index]
        scope = {key: step["with"][key] for key in SCOPE_INPUTS if key in step["with"]}
        shipped[(file, job, step["id"])] = scope

    assert_that(shipped).is_length(len(MINTS))
    assert_that(validator.app_mints.MINT_SCOPES).is_equal_to(shipped)


@pytest.mark.parametrize(
    "text",
    [
        "x\n::error::forged",
        "x\r::error::forged",
        "x\r\n::stop-commands::t",
        "##[error]forged",
        "x ###[command]forged",
    ],
)
@pytest.mark.parametrize("field", ["name", "uses", "input", "job", "env", "file"])
def test_printed_diagnostics_hold_no_runner_command(  # pylint: disable=too-many-arguments
    validator: ModuleType,
    repository: Path,
    capsys: pytest.CaptureFixture[str],
    *,
    text: str,
    field: str,
) -> None:
    """Text a workflow chooses cannot start a line or a command in the log (#2049)."""
    document = read(GOVERNOR)
    job, index = mint_of(GOVERNOR)
    file = f"{text}.yml" if field == "file" else GOVERNOR
    step: Workflow = {"uses": "x/y@v1"}
    if field == "input":
        step = {**governor_mint(), "with": {"owner": "lgtm-hq", text: "x"}}
    elif field == "job":
        document["jobs"][text] = document["jobs"].pop(job)
        document["jobs"][text]["defaults"] = {"run": {"shell": "bash"}}
        job = text
    elif field == "env":
        document["env"][text] = "x"
    elif field != "file":
        step[field] = text
    document["jobs"][job]["steps"].insert(index, step)
    workflows = repository / ".github" / "workflows"
    (workflows / file).write_text(yaml.safe_dump(document), encoding="utf-8")
    actions = ROOT / ".github" / "actions"

    status = validator.main(
        ["--workflows-dir", str(workflows), "--actions-dir", str(actions)],
    )

    assert_that(status).is_equal_to(1)
    printed = capsys.readouterr().err
    assert_that(printed).contains("#%23[" if "##[" in text else "%0")
    assert_that(printed).does_not_contain("##[")
    assert_that(printed).does_not_contain("\r")
    for line in printed.rstrip("\n").split("\n")[1:]:
        assert_that(line).starts_with("  - ")

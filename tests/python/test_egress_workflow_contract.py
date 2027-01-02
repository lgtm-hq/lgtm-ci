# SPDX-License-Identifier: MIT
"""Contract for how workflows select from their embedded preset map (#913, #1623).

step-security/harden-runner installs its agent in the action pre hook, so a
reusable workflow's allowlist must be a literal at job start. Each reusable
therefore carries the rendered map in ``env.LGTM_CI_EGRESS_PRESETS`` and
selects from it by expression. These tests pin that the map is a job-start
literal, that every harden-runner step selects from it with the canonical
replace/append expression and an unknown-preset guard, that the results
storage and the approved hook hosts appear exactly where they are read, and
that every preset passed to a reusable is one it accepts.
"""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

import pytest
from assertpy import assert_that
from egress_preset_support import (
    BEGIN_MARK,
    HOOK_APPROVED_KEY,
    MAP_KEY,
    PRESETS_YML,
    ROOT,
    STORAGE_KEY,
    STORAGE_PRESETS_KEY,
    WORKFLOWS,
    egress_presets,
    embedded_block,
    harden_allowed_endpoints_blocks,
    input_default,
    marked_workflows,
    squeezed,
    sync,
    workflow_values,
)

PRESETS = egress_presets.load(PRESETS_YML)
REUSABLES = sorted(WORKFLOWS.glob("reusable-*.yml"))
MARKED = marked_workflows()
SCORECARDS = "reusable-scorecards.yml"
SCORECARD_NEEDS_AE = (
    "allowed-endpoints: ${{ needs.egress-preset.outputs.allowed-endpoints }}"
)
DOCKER_BLOB = "docker-images-prod.s3.dualstack.us-east-1.amazonaws.com:443"
SELECT = "fromJSON(env.LGTM_CI_EGRESS_PRESETS)"
SELECTOR_OPEN = re.compile(r"fromJSON\(env\.LGTM_CI_EGRESS_PRESETS\)\[")
STORAGE_HOST = re.compile(r"productionresultssa[0-9]+\.blob\.core\.windows\.net:443")
HARDEN_USES = "uses: step-security/harden-runner@"
VALIDATOR = ROOT / "scripts" / "ci" / "actions" / "validate-harden-runner-action-ref.sh"
PASSED_USES = re.compile(
    r"    uses: (\./|lgtm-hq/lgtm-ci/)\.github/workflows/reusable-"
)
PASSED_KEY = re.compile(r"      ([a-z-]*preset): ")


def ids(path: Path) -> str:
    """Return a workflow's file name as its test id."""
    return path.name


def text_of(path: Path) -> str:
    """Return one workflow's text."""
    return path.read_text(encoding="utf-8")


def joined_blocks(path: Path) -> str:
    """Return every harden-runner allowed-endpoints block, squeezed to one line."""
    text: str = squeezed("\n".join(harden_allowed_endpoints_blocks(path)))
    return text


def violations(blocks: list[str]) -> str:
    """Return what the CI validator's expression analyser says about the blocks."""
    script = (
        "source <(sed -n '/^_allowed_endpoints_violations()/,/^}/p' \"$0\"); "
        "while IFS= read -r -d '' b; do _allowed_endpoints_violations <<<\"$b\"; done"
    )
    completed = subprocess.run(
        ["bash", "-c", script, str(VALIDATOR)],
        input="".join(f"{block}\0" for block in blocks),
        capture_output=True,
        text=True,
        check=True,
    )
    return completed.stdout


@pytest.mark.parametrize("path", MARKED, ids=ids)
def test_docker_hub_presets_allow_only_the_exact_aws_blob(path: Path) -> None:
    """Embedded Docker Hub presets allow only the observed AWS blob endpoint (#1269)."""
    values = workflow_values(path)
    mapping = json.loads(values[MAP_KEY])
    expected = [
        f"{key} {DOCKER_BLOB}"
        for key in mapping
        if key in ("docker", "quality", "rust-release")
    ]
    found = [
        f"{key} {host}"
        for key, value in mapping.items()
        for host in value.split(" ")
        if "amazonaws.com" in host
    ]
    assert_that(found).is_equal_to(expected)
    assert_that(values.get(STORAGE_KEY, "")).does_not_contain("amazonaws.com")


def test_some_workflow_embeds_a_docker_hub_preset() -> None:
    """The AWS blob check above is not vacuous."""
    carriers = [p for p in MARKED if DOCKER_BLOB in workflow_values(p)[MAP_KEY]]
    assert_that(carriers).is_not_empty()


@pytest.mark.parametrize("path", MARKED, ids=ids)
def test_results_storage_once_and_only_where_a_preset_uses_it(path: Path) -> None:
    """Storage hosts appear once, only where a selected preset uses them (#1623)."""
    text = text_of(path)
    hosts = len(STORAGE_HOST.findall(text))
    storage = sum(f"{STORAGE_KEY}: >-" in line for line in text.splitlines())
    uses = 0
    if SELECTOR_OPEN.search(text):
        keys = json.loads(workflow_values(path)[MAP_KEY])
        uses = sum(key in PRESETS.storage_presets for key in keys)
    if uses:
        assert_that(storage).is_equal_to(1)
        assert_that(hosts).is_equal_to(len(PRESETS.storage_hosts))
    else:
        assert_that((storage, hosts)).is_equal_to((0, 0))
        reads = re.compile(
            rf"env.{STORAGE_PRESETS_KEY}|env.{STORAGE_KEY}\b",
        )
        assert_that(reads.search(text)).is_none()


@pytest.mark.parametrize(
    "path", [p for p in MARKED if f"{STORAGE_KEY}: >-" in text_of(p)], ids=ids
)
def test_every_selector_appends_the_storage_for_listed_presets(path: Path) -> None:
    """With storage keys, every selector that can pick a storage preset adds them."""
    blocks = joined_blocks(path)
    selectors = re.findall(r"fromJSON\(env\.LGTM_CI_EGRESS_PRESETS\)\[[^]]+\],", blocks)
    storage = "|".join(PRESETS.storage_presets)
    n_select = sum(not re.search(r"\['[a-z-]+'\],$", sel) for sel in selectors)
    n_select += len(
        re.findall(
            rf"fromJSON\(env\.LGTM_CI_EGRESS_PRESETS\)\['({storage})'\],", blocks
        )
    )
    compose = (
        r"fromJSON\(env\.LGTM_CI_EGRESS_PRESETS\)\[([^]]+)\], "
        rf"contains\(fromJSON\(env\.{STORAGE_PRESETS_KEY}\), [^)]+\) "
        rf"&& env\.{STORAGE_KEY} \|\| '',"
    )
    n_compose = len(re.findall(compose, blocks))
    assert_that(n_select).is_greater_than(0)
    assert_that(n_compose).is_equal_to(n_select)


def passed_presets(paths: list[Path]) -> list[tuple[str, str, str, str]]:
    """Return every preset a file passes to a lgtm-ci reusable.

    Each entry is ``(file, callee, key, value)``: literal values and forwarded
    inputs, any ``*preset`` key, local and pinned calls.
    """
    found = []
    for path in paths:
        callee = ""
        for line in text_of(path).splitlines():
            if re.fullmatch(r"  [A-Za-z0-9_-]+:", line):
                callee = ""
            if PASSED_USES.match(line):
                callee = line.split()[1].split("@")[0].rsplit("/", 1)[-1]
                continue
            if line.startswith("    uses: "):
                callee = ""
                continue
            match = PASSED_KEY.match(line) if callee else None
            if match:
                value = re.sub(r" +#.*$", "", line[match.end() :].lstrip(" "))
                value = re.sub(r"^[\"']|[\"']$", "", value)
                found.append((path.name, callee, match.group(1), value))
    return found


def test_every_passed_preset_is_one_the_callee_accepts() -> None:
    """Literals are in the callee's set; a forwarder accepts no more (#1623)."""
    examples = sorted((ROOT / "examples").glob("*.yml"))
    checked = 0
    for file, callee, key, value in passed_presets(
        [*sorted(WORKFLOWS.glob("*.yml")), *examples]
    ):
        if key == "publish-egress-preset":  # inert (#770)
            continue
        callee_set = sync.declared_presets(WORKFLOWS / callee).split(",")
        checked += 1
        forwarded = re.fullmatch(r"\$\{\{ inputs\.([a-z-]+) \}\}", value)
        where = f"{file} passes {key}: {value} to {callee}"
        if forwarded:
            assert_that((WORKFLOWS / file).is_file()).described_as(where).is_true()
            wrapper_set = sync.declared_presets(WORKFLOWS / file).split(",")
            assert_that(callee_set).described_as(where).contains(*wrapper_set)
        else:
            assert_that(value).described_as(where).does_not_contain("${{")
            assert_that(callee_set).described_as(where).contains(value)
    assert_that(checked).is_greater_than_or_equal_to(10)


def test_preset_scan_catches_a_rejected_literal_and_a_forward(tmp_path: Path) -> None:
    """The scan reports a literal and a forwarded input for the check above (#1623)."""
    caller = tmp_path / "caller.yml"
    caller.write_text(
        "jobs:\n  a:\n"
        "    uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-test-rust-build.yml"
        "@0123456789abcdef0123456789abcdef01234567 # vX\n"
        "    with:\n      egress-preset: build-artifact # comment\n"
        "  b:\n    uses: ./.github/workflows/reusable-rust-build.yml\n"
        '    with:\n      egress-preset: "${{ inputs.egress-preset }}"\n',
        encoding="utf-8",
    )
    assert_that(passed_presets([caller])).is_equal_to(
        [
            (
                "caller.yml",
                "reusable-test-rust-build.yml",
                "egress-preset",
                "build-artifact",
            ),
            (
                "caller.yml",
                "reusable-rust-build.yml",
                "egress-preset",
                "${{ inputs.egress-preset }}",
            ),
        ],
    )
    rust_build = WORKFLOWS / "reusable-test-rust-build.yml"
    assert_that(sync.declared_presets(rust_build)).is_equal_to("quality")


@pytest.mark.parametrize("path", REUSABLES, ids=ids)
def test_preset_map_is_a_job_start_env_literal(path: Path) -> None:
    """The map follows a workflow-level env (job-level only in scorecards, #1173)."""
    env_line = "    env:" if path.name == SCORECARDS else "env:"
    lines = text_of(path).splitlines()
    mark = next(i for i, line in enumerate(lines) if BEGIN_MARK in line)
    envs = [i for i, line in enumerate(lines[:mark]) if line == env_line]
    assert_that(envs).is_not_empty()
    assert_that(mark - envs[-1]).is_less_than(12)
    assert_that(embedded_block(path)).does_not_contain("${{")


@pytest.mark.parametrize("path", REUSABLES, ids=ids)
def test_every_harden_runner_step_selects_from_the_map(path: Path) -> None:
    """Each harden-runner step's allowed-endpoints selects from the env map."""
    steps = sum(HARDEN_USES in line for line in text_of(path).splitlines())
    rows = "\n".join(harden_allowed_endpoints_blocks(path)).splitlines()
    selects = sum(SELECT in row for row in rows)
    if path.name == SCORECARDS:
        selects += sum(row == f"          {SCORECARD_NEEDS_AE}" for row in rows)
    assert_that(selects).is_equal_to(steps)


@pytest.mark.parametrize("path", REUSABLES, ids=ids)
def test_allowed_endpoints_read_only_inputs_and_env(path: Path) -> None:
    """No allowed-endpoints reads another context or lists a literal host."""
    blocks = [
        block
        for block in harden_allowed_endpoints_blocks(path)
        if not (path.name == SCORECARDS and block.strip() == SCORECARD_NEEDS_AE)
    ]
    assert_that(violations(blocks)).is_empty()


def test_expression_analyser_rejects_literal_hosts_and_other_contexts() -> None:
    """The analyser flags a literal host next to an expression and a github context."""
    literal = f"          allowed-endpoints: ${{{{ {SELECT}['a'] }}}} evil.example:443"
    assert_that(violations([literal])).contains("literal host:port (evil.example:443)")
    context = (
        "          allowed-endpoints: >\n"
        f"            ${{{{ format('{{0}} {{1}}', {SELECT}['a'], github.head_ref) }}}}"
    )
    assert_that(violations([context])).contains("found: github")


def test_every_selected_name_and_default_is_a_preset() -> None:
    """Every literal a selector names and every preset input default exists."""
    known = PRESETS.names()
    literal = re.compile(r"fromJSON\(env\.LGTM_CI_EGRESS_PRESETS\)\[[^]]*'([a-z-]+)'\]")
    for path in REUSABLES:
        for line in text_of(path).splitlines():
            for name in literal.findall(line):
                assert_that(known).described_as(path.name).contains(name)
        for key in ("egress-preset", "egress-build-preset", "egress-deploy-preset"):
            default = input_default(path, key)
            if default:
                assert_that(known).described_as(f"{path.name} {key}").contains(default)


@pytest.mark.parametrize("path", REUSABLES, ids=ids)
def test_selectors_fall_back_to_the_egress_preset_default(path: Path) -> None:
    """Each ``inputs.egress-preset || '<name>'`` literal equals the input default."""
    default = input_default(path, "egress-preset")
    if not default:
        return
    found = re.findall(r"\[inputs\.egress-preset \|\| '([a-z-]+)'\]", text_of(path))
    for literal in found:
        assert_that(literal).described_as(path.name).is_equal_to(default)


@pytest.mark.parametrize("path", REUSABLES, ids=ids)
def test_caller_selectable_blocks_use_the_canonical_expression(path: Path) -> None:
    """Replace mode with a list uses it alone; otherwise preset plus list (#913)."""
    default = input_default(path, "egress-preset")
    blocks = joined_blocks(path)
    selector = f"[inputs.egress-preset || '{default}']"
    if not default or selector not in blocks:
        return
    gate = (
        "${{ (inputs.allowed-endpoints-mode != 'append' && inputs.allowed-endpoints"
        " != '') && inputs.allowed-endpoints || "
    )
    choice = f"inputs.egress-preset || '{default}'"
    tail = f"{SELECT}[{choice}]"
    expected = f"{gate}format('{{0}} {{1}}', {tail}, inputs.allowed-endpoints) }}}}"
    if f"{STORAGE_KEY}: >-" in text_of(path):
        expected = (
            f"{gate}format('{{0}} {{1}} {{2}}', {tail}, contains(fromJSON("
            f"env.{STORAGE_PRESETS_KEY}), {choice}) && env.{STORAGE_KEY} || '',"
            " inputs.allowed-endpoints) }}"
        )
    assert_that(blocks.count(expected)).is_equal_to(blocks.count(selector))


def test_per_job_variants_keep_the_replace_append_gate() -> None:
    """deploy-site and the site-quality test job keep the same gate."""
    for name in ("reusable-deploy-site-with-reports", "reusable-site-quality"):
        blocks = joined_blocks(WORKFLOWS / f"{name}.yml")
        assert_that(blocks).contains(
            "(inputs.allowed-endpoints-mode != 'append' && (inputs.",
            f"|| format('{{0}} {{1}}', {SELECT}[inputs.",
        )
    deploy = text_of(WORKFLOWS / "reusable-deploy-site-with-reports.yml")
    pattern = (
        r"\[inputs\.egress-(build|deploy)-preset \|\| '(playwright|github-pages)'\]"
    )
    assert_that(re.findall(pattern, deploy)).is_length(3)
    assert_that(text_of(WORKFLOWS / "reusable-site-quality.yml")).contains(
        "[inputs.test-egress-preset || inputs.egress-preset || 'github-tooling']",
    )


def guard_problems(lines: list[str]) -> list[str]:
    """Return each caller-selectable harden step without a matching guard after it."""
    problems: list[str] = []
    in_harden, expect = False, False
    selector = want = joined = ""
    for line in lines:
        if HARDEN_USES in line:
            in_harden, selector = True, ""
            continue
        step = line.startswith("      - ")
        if in_harden:
            match = re.search(
                r"fromJSON\(env\.LGTM_CI_EGRESS_PRESETS\)\[inputs\.[^]]+\]", line
            )
            if match:
                selector = match.group(0)
            if line == "      - name: Verify harden-runner agent":
                continue
            if step:
                in_harden = False
                if selector:
                    if "- name: Fail on unknown egress-preset" not in line:
                        problems.append(f"missing guard after {selector}")
                        continue
                    want, expect = f"{selector} == null", True
                    continue
        if expect and not step:
            joined = re.sub(r"\s+", " ", f"{joined} {line}")
        if expect and want in joined:
            expect, want, joined = False, "", ""
        if expect and step:
            problems.append(f"guard selector differs from harden selector: {want}")
            expect, joined = False, ""
    return problems


@pytest.mark.parametrize("path", REUSABLES, ids=ids)
def test_every_caller_selectable_step_has_an_unknown_preset_guard(path: Path) -> None:
    """The next step fails by name on an unknown preset, with the same selector."""
    assert_that(guard_problems(text_of(path).splitlines())).is_empty()


@pytest.mark.parametrize("path", REUSABLES, ids=ids)
def test_unknown_preset_guard_is_skipped_in_replace_mode(path: Path) -> None:
    """A guard runs only when the preset is consulted; no audit escape (#1203)."""
    lines = text_of(path).splitlines()
    guards = sum(
        line.startswith("      - name: Fail on unknown egress-preset") for line in lines
    )
    gated = sum(
        line.startswith("          (inputs.allowed-endpoints-mode == 'append'")
        for line in lines
    )
    assert_that(gated).is_equal_to(guards)
    if guards:
        assert_that(text_of(path)).does_not_contain("inputs.egress-policy != 'audit'")


@pytest.mark.parametrize("path", REUSABLES, ids=ids)
def test_allowed_endpoints_inputs_default_to_empty(path: Path) -> None:
    """A non-empty default would replace the preset in replace mode."""
    names = ("allowed-endpoints", "allowed-endpoints-build", "allowed-endpoints-deploy")
    for name in (*names, "test-allowed-endpoints"):
        if f"\n      {name}:\n" in text_of(path):
            assert_that(input_default(path, name)).described_as(name).is_empty()


def test_the_removed_resolve_step_and_bundle_are_gone() -> None:
    """No workflow or action uses the retired resolve step or harden bundle."""
    retired = re.compile(r"resolve-egress-allowlist|\.github/actions/harden-runner")
    actions = sorted((ROOT / ".github" / "actions").glob("*/action.yml"))
    for path in [*sorted(WORKFLOWS.glob("*.yml")), *actions]:
        assert_that(retired.search(text_of(path))).described_as(str(path)).is_none()
    for name in ("resolve-egress-allowlist", "harden-runner"):
        assert_that((ROOT / ".github" / "actions" / name).exists()).is_false()


def test_only_the_version_pr_reusable_carries_the_hook_hosts() -> None:
    """The hook hosts are embedded where read and equal presets.yml (#1753)."""
    carriers = [
        p.name
        for p in WORKFLOWS.glob("*.yml")
        if f"{HOOK_APPROVED_KEY}: >-" in text_of(p)
    ]
    readers = [
        p.name
        for p in WORKFLOWS.glob("*.yml")
        if f"env.{HOOK_APPROVED_KEY}" in text_of(p)
    ]
    assert_that(carriers).is_equal_to(["reusable-release-version-pr.yml"])
    assert_that(readers).is_equal_to(carriers)
    embedded = workflow_values(WORKFLOWS / carriers[0])[HOOK_APPROVED_KEY]
    assert_that(embedded).is_equal_to(" ".join(PRESETS.hook_approved))


def test_no_hook_host_joins_a_default_version_pr_preset() -> None:
    """registry.npmjs.org stays out of release-version-pr and github-minimal (#1753)."""
    for name in ("github-minimal", "release-version-pr"):
        assert_that(PRESETS.hosts(name)).does_not_contain("registry.npmjs.org:443")

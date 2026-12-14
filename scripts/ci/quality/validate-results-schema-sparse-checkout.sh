#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Fail when a reusable job runs a script that (transitively) sources
#          lib/testing/results.sh without checking out schemas/ with the tooling,
#          or when a composite action that reaches it stages its own tooling
#          (itself, through a wrapper script or through a nested composite)
#          with a stage-action-tooling.sh that does not copy schemas/.
#
# results_v1_validate reads schemas/results.v1.json from the tooling
# checkout, so every job that reaches it must list `schemas/` in its tooling
# sparse-checkout (sparse-checkout-extra of checkout-and-harden). A composite
# action that runs scripts/ci/actions/stage-action-tooling.sh runs the staged
# copy instead, so that script must copy schemas/ beside scripts/ (#1834).
# That is checked by running the staging script on a scratch repository and
# looking for the schema where results.sh will resolve it.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [[ -z "${REPO_ROOT:-}" ]]; then
	REPO_ROOT="$(cd "${SCRIPT_DIR}/../../.." && pwd)"
fi
WORKFLOWS_DIR="${WORKFLOWS_DIR:-${REPO_ROOT}/.github/workflows}"
ACTIONS_DIR="${ACTIONS_DIR:-${REPO_ROOT}/.github/actions}"
SCRIPTS_CI_DIR="${SCRIPTS_CI_DIR:-${REPO_ROOT}/scripts/ci}"

for dir in "${WORKFLOWS_DIR}" "${ACTIONS_DIR}" "${SCRIPTS_CI_DIR}"; do
	if [[ ! -d "${dir}" ]]; then
		echo "ERROR: directory not found: ${dir}" >&2
		exit 1
	fi
done

python3 - "${WORKFLOWS_DIR}" "${ACTIONS_DIR}" "${SCRIPTS_CI_DIR}" <<'PY'
"""Validate jobs that reach lib/testing/results.sh also check out schemas/."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

workflows_dir = Path(sys.argv[1])
actions_dir = Path(sys.argv[2])
scripts_dir = Path(sys.argv[3])

RESULTS_LIB = "lib/testing/results.sh"

# --- Scripts that source results.sh, directly or through other libraries ----
all_scripts = {p.relative_to(scripts_dir).as_posix(): p for p in scripts_dir.rglob("*.sh")}

SOURCE_RE = re.compile(r'^\s*(?:source|\.)\s+"?([^"\s;]+\.sh)"?', re.M)


def sourced(rel: str) -> set[str]:
    """Resolve the scripts that `rel` sources (suffix match on the path tail)."""
    found: set[str] = set()
    for arg in SOURCE_RE.findall(all_scripts[rel].read_text()):
        tail = re.sub(r"^(?:.*\}|\$\w+)", "", arg)
        tail = re.sub(r"^(?:\.{0,2}/)+", "", tail.lstrip("/"))
        tail = re.sub(r"^(?:\.\./)+", "", tail)
        if not tail:
            continue
        matches = [c for c in all_scripts if c == tail or c.endswith("/" + tail)]
        if not matches:
            matches = [c for c in all_scripts if Path(c).name == Path(tail).name]
        found.update(matches)
    return found


# Reverse reachability to a fixpoint: a script needs the schema when it sources
# results.sh or any script already known to need it. No memo, so cycles cannot
# cache a false negative.
needs_schema_scripts = {RESULTS_LIB} if RESULTS_LIB in all_scripts else set()
deps = {rel: sourced(rel) for rel in all_scripts}
while True:
    grown = {rel for rel, srcs in deps.items() if srcs & needs_schema_scripts}
    if grown <= needs_schema_scripts:
        break
    needs_schema_scripts |= grown


def script_refs(text: str) -> set[str]:
    """Script paths (relative to scripts/ci) referenced in a run/action body."""
    refs: set[str] = set()
    for match in re.finditer(r"(?:scripts/ci|\$\{?SCRIPTS_DIR\}?/ci)/([\w./-]+\.sh)", text):
        refs.add(match.group(1))
    return refs


# --- Composite actions that run such scripts (following nested composites) --
action_text = {p.parent.name: p.read_text() for p in actions_dir.glob("*/action.yml")}
NESTED_RE = re.compile(r"uses:\s*\./(?:\.lgtm-ci-tooling/)?\.github/actions/([\w-]+)")


def action_needs_schema(name: str, seen: frozenset[str] = frozenset()) -> bool:
    text = action_text.get(name)
    if text is None or name in seen:
        return False
    if script_refs(text) & needs_schema_scripts:
        return True
    return any(action_needs_schema(n, seen | {name}) for n in NESTED_RE.findall(text))


needs_schema_actions = {name for name in action_text if action_needs_schema(name)}

violations: list[str] = []

# --- Composite actions that stage their own tooling (#1834) ------------------
# They run the copy stage-action-tooling.sh puts in .lgtm-ci-tooling, which
# holds schemas/ only when the staging script copies it there. The script is
# run, not read: on a scratch repository with a marked schemas/results.v1.json,
# the marked file must land where results.sh resolves it from the staged
# scripts (<SCRIPTS_DIR>/../schemas/results.v1.json), so a copy to another
# place, or one that never runs, does not count.
STAGE_SCRIPT = "actions/stage-action-tooling.sh"
SCHEMA_REL = Path("schemas") / "results.v1.json"


def staging_problem(stage: Path) -> str | None:
    """Run the staging script on a scratch repository; why the schema is not staged, or None."""
    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch) / "source"
        workspace = Path(scratch) / "workspace"
        action = root / ".github" / "actions" / "probe"
        for directory in (action, root / "scripts" / "ci", workspace):
            directory.mkdir(parents=True)
        (action / "action.yml").write_text("name: probe\n")
        marker = json.dumps({"staging-probe": Path(scratch).name})
        (root / SCHEMA_REL).parent.mkdir()
        (root / SCHEMA_REL).write_text(marker)
        env_file = Path(scratch) / "github-env"
        env_file.write_text("")
        env = {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "HOME": scratch,
            "GITHUB_ACTION_PATH": str(action),
            "GITHUB_WORKSPACE": str(workspace),
            "GITHUB_ENV": str(env_file),
        }
        try:
            run = subprocess.run(
                ["bash", str(stage)],
                env=env,
                cwd=scratch,
                capture_output=True,
                text=True,
                timeout=120,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            return f"the staging script could not be run ({error})"
        if run.returncode != 0:
            return f"the staging script failed on a scratch repository (exit {run.returncode})"
        exported = [
            line.removeprefix("SCRIPTS_DIR=")
            for line in env_file.read_text().splitlines()
            if line.startswith("SCRIPTS_DIR=")
        ]
        if not exported:
            return "the staging script exported no SCRIPTS_DIR"
        staged = Path(exported[-1]).parent / SCHEMA_REL
        try:
            inside = staged.resolve().is_relative_to(workspace.resolve())
            content = staged.read_text() if staged.is_file() else None
        except OSError:
            content = None
        if not inside or content != marker:
            return f"the staging script does not copy 'schemas/' beside the staged scripts ({SCHEMA_REL} missing)"
    return None


# Scripts that run the staging script, directly or through another such
# script (a wrapper), to a fixpoint like needs_schema_scripts above. A script
# counts when a line that is not a comment names a staging script's file.
code_text = {
    rel: "\n".join(line for line in path.read_text().splitlines() if not line.lstrip().startswith("#"))
    for rel, path in all_scripts.items()
}
staging_scripts = {STAGE_SCRIPT} if STAGE_SCRIPT in all_scripts else set()
while True:
    names = {Path(rel).name for rel in staging_scripts}
    grown = {rel for rel, text in code_text.items() if any(name in text for name in names)}
    if grown <= staging_scripts:
        break
    staging_scripts |= grown


def action_stages(name: str, seen: frozenset[str] = frozenset()) -> bool:
    """Whether `name` stages its tooling itself, through a script, or through a nested composite.

    Follows nested composites the way action_needs_schema does, so a parent that
    invokes a staging-only sibling and then runs a results consumer itself is
    probed (lintro review on #1873). `seen` stops a cycle of composites.
    """
    text = action_text.get(name)
    if text is None or name in seen:
        return False
    if script_refs(text) & staging_scripts:
        return True
    return any(action_stages(n, seen | {name}) for n in NESTED_RE.findall(text))


stage_path = all_scripts.get(STAGE_SCRIPT)
staged_actions = [name for name in sorted(needs_schema_actions) if action_stages(name)]
if staged_actions:
    problem = staging_problem(stage_path) if stage_path else f"scripts/ci/{STAGE_SCRIPT} is missing"
    if problem:
        violations.extend(
            f"action {name}: stages its tooling with scripts/ci/{STAGE_SCRIPT} and reaches "
            f"lib/testing/results.sh, but {problem}"
            for name in staged_actions
        )


# --- Workflow jobs -----------------------------------------------------------
def tooling_paths(job: str) -> list[str]:
    paths: list[str] = []
    for key in ("sparse-checkout-extra", "sparse-checkout"):
        for match in re.finditer(rf"{key}:\s*\|\s*\n((?:[ ]{{10,}}\S.*\n?)+)", job):
            paths += [line.strip() for line in match.group(1).splitlines() if line.strip()]
    return paths


for workflow in sorted(workflows_dir.glob("reusable-*.yml")):
    content = workflow.read_text()
    if ".lgtm-ci-tooling" not in content:
        continue
    for job in re.split(r"(?=^  [_a-zA-Z][\w-]*:\n)", content, flags=re.M):
        job_match = re.match(r"  ([\w-]+):", job)
        if not job_match or "Checkout lgtm-ci tooling" not in job:
            continue
        reasons = sorted(
            {
                f"action {name}"
                for name in re.findall(r"\./\.lgtm-ci-tooling/\.github/actions/([\w-]+)", job)
                if name in needs_schema_actions
            }
            | {
                f"script {rel}"
                for rel in script_refs(job)
                if rel in needs_schema_scripts
            }
        )
        if not reasons:
            continue
        paths = {p.removesuffix("/") for p in tooling_paths(job)}
        if "schemas" not in paths:
            violations.append(
                f"{workflow.name}: job '{job_match.group(1)}' uses {', '.join(reasons)} "
                "(reaches lib/testing/results.sh) but its sparse-checkout-extra lacks 'schemas/'"
            )

if violations:
    print("ERROR: results.sh consumers need schemas/ with the tooling:", file=sys.stderr)
    for violation in violations:
        print(f"  - {violation}", file=sys.stderr)
    sys.exit(1)

print("OK: every job and staged action reaching lib/testing/results.sh has schemas/")
PY

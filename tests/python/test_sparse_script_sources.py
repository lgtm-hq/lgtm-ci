# SPDX-License-Identifier: MIT
"""Check static shell imports against the checkout available at each step."""

from __future__ import annotations

import re
from collections.abc import Iterator
from functools import cache
from pathlib import Path
from typing import Any

import yaml
from assertpy import assert_that

ROOT = Path(__file__).resolve().parents[2]
TOOLING = ".lgtm-ci-tooling"
SCRIPT = re.compile(r"(?:scripts|\$\{?SCRIPTS_DIR\}?)/ci/([\w./-]+\.(?:sh|py))\b")
SOURCE = re.compile(r"""^\s*(?:source|\.)\s+["']?(.+?\.sh)\b""", re.MULTILINE)
Step = dict[str, Any]


@cache
def _action_steps(name: str) -> list[Step]:
    """Read the local composite from the checked-in action definition."""
    path = ROOT / ".github/actions" / name / "action.yml"
    return list(yaml.safe_load(path.read_text())["runs"].get("steps", []))


def _steps(steps: list[Step], extra: str = "") -> Iterator[tuple[Step, str]]:
    """Expand local composites in order, including their own tooling checkout."""
    for step in steps:
        action = re.fullmatch(
            r"\./(?:\.lgtm-ci-tooling/)?\.github/actions/([\w-]+)",
            step.get("uses", ""),
        )
        if action:
            paths = step.get("with", {}).get("sparse-checkout-extra", "")
            yield from _steps(steps=_action_steps(action[1]), extra=paths)
        else:
            yield step, extra


def _scripts(steps: list[Step]) -> Iterator[tuple[str, tuple[str, ...]]]:
    """Pair each literal CI script path with its current checkout's sparse paths."""
    paths: dict[str, tuple[str, ...]] = {}
    for step, extra in _steps(steps):
        if step.get("uses", "").startswith("actions/checkout@"):
            inputs = step.get("with", {})
            sparse = inputs.get("sparse-checkout", "").replace(
                "${{ inputs.sparse-checkout-extra }}", extra
            )
            paths[inputs.get("path", "")] = tuple(sparse.split())
        default = step.get("env", {}).get("DEFAULT_SCRIPT_PATH", "")
        for line in [default, *step.get("run", "").splitlines()]:
            if line.lstrip().startswith("#"):
                continue
            for script in SCRIPT.findall(line):
                mount = next((p for p in paths if p and p in line), "")
                if not mount and (
                    "SCRIPTS_DIR" in line or "GITHUB_ACTION_PATH" in line
                ):
                    mount = TOOLING if TOOLING in paths else ""
                yield "scripts/ci/" + script, paths.get(mount, ())


@cache
def _sources(script: str) -> set[str]:
    """Resolve static source suffixes relative to the script or CI library."""
    found = set()
    body = (ROOT / script).read_text()
    # Aggregators like installer.sh set a directory variable to a subdirectory.
    # The shellcheck directive records its source path relative to the file.
    hints = re.findall(r"^\s*# shellcheck source=(\S+\.sh)$", body, re.MULTILINE)
    for arg in [*SOURCE.findall(body), *hints]:
        tail = re.split(r"\)|\}|\$\w+", arg)[-1].lstrip("/")
        for base in (Path(script).parent, Path("scripts/ci/lib"), Path()):
            target = (ROOT / base / tail).resolve()
            if target.is_file() and target.is_relative_to(ROOT):
                found.add(target.relative_to(ROOT).as_posix())
                break
    return found


def _missing(script: str, paths: tuple[str, ...]) -> set[str]:
    """Walk static imports once per script, checking the whole chain."""
    pending = {script}
    seen: set[str] = set()
    missing = set()
    while pending:
        current = pending.pop()
        seen.add(current)
        if not any(Path(current).is_relative_to(path) for path in paths):
            missing.add(current)
        elif current.endswith(".sh"):
            pending.update(_sources(current) - seen)
    return missing


def test_sparse_script_sources() -> None:
    """Every statically sourced file must arrive with its calling script."""
    errors = []
    for path in sorted((ROOT / ".github/workflows").glob("*.yml")):
        for name, job in yaml.safe_load(path.read_text())["jobs"].items():
            for script, paths in _scripts(job.get("steps", [])):
                if not paths:
                    continue
                for missing in sorted(_missing(script=script, paths=paths)):
                    errors.append(f"{path.name}/{name}: {script} needs {missing}")
    assert_that(errors).is_empty()

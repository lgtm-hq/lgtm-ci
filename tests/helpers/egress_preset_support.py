# SPDX-License-Identifier: MIT
"""Shared helpers for the egress preset tests (#913, #1623, #2278).

Loads the presets library and the two CLIs (``presets.py`` and
``sync_workflow_presets.py``) as modules, runs them as processes with only the
test seams a test sets, and reads the generated blocks and harden-runner
steps out of the workflows.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from importlib import import_module
from pathlib import Path
from types import ModuleType

import yaml

ROOT = Path(__file__).resolve().parents[2]
EGRESS = ROOT / "scripts" / "ci" / "egress"
PRESETS_YML = EGRESS / "presets.yml"
PRESETS_JSON = EGRESS / "presets.json"
PRESETS_PY = EGRESS / "presets.py"
SYNC_PY = EGRESS / "sync_workflow_presets.py"
WORKFLOWS = ROOT / ".github" / "workflows"
BEGIN_MARK = "# lgtm-ci-egress-presets:begin"
END_MARK = "# lgtm-ci-egress-presets:end"
MAP_KEY = "LGTM_CI_EGRESS_PRESETS"
STORAGE_KEY = "LGTM_CI_EGRESS_RESULTS_STORAGE"
STORAGE_PRESETS_KEY = "LGTM_CI_EGRESS_RESULTS_STORAGE_PRESETS"
HOOK_APPROVED_KEY = "LGTM_CI_EGRESS_HOOK_APPROVED"
SEAMS = (
    "EGRESS_PRESETS_FILE",
    "EGRESS_RENDER_WRAP_WIDTH",
    "REPO_ROOT",
    "WORKFLOWS_DIR",
)
KEY_LINE = re.compile(r"([A-Z_]+): >-")

for _path in (str(ROOT / "scripts" / "ci" / "lib"), str(EGRESS)):
    if _path not in sys.path:
        sys.path.insert(0, _path)
egress_presets: ModuleType = import_module("egress_presets")
presets_cli: ModuleType = import_module("presets")
sync: ModuleType = import_module("sync_workflow_presets")


def marked_workflows() -> list[Path]:
    """Return every workflow that carries both preset markers, by name."""
    return [
        path
        for path in sorted(WORKFLOWS.glob("*.yml"))
        if BEGIN_MARK in (text := path.read_text(encoding="utf-8")) and END_MARK in text
    ]


def run_cli(
    script: Path,
    *args: str,
    **seams: str,
) -> subprocess.CompletedProcess[str]:
    """Run one CLI with only the given test seams set in its environment."""
    env = {key: value for key, value in os.environ.items() if key not in SEAMS}
    env.update(seams)
    return subprocess.run(
        [sys.executable, str(script), *args],
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )


def embedded_block(path: Path) -> str:
    """Return the block between a workflow's markers, dedented to the marker."""
    lines = path.read_text(encoding="utf-8").splitlines()
    start = next(i for i, line in enumerate(lines) if BEGIN_MARK in line)
    end = next(i for i, line in enumerate(lines) if END_MARK in line)
    indent = len(lines[start]) - len(lines[start].lstrip(" "))
    return "".join(f"{line[indent:]}\n" for line in lines[start + 1 : end])


def folded_values(block: str) -> dict[str, str]:
    """Return each key of a rendered env block, folded the way YAML folds it."""
    values: dict[str, list[str]] = {}
    key = ""
    for line in block.splitlines():
        match = KEY_LINE.fullmatch(line)
        if match:
            key = match.group(1)
            values[key] = []
        else:
            values[key].append(line.strip())
    return {name: " ".join(rows) for name, rows in values.items()}


def workflow_values(path: Path) -> dict[str, str]:
    """Return the folded env values one workflow embeds."""
    return folded_values(embedded_block(path))


def harden_allowed_endpoints_blocks(path: Path) -> list[str]:
    """Return the ``allowed-endpoints`` text of every harden-runner step.

    Each entry holds the key line and its continuation lines, joined by
    newlines, in file order.
    """
    blocks: list[str] = []
    current: list[str] | None = None
    in_step = False
    for line in path.read_text(encoding="utf-8").splitlines():
        if "uses: step-security/harden-runner@" in line:
            in_step = True
            continue
        if not in_step:
            continue
        if current is not None and line.startswith("            "):
            current.append(line)
            continue
        if current is not None:
            blocks.append("\n".join(current))
            current = None
        if line.startswith("      - "):
            in_step = False
        elif line.startswith("          allowed-endpoints:"):
            current = [line]
    if current is not None:
        blocks.append("\n".join(current))
    return blocks


def squeezed(text: str) -> str:
    """Return text with every run of spaces and newlines folded to one space."""
    return re.sub(r"[ \n]+", " ", text)


def input_default(path: Path, name: str) -> str:
    """Return the YAML-parsed ``default`` of ``on.workflow_call.inputs.<name>``."""
    doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(doc, dict):
        return ""
    triggers = doc.get("on", doc.get(True))
    call = triggers.get("workflow_call") if isinstance(triggers, dict) else None
    inputs = call.get("inputs") if isinstance(call, dict) else None
    entry = inputs.get(name) if isinstance(inputs, dict) else None
    value = entry.get("default") if isinstance(entry, dict) else None
    return "" if value is None else str(value).strip()

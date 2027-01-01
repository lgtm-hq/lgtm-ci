# SPDX-License-Identifier: MIT
"""Lay out the tooling as a job checks it out, and nothing more (#2203).

A workflow takes only some folders of this repository. A script that needs a file from
another one works in the repository and fails on a runner, so a test has to run it in
what the checkout leaves there.
"""

from __future__ import annotations

import atexit
import re
import shutil
import tempfile
from collections.abc import Iterator, Mapping, Sequence
from functools import cache
from pathlib import Path
from typing import Any

import publisher_run as base
import yaml

TOOLING = ".lgtm-ci-tooling"
OWN_CHECKOUT = ".github/actions/checkout-and-harden"


def wanted(step: Mapping[str, Any]) -> list[str] | None:
    """Return the folders a step checks out as tooling; None when it does not.

    An empty list is the whole repository.
    """
    uses, given = str(step.get("uses", "")), step.get("with") or {}
    if uses == f"./{TOOLING}/{OWN_CHECKOUT}":
        extra = str(given.get("sparse-checkout-extra", ""))
        return [
            line.strip()
            for line in _own()
            .replace("${{ inputs.sparse-checkout-extra }}", extra)
            .splitlines()
            if line.strip()
        ]
    if uses.startswith("actions/checkout@") and given.get("path") == TOOLING:
        if given.get("sparse-checkout") and not given.get(
            "sparse-checkout-cone-mode", True
        ):
            raise base.WiringError("only folders are known here, not patterns")
        return str(given.get("sparse-checkout", "")).split()
    return None


@cache
def _own() -> str:
    """Return what the action checkout-and-harden takes."""
    text = (base.PROJECT_ROOT / OWN_CHECKOUT / "action.yml").read_text("utf-8")
    for step in yaml.safe_load(text)["runs"]["steps"]:
        given = step.get("with") or {}
        if given.get("path") == TOOLING:
            return str(given["sparse-checkout"])
    raise base.WiringError("checkout-and-harden checks out no tooling")


def laid(folders: Sequence[str]) -> Path:
    """Return a folder with what git leaves there for these folders (cone mode)."""
    if not folders:
        return Path(base.PROJECT_ROOT)
    return _laid(frozenset(folder.strip("/") for folder in folders))


@cache
def _laid(folders: frozenset[str]) -> Path:
    """Copy each folder, and of those above it only the files right in them.

    They are copies: a script that looks for its neighbours follows a link.
    """
    place = Path(tempfile.mkdtemp(prefix="tooling-"))
    atexit.register(shutil.rmtree, place, ignore_errors=True)
    for folder in folders:
        source = base.PROJECT_ROOT / folder
        if source.is_dir():
            skip = shutil.ignore_patterns("__pycache__")
            shutil.copytree(source, place / folder, dirs_exist_ok=True, ignore=skip)
        for above in Path(folder).parents:
            (place / above).mkdir(parents=True, exist_ok=True)
            for path in (base.PROJECT_ROOT / above).iterdir():
                if path.is_file():
                    shutil.copy2(path, place / above / path.name)
    return place


def jobs() -> Iterator[tuple[str, list[Mapping[str, Any]]]]:
    """Yield each job of each workflow with its steps."""
    for path in sorted((base.PROJECT_ROOT / ".github/workflows").glob("*.y*ml")):
        for name, job in yaml.safe_load(path.read_text("utf-8"))["jobs"].items():
            if steps := job.get("steps"):
                yield f"{path.name}: {name}", steps


def named(step: Mapping[str, Any]) -> set[str]:
    """Return the files and actions of the tooling that a step names."""
    said = "\n".join(str(step.get(key, "")) for key in ("uses", "run", "env"))
    return set(re.findall(rf"{re.escape(TOOLING)}/([\w./-]*\w)", said))

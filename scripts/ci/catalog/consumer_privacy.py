# SPDX-License-Identifier: MIT
"""Check public consumer identities and tracked text before publishing (#2076)."""

from __future__ import annotations

import json
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import catalog_lib

# A person's home directory at the start of a path. A URL or a relative path
# such as docs/home/ is not one, and neither are the accounts of runners,
# containers and examples. Tests use single-letter homes.
SHARED_HOMES = "runner|agent|linuxbrew|vscode|node|app|nonroot|user|username"
HOME_PATH = re.compile(
    rf"(?<![\w.-])/(?:Users|home)/(?!(?:{SHARED_HOMES})(?![\w.-]))[\w.-]{{2,}}"
)


def is_public(name: str) -> bool | None:
    """Ask GitHub without credentials: what anyone can read is public.

    Sending no token means a login that can see private repositories cannot
    make one pass, and CI needs no extra permission. Only new names are asked
    for, so the anonymous rate limit is not a concern. One inconclusive read
    is retried.

    Returns:
        True or False when GitHub answered, None when it could not be verified.
    """
    for attempt in range(2):
        if attempt:
            time.sleep(1)
        try:
            # Ignore local curl configuration and do not follow a rename.
            result = subprocess.run(
                [
                    "curl",
                    "--disable",
                    "--silent",
                    "--max-time",
                    "10",
                    "--write-out",
                    "\n%{http_code}",
                    f"https://api.github.com/repos/{name}",
                ],
                capture_output=True,
                check=True,
                text=True,
                timeout=15,
            )
            body, _, status = result.stdout.rpartition("\n")
            if status in ("301", "404"):
                return False
            data = json.loads(body) if status == "200" else None
        except (OSError, ValueError, subprocess.SubprocessError):
            # Neither the error nor the command is safe to print.
            continue
        if isinstance(data, dict) and str(data.get("full_name")).lower() == name:
            return data.get("visibility") == "public"
    return None


def require_public(
    rows: list[dict[str, Any]],
    known: frozenset[str] = frozenset(),
) -> None:
    """Check all named rows before scanning, or only additions when CI has a base."""
    for index, row in enumerate(rows, start=1):
        if "private-count" in row and "repository" not in row:
            continue
        name = str(row.get("repository", "")).lower()
        if not catalog_lib.REPOSITORY.fullmatch(name):
            raise ValueError(f"consumer row {index} has an invalid repository")
        if name in known:
            continue
        public = is_public(name)
        if public is None:
            raise ValueError(
                f"consumer row {index} visibility could not be verified. "
                "Re-run the check."
            )
        if not public:
            raise ValueError(f"consumer row {index} is not public")


def registry(repo_root: Path, ref: str | None) -> list[dict[str, Any]]:
    """Read the work tree or the base fetched by the Support Catalog job."""
    rows: list[dict[str, Any]] = catalog_lib.load_rows(
        repo_root=repo_root,
        relpath=catalog_lib.CONSUMERS_RELPATH,
        list_key="consumers",
        ref=ref,
    )
    return rows


def check_tracked_paths(repo_root: Path) -> None:
    """Check tracked text, reporting locations without printing a personal path."""
    result = catalog_lib.git(repo_root, "grep", "-nI", "-E", "/(Users|home)/")
    if result.returncode not in (0, 1):
        raise ValueError("cannot check tracked files for home paths")
    for line in result.stdout.splitlines():
        path, number, text = line.split(":", 2)
        if HOME_PATH.search(text):
            raise ValueError(f"{path}:{number} contains a home path")


def main(repo_root: Path) -> int:
    """Run both checks before the CI catalog validator prints any registry rows."""
    try:
        check_tracked_paths(repo_root)
        base = registry(repo_root=repo_root, ref="origin/main")
        known = frozenset(
            str(r["repository"]).lower() for r in base if "repository" in r
        )
        require_public(rows=registry(repo_root=repo_root, ref=None), known=known)
    except catalog_lib.yaml.YAMLError:
        print("ERROR: cannot parse the consumer registry", file=sys.stderr)
        return 1
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(catalog_lib.REPO_ROOT))

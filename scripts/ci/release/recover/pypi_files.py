#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Compare the attested distributions with what PyPI serves (#1938).

PyPI never accepts a filename twice, but it does take new files for an existing
version, so a partial upload can be completed from the original artifacts. The
release recovery plan calls this for the configured projects.

Environment:
    PYPI_PACKAGE: Project names (comma or space separated, or a JSON array).
    VERSION: Release version, without the leading ``v``.
    RELEASE_MANIFEST: SHA256SUMS manifest of the verified release artifacts.

Prints three lines: the state, a one-line detail and the JSON array of files
PyPI lacks. The state is ``DONE``, ``MISSING`` (only missing files, so
resumable), ``MISMATCH`` (published bytes differ from the attested ones) or
``UNKNOWN`` (nothing could be proven, so nothing may be uploaded).
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path
from typing import NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# pylint: disable-next=wrong-import-position,import-error
from release_channel_http import (  # noqa: E402
    Fetcher,
    NotFound,
    Unreachable,
    fetch,
    fetch_object,
)

# pylint: disable-next=wrong-import-position,import-error
from release_channel_text import plain  # noqa: E402

_ARCHIVES = (".tar.gz", ".zip")
_LINE = re.compile(r"^([0-9a-fA-F]{64})[ \t]+\*?(.+?)\s*$")


class Verdict(NamedTuple):
    """The comparison of one release with PyPI."""

    state: str
    detail: str
    files: list[str]


def _normalise(name: str) -> str:
    """Return the PEP 503 project name, which PyPI serves without redirect."""
    return re.sub(r"[-_.]+", "-", name).lower()


def parse_projects(value: str) -> list[str]:
    """Split the configured project list."""
    text = value.strip()
    if text.startswith("["):
        names = [str(name) for name in json.loads(text)]
    else:
        names = re.split(r"[\s,]+", text)
    return list(dict.fromkeys(_normalise(name) for name in names if name))


def expected_files(
    manifest: str,
    projects: list[str],
    version: str,
) -> dict[str, dict[str, str]]:
    """Return ``{project: {filename: sha256}}`` from a checksums manifest.

    Every wheel must belong to a configured project. An archive that does not
    is left out: a release manifest may also list binary tarballs.

    Args:
        manifest: Content of the SHA256SUMS file.
        projects: Normalised project names.
        version: Release version.

    Raises:
        ValueError: When a wheel matches no project at this version, or a
            project has no file at all.
    """
    found: dict[str, dict[str, str]] = {project: {} for project in projects}
    for line in manifest.splitlines():
        match = _LINE.match(line)
        if not match:
            continue
        digest, filename = match.group(1).lower(), match.group(2).rsplit("/", 1)[-1]
        if filename.endswith(".whl"):
            parts = filename.split("-")
        elif filename.endswith(_ARCHIVES):
            stem = filename.removesuffix(".tar.gz").removesuffix(".zip")
            parts = stem.rsplit("-", 1)
        else:
            continue
        project = _normalise(parts[0])
        if len(parts) > 1 and project in found and parts[1] == version:
            found[project][filename] = digest
        elif filename.endswith(".whl"):
            raise ValueError(f"{filename} matches no configured project at {version}")
    empty = [project for project, files in found.items() if not files]
    if empty or not found:
        raise ValueError(f"the manifest lists no file for {', '.join(empty) or 'PyPI'}")
    return found


def published_files(project: str, version: str, fetcher: Fetcher) -> dict[str, str]:
    """Return ``{filename: sha256}`` for one version on PyPI, empty when absent.

    Raises:
        Unreachable: When PyPI gives no usable file list.
    """
    url = f"https://pypi.org/pypi/{project}/{version}/json"
    try:
        payload = fetch_object(fetcher, url)
    except NotFound:
        return {}
    entries = payload.get("urls")
    if not isinstance(entries, list):
        raise Unreachable("the response has no file list")
    try:
        return {
            str(entry["filename"]): str(entry["digests"]["sha256"]).lower()
            for entry in entries
        }
    except (KeyError, TypeError) as exc:
        raise Unreachable("a file entry has no name or sha256") from exc


def compare(
    manifest: str,
    projects: list[str],
    version: str,
    fetcher: Fetcher,
) -> Verdict:
    """Classify the release on PyPI against the attested manifest.

    A digest that differs, or a published file the manifest does not list,
    outranks everything else: those bytes are not the attested ones.
    """
    try:
        expected = expected_files(manifest, projects, version)
    except ValueError as exc:
        return Verdict("UNKNOWN", f"cannot compare: {exc}", [])
    different: list[str] = []
    unread: list[str] = []
    missing: list[str] = []
    for project, files in expected.items():
        try:
            published = published_files(project, version, fetcher)
        except Unreachable as exc:
            unread.append(f"{project} ({exc})")
            continue
        different.extend(
            name for name, digest in published.items() if files.get(name) != digest
        )
        missing.extend(name for name in files if name not in published)
    total = sum(len(files) for files in expected.values())
    if different:
        return Verdict(
            "MISMATCH",
            f"published files differ from the attested artifacts: "
            f"{' '.join(sorted(different))}. Tier three: cut a new patch version",
            [],
        )
    if unread:
        return Verdict("UNKNOWN", f"PyPI unreachable: {', '.join(unread)}", [])
    if missing:
        names = sorted(missing)
        return Verdict(
            "MISSING",
            f"resumable: {total - len(names)}/{total} files published, "
            f"missing: {' '.join(names)}",
            names,
        )
    return Verdict("DONE", f"all {total} files published with matching digests", [])


def main() -> int:
    """Print the verdict for the environment's release."""
    path = Path(os.environ["RELEASE_MANIFEST"])
    if path.is_file():
        verdict = compare(
            manifest=path.read_text(encoding="utf-8"),
            projects=parse_projects(os.environ["PYPI_PACKAGE"]),
            version=os.environ["VERSION"],
            fetcher=fetch,
        )
    else:
        verdict = Verdict("UNKNOWN", f"release manifest {path} not found", [])
    # Filenames and server errors reach a Markdown table and step outputs.
    print(verdict.state)
    print(plain(verdict.detail))
    print(json.dumps(verdict.files))
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Compare the attested distributions with what PyPI serves (#1938).

PyPI never accepts a filename twice, but it does take new files for an existing
version, so a partial upload can be completed from the original artifacts. The
release recovery plan calls this for the configured projects.

Environment:
    PYPI_PACKAGE: Project names (comma or space separated, or a JSON array).
    VERSION: Release version, without the leading ``v``.
    PYPI_MANIFEST: SHA256SUMS manifest of the verified PyPI artifact.

Prints three lines: the state, a one-line detail and the files PyPI lacks, as a
JSON array of ``{"filename", "sha256"}`` objects: the upload must check the
bytes it stages, not only their names. The state is ``DONE``, ``MISSING`` (only
missing files, so resumable), ``MISMATCH`` (published bytes differ from the
attested ones) or ``UNKNOWN`` (nothing could be proven, so nothing may be
uploaded).
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path
from typing import Any, NamedTuple
from urllib.parse import quote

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

# pylint: disable-next=wrong-import-position,import-error
from release_channel_versions import version_order  # noqa: E402

_ARCHIVES = (".tar.gz", ".zip")
#: The separator is exactly what ``sha256sum`` writes (two spaces, or space and
#: ``*`` in binary mode), so group 2 is the name it would open, nothing trimmed.
_LINE = re.compile(r"([0-9a-fA-F]{64}) [ *](.+)")
_SHA256 = re.compile(r"[0-9a-fA-F]{64}")
#: A project name as PEP 508 defines it.
_NAME = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?")


class Verdict(NamedTuple):
    """The comparison of one release with PyPI."""

    state: str
    detail: str
    files: list[dict[str, str]]


def _normalise(name: str) -> str:
    """Return the PEP 503 project name, which PyPI serves without redirect."""
    return re.sub(r"[-_.]+", "-", name).lower()


def _canonical(version: str) -> tuple[object, str] | None:
    """Return a key equal for every PEP 440 spelling of ``version``.

    ``pep440_key`` ignores the local label, which names another release, so it
    is compared too. A leading ``v`` never occurs in a distribution filename,
    nor does surrounding whitespace, which ``pep440_key`` would strip.
    """
    key = version_order.pep440_key(version)
    if key is None or not version[:1].isdigit() or version != version.strip():
        return None
    return key, re.sub(r"[-_.]", ".", version.partition("+")[2]).lower()


def parse_projects(value: str) -> list[str]:
    """Split the configured project list.

    Raises:
        ValueError: When an entry is no project name, or there is none.
    """
    text = value.strip()
    names: list[Any]
    if text.startswith("["):
        names = json.loads(text)
    else:
        names = [name for name in re.split(r"[\s,]+", text) if name]
    if not names:
        raise ValueError("no PyPI project is configured")
    for name in names:
        if not isinstance(name, str) or not _NAME.fullmatch(name):
            raise ValueError(f"{name!r} is not a PyPI project name")
    return list(dict.fromkeys(_normalise(name) for name in names))


def _manifest_files(manifest: str) -> dict[str, str]:
    """Return ``{filename: sha256}`` of the distributions a manifest lists.

    Raises:
        ValueError: When a line is no checksum entry; any entry's path has
            whitespace, ``*``, a non-printable or non-ASCII character, or no filename
            (checked before the suffix, which such a character would hide,
            calling the release complete without that file); or two entries
            name the same distribution: only one of them could be uploaded.
    """
    files: dict[str, str] = {}
    # Not splitlines(): the shell verifier ends a line at a newline only.
    for line in manifest.split("\n"):
        if not line:
            continue
        match = _LINE.fullmatch(line)
        if not match:
            raise ValueError("the manifest has a line that is no checksum entry")
        path = match.group(2)
        filename = path.rsplit("/", 1)[-1]
        # isascii: some invisible characters, such as U+FE0F, are "printable".
        # A ``*`` here follows the text-mode separator, so it is part of the
        # name and would leave an sdist matching no project, silently skipped.
        safe = filename and path.isascii() and path.isprintable()
        if not safe or " " in path or "*" in path:
            raise ValueError(f"the manifest lists an unsafe filename {path!r}")
        if not filename.endswith((".whl", *_ARCHIVES)):
            continue
        if filename in files:
            raise ValueError(f"the manifest lists {filename} more than once")
        files[filename] = match.group(1).lower()
    return files


def expected_files(
    manifest: str,
    projects: list[str],
    version: str,
) -> dict[str, dict[str, str]]:
    """Return ``{project: {filename: sha256}}`` from a checksums manifest.

    Every wheel must belong to a configured project. An archive that does not
    is left out: a manifest may also list binary tarballs.

    Args:
        manifest: Content of the SHA256SUMS file.
        projects: Normalised project names.
        version: Release version.

    Raises:
        ValueError: When the manifest or the version is malformed, a wheel
            matches no project, a file of a project has another version, or a
            project has no file at all.
    """
    release = _canonical(version)
    if release is None:
        raise ValueError(f"{version} is not a PEP 440 version")
    found: dict[str, dict[str, str]] = {project: {} for project in projects}
    for filename, digest in _manifest_files(manifest).items():
        wheel = filename.endswith(".whl")
        if wheel:
            parts = filename.split("-")
        else:
            stem = filename.removesuffix(".tar.gz").removesuffix(".zip")
            parts = stem.rsplit("-", 1)
        project = _normalise(parts[0])
        shown = _canonical(parts[1]) if len(parts) > 1 else None
        if project in found and shown == release:
            found[project][filename] = digest
        elif wheel or (project in found and shown is not None):
            raise ValueError(f"{filename} matches no configured project at {version}")
    empty = [project for project, files in found.items() if not files]
    if empty or not found:
        raise ValueError(f"the manifest lists no file for {', '.join(empty) or 'PyPI'}")
    return found


def _published_file(entry: object) -> tuple[str, str]:
    """Return the name and sha256 of one entry of PyPI's file list.

    Raises:
        Unreachable: When the entry is malformed, so it proves nothing.
    """
    if not isinstance(entry, dict):
        raise Unreachable("a file entry is not an object")
    filename, digests = entry.get("filename"), entry.get("digests")
    if not isinstance(filename, str) or not filename:
        raise Unreachable("a file entry has no name")
    digest = digests.get("sha256") if isinstance(digests, dict) else None
    if not isinstance(digest, str) or not _SHA256.fullmatch(digest):
        raise Unreachable("a file entry has no valid sha256")
    return filename, digest.lower()


def published_files(project: str, version: str, fetcher: Fetcher) -> dict[str, str]:
    """Return ``{filename: sha256}`` for one version on PyPI, empty when absent.

    Raises:
        Unreachable: When PyPI gives no usable file list.
    """
    path = f"{quote(project, safe='')}/{quote(version, safe='')}"
    try:
        payload = fetch_object(fetcher, f"https://pypi.org/pypi/{path}/json")
    except NotFound:
        return {}
    entries = payload.get("urls")
    if not isinstance(entries, list):
        raise Unreachable("the response has no file list")
    files: dict[str, str] = {}
    for entry in entries:
        filename, digest = _published_file(entry)
        if filename in files:
            raise Unreachable("the response lists a file more than once")
        files[filename] = digest
    return files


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
    missing: dict[str, str] = {}
    for project, files in expected.items():
        try:
            published = published_files(project, version, fetcher)
        except Unreachable as exc:
            unread.append(f"{project} ({exc})")
            continue
        different.extend(
            name for name, digest in published.items() if files.get(name) != digest
        )
        missing.update(
            (name, digest) for name, digest in files.items() if name not in published
        )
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
            [{"filename": name, "sha256": missing[name]} for name in names],
        )
    return Verdict("DONE", f"all {total} files published with matching digests", [])


def main() -> int:
    """Print the verdict for the environment's release."""
    path = Path(os.environ["PYPI_MANIFEST"])
    try:
        verdict = compare(
            # Bytes: text mode would turn a lone carriage return into a line end.
            manifest=path.read_bytes().decode("utf-8"),
            projects=parse_projects(os.environ["PYPI_PACKAGE"]),
            version=os.environ["VERSION"],
            fetcher=fetch,
        )
    except OSError:
        verdict = Verdict("UNKNOWN", f"PyPI manifest {path} not readable", [])
    except ValueError as exc:
        verdict = Verdict("UNKNOWN", f"cannot compare: {exc}", [])
    # Filenames and server errors reach a Markdown table and step outputs.
    print(verdict.state)
    print(plain(verdict.detail))
    print(json.dumps(verdict.files))
    return 0


if __name__ == "__main__":
    sys.exit(main())

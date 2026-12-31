#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# For license details, see the repository root LICENSE file.
"""Write generated inline blocks into workflows, or check them (#1450).

Some workflow steps must stay inline because they are workflow-owned: on GHES
the tooling tree is caller-selected, so a step that pins checksums cannot run a
script from it. Each such block has one tested source script, usually under
``scripts/ci/bootstrap/``; this script copies it into every workflow, and into
the caller-owned workflows under ``examples/``, which have no tooling checkout
either and must not drift from the source.

Most blocks are the body of a ``run:``. A block may also be workflow YAML
itself, kept in a ``.yml`` source: the tooling App credential (#1622) is a
pair of whole steps and the job ``env:`` entries they read. The copy is the
same either way: lines, indented to the begin marker.

In the source script and in each workflow, the generated body sits between two
comment markers::

    # lgtm-ci-inline:begin <id>
    ...
    # lgtm-ci-inline:end <id>

Only the source lines strictly between its markers are copied, so the shebang
and license header stay out of the YAML. Each copy starts with a generated
header (:func:`header_lines`): a comment that says it is a generated copy,
names its source file and says why the step is inline (#1624). In a workflow,
the lines between the markers are replaced by that header and body, each
non-empty line prefixed with the begin marker's indentation. Everything else
in the file is left byte for byte.

Each block declares how many copies the workflows must carry, so a removed
marker pair fails the check like a drifted body does. A begin marker without
its end marker, a stray end marker, a nested marker or an unknown id is an
error.

Usage:
    uv run python scripts/ci/bootstrap/sync_inline_blocks.py          # rewrite
    uv run python scripts/ci/bootstrap/sync_inline_blocks.py --check  # exit 1 on drift

``WORKFLOWS_DIR`` and ``EXAMPLES_DIR`` override the scanned directories (tests
use scratch copies).
"""

from __future__ import annotations

import argparse
import os
import re
import sys
import textwrap
from collections.abc import Sequence
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DEFAULT_WORKFLOWS_DIR = ROOT / ".github" / "workflows"
DEFAULT_EXAMPLES_DIR = ROOT / "examples"
# Only spaces and tabs may follow the id. A trailing \r, \v, \f or other
# Unicode space would make bash and the line splitter of a reader disagree
# on where the line ends, so such a line is not a marker (#1624).
MARKER = re.compile(
    r"^(?P<indent>[ ]*)# lgtm-ci-inline:(?P<kind>begin|end) (?P<id>\S+)[ \t]*\Z",
)


# The registry lives beside this script; importers that load this module by
# path (tests, the inline-shell and tooling-token validators) may not have its
# directory on sys.path yet.
_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

# pylint: disable-next=wrong-import-position
from inline_block_registry import BLOCKS, Block  # noqa: E402

# Blocks only the egress-profile generator writes, into an audit or none copy
# (#1597); this script never writes or accepts them. A validator reading such
# a copy compares each one with its source body, which names its generator.
PROFILE_BLOCKS: dict[str, str] = {
    "egress-profile-notice": "scripts/ci/bootstrap/egress-profile-notice.sh",
}

__all__ = ["BLOCKS", "PROFILE_BLOCKS", "Block", "MarkerError", "main", "sync"]


GENERATOR = "scripts/ci/bootstrap/sync_inline_blocks.py"
HEADER_WIDTH = 78
TRIVY_INSTALLER = "scripts/ci/bootstrap/install-verified-trivy.sh"
INSTALLER_STALE = "generated Trivy installer differs from central pins"


class MarkerError(ValueError):
    """A marker is unpaired, nested, unknown or otherwise malformed."""


def source_body(block_id: str, root: Path = ROOT) -> list[str]:
    """Return the source lines between one block's markers.

    Args:
        block_id: Key in :data:`BLOCKS` or :data:`PROFILE_BLOCKS`.
        root: Repository root the script path is relative to.

    Returns:
        The body lines without their line endings. A ``.py`` source is wrapped
        in the shell line that runs it, isolated, from a quoted here-document.

    Raises:
        MarkerError: When the source lacks exactly one marker pair for the id.
    """
    block = BLOCKS.get(block_id)
    script: str = block.script if block else PROFILE_BLOCKS[block_id]
    path = root / script
    lines: list[str] = path.read_text(encoding="utf-8").splitlines()
    begins = [i for i, line in enumerate(lines) if _marker(line) == ("begin", block_id)]
    ends = [i for i, line in enumerate(lines) if _marker(line) == ("end", block_id)]
    if len(begins) != 1 or len(ends) != 1 or begins[0] > ends[0]:
        raise MarkerError(
            f"{path}: needs exactly one begin/end marker pair for {block_id}",
        )
    body = lines[begins[0] + 1 : ends[0]]
    return ["python3 -I - <<'PY'", *body, "PY"] if path.suffix == ".py" else body


def header_lines(block_id: str) -> list[str]:
    """Return the comment lines every copy of one block starts with (#1624).

    The header says the copy is generated, names its source file and gives
    :attr:`Block.reason`, wrapped to :data:`HEADER_WIDTH` columns before the
    copy's indentation. The same text is a shell and a YAML comment.

    Args:
        block_id: Key in :data:`BLOCKS`.

    Returns:
        The header lines without line endings.
    """
    block = BLOCKS[block_id]
    sentence = (
        f"Generated from {block.script} by {GENERATOR.rsplit('/', 1)[-1]}: "
        f"edit the source, not this copy. Inline because {block.reason}."
    )
    # Never split a path at its hyphens: the header must name the file whole.
    lines = textwrap.wrap(
        sentence,
        HEADER_WIDTH - 2,
        break_long_words=False,
        break_on_hyphens=False,
    )
    return [f"# {line}" for line in lines]


def generated_body(block_id: str, root: Path = ROOT) -> list[str]:
    """Return what the generator writes between one block's markers.

    Args:
        block_id: Key in :data:`BLOCKS`.
        root: Repository root the script path is relative to.

    Returns:
        :func:`header_lines` followed by :func:`source_body`.
    """
    return [*header_lines(block_id), *source_body(block_id, root)]


def _marker(line: str) -> tuple[str, str] | None:
    """Return ``(kind, id)`` when the line is a marker comment."""
    match = MARKER.match(line)
    return (match["kind"], match["id"]) if match else None


def render(text: str, bodies: dict[str, list[str]]) -> tuple[str, dict[str, int]]:
    """Replace every marked block in one workflow with its generated body.

    Args:
        text: Workflow file contents.
        bodies: Generated body lines keyed by block id.

    Returns:
        The rewritten text and the number of marker pairs per block id.

    Raises:
        MarkerError: On an unknown id or an unpaired or nested marker.
    """
    out: list[str] = []
    counts: dict[str, int] = {}
    open_id: str | None = None
    for number, line in enumerate(text.splitlines(keepends=True), start=1):
        match = MARKER.match(line.rstrip("\r\n"))
        if match is None:
            if open_id is None:
                out.append(line)
            continue
        kind, block_id, indent = match["kind"], match["id"], match["indent"]
        if block_id not in bodies:
            raise MarkerError(f"line {number}: unknown inline block id {block_id!r}")
        if kind == "begin":
            if open_id is not None:
                raise MarkerError(
                    f"line {number}: begin {block_id} inside open {open_id}",
                )
            open_id = block_id
            out.append(line)
            newline = line[len(line.rstrip("\r\n")) :] or "\n"
            for body in bodies[block_id]:
                out.append(f"{indent}{body}{newline}" if body else newline)
            continue
        if open_id != block_id:
            raise MarkerError(f"line {number}: end {block_id} without a matching begin")
        open_id = None
        counts[block_id] = counts.get(block_id, 0) + 1
        out.append(line)
    if open_id is not None:
        raise MarkerError(f"begin {open_id} has no end marker")
    return "".join(out), counts


def _report(
    workflow_dirs: Sequence[Path],
    totals: dict[str, int],
    drifted: list[str],
    broken: list[str],
    installer_stale: bool = False,
) -> int:
    """Print every problem found by :func:`sync` and return the exit code.

    Args:
        workflow_dirs: Scanned directories, named in the copy-count message.
        totals: Marker pairs found per block id.
        drifted: Workflows whose generated copy differs from its source.
        broken: Per-workflow marker errors.
        installer_stale: Whether the generated Trivy installer differs from
            the central pins; reported first, beside any workflow problems.

    Returns:
        0 when there is nothing to report, 1 otherwise.
    """
    problems: list[str] = []
    if installer_stale:
        problems.append(f"sync-inline-blocks: {INSTALLER_STALE}")
    problems.extend(f"sync-inline-blocks: {message}" for message in broken)
    scanned = " ".join(str(path) for path in workflow_dirs)
    if not broken:
        problems.extend(
            f"sync-inline-blocks: expected {block.copies} copies of {block_id}, "
            f"found {totals[block_id]} marker pairs in {scanned}"
            for block_id, block in BLOCKS.items()
            if totals[block_id] != block.copies
        )
    if drifted:
        names = " ".join(drifted)
        problems.append(
            f"sync-inline-blocks: generated block differs from its source in: {names}",
        )
        problems.append("run: uv run python scripts/ci/bootstrap/sync_inline_blocks.py")
    for problem in problems:
        print(problem, file=sys.stderr)
    return 1 if problems else 0


def sync_trivy_installer(root: Path, check: bool) -> bool:
    """Generate the self-contained installer from central pins without executing them.

    Args:
        root: Repository root containing the template and versions.env.
        check: Detect drift without changing the generated installer.

    Returns:
        Whether the installer matches the pins, after writing when requested.

    Raises:
        MarkerError: When pins or template placeholders are malformed.
    """
    rules = {
        "DEFAULT_TRIVY_VERSION": r"[0-9]+\.[0-9]+\.[0-9]+",
        "DEFAULT_TRIVY_SHA256_LINUX_AMD64": r"[a-f0-9]{64}",
        "DEFAULT_TRIVY_SHA256_LINUX_ARM64": r"[a-f0-9]{64}",
    }
    pins = re.findall(
        r'^\s*(DEFAULT_TRIVY_\w+)="([^"]*)"(?: # [^\n]+)?$',
        (root / "scripts/ci/versions.env").read_text(encoding="utf-8"),
        re.MULTILINE,
    )
    if len(pins) != len(rules) or dict(pins).keys() != rules.keys():
        raise MarkerError("Trivy needs exactly one version and two central digests")
    path = root / TRIVY_INSTALLER
    text = path.with_suffix(".sh.in").read_text(encoding="utf-8")
    for key, value in pins:
        token = f"@{key}@"
        if not re.fullmatch(rules[key], value) or token not in text:
            raise MarkerError(f"Invalid Trivy pin or template placeholder: {key}")
        text = text.replace(token, value)
    if path.exists() and path.read_bytes() == text.encode("utf-8"):
        return True
    if check:
        return False
    path.write_text(text, encoding="utf-8")
    path.chmod(0o755)
    return True


def _workflows(workflow_dirs: Sequence[Path]) -> list[Path]:
    """Return every workflow file in some directories, sorted per directory.

    Args:
        workflow_dirs: Directories holding ``*.yml`` and ``*.yaml`` workflows.

    Returns:
        The workflow paths, in directory order.
    """
    return [
        path
        for directory in workflow_dirs
        for path in sorted([*directory.glob("*.yml"), *directory.glob("*.yaml")])
    ]


def sync(workflow_dirs: Sequence[Path], check: bool, root: Path = ROOT) -> int:
    """Rewrite or check every workflow in some directories.

    Args:
        workflow_dirs: Directories holding ``*.yml`` and ``*.yaml`` workflows.
        check: Report drift instead of rewriting files.
        root: Repository root the source scripts are relative to.

    Returns:
        Process exit code: 0 when in sync (or rewritten), 1 otherwise.
    """
    # Record installer drift and keep scanning, so one check run names every
    # kind of drift instead of hiding the workflow copies behind the installer.
    installer_stale = not sync_trivy_installer(root, check=check)
    if installer_stale and not (root / TRIVY_INSTALLER).exists():
        # The installer is the source of its own block: with the file absent
        # there is no body to compare any copy with, so this is the one
        # problem that can be named.
        print(f"sync-inline-blocks: {INSTALLER_STALE}", file=sys.stderr)
        return 1
    bodies = {block_id: generated_body(block_id, root) for block_id in BLOCKS}
    totals = dict.fromkeys(BLOCKS, 0)
    drifted: list[str] = []
    broken: list[str] = []
    for workflow in _workflows(workflow_dirs):
        # Bytes, not read_text(): newline translation would hide a CRLF in a
        # copy and rewrite every line outside the markers on sync.
        text = workflow.read_bytes().decode("utf-8")
        try:
            updated, counts = render(text, bodies)
        except MarkerError as error:
            broken.append(f"{workflow.name}: {error}")
            continue
        for block_id, count in counts.items():
            totals[block_id] += count
        if updated == text:
            continue
        if check:
            drifted.append(workflow.name)
        else:
            workflow.write_bytes(updated.encode("utf-8"))
            print(f"updated {workflow.name}")
    return _report(workflow_dirs, totals, drifted, broken, installer_stale)


def main(argv: Sequence[str] | None = None) -> int:
    """Parse arguments and run the sync.

    Args:
        argv: Command-line arguments, defaulting to ``sys.argv[1:]``.

    Returns:
        Process exit code.
    """
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="exit 1 on drift")
    parser.add_argument("--server-stops", action="store_true", help="only list them")
    args = parser.parse_args(argv)
    workflows_dir = Path(os.environ.get("WORKFLOWS_DIR") or DEFAULT_WORKFLOWS_DIR)
    examples_dir = Path(os.environ.get("EXAMPLES_DIR") or DEFAULT_EXAMPLES_DIR)
    # Imported here: it needs PyYAML, which importers of this module may lack.
    sys.path.insert(0, str(ROOT / "scripts" / "ci" / "catalog"))
    import server_stop  # pylint: disable=import-outside-toplevel

    # First: it writes whole steps, each with a copy of its inline block (#2102).
    stop = generated_body(server_stop.BLOCK)
    if args.server_stops:
        print(*server_stop.exact(ROOT, workflows_dir, stop), sep="\n")
        return 0
    stale = server_stop.sync(ROOT, workflows_dir, stop, check=args.check)
    return sync([workflows_dir, examples_dir], check=args.check) or stale


if __name__ == "__main__":
    sys.exit(main())

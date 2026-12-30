#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# For license details, see the repository root LICENSE file.
"""Merge kcov Cobertura XML reports from sharded BATS coverage runs.

kcov v43 does not merge bash coverage across separate invocations, so sharded
``reusable-test-shell.yml`` jobs each emit their own ``cov.xml`` /
``cobertura.xml``. This script unions those reports: every instrumented file
appears once, and each ``(file, line)`` keeps the maximum hit count seen in
any input. A file present in only one input is copied as-is.

The merged line-rate is recomputed as covered-lines / valid-lines (a line is
covered when hits > 0). The integer percent (rounded half-up) is printed to
stdout and written to ``GITHUB_OUTPUT`` as ``coverage-percent`` when that
file is set.

Every input goes through the validated reader (``cobertura_rates.py``, #1720),
which declares and fetches no entity. One malformed input, or one whose lines do
not add up to its root counts, stops the merge and the message names it. Do not
pass ``kcov --merge``; it yields empty bash coverage.

Usage:
    python3 scripts/ci/actions/merge-cobertura.py \\
        --output merged.xml shard0/cov.xml shard1/cov.xml
"""

# pylint: disable=invalid-name  # CLI script; hyphenated filename is the invocation contract

from __future__ import annotations

import argparse
import importlib
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib" / "testing"))
cobertura = importlib.import_module("cobertura_rates")


def _shown(path: Path) -> str:
    """Return the end of a path, fit for one log line without a runner command."""
    shown: str = cobertura.safe_name(str(path)[-200:])
    return shown


def _escape_xml(value: str) -> str:
    """Escape XML special characters for an attribute or text node.

    Args:
        value: Raw string.

    Returns:
        XML-safe string. ``&`` is escaped first.
    """
    escaped = value.replace("&", "&amp;")
    escaped = escaped.replace("<", "&lt;")
    escaped = escaped.replace(">", "&gt;")
    return escaped.replace('"', "&quot;")


def merge_line_hits(input_paths: list[Path]) -> dict[str, dict[int, int]]:
    """Union per-file line hits across Cobertura documents.

    Per ``(filename, line)`` the maximum hit count wins. A file that appears
    in only one input is included with that input's lines unchanged.

    Args:
        input_paths: Cobertura XML files (kcov ``cov.xml`` or
            ``cobertura.xml``).

    Returns:
        Mapping of filename to line-number → max hits.

    Raises:
        ValueError: When a report cannot be read or is malformed; the message
            names the file.
    """
    merged: dict[str, dict[int, int]] = {}
    for path in input_paths:
        try:
            report = cobertura.read_kcov(path)
        except (cobertura.Unreadable, OSError) as exc:
            reason = exc.strerror if isinstance(exc, OSError) else exc
            message = f"cannot parse Cobertura XML {_shown(path)}: {reason}"
            raise ValueError(message) from exc
        for filename, hits in report.hits.items():
            file_hits = merged.setdefault(filename, {})
            for number, count in hits.items():
                file_hits[number] = max(file_hits.get(number, 0), count)
    return merged


def coverage_percent(merged: dict[str, dict[int, int]]) -> int:
    """Return the merged line-rate as a rounded integer percent.

    Args:
        merged: Filename → line-number → hits mapping.

    Returns:
        Integer percent in ``[0, 100]``. Zero valid lines yields ``0``.
        Rounding is half-up so it matches awk ``printf '%.0f'`` used by
        ``parse-coverage``.
    """
    lines_covered, lines_valid = _coverage_counts(merged)
    if lines_valid == 0:
        return 0
    return int((lines_covered / lines_valid) * 100 + 0.5)


def _coverage_counts(merged: dict[str, dict[int, int]]) -> tuple[int, int]:
    """Count covered and valid lines across a merged hit map.

    Args:
        merged: Filename → line-number → hits mapping.

    Returns:
        A ``(lines_covered, lines_valid)`` pair. A line is covered when
        its hit count is greater than zero.
    """
    lines_covered = 0
    lines_valid = 0
    for file_hits in merged.values():
        lines_valid += len(file_hits)
        for count in file_hits.values():
            if count > 0:
                lines_covered += 1
    return lines_covered, lines_valid


def _coverage_header(
    line_rate: str,
    lines_covered: int,
    lines_valid: int,
    source: str,
) -> list[str]:
    """Build the XML preamble up to the opening ``<classes>`` element.

    Args:
        line_rate: Formatted overall line rate.
        lines_covered: Total number of covered lines.
        lines_valid: Total number of valid lines.
        source: Folder the filenames are relative to.

    Returns:
        The opening XML chunks.
    """
    return [
        '<?xml version="1.0" encoding="utf-8"?>',
        "".join(
            [
                "<coverage",
                f' line-rate="{line_rate}"',
                ' branch-rate="0"',
                f' lines-covered="{lines_covered}"',
                f' lines-valid="{lines_valid}"',
                ' version="lgtm-ci-merge-cobertura"',
                ">",
            ],
        ),
        f"<sources><source>{_escape_xml(source)}</source></sources>",
        "<packages>",
        "".join(
            [
                "<package",
                ' name="merged"',
                f' line-rate="{line_rate}"',
                ' complexity="0"',
                ">",
            ],
        ),
        "<classes>",
    ]


def _class_chunk(filename: str, file_hits: dict[int, int]) -> list[str]:
    """Build the ``<class>`` chunk for one merged file.

    Args:
        filename: File path as recorded by kcov.
        file_hits: Line-number → max hits for the file.

    Returns:
        Chunk list covering the class element and its lines.
    """
    file_total = len(file_hits)
    file_covered = sum(1 for count in file_hits.values() if count > 0)
    file_rate = f"{(file_covered / file_total) if file_total else 0:.4f}"
    escaped_name = _escape_xml(filename)
    escaped_basename = _escape_xml(Path(filename).name)
    chunks: list[str] = [
        "".join(
            [
                "<class",
                f' filename="{escaped_name}"',
                f' name="{escaped_basename}"',
                f' line-rate="{file_rate}"',
                ">",
            ],
        ),
        "<methods />",
        "<lines>",
    ]
    for number in sorted(file_hits):
        chunks.append(
            f'<line number="{number}" hits="{file_hits[number]}" />',
        )
    chunks.append("</lines></class>")
    return chunks


def write_cobertura(
    merged: dict[str, dict[int, int]],
    output_path: Path,
    source: str = ".",
) -> None:
    """Write a Cobertura document for the merged hit map.

    Args:
        merged: Filename → line-number → hits mapping.
        output_path: Destination XML path.
        source: Folder the filenames are relative to.
    """
    lines_covered, lines_valid = _coverage_counts(merged)
    line_rate = f"{(lines_covered / lines_valid) if lines_valid else 0:.4f}"

    chunks = _coverage_header(
        line_rate=line_rate,
        lines_covered=lines_covered,
        lines_valid=lines_valid,
        source=source,
    )
    for filename in sorted(merged):
        chunks.extend(_class_chunk(filename, merged[filename]))
    chunks.append("</classes></package></packages></coverage>")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text("\n".join(chunks) + "\n", encoding="utf-8")


def _emit_percent(percent: int | str) -> None:
    """Print the merged percent and append ``coverage-percent`` to GITHUB_OUTPUT.

    Args:
        percent: Rounded integer coverage percent, or ``"n/a"``.
    """
    print(percent)
    github_output = os.environ.get("GITHUB_OUTPUT", "")
    if github_output:
        with Path(github_output).open("a", encoding="utf-8") as handle:
            handle.write(f"coverage-percent={percent}\n")


def main(argv: list[str] | None = None) -> int:
    """Merge Cobertura inputs and write the combined report.

    Args:
        argv: Optional argument vector (defaults to ``sys.argv[1:]``).

    Returns:
        Process exit code: 0 on success, 2 on usage error, 1 on parse/write
        failure.
    """
    parser = argparse.ArgumentParser(
        description="Merge kcov Cobertura XML reports by max per-line hits.",
        epilog="See lgtm-ci#874. kcov v43 cannot merge bash coverage itself.",
    )
    parser.add_argument(
        "--output",
        required=True,
        help="Path to write the merged Cobertura XML.",
    )
    parser.add_argument(
        "inputs",
        nargs="+",
        help="Cobertura XML files to merge (cov.xml or cobertura.xml).",
    )
    args = parser.parse_args(argv)

    input_paths = [Path(raw) for raw in args.inputs]
    missing = [path for path in input_paths if not path.is_file()]
    if missing:
        names = ", ".join(_shown(path) for path in missing)
        print(
            f"[ERROR] input file(s) not found: {names}",
            file=sys.stderr,
        )
        return 2

    try:
        merged = merge_line_hits(input_paths)
        percent: int | str = coverage_percent(merged)
        # #1373: nothing instrumented is "n/a" under the not-applicable policy.
        if (
            os.environ.get("COVERAGE_ON_EMPTY", "fail") == "not-applicable"
            and _coverage_counts(merged)[1] == 0
        ):
            percent = "n/a"
        write_cobertura(
            merged=merged,
            output_path=Path(args.output),
        )
    except ValueError as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"[ERROR] cannot write merged coverage: {exc}", file=sys.stderr)
        return 1

    _emit_percent(percent)
    suffix = "" if percent == "n/a" else "%"
    print(f"[INFO] merged coverage: {percent}{suffix}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())

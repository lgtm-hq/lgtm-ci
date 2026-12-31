#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# For license details, see the repository root LICENSE file.
"""Write one report from the data files of coverage.py that are named, and no other.

coverage.py looks for data files itself. Since 7.14.0 every report first joins what
lies beside its data file as ``.coverage.*`` and deletes it, and ``combine`` writes
into the ``.coverage`` of the folder, or wherever ``data_file`` of the project says.
So files that nobody named were counted, and files of the caller were gone.

This works on copies in a folder of its own, where only the named files are. The
project's folder stays the working directory, because the settings and the source
files are there; ``COVERAGE_FILE`` overrules its ``data_file``.

Every named file is in the report, or there is none. ``combine`` only warns about a file
that it cannot read and joins the others. It deletes each file it used, a copy of
another one too, and leaves such a file where it is; coverage.py promises that since
before 7.4. So a copy that is left over is a file that the report would lack.

Usage:
    coverage_py_data.py {json,lcov,xml} OUTPUT FILE...
"""

from __future__ import annotations

import os
import shutil
import subprocess  # nosec B404 - runs the caller's own coverage command, no shell
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# pylint: disable=wrong-import-position
from workflow_command import escape_command_data  # noqa: E402

FORMS = ("json", "lcov", "xml")
#: No name that coverage.py takes for a part of its data file.
PART = "part-{}"


def write_report(form: str, output: str, files: Sequence[str]) -> int:
    """Write a report of the data files together.

    Args:
        form: The report command of coverage.py.
        output: Where the report goes.
        files: The data files, each from any folder.

    Returns:
        0 when the report is there and holds every file; else the exit code of
        coverage.py, or 1 when it left a file out.
    """
    with tempfile.TemporaryDirectory(prefix="lgtm-ci-coverage-") as folder:
        data = Path(folder) / ".coverage"
        if len(files) == 1:
            shutil.copyfile(files[0], data)
        else:
            parts = [str(data.with_name(PART.format(n))) for n in range(len(files))]
            for file, part in zip(files, parts, strict=True):
                shutil.copyfile(file, part)
            code = _coverage(data, "combine", "-q", *parts)
            pairs = zip(files, parts, strict=True)
            left = [file for file, part in pairs if Path(part).exists()]
            if left or code:
                return _refuse(left or files, code or 1)
            print(f"Joined {len(files)} data files", flush=True)
        code = _coverage(data, form, "-o", output)
        return _refuse(files, code) if code else 0


def _refuse(files: Sequence[str], code: int) -> int:
    """Name the files that coverage.py made no report of, and return the code."""
    names = escape_command_data(", ".join(files))
    print(
        "::error title=coverage data::coverage.py made no report of "
        f"{names}. Its own message is in the log",
        flush=True,
    )
    return code


def _coverage(data: Path, *arguments: str) -> int:
    """Run coverage.py on a data file and return its exit code."""
    env = os.environ | {"COVERAGE_FILE": str(data)}
    command = ["coverage", *arguments]
    return subprocess.run(command, env=env, check=False).returncode  # nosec B603 B607


def main(arguments: Sequence[str]) -> int:
    """Read the command line and write the report."""
    if len(arguments) < 3 or arguments[0] not in FORMS:
        print(__doc__, file=sys.stderr)
        return 2
    form, output, *files = arguments
    try:
        return write_report(form, output, files)
    except OSError as error:
        print(f"coverage_py_data.py: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

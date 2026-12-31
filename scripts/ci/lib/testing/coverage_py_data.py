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
        The exit code of coverage.py; 0 when the report is there.
    """
    with tempfile.TemporaryDirectory(prefix="lgtm-ci-coverage-") as folder:
        data = Path(folder) / ".coverage"
        if len(files) == 1:
            shutil.copyfile(files[0], data)
        else:
            parts = [str(data.with_name(PART.format(n))) for n in range(len(files))]
            for file, part in zip(files, parts, strict=True):
                shutil.copyfile(file, part)
            if code := _coverage(data, "combine", "-q", *parts):
                return code
            print(f"Joined {len(files)} data files: {', '.join(files)}", flush=True)
        return _coverage(data, form, "-o", output)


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

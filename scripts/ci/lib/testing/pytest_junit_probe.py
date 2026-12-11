#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# For license details, see the repository root LICENSE file.
"""Ask the caller's pytest where it will write its JUnit report (#1833).

``run-pytest.sh`` adds ``--junitxml=<file>`` so the parse step can read the
expected failures' marker reasons, but only when the caller has not asked for
a JUnit report already: pytest keeps one ``--junitxml`` and the last one
wins, so a second option would silently replace the caller's file. The
caller's option can come from the command line (``extra-args``),
``PYTEST_ADDOPTS``, the ``addopts`` of whichever configuration file pytest
picks (``-c``, ``-o addopts=...``, the file search pytest does itself) or a
conftest that edits the arguments. Rather than copy pytest's rules, this
probe lets pytest parse exactly the arguments of the real run and reads the
result.

Usage: ``uv run --frozen python -I pytest_junit_probe.py OUT_FILE ARGS...``

It runs ``pytest.main(ARGS)`` with one in-memory hook object that answers
``pytest_cmdline_main`` first and returns 0, so pytest stops after parsing:
plugins and the initial conftest files load as they do in the real run, but
``pytest_configure`` never runs, nothing is collected and no test runs. It
is never registered in the real test run. ``OUT_FILE`` receives one JSON
object:

- ``{"state": "caller", "path": "<absolute path>"}``: the caller asked for a
  JUnit report at that path, resolved the way pytest's own ``LogXML`` does it
  (``~`` and ``$VAR`` expanded, relative to the working directory);
- ``{"state": "none"}``: no JUnit report was asked for;
- ``{"state": "unavailable"}``: pytest has no ``--junitxml`` option (the
  caller disabled the plugin with ``-p no:junitxml``).

When pytest cannot parse the arguments (a usage error, a conftest that
fails to import) ``OUT_FILE`` is not written and the exit status is pytest's.

Runs on the caller's interpreter, which may be older than 3.11: the
standard library and the caller's own pytest only. ``python -I`` keeps the
tooling directory off ``sys.path``; ``PYTHONPATH``, which ``-I`` ignores and
the real ``pytest`` honours, is put back so the same conftest files import.
"""

from __future__ import annotations

import json
import os
import sys
from typing import Any

import pytest

USAGE_EXIT = 2


class Probe:
    """pytest hook object that records the parsed ``--junitxml`` and stops."""

    #: The answer, set once pytest has parsed the arguments.
    answer: dict[str, str] | None = None

    @pytest.hookimpl(tryfirst=True)
    def pytest_cmdline_main(self, config: Any) -> int:
        """Record the JUnit report option and end the session before it starts.

        Args:
            config: The parsed pytest configuration of the real arguments.

        Returns:
            0, which pytest's first-result hook takes as the session's exit
            status, so no other ``pytest_cmdline_main`` runs.
        """
        if not hasattr(config.option, "xmlpath"):
            self.answer = {"state": "unavailable"}
        elif config.option.xmlpath:
            path = log_xml_path(config.option.xmlpath)
            self.answer = {"state": "caller", "path": path}
        else:
            self.answer = {"state": "none"}
        return 0

    def write(self, out_file: str) -> bool:
        """Write the answer to ``out_file`` as one JSON line.

        Args:
            out_file: The file ``run-pytest.sh`` reads the answer from.

        Returns:
            False when pytest never reached ``pytest_cmdline_main``.
        """
        if self.answer is None:
            return False
        with open(out_file, "w", encoding="utf-8") as handle:
            json.dump(self.answer, handle)
            handle.write("\n")
        return True


def log_xml_path(xmlpath: str) -> str:
    """Return the file pytest's ``LogXML`` writes for ``xmlpath``.

    Args:
        xmlpath: The ``--junitxml`` value as pytest parsed it.

    Returns:
        The absolute, normalised path, with ``~`` and ``$VAR`` expanded.
    """
    expanded = os.path.expanduser(os.path.expandvars(xmlpath))
    return os.path.normpath(os.path.abspath(expanded))


def restore_pythonpath() -> None:
    """Put ``PYTHONPATH`` entries on ``sys.path`` as the ``pytest`` script has them."""
    raw = os.environ.get("PYTHONPATH", "")
    entries = [entry for entry in raw.split(os.pathsep) if entry]
    sys.path[1:1] = [entry for entry in entries if entry not in sys.path]


def main(argv: list[str]) -> int:
    """Probe the arguments and write the answer.

    Args:
        argv: ``OUT_FILE`` followed by the pytest arguments of the real run.

    Returns:
        0 when ``OUT_FILE`` was written, else pytest's exit status (2 on a
        usage error of this script).
    """
    if not argv:
        sys.stderr.write("usage: pytest_junit_probe.py OUT_FILE [PYTEST_ARGS...]\n")
        return USAGE_EXIT
    out_file, pytest_args = argv[0], argv[1:]
    restore_pythonpath()
    probe = Probe()
    status = int(pytest.main(pytest_args, plugins=[probe]))
    if status != 0:
        return status
    return 0 if probe.write(out_file) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

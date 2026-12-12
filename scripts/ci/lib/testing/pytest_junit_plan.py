#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# For license details, see the repository root LICENSE file.
"""Decide from text alone whether run-pytest adds its own JUnit report (#1833).

``run-pytest.sh`` adds ``--junitxml`` so the parse step can read the expected
failures' marker reasons. pytest keeps one ``--junitxml`` (the last wins), so a
second option would replace a caller's own report. This script decides,
without running any of the caller's code, whether that is safe. It only reads
text: the pytest arguments, ``PYTEST_ADDOPTS``, every ``@argfile`` named in
them (one argument per line, as pytest's parser reads it), the file given
with ``-c``/``--config-file`` and every pytest configuration file
(``CONFIG_NAMES``) in the working directory, in the directory of each path
argument, and in all their parents. This includes argfiles in config addopts.

Usage: ``python3 -I pytest_junit_plan.py [PYTEST_ARGS...]``, run in the
working directory of the test run. It prints one JSON object:

- ``{"plan": "add"}``: none of ``MARKERS`` appears anywhere, so the run may
  add ``--junitxml`` (and choose the JUnit family of its own report);
- ``{"plan": "caller", "path": "<absolute path>"}``: the caller asks for a
  JUnit report, and the only mentions are ``--junitxml``/``--junit-xml``
  options in the arguments, ``PYTEST_ADDOPTS`` or an argfile, so the path is
  known; it is resolved the way pytest's ``LogXML`` resolves it;
- ``{"plan": "none", "why": "<reason>"}``: anything else, including any doubt
  (a mention in a configuration file, a file that cannot be read, a
  ``junit_family`` setting). Nothing is added and the reasons come from the
  JSON report.

What it deliberately does not see: an option a plugin or a conftest adds while
pytest runs. Set ``junit-reasons: false`` in that case to preserve both
the project's report path and its JUnit family.

Runs as ``python3 -I`` on any runner ``python3`` (3.10 on ubuntu-22.04):
standard library only. The exit status is 0 whenever a line was printed.
"""

from __future__ import annotations

import configparser
import json
import os
import re
import shlex
import sys
from pathlib import Path

if sys.version_info >= (3, 11):
    from tomllib import loads as TOML_LOADS
else:
    TOML_LOADS = None

#: Text whose presence means the caller may already configure JUnit output.
MARKERS = ("junitxml", "junit-xml", "junit_family")
#: The --junitxml spellings pytest accepts (it allows no abbreviation).
JUNIT_OPTIONS = ("--junitxml", "--junit-xml")
#: The configuration files pytest searches for, in any version.
CONFIG_NAMES = (
    "pytest.toml",
    ".pytest.toml",
    "pytest.ini",
    ".pytest.ini",
    "pyproject.toml",
    "tox.ini",
    "setup.cfg",
)
CONFIG_OPTIONS = ("-c", "--config-file", "--inifile")
# Only pytest's no-argument short flags can precede -c in a bundle.
# For example, -qcFILE selects FILE but -rcFILE gives cFILE to -r.
CONFIG_BUNDLE = re.compile(r"^-[xsvqlVh]+c")
#: Nested argfiles are followed this deep, then the plan is "none".
MAX_ARGFILE_DEPTH = 8
MAX_FILE_BYTES = 8 * 1024 * 1024


class Doubt(Exception):
    """The text cannot be read with certainty; nothing is added."""


def _read(path: Path) -> str:
    """Return a file's text, or raise ``Doubt`` when it cannot be read.

    Args:
        path: The file to read.

    Returns:
        Its text; bytes that are not UTF-8 are replaced, never dropped.

    Raises:
        Doubt: The file is missing, unreadable or too large.
    """
    try:
        if path.stat().st_size > MAX_FILE_BYTES:
            raise Doubt(f"{path} is too large to read")
        return path.read_bytes().decode("utf-8", errors="replace")
    except OSError as error:
        raise Doubt(f"{path} cannot be read ({error.strerror})") from error


def expand_argfiles(args: list[str], cwd: Path, depth: int = 0) -> list[str]:
    """Return ``args`` with every ``@file`` replaced by the file's lines.

    Args:
        args: Arguments as pytest receives them.
        cwd: The working directory of the run, which relative argfiles name.
        depth: Nesting level of the current argfile.

    Returns:
        The arguments pytest parses, argfiles expanded in place.

    Raises:
        Doubt: An argfile cannot be read or nests too deep.
    """
    expanded: list[str] = []
    for arg in args:
        if not arg.startswith("@"):
            expanded.append(arg)
            continue
        if depth >= MAX_ARGFILE_DEPTH:
            raise Doubt(f"argfile {arg} nests more than {MAX_ARGFILE_DEPTH} deep")
        lines = _read(cwd / arg[1:]).splitlines()
        expanded.extend(expand_argfiles(lines, cwd, depth + 1))
    return expanded


def config_files(args: list[str], cwd: Path) -> list[Path]:
    """Return the configuration files pytest could read for ``args``.

    Args:
        args: The expanded arguments (``PYTEST_ADDOPTS`` first).
        cwd: The working directory of the run.

    Returns:
        Every existing file named in ``CONFIG_NAMES`` in ``cwd``, in the
        directory of each path argument and in all their parents, and every
        file given with ``-c``.
    """
    starts = [cwd]
    for arg in args:
        if not arg.startswith("-"):
            candidate = cwd / arg.split("::", 1)[0]
            if candidate.exists():
                starts.append(candidate if candidate.is_dir() else candidate.parent)
    found: list[Path] = []
    seen: set[Path] = set()
    for start in starts:
        resolved = start.resolve()
        for directory in (resolved, *resolved.parents):
            if directory in seen:
                continue
            seen.add(directory)
            candidates = [directory / name for name in CONFIG_NAMES]
            found.extend(path for path in candidates if path.is_file())
    return found + _explicit_configs(args=args, cwd=cwd)


def _explicit_configs(args: list[str], cwd: Path) -> list[Path]:
    """Collect explicit config paths before the option terminator.

    Args:
        args: The expanded pytest arguments.
        cwd: The working directory of the run.

    Returns:
        Paths from separate, attached and equals forms of the option.
    """
    paths: list[Path] = []
    for index, raw in enumerate(args):
        if raw == "--":
            break
        arg = CONFIG_BUNDLE.sub("-c", raw)
        name, sep, value = arg.partition("=")
        if name in CONFIG_OPTIONS and sep:
            paths.append(cwd / value)
        elif arg in CONFIG_OPTIONS and index + 1 < len(args):
            paths.append(cwd / args[index + 1])
        elif arg.startswith("-c") and len(arg) > 2:
            paths.append(cwd / arg[2:])
    return paths


def _toml_addopts(text: str, path: Path) -> list[str]:
    """Read pytest's native TOML and legacy ini_options argument forms.

    Args:
        text: Contents of the TOML file.
        path: Configuration file name for diagnostics and table selection.

    Returns:
        Arguments before argfile expansion.

    Raises:
        Doubt: The runner cannot safely read the TOML arguments.
    """
    if TOML_LOADS is None:
        raise Doubt(f"cannot check TOML argfiles in {path} without tomllib")
    data = TOML_LOADS(text)
    if path.name in ("pytest.toml", ".pytest.toml"):
        settings = data.get("pytest", {})
    else:
        settings = data.get("tool", {}).get("pytest", {})
        settings = settings.get("ini_options", settings)
    value = settings.get("addopts", [])
    if isinstance(value, str):
        return shlex.split(value)
    if isinstance(value, list) and all(isinstance(arg, str) for arg in value):
        return value
    raise Doubt(f"cannot read addopts in {path}")


def _config_mentions_junit(path: Path, cwd: Path) -> bool:
    """Check the file itself and expand argfiles named by its addopts.

    Args:
        path: A possible pytest configuration file.
        cwd: The working directory pytest resolves argfiles against.

    Returns:
        Whether the configuration could set JUnit options.
    """
    text = _read(path)
    if any(marker in text for marker in MARKERS):
        return True
    if "addopts" not in text or not any(s in text for s in ("@", r"\u", r"\U")):
        return False
    if path.suffix == ".toml":
        args = _toml_addopts(text=text, path=path)
    else:
        parser = configparser.ConfigParser(interpolation=None, strict=False)
        parser.read_string(text, source=str(path))
        section = "tool:pytest" if path.suffix == ".cfg" else "pytest"
        args = shlex.split(parser.get(section, "addopts", fallback=""))
    expanded = expand_argfiles(args=args, cwd=cwd)
    return any(marker in arg for arg in expanded for marker in MARKERS)


def log_xml_path(value: str, cwd: Path) -> str:
    """Return the file pytest's ``LogXML`` writes for ``--junitxml=value``.

    Args:
        value: The option's value.
        cwd: The working directory of the run.

    Returns:
        The absolute, normalised path, with ``~`` and ``$VAR`` expanded.
    """
    expanded = os.path.expanduser(os.path.expandvars(value))
    return os.path.normpath(os.path.join(str(cwd), expanded))


def caller_path(args: list[str], cwd: Path) -> str | None:
    """Return the caller's report path when every mention is a plain option.

    Args:
        args: The expanded arguments in pytest's order (``PYTEST_ADDOPTS``
            first); the last option wins, as in pytest.
        cwd: The working directory of the run.

    Returns:
        The path of the last ``--junitxml`` option, or None when a mention
        is not such an option (``-o addopts=...``, a value-less option).
        Nothing after ``--`` is an option: pytest reads it as a path.
    """
    path: str | None = None
    index = 0
    while index < len(args):
        arg = args[index]
        if arg == "--":
            break
        name, has_value, value = arg.partition("=")
        if name in JUNIT_OPTIONS and has_value:
            path = log_xml_path(value, cwd)
        elif arg in JUNIT_OPTIONS:
            if index + 1 >= len(args):
                return None
            index += 1
            path = log_xml_path(args[index], cwd)
        elif any(marker in arg for marker in MARKERS):
            return None
        index += 1
    return path


def overrides_addopts(args: list[str]) -> bool:
    """Tell whether an option replaces ``addopts`` (``-o addopts=...``).

    Its value is a second command line that may name a report or an
    argfile, so nothing about the run's JUnit options is certain.

    Args:
        args: The expanded arguments in pytest's order.

    Returns:
        True for ``-o``, ``-oKEY=...``, ``--override-ini KEY=...`` or
        ``--override-ini=KEY=...`` before any ``--`` whose key is ``addopts``.
    """
    previous = ""
    for arg in args:
        if arg == "--":
            break
        value = ""
        if previous in ("-o", "--override-ini"):
            value = arg
        elif arg.startswith("--override-ini="):
            value = arg.partition("=")[2]
        elif arg.startswith("-o") and not arg.startswith("--"):
            value = arg[2:]
        if value.partition("=")[0].strip() == "addopts":
            return True
        previous = arg
    return False


def plan(args: list[str], addopts: str, cwd: Path) -> dict[str, str]:
    """Decide what the run does about its JUnit report.

    Args:
        args: The pytest arguments of the run, without a ``--junitxml`` of ours.
        addopts: The ``PYTEST_ADDOPTS`` value.
        cwd: The working directory of the run.

    Returns:
        The plan object described in the module docstring.
    """
    try:
        expanded = expand_argfiles(shlex.split(addopts) + args, cwd)
        if overrides_addopts(expanded):
            raise Doubt("an addopts override (-o addopts=...) in the arguments")
        mentioned_in = [
            str(path)
            for path in config_files(expanded, cwd)
            if _config_mentions_junit(path=path, cwd=cwd)
        ]
    except (Doubt, ValueError, configparser.Error) as error:
        return {"plan": "none", "why": str(error)}
    in_arguments = any(marker in arg for arg in expanded for marker in MARKERS)
    if not mentioned_in and not in_arguments:
        return {"plan": "add"}
    if mentioned_in:
        files = ", ".join(mentioned_in)
        return {"plan": "none", "why": f"JUnit settings in {files}"}
    path = caller_path(expanded, cwd)
    if path is None or "\n" in path or "\r" in path:
        return {"plan": "none", "why": "JUnit settings in the arguments"}
    return {"plan": "caller", "path": path}


def printable(text: str) -> str:
    """Return ``text`` with every control character replaced by ``?``.

    Args:
        text: A reason that may quote a caller's file name.

    Returns:
        Text safe to print on one log line.
    """
    return "".join("?" if _is_control(char) else char for char in text)


def _is_control(char: str) -> bool:
    """Return whether ``char`` is an ASCII control character.

    Args:
        char: One character.

    Returns:
        True for U+0000 to U+001F and U+007F.
    """
    return ord(char) < 0x20 or ord(char) == 0x7F


def main(argv: list[str]) -> int:
    """Print the plan for the arguments in ``argv``.

    Args:
        argv: The pytest arguments of the run.

    Returns:
        0.
    """
    result = plan(argv, os.environ.get("PYTEST_ADDOPTS", ""), Path.cwd())
    if "why" in result:
        result["why"] = printable(result["why"])
    sys.stdout.write(json.dumps(result) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

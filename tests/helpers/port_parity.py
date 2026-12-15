# SPDX-License-Identifier: MIT
"""Compare a trusted Bash entry point with its Python port on a fixture tree.

Define a Port beside its pytest cases and pass it to assert_port_parity for
each fixture. Use synthetic inputs only. The gh and curl recorders on PATH
return success with empty output. Direct network access is outside their scope.
"""

import json
import os
import shutil
import subprocess
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

_COMMAND_FILES = ("GITHUB_OUTPUT", "GITHUB_STEP_SUMMARY")


@dataclass(frozen=True)
class Difference:
    """Allow only this exact transition on one channel for a documented reason."""

    channel: str
    bash: object
    python: object
    reason: str = ""

    def __post_init__(self) -> None:
        """Reject undocumented exceptions even on cases that happen to match."""
        if not isinstance(self.reason, str) or not self.reason.strip():
            raise ValueError(f"{self.channel} requires a nonblank reason")


@dataclass(frozen=True)
class Port:
    """Keep the original, replacement and their permitted changes together."""

    bash: Path
    python: Path
    differences: Sequence[Difference] = ()


def _prepare(root: Path, fixture_dir: Path, env: Mapping[str, str]) -> dict[str, str]:
    """Build fresh inputs at the same absolute paths for both subprocesses."""
    workspace = root / "workspace"
    shutil.copytree(fixture_dir, workspace, symlinks=True)
    tools = root / "bin"
    tools.mkdir()
    (tools / "python3").symlink_to(sys.executable)
    for tool in ("gh", "curl"):
        recorder = tools / tool
        shutil.copyfile(Path(__file__).with_name("record_port_call.py"), recorder)
        recorder.chmod(0o700)
    (root / "calls").touch()
    (root / "home").mkdir()
    (root / "tmp").mkdir()
    environment = {
        **env,
        "PATH": f"{tools}{os.pathsep}{os.defpath}",
        "HOME": str(root / "home"),
        "TMPDIR": str(root / "tmp"),
        "GITHUB_WORKSPACE": str(workspace),
        "LC_ALL": "C",
        "TZ": "UTC",
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    for name in _COMMAND_FILES:
        (root / name).touch()
        environment[name] = str(root / name)
    return environment


def _run(
    root: Path, command: list[str], fixture_dir: Path, env: Mapping[str, str]
) -> dict[str, object]:
    """Capture bytes without decoding streams or normalizing newlines."""
    environment = _prepare(root, fixture_dir, env)
    result = subprocess.run(
        command,
        cwd=environment["GITHUB_WORKSPACE"],
        env=environment,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        check=False,
        timeout=30,
    )
    calls = (root / "calls").read_text(encoding="utf-8").splitlines()
    snapshot: dict[str, object] = {
        "exit_code": result.returncode,
        "stdout": result.stdout,
        "stderr": result.stderr,
        "calls": [(argv, bytes.fromhex(data)) for argv, data in map(json.loads, calls)],
    }
    for name in _COMMAND_FILES:
        path = root / name
        snapshot[name] = path.read_bytes() if path.exists() else None
    for directory in ("workspace", "home", "tmp"):
        for path in (root / directory).rglob("*"):
            key = str(path.relative_to(root))
            if path.is_symlink():
                snapshot[key] = ("symlink", os.readlink(path))
            elif path.is_file():
                snapshot[key] = path.read_bytes()
    return snapshot


def assert_port_parity(
    port: Port,
    fixture_dir: Path,
    *,
    args: Sequence[str] = (),
    env: Mapping[str, str] | None = None,
) -> dict[str, object]:
    """Run both scripts, report all undeclared changes and return the Bash baseline.

    Pass entry points outside the fixture directory. Each gets the same arguments
    and explicit environment additions in a fresh copy of the fixture. File keys
    are relative to workspace/, home/ or tmp/ and a missing file is None.
    Calls are ordered pairs of argv (including tool name) and raw stdin bytes.
    """
    with TemporaryDirectory() as temp:
        root = Path(temp).resolve() / "run"
        original = ["bash", str(port.bash.resolve()), *args]
        replacement = [sys.executable, "-B", str(port.python.resolve()), *args]
        old = _run(root, original, fixture_dir, env or {})
        shutil.rmtree(root)
        new = _run(root, replacement, fixture_dir, env or {})

    errors = []
    for key in sorted(old.keys() | new.keys()):
        before, after = old.get(key), new.get(key)
        if before == after:
            continue
        if any(
            (item.channel, item.bash, item.python) == (key, before, after)
            for item in port.differences
        ):
            continue
        errors.append(f"{key}: Bash={before!r}, Python={after!r}")
    if errors:
        raise AssertionError("Undeclared port differences:\n" + "\n".join(errors))
    return old

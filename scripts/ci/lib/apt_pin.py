#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# For license details, see the repository root LICENSE file.
"""Write the runner's apt mirror list with only hosts egress allows (#1993).

GitHub's Ubuntu images read every Ubuntu suite, ``-security`` included,
through ``mirror+file:/etc/apt/apt-mirrors.txt``, and that list depends on
the cloud the runner lands in. On Azure it names
``http://azure.archive.ubuntu.com/ubuntu``; on AWS it names a regional mirror
such as ``http://us-west-2.ec2.archive.ubuntu.com/ubuntu``, then
``https://archive.ubuntu.com`` and ``https://security.ubuntu.com``. Under
block-mode egress an allow list without those exact hosts and ports has
harden-runner refuse every connection, so an apt call that does not go
through ``apt_helper.py`` (``playwright install --with-deps`` in a caller's
own test command) fails on AWS runners and passes on Azure ones
(ai-skills run 51021784443: attempt 1 in us-west-2 failed, attempt 2 in
eastus passed).

This module builds the replacement list. It uses the same proof and the
same host order as the helper's archive list (``apt_mirrors.load_policy``,
``MirrorPolicy.candidates``): harden-runner's agent configuration must
prove ``egress_policy: block``, and only the allowed
``https://archive.ubuntu.com``, ``http://azure.archive.ubuntu.com`` and
``http://archive.ubuntu.com`` hosts are listed, in that order. The image
already serves ``-security`` from this one list, and those hosts carry
byte-identical signed ``-security`` pockets (docs/contract/apt.md).

Only a stock list is replaced: every entry must be an ``http(s)`` URI on
``archive.ubuntu.com``, ``security.ubuntu.com`` or a ``*.archive.ubuntu.com``
host (``azure.archive``, ``<region>.ec2.archive``), on the ``/ubuntu`` path,
with no user, password, port, query or fragment (``stock_mirror_host``). A
list with any other entry (a Debian, private or credentialed mirror) is the
runner owner's and stays as it is. Log lines name only the validated hosts
of the old list, never its raw lines, which could carry credentials.

``scripts/ci/actions/pin-apt-mirrors.sh`` installs the result as root. This
module only reads the current list and writes the new one to ``--output``.

Usage:
    python3 -I scripts/ci/lib/apt_pin.py --mirror-file PATH --output PATH

Exit codes:
    0 - the list at ``--output`` should replace ``--mirror-file``; one log
        line on stdout names the old (validated) and new hosts
    3 - nothing to pin; one log line on stdout says why
    2 - usage error

Loaded under ``python3 -I`` on any runner ``python3`` (3.10 on
``ubuntu-22.04``): standard library only.
"""

from __future__ import annotations

import argparse
import os
import platform
import re
import stat
import sys
from collections.abc import Sequence
from pathlib import Path

try:
    import apt_mirrors
except ImportError:  # python3 -I leaves this lib/ directory off sys.path
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import apt_mirrors
import apt_failover  # importable once apt_mirrors is: same directory

EXIT_PIN = 0
EXIT_USAGE = 2
EXIT_UNCHANGED = 3
# Upper bound of the image's mirror list read; the real one is under 200 bytes.
MAX_MIRROR_FILE_BYTES = 1 << 16
# Paths of the image's stock Ubuntu archive mirror entries.
STOCK_PATHS = frozenset({"/ubuntu", "/ubuntu/"})
# One lower-case DNS label; a stock mirror host is made of these only.
_HOST_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")


def mirror_uris(text: str) -> list[str]:
    """Return the URIs of a mirror list, in file order.

    Args:
        text: The list. One URI per line; empty and ``#`` lines are skipped,
            and a tab starts the line's tags (``apt-transport-mirror(1)``).

    Returns:
        The URIs, without tags.
    """
    uris = []
    for line in text.splitlines():
        uri = line.split("\t", 1)[0].strip()
        if uri and not uri.startswith("#"):
            uris.append(uri)
    return uris


def stock_mirror_host(uri: str) -> str | None:
    """Return the host of a stock hosted-runner Ubuntu archive mirror URI.

    GitHub's Ubuntu images list ``http://azure.archive.ubuntu.com/ubuntu/``
    (then ``https://archive.ubuntu.com/ubuntu/`` and
    ``https://security.ubuntu.com/ubuntu/``) on Azure and
    ``http://<region>.ec2.archive.ubuntu.com/ubuntu/`` first on AWS.

    Args:
        uri: One entry of the mirror list, without tags.

    Returns:
        The host, or None when ``uri`` is anything else: another host,
        scheme or path, a host with upper-case or other characters, or a
        URI with a user, password, port, query or fragment.
    """
    parsed = apt_failover.split_uri(uri)
    if parsed is None:
        return None
    parts, port = parsed
    if parts.scheme not in apt_mirrors.PORTS or parts.path not in STOCK_PATHS:
        return None
    if any(value is not None for value in (port, parts.username, parts.password)):
        return None
    if parts.query or parts.fragment or "?" in uri or "#" in uri:
        return None
    host = parts.netloc
    if not all(_HOST_LABEL.fullmatch(label) for label in host.split(".")):
        return None
    return host if apt_mirrors.is_archive_host(host) else None


def stock_hosts(uris: Sequence[str]) -> list[str] | None:
    """Return the distinct hosts of a stock list, or None for any other list.

    Args:
        uris: ``mirror_uris`` of the list.

    Returns:
        The hosts in first-seen order, or None when the list is empty or any
        entry fails ``stock_mirror_host``.
    """
    hosts: list[str] = []
    for uri in uris:
        host = stock_mirror_host(uri)
        if host is None:
            return None
        if host not in hosts:
            hosts.append(host)
    return hosts or None


def plan(
    current: str,
    config: Path,
    machine: str,
) -> tuple[bytes | None, str]:
    """Return the new mirror list and the log line.

    Args:
        current: The image's mirror list.
        config: harden-runner's agent configuration.
        machine: ``platform.machine()``.

    Returns:
        The new list, or None when nothing is pinned, and the log line. The
        line names the old list's hosts only once every entry is validated,
        and otherwise only counts entries, so no raw entry is ever logged.
    """
    policy, note = apt_mirrors.load_policy(config=config, machine=machine)
    if policy is None:
        return None, f"apt mirror list left as it is: {note}"
    _, targets = policy.candidates(suite="", path=apt_mirrors.ARCHIVE_PATH)
    if not targets:
        return None, "apt mirror list left as it is: no allowed archive host"
    old = mirror_uris(current)
    if not old:
        return None, "apt mirror list left as it is: it names no mirror"
    hosts = stock_hosts(old)
    if hosts is None:
        unknown = sum(stock_mirror_host(uri) is None for uri in old)
        verb = "is" if unknown == 1 else "are"
        return None, (
            f"apt mirror list left as it is: {unknown} of its {len(old)}"
            f" entries {verb} not a stock Ubuntu archive mirror"
            " (a custom list is the runner owner's)"
        )
    data = apt_failover.list_bytes(targets)
    if old == targets and current.encode("utf-8") == data:
        return None, f"apt mirror list already names {', '.join(targets)}"
    line = (
        f"pinned the apt mirror list to {', '.join(targets)}"
        f" (allowed archive hosts from {config}); it named {', '.join(hosts)}"
    )
    return data, line


def _read_mirror_file(path: Path) -> str:
    """Return the image's mirror list, refusing anything but a small file.

    Opened like ``apt_mirrors.read_config``: without following a symlink and
    with ``O_NONBLOCK``, so a FIFO or device at the path is refused by the
    ``fstat`` check instead of blocking the step, in any egress mode.

    Raises:
        OSError: When the path is not a regular file, is too large or cannot
            be read.
    """
    flags = (
        os.O_RDONLY
        | os.O_NONBLOCK
        | getattr(os, "O_NOFOLLOW", 0)
        | getattr(os, "O_CLOEXEC", 0)
    )
    fd = os.open(path, flags)
    chunks: list[bytes] = []
    size = 0
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise OSError(f"{path} is not a regular file")
        while size <= MAX_MIRROR_FILE_BYTES:
            chunk = os.read(fd, MAX_MIRROR_FILE_BYTES + 1 - size)
            if not chunk:
                break
            chunks.append(chunk)
            size += len(chunk)
    finally:
        os.close(fd)
    if size > MAX_MIRROR_FILE_BYTES:
        raise OSError(f"{path} is larger than {MAX_MIRROR_FILE_BYTES} bytes")
    return b"".join(chunks).decode("utf-8", errors="replace")


def main(argv: Sequence[str] | None = None) -> int:
    """Write the pinned list to ``--output`` when one is due.

    Args:
        argv: Command-line arguments (defaults to ``sys.argv[1:]``).

    Returns:
        ``EXIT_PIN``, ``EXIT_UNCHANGED`` or ``EXIT_USAGE``.
    """
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--mirror-file", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    try:
        args = parser.parse_args(argv)
    except SystemExit as error:
        return EXIT_USAGE if error.code not in (0, None) else EXIT_PIN
    # LGTM_CI_APT_EGRESS_CONFIG and LGTM_CI_APT_MACHINE are test hooks only,
    # shared with apt_helper.py; never set them in a workflow.
    config = Path(
        os.environ.get("LGTM_CI_APT_EGRESS_CONFIG") or apt_mirrors.AGENT_CONFIG,
    )
    machine = os.environ.get("LGTM_CI_APT_MACHINE") or platform.machine()
    try:
        current = _read_mirror_file(args.mirror_file)
    except OSError as error:
        print(f"[apt] apt mirror list left as it is: cannot read it ({error})")
        return EXIT_UNCHANGED
    data, line = plan(current=current, config=config, machine=machine)
    print(f"[apt] {line}")
    if data is None:
        return EXIT_UNCHANGED
    args.output.write_bytes(data)
    return EXIT_PIN


if __name__ == "__main__":
    sys.exit(main())

# SPDX-License-Identifier: MIT
"""Gates that decide whether the squash message check can run at all (#1797).

``scripts/ci/actions/compose_squash_message.py`` asks these two questions before it
reads anything from the API: does the repository have a commitlint config (without
one lintro skips too, and nothing else is worth saying), and does the job's egress
allow-list let the lintro image be pulled. Standard library only.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

CONFIG_GLOBS = ("commitlint.config.*", ".commitlintrc*")
PACKAGE_YAML_KEY = re.compile(r"^commitlint[ \t]*:", re.MULTILINE)


def package_json_has_commitlint(path: Path) -> bool:
    """Tell whether ``package.json`` has a top-level ``commitlint`` key.

    A dependency that is named commitlint is not one. An unreadable file counts as
    a yes, so commitlint itself decides.

    Args:
        path: The ``package.json`` file.

    Returns:
        True when the key is there, or the file cannot be read or parsed.
    """
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return True
    return not isinstance(data, dict) or "commitlint" in data


def has_commitlint_config(root: Path) -> bool:
    """Tell whether a checkout has a commitlint configuration.

    Mirrors ``scripts/ci/lib/commitlint_config.sh``, which the validate script
    uses, and the patterns are broader than lintro's native-config list so a new
    file extension is never skipped by mistake: ``commitlint.config.*``,
    ``.commitlintrc*``, or a ``commitlint`` key in ``package.json`` or
    ``package.yaml``.

    Args:
        root: The repository checkout.

    Returns:
        True when commitlint would find a configuration there.
    """
    for pattern in CONFIG_GLOBS:
        if any(found.exists() for found in root.glob(pattern)):
            return True
    package_json = root / "package.json"
    if package_json.is_file() and package_json_has_commitlint(package_json):
        return True
    package_yaml = root / "package.yaml"
    if package_yaml.is_file():
        try:
            text = package_yaml.read_text(encoding="utf-8")
        except (OSError, ValueError):
            return False
        return bool(PACKAGE_YAML_KEY.search(text))
    return False


def split_endpoint(endpoint: str) -> tuple[str, str]:
    """Split an allow-list entry into its host and port.

    Args:
        endpoint: ``host:port``, or a bare host.

    Returns:
        The host and the port; the port is empty for a bare host.
    """
    host, _, port = endpoint.rpartition(":")
    return (host, port) if host else (port, "")


def endpoint_covers(entry: str, required: str) -> bool:
    """Tell whether one allow-list entry admits one required host.

    An entry covers a host when they are equal, or when the entry is a
    leading-wildcard host (``*.githubusercontent.com:443``) on the same port and the
    host has at least one label in front of that suffix.

    Args:
        entry: An allow-list entry, ``host:port``.
        required: The ``host:port`` that must be reachable.

    Returns:
        True when the entry lets the host through.
    """
    if entry == required:
        return True
    entry_host, entry_port = split_endpoint(entry)
    host, port = split_endpoint(required)
    if not entry_host.startswith("*.") or entry_port != port:
        return False
    suffix = entry_host[1:]
    return host.endswith(suffix) and len(host) > len(suffix)


def is_allowed(host: str, allowed: list[str]) -> bool:
    """Tell whether any allow-list entry admits a host.

    Args:
        host: The required ``host:port``.
        allowed: The allow-list entries.

    Returns:
        True when at least one entry covers the host.
    """
    return any(endpoint_covers(entry, host) for entry in allowed)


def missing_endpoints(env: dict[str, str]) -> list[str]:
    """List the image hosts the job's egress allow-list lacks.

    The hosts the lintro image pull needs are the ones ``github-packages`` adds to
    ``github-minimal``. Without ``PACKAGES_ENDPOINTS`` nothing is known about them,
    so nothing is reported missing. A wildcard entry in the allow-list covers the
    hosts it matches (see ``endpoint_covers``).

    Args:
        env: The environment: ``EFFECTIVE_ENDPOINTS`` (the allow-list given to
            harden-runner), ``BASE_ENDPOINTS`` and ``PACKAGES_ENDPOINTS``.

    Returns:
        The required hosts absent from the allow-list, sorted.
    """
    required = set(env.get("PACKAGES_ENDPOINTS", "").split()) - set(
        env.get("BASE_ENDPOINTS", "").split()
    )
    allowed = env.get("EFFECTIVE_ENDPOINTS", "").split()
    return sorted(host for host in required if not is_allowed(host, allowed))

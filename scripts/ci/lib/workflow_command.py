# SPDX-License-Identifier: MIT
"""Escape data interpolated into GitHub Actions workflow commands."""

import re

# Keep these two substitutions in sync with request_detail in annotation.sh.
_ADDRESS = re.compile(
    r'([A-Za-z][A-Za-z0-9+.-]*://)([^\s"/?#@<>]*@)?'
    r"(\[[0-9A-Fa-f:.]*(?:%[A-Za-z0-9]*)?\]?|[\w.\u0080-\U0010ffff-]+)"
    r"""([^\s"<>]*[^\s"<>:)'\]])?""",
    re.ASCII,
)
_TOKEN = re.compile(
    r"(gh[a-z]_|github_pat_)[A-Za-z0-9_]+|([Bb]earer|[Bb]asic)[ \t]+[^\s,]+"
    r"|eyJ[\w-]+\.[\w-]+\.[\w-]+",
    re.ASCII,
)


def network_detail(message: str) -> str:
    """Keep both ends of a diagnostic, excluding signed addresses."""
    text = _ADDRESS.sub(r"\1\3/…", message)
    text = _TOKEN.sub("***", text).rstrip("\n")
    return text if len(text) <= 300 else f"{text[:100]} … {text[-200:]}"


def request_failure(code: int, stderr: bytes | str = "") -> str:
    """Keep the exit status even when a command has no diagnostic."""
    if isinstance(stderr, bytes):
        stderr = stderr.decode("utf-8", "replace")
    detail = network_detail(stderr)
    return f"exit {code}: {detail}" if detail else f"exit {code}"


def request_error(error: Exception) -> str:
    """Describe a failed request without printing a subprocess command line."""
    code = getattr(error, "returncode", None)
    if isinstance(code, int):
        return request_failure(code, getattr(error, "stderr", None) or "")
    if hasattr(error, "cmd"):
        return type(error).__name__
    return network_detail(str(error)) or type(error).__name__


def escape_command_data(
    value: str,
) -> str:
    """Escape text for the message part of a workflow command.

    Args:
        value: Text that may hold ``%`` or line breaks.

    Returns:
        The text with the characters the runner would interpret encoded.
    """
    return value.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")

# SPDX-License-Identifier: MIT
"""Escape data interpolated into GitHub Actions workflow commands."""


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

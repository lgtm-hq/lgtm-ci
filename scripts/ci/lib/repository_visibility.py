#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# For license details, see the repository root LICENSE file.
# lgtm-ci-inline:begin repository-visibility
"""Decide whether a repository is known to be public on the internet (#2173).

A guard that keeps data of a repository out of a public service asks
``is_public``. Anything but a clear yes is a no.

As a step it reads REPOSITORY_VISIBILITY and REPOSITORY_PRIVATE (from
github.event.repository) and SERVER_URL (github.server_url), and writes the
outputs ``visibility`` (public, private, internal or unknown) and ``public``
(true or false). Standard library only: also copied inline into workflows.
"""

import os
from pathlib import Path

PUBLIC_SERVER = "https://github.com"
UNKNOWN = "unknown"
PRIVATE_FLAG = {"public": "false", "private": "true", "internal": "true"}


def known_visibility(*, visibility: str, private: str) -> str:
    """Return the visibility both payload fields agree on.

    Args:
        visibility: ``github.event.repository.visibility``, empty when missing.
        private: ``github.event.repository.private`` as text, empty when missing.

    Returns:
        public, private or internal; unknown when a field is missing, has
        another value or contradicts the other one.
    """
    return visibility if PRIVATE_FLAG.get(visibility) == private else UNKNOWN


def is_public(*, visibility: str, private: str, server_url: str) -> bool:
    """Return whether anyone on the internet can already read the repository.

    Args:
        visibility: ``github.event.repository.visibility``, empty when missing.
        private: ``github.event.repository.private`` as text, empty when missing.
        server_url: ``github.server_url``. On any other server than github.com,
            public means visible to the users of that server only.

    Returns:
        True only for a confirmed public repository on github.com.
    """
    known = known_visibility(visibility=visibility, private=private)
    return known == "public" and server_url == PUBLIC_SERVER


def main() -> None:
    """Write the outputs ``visibility`` and ``public`` of the running step."""
    visibility = os.environ.get("REPOSITORY_VISIBILITY", "")
    private = os.environ.get("REPOSITORY_PRIVATE", "")
    known = known_visibility(visibility=visibility, private=private)
    public = is_public(
        visibility=visibility,
        private=private,
        server_url=os.environ.get("SERVER_URL", ""),
    )
    lines = f"visibility={known}\npublic={str(public).lower()}\n"
    with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as output:
        output.write(lines)
    print(lines, end="")


if __name__ == "__main__":
    main()
# lgtm-ci-inline:end repository-visibility

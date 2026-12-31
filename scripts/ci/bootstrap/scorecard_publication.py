#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# For license details, see the repository root LICENSE file.
# lgtm-ci-inline:begin scorecard-publication
"""Keep Scorecard results of a repository that is not public unpublished (#2173).

Reads PUBLIC and VISIBILITY (outputs of repository_visibility.py), and the
caller's PUBLISH_RESULTS and composed ALLOWED_ENDPOINTS. Writes the outputs
``publish-results`` and ``allowed-endpoints``. For a public repository both are
the caller's values, unchanged. For any other one publish-results is false, the
hosts of the Scorecard service leave the list and the job summary says why.
Standard library only: it runs as an inline copy in reusable-scorecards.yml.
"""

import os
import secrets
from pathlib import Path

SERVICE_HOSTS = ("api.scorecard.dev", "api.securityscorecards.dev")
REASONS = {
    "public": "it is on a server other than github.com, where public does not"
    " mean public on the internet",
    "private": "it is private",
    "internal": "it is internal",
}
UNCONFIRMED = (
    "GitHub did not confirm that it is public (its visibility is missing or"
    " contradictory in the event)"
)


def reaches_service(entry: str) -> bool:
    """Return whether one host:port entry allows a host of the Scorecard service.

    Args:
        entry: One allowlist entry, a wildcard such as ``*.scorecard.dev:443``
            included.

    Returns:
        True when the entry covers one of SERVICE_HOSTS on any port.
    """
    host = entry.lower().partition(":")[0].rstrip(".")
    if host.startswith("*"):
        return any(service.endswith(host[1:]) for service in SERVICE_HOSTS)
    return host in SERVICE_HOSTS


def without_service(endpoints: str) -> str:
    """Return the allowlist without the hosts of the Scorecard service.

    Args:
        endpoints: Whitespace-separated host:port entries.

    Returns:
        The remaining entries in their order, separated by one space.
    """
    return " ".join(entry for entry in endpoints.split() if not reaches_service(entry))


def summary(*, visibility: str, requested: bool) -> str:
    """Return the job summary of a repository that is not known to be public.

    Args:
        visibility: public, private, internal or unknown.
        requested: Whether publish-results was true.

    Returns:
        Markdown that ends with a line break.
    """
    setting = "`publish-results` is `false` as well."
    if requested:
        setting = (
            "`publish-results` is `true` (the default, or set by the caller) and"
            " was not used: it would send the findings, the repository name and"
            " the commit to public services."
        )
    hosts = " or ".join(f"`{host}`" for host in SERVICE_HOSTS)
    return (
        "### OpenSSF Scorecard results are not published\n\n"
        "This repository does not publish its results, because"
        f" {REASONS.get(visibility, UNCONFIRMED)}. {setting}\n\n"
        "The scan and the upload to code scanning do not change. The network list"
        f" of the scan job does not hold {hosts}.\n"
    )


def main() -> None:
    """Write the step outputs and, when not public, the job summary."""
    requested = os.environ.get("PUBLISH_RESULTS") == "true"
    endpoints = os.environ.get("ALLOWED_ENDPOINTS", "")
    public = os.environ.get("PUBLIC") == "true"
    if not public:
        endpoints = without_service(endpoints)
        text = summary(
            visibility=os.environ.get("VISIBILITY", ""),
            requested=requested,
        )
        with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a", encoding="utf-8") as out:
            out.write(text)
    publish = str(public and requested).lower()
    # The caller's list may span lines, and must not be able to end the value.
    end = f"end-{secrets.token_hex(16)}"
    with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as out:
        out.write(f"publish-results={publish}\n")
        out.write(f"allowed-endpoints<<{end}\n{endpoints}\n{end}\n")
    print(f"publish-results={publish}")


if __name__ == "__main__":
    main()
# lgtm-ci-inline:end scorecard-publication

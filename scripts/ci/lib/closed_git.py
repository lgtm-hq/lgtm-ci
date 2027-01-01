# SPDX-License-Identifier: MIT
"""The environment of a git that knows this one process alone (#2231).

Nothing that the job, the machine or a checkout has set for git reaches it: no other
repository, configuration, template, credential helper, prompt or hook. With a token,
the one address of ``server`` gets it in a header, and no other. Standard library only.
"""

from __future__ import annotations

import base64
import os

#: What stays of git's own variables: how a company's server and proxy are reached.
#: These are all that git-config(1) names for certificates and proxies (http.ssl* and
#: http.proxy*), but GIT_SSL_NO_VERIFY, which turns the check off, and the two that ask
#: for a password. The address of a proxy is in variables that are not git's own.
KEPT = (
    "GIT_SSL_CAINFO",
    "GIT_SSL_CAPATH",
    "GIT_SSL_CERT",
    "GIT_SSL_CERT_TYPE",
    "GIT_SSL_KEY",
    "GIT_SSL_KEY_TYPE",
    "GIT_SSL_VERSION",
    "GIT_SSL_CIPHER_LIST",
    "GIT_PROXY_SSL_CAINFO",
    "GIT_PROXY_SSL_CERT",
    "GIT_PROXY_SSL_KEY",
    "GIT_HTTP_PROXY_AUTHMETHOD",
)
TOKENS = ("GH_TOKEN", "GITHUB_TOKEN", "GH_ENTERPRISE_TOKEN", "GITHUB_ENTERPRISE_TOKEN")
DROPPED = (*TOKENS, "SSH_ASKPASS", "SSH_AUTH_SOCK", "XDG_CONFIG_HOME", "HOME")


def environment(server: str) -> dict[str, str]:
    """Return the whole environment for one start of git.

    Args:
        server: The address of the run's server, which gets GH_TOKEN.
    """
    settings = {
        "core.hooksPath": os.devnull,
        "core.fsmonitor": "false",
        "credential.helper": "",
        "http.followRedirects": "false",  # the header is for this server
    }
    token = os.environ.get("GH_TOKEN", "")
    if token:
        basic = base64.b64encode(f"x-access-token:{token}".encode()).decode()
        login = {f"http.{server}/.extraheader": f"AUTHORIZATION: basic {basic}"}
        settings = login | settings
    env = {
        name: value
        for name, value in os.environ.items()
        if name in KEPT or not (name.startswith("GIT_") or name in DROPPED)
    }
    env |= {
        "HOME": os.devnull,  # a .netrc is a login, too
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_SYSTEM": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_ATTR_NOSYSTEM": "1",
        "GIT_TEMPLATE_DIR": "",
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_ALLOW_PROTOCOL": "https",
        "GIT_CONFIG_COUNT": str(len(settings)),
    }
    for number, (key, value) in enumerate(settings.items()):
        env |= {f"GIT_CONFIG_KEY_{number}": key, f"GIT_CONFIG_VALUE_{number}": value}
    return env

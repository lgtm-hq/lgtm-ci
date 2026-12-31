# SPDX-License-Identifier: MIT
"""Tests for the shared GitHub workflow command data encoder."""

from collections.abc import Callable
from pathlib import Path
from types import ModuleType

import pytest
from assertpy import assert_that
from bash_script import BashScript


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("", ""),
        ("a:b,c\\n", "a:b,c\\n"),
        ("%0A%0D%\r\n::error::x", "%250A%250D%25%0D%0A::error::x"),
    ],
)
def test_escape_command_data(
    load_script: Callable[[str], ModuleType], text: str, expected: str
) -> None:
    """Encode percent before line endings and preserve other message text."""
    module = load_script("scripts/ci/lib/workflow_command.py")
    assert_that(module.escape_command_data(text)).is_equal_to(expected)


@pytest.mark.parametrize(
    ("message", "safe"),
    [
        ("gh: Need help? (HTTP 403)", None),
        (
            "HTTP 422: failed ({url})\ntry again",
            "HTTP 422: failed (https://cdn.invalid/…)\ntry again",
        ),
        (
            "fatal: repository '{url}' not found",
            "fatal: repository 'https://cdn.invalid/…' not found",
        ),
        ("Bearer\nnext line", None),
        ("curl: (22) The requested URL returned error: 403", None),
        ("git@github.com: Permission denied (publickey).", None),
        ("manifest for ghcr.io/org/img@sha256:abc not found: manifest unknown", None),
        ("npm error 404 '@scope/pkg@1.2.3' is not in this registry.", None),
        ("50% complete\nrequest_id=0123456789abcdef", None),
        (
            "unknown flag: --new\n" + "x" * 320 + "fatal: no such host",
            "unknown flag: --new\n"
            + "x" * 80
            + " … "
            + "x" * 181
            + "fatal: no such host",
        ),
        ("https://пример.invalid/путь?sig=x", "https://пример.invalid/…"),
        ("https://[fe80::1%25eth0]:443/a?sig=x", "https://[fe80::1%25eth0]/…"),
        ("https://[bad?sig=x", "https://[bad/…"),
        ("https://user:pa/ss?sig=x", "https://user/…"),
        ("https://" + "user:p@ss" + "@h.invalid/a", "https://h.invalid/…"),
        ("https://h.invalid/@scope/pkg@1.2 and a@b", "https://h.invalid/… and a@b"),
        ("https://h.invalid&sig=x", "https://h.invalid/…"),
        ("https://h.invalid%2Fa%3Fsig%3Dx", "https://h.invalid/…"),
        ("https://h.invalid\\u003fsig=x", "https://h.invalid/…"),
        ("https://h.invalid[x=sig", "https://h.invalid/…"),
        ("https://[::1%3Fsig%3Dx", "https://[::1%3Fsig/…"),
        ("https://cdn.invalid/a\u00a0?sig=x end", "https://cdn.invalid/… end"),
        ("(see https://cdn.invalid), then", "(see https://cdn.invalid/… then"),
        ('Get "{url}"\nno such host', 'Get "https://cdn.invalid/…"\nno such host'),
        ("https://[2001:db8::1]:443/a#b", "https://[2001:db8::1]/…"),
        ("ghp_demo ghs_demo github_pat_demo", "*** *** ***"),
        ("Bearer demo.value Basic ZGVtbw==", "*** ***"),
        ("JWT eyJdemo.eyJbody.signature", "JWT ***"),
    ],
)
def test_request_failure(
    load_script: Callable[[str], ModuleType],
    tmp_path: Path,
    message: str,
    safe: str | None,
) -> None:
    """Shell without Python and Python give the same bounded diagnostic."""
    login = "user" + ":" + "password"
    url = f"https://{login}@cdn.invalid:443/a?sig=demo#part"
    raw = message.format(url=url)
    expected = "exit 7: " + (safe or message)
    module = load_script("scripts/ci/lib/workflow_command.py")
    wrapper = tmp_path / "run.sh"
    wrapper.write_text('source "$LIB/annotation.sh"\nrequest_failure 7 <<<"$RAW"\n')
    script = BashScript(str(wrapper), tmp_path)
    script.stub("python3", "exit 127")
    lib = Path(__file__).resolve().parents[2] / "scripts/ci/lib"
    result = script.run(RAW=raw, LIB=str(lib))
    assert_that(result.returncode).is_zero()
    assert_that(result.stdout.rstrip("\n")).is_equal_to(expected)
    assert_that(module.request_failure(7, raw.encode())).is_equal_to(expected)

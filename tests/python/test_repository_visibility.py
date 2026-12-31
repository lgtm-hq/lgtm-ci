# SPDX-License-Identifier: MIT
"""Test the visibility decision that guards share (#2173)."""

import importlib
from pathlib import Path
from types import ModuleType

import pytest
from assertpy import assert_that

BOOTSTRAP = Path(__file__).resolve().parents[2] / "scripts/ci/bootstrap"
GITHUB = "https://github.com"


@pytest.fixture(name="module")
def fixture_module(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    """Import the module from the folder of the inline sources."""
    monkeypatch.syspath_prepend(str(BOOTSTRAP))
    return importlib.import_module("repository_visibility")


@pytest.mark.parametrize(
    ("payload", "known", "public"),
    [
        pytest.param(("public", "false", GITHUB), "public", True, id="public"),
        pytest.param(("private", "true", GITHUB), "private", False, id="private"),
        pytest.param(("internal", "true", GITHUB), "internal", False, id="internal"),
        pytest.param(("", "", GITHUB), "unknown", False, id="both-missing"),
        pytest.param(("", "false", GITHUB), "unknown", False, id="no-visibility"),
        pytest.param(("public", "", GITHUB), "unknown", False, id="no-private-flag"),
        pytest.param(("public", "true", GITHUB), "unknown", False, id="public-private"),
        pytest.param(("private", "false", GITHUB), "unknown", False, id="not-private"),
        pytest.param(("PUBLIC", "false", GITHUB), "unknown", False, id="other-value"),
        pytest.param(
            ("public", "false", "https://github.example.com"),
            "public",
            False,
            id="another-server",
        ),
        pytest.param(
            ("public", "false", "https://github.com.example.com"),
            "public",
            False,
            id="look-alike-server",
        ),
        pytest.param(("public", "false", ""), "public", False, id="no-server"),
    ],
)
def test_only_a_confirmed_public_repository_on_github_com_is_public(
    module: ModuleType,
    payload: tuple[str, str, str],
    known: str,
    public: bool,
) -> None:
    """Both payload fields and the server must agree; doubt is never public."""
    visibility, private, server_url = payload

    decided = module.is_public(
        visibility=visibility,
        private=private,
        server_url=server_url,
    )

    assert_that(decided).is_equal_to(public)
    assert_that(
        module.known_visibility(visibility=visibility, private=private),
    ).is_equal_to(known)


@pytest.mark.parametrize(
    ("payload", "written"),
    [
        (("public", "false", GITHUB), "visibility=public\npublic=true\n"),
        (("internal", "true", GITHUB), "visibility=internal\npublic=false\n"),
        ((None, None, None), "visibility=unknown\npublic=false\n"),
    ],
    ids=["public", "internal", "nothing-set"],
)
def test_the_step_writes_the_decision(
    module: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    payload: tuple[str | None, str | None, str | None],
    written: str,
) -> None:
    """The step outputs carry the decision, also when a variable is not set."""
    output = tmp_path / "output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    names = ("REPOSITORY_VISIBILITY", "REPOSITORY_PRIVATE", "SERVER_URL")
    for name, value in zip(names, payload, strict=True):
        if value is None:
            monkeypatch.delenv(name, raising=False)
        else:
            monkeypatch.setenv(name, value)

    module.main()

    assert_that(output.read_text(encoding="utf-8")).is_equal_to(written)

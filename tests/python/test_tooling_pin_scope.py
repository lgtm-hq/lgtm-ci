# SPDX-License-Identifier: MIT
"""The pin scope switch, ``LGTM_CI_TOOLING_PIN_SCOPE`` (#1829).

``global``, the default, is the one-commit rule across the checked directory,
unchanged. ``tooling`` is the opt-in narrowed rule: held jobs at the tooling's
pins, every other difference a notice. The same trees are checked in both
scopes here.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path
from types import ModuleType

import pytest
from assertpy import assert_that
from tooling_app_tree import PILOT, VALIDATOR, Tree, accepted, pinned, scratch_tooling

OTHER = "0123456789abcdef0123456789abcdef01234567"
HARDEN = "step-security/harden-runner"
CHECKOUT = "actions/checkout"
MINT = "actions/create-github-app-token"
VARIABLE = "LGTM_CI_TOOLING_PIN_SCOPE"
SCOPE_TITLE = "::notice title=tooling pin scope::"
DRIFT = "::notice title=pin different from the tooling::"
OWN = (
    "---\nname: Own checks\non:\n  push:\njobs:\n  test:\n"
    "    runs-on: ubuntu-latest\n    steps:\n"
    f"      - uses: {HARDEN}@{OTHER} # v9.9.9\n"
    f"      - uses: {CHECKOUT}@{OTHER} # v9.9.9\n"
)
# A job key and a ref, YAML-quoted, that each hold a newline and a command.
HOSTILE = (
    "---\nname: Hostile\non:\n  push:\njobs:\n"
    '  "build\\n::error::from the job key":\n'
    "    runs-on: ubuntu-latest\n    steps:\n"
    f'      - uses: "{CHECKOUT}@main\\n::error::from the ref"\n'
)
COUNT = f"but the repository pins `{CHECKOUT}` at more than one commit"
OK_ONE = "OK: tooling token contract satisfied (1 converted)"
MINT_DIFFERS = "`tooling-app-token.uses` must be exactly"


@pytest.fixture(name="validator")
def fixture_validator(load_script: Callable[[str], ModuleType]) -> ModuleType:
    """Load the validator, which loads the App rules beside it."""
    return load_script(VALIDATOR)


@pytest.fixture(name="tree")
def fixture_tree(tmp_path: Path, validator: ModuleType) -> Tree:
    """Return scratch copies of the real pilot and composite."""
    return Tree(tmp_path / ".github", validator)


@pytest.fixture(name="cli")
def fixture_cli(
    tree: Tree,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> Callable[[str | None], tuple[int, str, str]]:
    """Return a runner of ``main`` with the scope variable set or unset."""
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)

    def run(value: str | None) -> tuple[int, str, str]:
        if value is None:
            monkeypatch.delenv(VARIABLE, raising=False)
        else:
            monkeypatch.setenv(VARIABLE, value)
        argv = ["--workflows-dir", str(tree.github / "workflows")]
        argv += ["--actions-dir", str(tree.github / "actions")]
        code = tree.validator.main(argv)
        captured = capsys.readouterr()
        return code, captured.out, captured.err

    return run


@pytest.mark.parametrize(
    ("value", "expected"),
    [(None, "global"), ("", "global"), ("global", "global"), ("tooling", "tooling")],
    ids=["unset", "empty", "global", "tooling"],
)
def test_the_variable_selects_the_scope(
    validator: ModuleType,
    value: str | None,
    expected: str,
) -> None:
    """Unset and empty mean global; only the two names are accepted."""
    assert_that(validator.read_scope(value or "")).is_equal_to((expected, ""))


@pytest.mark.parametrize("value", ["Tooling", "narrow", " tooling", "a\n::error::x"])
def test_any_other_value_fails(
    cli: Callable[[str | None], tuple[int, str, str]],
    value: str,
) -> None:
    """Exit 2 with one line naming the variable; the value is escaped."""
    code, out, err = cli(value)

    assert_that(code).is_equal_to(2)
    assert_that(out).is_empty()
    assert_that(err.splitlines()).is_length(1)
    assert_that(err).starts_with(f"ERROR: {VARIABLE} must be `global` or `tooling`")


def test_validate_refuses_an_unknown_scope(tree: Tree) -> None:
    """The library call refuses it too."""
    with pytest.raises(ValueError, match="unknown pin scope"):
        tree.validated("narrow")


@pytest.mark.parametrize("value", [None, "", "global"])
def test_the_default_scope_prints_what_main_prints(
    cli: Callable[[str | None], tuple[int, str, str]],
    tree: Tree,
    value: str | None,
) -> None:
    """No scope notice and no drift notice; main's failure for another pin."""
    tree.write("own.yml", OWN)

    code, out, err = cli(value)

    assert_that(code).is_equal_to(1)
    assert_that(out).is_empty()
    assert_that(err).starts_with("ERROR: tooling token contract violations:\n")
    assert_that(err).contains(COUNT).does_not_contain("::notice")


def test_the_tooling_scope_prints_one_scope_notice(
    cli: Callable[[str | None], tuple[int, str, str]],
    tree: Tree,
) -> None:
    """One notice says the narrowed scope is on; each difference has its own."""
    tree.write("own.yml", OWN)

    code, out, _ = cli("tooling")

    lines = out.splitlines()
    assert_that(code).is_equal_to(0)
    assert_that([line for line in lines if line.startswith(SCOPE_TITLE)]).is_length(1)
    assert_that(lines[0]).starts_with(SCOPE_TITLE).contains(
        "only the jobs that may hold the tooling App token are held",
        "does not fail",
    )
    assert_that([line for line in lines if line.startswith(DRIFT)]).is_length(2)
    assert_that(lines[-1]).is_equal_to(OK_ONE)


@pytest.mark.parametrize(
    ("scope", "failed", "noted"),
    [("global", True, False), ("tooling", False, True)],
)
def test_the_same_tree_in_each_scope(
    tree: Tree,
    scope: str,
    failed: bool,
    noted: bool,
) -> None:
    """Another pin in a workflow that mints nothing, beside the pilot."""
    tree.write("own.yml", OWN)

    findings, notes = tree.validated(scope)

    assert_that(any(COUNT in line for line in findings)).is_equal_to(failed)
    assert_that(bool(notes)).is_equal_to(noted)


def test_the_global_scope_does_not_read_the_anchors(
    tree: Tree,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A broken checkout or harden-runner source matters only when opted in."""
    ambient = tree.validator.app.ambient
    root = tmp_path / "tooling"
    scratch_tooling(root, ambient.sync_inline_blocks)
    action = root / ".github/actions/checkout-and-harden/action.yml"
    text = action.read_text(encoding="utf-8")
    broken = text.replace(f"{CHECKOUT}@", f"{CHECKOUT}@v4#", 1)
    action.write_text(broken, encoding="utf-8")
    monkeypatch.setattr(ambient, "SOURCE_ROOT", root)

    global_findings, _ = tree.validated("global")
    tooling_findings, _ = tree.validated("tooling")

    assert_that(global_findings).is_empty()
    assert_that("\n".join(tooling_findings)).contains(
        ".github/actions/checkout-and-harden/action.yml:",
        f"the accepted pin of {CHECKOUT} is read from",
    )


def test_a_newline_in_a_job_key_or_ref_cannot_start_a_command(
    cli: Callable[[str | None], tuple[int, str, str]],
    tree: Tree,
) -> None:
    """Every value printed into a notice is escaped."""
    tree.write("hostile.yml", HOSTILE)

    code, out, err = cli("tooling")

    lines = out.splitlines()
    assert_that(code).is_equal_to(0)
    assert_that(err).is_empty()
    assert_that([line for line in lines if line.startswith("::error")]).is_empty()
    drift = [line for line in lines if line.startswith(DRIFT)]
    assert_that(drift).is_length(1)
    assert_that(drift[0]).contains(
        "job `build%0A::error::from the job key`",
        f"uses {CHECKOUT}@main%0A::error::from the ref",
    )


@pytest.mark.parametrize("action", [HARDEN, CHECKOUT, MINT])
def test_a_grouped_bump_needs_no_other_edit_when_opted_in(
    tree: Tree,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    action: str,
) -> None:
    """Every copy and its source moved together pass in the tooling scope."""
    ambient = tree.validator.app.ambient
    root = tmp_path / "tooling"
    scratch_tooling(root, ambient.sync_inline_blocks)
    commit = accepted(action)
    for path in (item for item in root.rglob("*") if item.is_file()):
        text = path.read_text(encoding="utf-8", errors="replace")
        if commit in text:
            path.write_text(text.replace(commit, OTHER), encoding="utf-8")
    tree.edit(f"{action}@{commit}", f"{action}@{OTHER}", count=-1)
    monkeypatch.setattr(ambient, "SOURCE_ROOT", root)

    findings, _ = tree.validated("tooling")

    assert_that(findings).is_empty()


def test_a_split_mint_bump_fails_when_opted_in(
    tree: Tree,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The pilot moved without its source: the generated mint step differs."""
    ambient = tree.validator.app.ambient
    root = tmp_path / "tooling"
    scratch_tooling(root, ambient.sync_inline_blocks)
    tree.edit(pinned(MINT), f"{MINT}@{OTHER}", count=-1)
    monkeypatch.setattr(ambient, "SOURCE_ROOT", root)

    findings, _ = tree.validated("tooling")

    mints = [line for line in findings if MINT_DIFFERS in line]
    assert_that(mints).is_length(1)
    assert_that(re.search(rf"{re.escape(MINT)}@{OTHER}", mints[0])).is_not_none()
    assert_that(PILOT).is_in(*(line.partition(":")[0] for line in findings))


@pytest.mark.parametrize("directory", ["workflows", "actions"])
def test_cli_refuses_either_own_directory_through_a_symlink(
    tree: Tree,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    directory: str,
) -> None:
    """The Python entry point checks both resolved paths independently."""
    monkeypatch.setenv(VARIABLE, "tooling")
    link = tmp_path / directory
    link.symlink_to(Path(__file__).resolve().parents[2] / ".github" / directory)
    paths = {name: tree.github / name for name in ("workflows", "actions")}
    paths[directory] = link
    argv = [arg for name, path in paths.items() for arg in (f"--{name}-dir", str(path))]

    code = tree.validator.main(argv)

    captured = capsys.readouterr()
    assert_that(code).is_equal_to(2)
    assert_that(captured.out).is_empty()
    assert_that(captured.err).is_equal_to(
        f"ERROR: {VARIABLE}=tooling is refused when the tooling checks its own "
        "repository; its own pins are always held by the global rule\n",
    )


def test_held_step_name_cannot_start_a_command(
    tree: Tree,
    cli: Callable[[str | None], tuple[int, str, str]],
) -> None:
    """A multiline name stays inside the held step's error on stderr."""
    tree.write(
        PILOT,
        tree.pilot + '      - name: "a\\n::error file=x::STEPNAME"\n'
        f"        uses: {CHECKOUT}@{OTHER}\n",
    )

    code, _, err = cli("tooling")

    assert_that(code).is_equal_to(1)
    assert_that(err).contains("step `a%0A::error file=x::STEPNAME` uses")
    assert_that(err).does_not_contain("\n::error")


def test_step_name_before_the_mint_cannot_start_a_command(
    tree: Tree,
    cli: Callable[[str | None], tuple[int, str, str]],
) -> None:
    """A multiline name stays inside the pre-mint error on stderr."""
    tree.write(
        PILOT,
        tree.pilot.replace(
            "      - name: Harden runner\n",
            '      - name: "a\\n::error file=x::STEPNAME"\n',
            1,
        ).replace(f"{HARDEN}@", f"{HARDEN}@{OTHER} # ", 1),
    )

    code, _, err = cli("tooling")

    assert_that(code).is_equal_to(1)
    assert_that(err).contains("step `a%0A::error file=x::STEPNAME` runs before")
    assert_that(err).does_not_contain("\n::error")


def test_file_name_cannot_start_a_command(
    tree: Tree,
    cli: Callable[[str | None], tuple[int, str, str]],
) -> None:
    """A workflow file name with a newline stays on its own error line."""
    hostile = "nm\n::error file=NL::X.yml"
    tree.write(
        hostile,
        "---\nname: Not callable\non:\n  push:\njobs:\n  job:\n"
        "    runs-on: ubuntu-latest\n    steps:\n"
        f"      - uses: {CHECKOUT}@{OTHER}\n"
        "        with:\n"
        "          token: ${{ secrets.LGTM_CI_TOOLING_APP_CLIENT_ID }}\n",
    )

    code, _, err = cli("tooling")

    assert_that(code).is_equal_to(1)
    assert_that(err).contains("nm%0A::error file=NL::X.yml:")
    assert_that(err).does_not_contain("\n::error")


@pytest.mark.parametrize("value", [None, "", "global"])
def test_missing_mint_uses_keeps_main_shape_error(
    tree: Tree,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    cli: Callable[[str | None], tuple[int, str, str]],
    value: str | None,
) -> None:
    """A readable mint block without uses gets main's exact shape diagnostic."""
    ambient = tree.validator.app.ambient
    root = tmp_path / "tooling"
    scratch_tooling(root, ambient.sync_inline_blocks)
    source = root / ambient.MINT_SOURCE
    text = source.read_text(encoding="utf-8")
    source.write_text(re.sub(r"(?m)^  uses: .*\n", "", text), encoding="utf-8")
    monkeypatch.setattr(ambient, "SOURCE_ROOT", root)
    line = tree.pilot.splitlines().index("      - name: Mint tooling App token") + 1

    code, out, err = cli(value)

    assert_that(code).is_equal_to(1)
    assert_that(out).is_empty()
    assert_that(err).is_equal_to(
        "ERROR: tooling token contract violations:\n"
        f"  - {PILOT}:{line}: [app] {MINT_DIFFERS} ``, found `{pinned(MINT)}` "
        f"(generated block tooling-app-mint, source {ambient.MINT_SOURCE}; "
        "run uv run python scripts/ci/bootstrap/sync_inline_blocks.py)\n",
    )


def test_tooling_validation_selects_its_own_scope(tree: Tree) -> None:
    """The tooling validator holds a uniform pin even outside validate()."""
    tree.edit(pinned(CHECKOUT), f"{CHECKOUT}@{OTHER}", count=-1)
    findings, _ = tree.validator.validate_tooling(
        workflows_dir=tree.github / "workflows",
        actions_dir=tree.github / "actions",
        notes=[],
    )

    assert_that([item.message for item in findings]).is_length(2)
    assert_that(tree.run()).is_empty()

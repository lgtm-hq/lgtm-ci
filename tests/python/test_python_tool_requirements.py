# SPDX-License-Identifier: MIT
"""The hash-locked Pipenv and Poetry requirements behind package-manager (#1972).

scripts/ci/lib/python/pm.sh installs Pipenv and Poetry with
``--require-hashes --only-binary :all:`` from
scripts/ci/python-tools/<tool>/requirements.txt. That is a supply-chain
control only while each file pins every package, the tool's dependencies
included, to one version with sha256 hashes, names no other index or
source, and matches the pin in requirements.in. Every test runs for both
tools.

Renovate's pip-compile manager keeps the pin current only while it can parse
the compile command in the lock's header. The header tests below apply the
rules of Renovate 45.47.0's ``extractHeaderCommand``
(lib/modules/manager/pip-compile/common.ts): a pull request that changes the
header to a form Renovate rejects would otherwise stop tool updates with
nothing but a warning in Renovate's log.
"""

from __future__ import annotations

import json
import re
import shlex
from pathlib import Path

import pytest
from assertpy import assert_that

REPO_ROOT = Path(__file__).resolve().parents[2]
TOOLS_DIR = REPO_ROOT / "scripts" / "ci" / "python-tools"
TOOLS = ("pipenv", "poetry")
PM_LIB = REPO_ROOT / "scripts" / "ci" / "lib" / "python" / "pm.sh"
HEADER = (
    "#    uv pip compile --generate-hashes --universal --python-version=3.11"
    " requirements.in --output-file=requirements.txt"
)
# Renovate 45.47.0: the header regex, the options that take a value (which
# must be written --option=value) and the options allowed for `uv`.
RENOVATE_HEADER = re.compile(
    r"^(?:#.*?\r?\n)+# {4}(?P<command>\S*)(?P<arguments> .*?)?\r?\n"
)
RENOVATE_OPTIONS_WITH_ARGUMENTS = frozenset(
    {
        "--output-file",
        "--extra",
        "--extra-index-url",
        "--resolver",
        "--constraint",
        "--constraints",
        "--python-version",
        "--no-emit-package",
        "--prerelease",
        "--format",
        "--resolution",
        "--fork-strategy",
        "--exclude-newer",
        "--exclude-newer-package",
        "--group",
        "--override",
        "--overrides",
    },
)
RENOVATE_UV_OPTIONS = frozenset(
    {
        "--no-strip-extras",
        "--universal",
        "-v",
        "--generate-hashes",
        "--emit-index-url",
        "--index-url",
        "--all-extras",
        "--constraints",
        "--constraint",
        "--python-version",
        "--no-emit-package",
        "--prerelease",
        "--format",
        "--resolution",
        "--fork-strategy",
        "--exclude-newer",
        "--exclude-newer-package",
        "--group",
        "--override",
        "--overrides",
        "--output-file",
        "--extra",
        "--extra-index-url",
    },
)
PIN = re.compile(r"^([a-z0-9][a-z0-9._-]*)==([A-Za-z0-9.+!-]+)(?: ; .+)? \\$")
HASH = re.compile(r"^    --hash=sha256:[0-9a-f]{64}(?: \\)?$")


@pytest.fixture(name="tool", params=TOOLS)
def fixture_tool(request: pytest.FixtureRequest) -> str:
    """Each hash-locked tool in turn.

    Args:
        request: The parametrized request.

    Returns:
        The tool name, which is also its directory and its package.
    """
    return str(request.param)


def requirement_blocks(tool: str) -> dict[str, list[str]]:
    """Split a tool's requirements.txt into one block of lines per requirement.

    Args:
        tool: The tool whose lock to read.

    Returns:
        Requirement line to the lines that follow it, comments excluded.
    """
    blocks: dict[str, list[str]] = {}
    current: list[str] | None = None
    text = (TOOLS_DIR / tool / "requirements.txt").read_text(encoding="utf-8")
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if line.startswith(" "):
            if current is None:
                pytest.fail(f"continuation line before any requirement: {line}")
            current.append(line)
            continue
        current = []
        blocks[line] = current
    return blocks


def test_every_requirement_is_pinned_with_sha256_hashes(tool: str) -> None:
    """Each package has one == version and only sha256 hash lines."""
    blocks = requirement_blocks(tool)
    assert_that(blocks).is_not_empty()
    for requirement, lines in blocks.items():
        assert_that(requirement).matches(PIN.pattern)
        assert_that(lines).described_as(requirement).is_not_empty()
        for line in lines:
            assert_that(line).described_as(requirement).matches(HASH.pattern)
        assert_that(lines[-1]).described_as(requirement).does_not_match(r"\\$")


def test_no_option_can_widen_the_install(tool: str) -> None:
    """No index, link, editable or option line sits in the lock."""
    for requirement in requirement_blocks(tool):
        assert_that(requirement).does_not_match(r"^-")
        assert_that(requirement).does_not_contain("://").does_not_contain(" @ ")


def input_lines(tool: str) -> list[str]:
    """Return a tool's requirements.in without comments and blank lines.

    Args:
        tool: The tool whose input to read.

    Returns:
        The option and requirement lines, in order.
    """
    source = (TOOLS_DIR / tool / "requirements.in").read_text(encoding="utf-8")
    return [line for line in source.splitlines() if line and not line.startswith("#")]


def test_lock_matches_the_input_pin(tool: str) -> None:
    """requirements.txt pins the tool at requirements.in's version."""
    pins = [line for line in input_lines(tool) if not line.startswith("-")]
    assert_that(pins).is_length(1)
    assert_that(pins[0]).matches(rf"^{tool}==[0-9.]+$")
    locked = [requirement.split(" ", 1)[0] for requirement in requirement_blocks(tool)]
    assert_that(locked).contains(pins[0])


def test_input_compiles_wheels_only(tool: str) -> None:
    """requirements.in keeps the compile to wheels, as the install is."""
    options = [line for line in input_lines(tool) if line.startswith("-")]
    assert_that(options).is_equal_to(["--only-binary :all:"])


def renovate_header_command(tool: str) -> dict[str, list[str] | str]:
    """Parse the lock's header as Renovate 45.47.0's extractHeaderCommand does.

    Args:
        tool: The tool whose lock to read.

    Returns:
        The command, its source files and its output file.
    """
    content = (TOOLS_DIR / tool / "requirements.txt").read_text(encoding="utf-8")
    match = RENOVATE_HEADER.match(content)
    if match is None:
        pytest.fail("Renovate finds no compile command in the header")
    assert_that(match.group("command")).is_equal_to("uv")
    sources: list[str] = []
    output = ""
    for arg in shlex.split(match.group("arguments") or ""):
        if arg in ("pip", "compile"):
            continue
        if not arg.startswith("-"):
            sources.append(arg)
            continue
        assert_that(RENOVATE_OPTIONS_WITH_ARGUMENTS).described_as(
            f"{arg} needs --option=value"
        ).does_not_contain(arg)
        option, _, value = arg.partition("=")
        assert_that(RENOVATE_UV_OPTIONS).described_as(
            f"Renovate rejects {arg}"
        ).contains(option)
        if option == "--output-file":
            assert_that(output).described_as("one --output-file").is_empty()
            output = value
    return {"sources": sources, "output": output}


def test_header_is_the_renovate_compatible_compile(tool: str) -> None:
    """The header regenerates every hash, in a form Renovate can rerun."""
    lock = TOOLS_DIR / tool / "requirements.txt"
    header = lock.read_text(encoding="utf-8").splitlines()[1]
    assert_that(header).is_equal_to(HEADER)


def test_renovate_extracts_the_tool_from_the_input_with_its_lock(tool: str) -> None:
    """Renovate pairs requirements.in with this lock and sees the tool pin."""
    command = renovate_header_command(tool)
    assert_that(command["output"]).is_equal_to("requirements.txt")
    assert_that(command["sources"]).is_equal_to(["requirements.in"])
    for source in command["sources"]:
        assert_that(str(TOOLS_DIR / tool / source)).is_file()
    pin = next(line for line in input_lines(tool) if line.startswith(f"{tool}=="))
    locked = [requirement.split(" ", 1)[0] for requirement in requirement_blocks(tool)]
    assert_that(locked).contains(pin)


def test_renovate_watches_this_lock(tool: str) -> None:
    """renovate.json points pip-compile at the lock and nothing else reads it."""
    config = json.loads((REPO_ROOT / "renovate.json").read_text(encoding="utf-8"))
    patterns = config["pip-compile"]["managerFilePatterns"]
    assert_that(patterns).is_length(1)
    regex = re.compile(patterns[0].strip("/"))
    assert_that(
        regex.search(f"scripts/ci/python-tools/{tool}/requirements.txt")
    ).is_not_none()
    assert_that(
        regex.search(f"scripts/ci/python-tools/{tool}/requirements.in")
    ).is_none()
    assert_that(config["pip_requirements"]["enabled"]).is_false()


@pytest.mark.parametrize(
    "flag",
    [
        "--require-hashes",
        "--only-binary :all:",
        "--no-config",
        '-r "$req"',
    ],
)
def test_installer_enforces_the_hashes(
    flag: str,
) -> None:
    """pm.sh installs Pipenv and Poetry only from their locks, hashes required."""
    text = PM_LIB.read_text(encoding="utf-8")
    assert_that(text.count("uv pip install")).is_equal_to(1)
    start = text.index("uv pip install")
    assert_that(text[start : text.index("\n\n", start)]).contains(flag)


def test_installer_reads_each_tools_own_lock() -> None:
    """The one install reads the requirements file of the tool it installs."""
    text = PM_LIB.read_text(encoding="utf-8")
    for tool in TOOLS:
        assert_that(text).contains(
            f"{tool}) printf '%s\\n' \"$PY_PM_{tool.upper()}_REQUIREMENTS\"",
            f'readonly PY_PM_{tool.upper()}_REQUIREMENTS="${{_PY_PM_DIR}}'
            f'/../../python-tools/{tool}/requirements.txt"',
        )

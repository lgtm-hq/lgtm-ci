# SPDX-License-Identifier: MIT
"""The strict-job derivation reads expressions as the runner does, or refuses.

``scripts/ci/bootstrap/actions_expressions.py`` tokenizes ``${{ }}`` quote by
quote; ``egress_block_required.py`` uses it for secret reads and status
functions. These regressions pin every shape that once slipped through a
pattern: a quoted ``}}``, mixed-case contexts and functions, an explicit
``success()``, a failure-tolerant gate, the generator reading its own output,
and text the tokenizer cannot read.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from assertpy import assert_that

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / ".github" / "workflows"
VERIFY = "Verify harden-runner agent"
READ = {"contents": "read"}
# The derivation error for a write job no verify step covers.
UNCOVERED = "publish: holds a write token"


@pytest.fixture(name="derivation")
def fixture_derivation(load_script: Callable[[str], ModuleType]) -> ModuleType:
    """Load the derivation module from its source path."""
    return load_script("scripts/ci/bootstrap/egress_block_required.py")


@pytest.fixture(name="reader")
def fixture_reader(load_script: Callable[[str], ModuleType]) -> ModuleType:
    """Load the expression reader from its source path."""
    return load_script("scripts/ci/bootstrap/actions_expressions.py")


@pytest.fixture(name="writer")
def fixture_writer(load_script: Callable[[str], ModuleType]) -> ModuleType:
    """Load the writer module from its source path."""
    return load_script("scripts/ci/bootstrap/egress_block_writer.py")


def _verified(env: dict[str, Any] | None = None, **job: Any) -> dict[str, Any]:
    """Return a read-only verified job whose verify step carries ``env``."""
    step: dict[str, Any] = {"name": VERIFY, "run": "true"}
    if env is not None:
        step["env"] = env
    return {"permissions": READ, "steps": [step], **job}


def _derive(derivation: ModuleType, jobs: dict[str, Any]) -> dict[str, str]:
    """Derive the values of a fixture workflow."""
    values: dict[str, str] = derivation.derive({"jobs": jobs}, "fixture.yml", WORKFLOWS)
    return values


# --- the tokenizer ------------------------------------------------------------


@pytest.mark.parametrize(
    "text,expected",
    [
        ("${{ a }} and ${{ b }}", [" a ", " b "]),
        ("${{ format('{{x}}', y) }}", [" format('{{x}}', y) "]),
        ("${{ 'it''s }}' }}", [" 'it''s }}' "]),
        ("no expression {{ here }}", []),
    ],
)
def test_embedded_expressions_end_outside_strings(
    reader: ModuleType,
    text: str,
    expected: list[str],
) -> None:
    """``}}`` inside a single-quoted string, doubled quotes included, is text."""
    assert_that(reader.embedded(text)).is_equal_to(expected)


@pytest.mark.parametrize(
    "text",
    ["${{ secrets.X ", "${{ 'abc }}", "${{ format('{0}) }}"],
)
def test_unterminated_expressions_are_refused(reader: ModuleType, text: str) -> None:
    """An expression or string without its end cannot be read with certainty."""
    with pytest.raises(reader.ExpressionError):
        reader.embedded(text)


@pytest.mark.parametrize("expression", ["a # b", "a ; b", "a ? b : c", "`x`"])
def test_text_outside_the_grammar_is_refused(
    reader: ModuleType,
    expression: str,
) -> None:
    """Characters the expression grammar does not have are not guessed at."""
    with pytest.raises(reader.ExpressionError):
        reader.tokens(expression)


# --- secret reads -------------------------------------------------------------


def test_a_secret_after_a_quoted_close_is_read(derivation: ModuleType) -> None:
    """``format('{{"token":"{0}"}}', secrets.X)`` reads ``secrets.X``."""
    expression = '${{ format(\'{{"token":"{0}"}}\', secrets.DEPLOY_TOKEN) }}'
    job = _verified()
    job["env"] = {"CONFIG": expression}
    assert_that(_derive(derivation, {"job": job})).is_equal_to(
        {"job": "${{ secrets.DEPLOY_TOKEN != '' }}"},
    )


def test_an_uncovered_job_with_a_secret_after_a_quoted_close_fails(
    derivation: ModuleType,
) -> None:
    """The same credential in an unverified job is an uncovered write job."""
    expression = '${{ format(\'{{"token":"{0}"}}\', secrets.DEPLOY_TOKEN) }}'
    publish = {"permissions": READ, "steps": [{"run": "x"}], "env": {"C": expression}}
    jobs = {"publish": publish}
    with pytest.raises(derivation.DerivationError, match=UNCOVERED):
        _derive(derivation, jobs)


@pytest.mark.parametrize(
    "expression,expected",
    [
        ("${{ Secrets.NEW_WRITE_TOKEN }}", "${{ secrets.NEW_WRITE_TOKEN != '' }}"),
        ("${{ SECRETS.registry_token }}", "${{ secrets.REGISTRY_TOKEN != '' }}"),
        ("${{ secrets.Github_Token }}", "false"),
        ("${{ toJSON(SECRETS) }}", "true"),
        ("${{ Secrets[inputs.name] }}", "true"),
    ],
)
def test_secret_references_are_case_insensitive(
    derivation: ModuleType,
    expression: str,
    expected: str,
) -> None:
    """``Secrets`` is ``secrets``, and names compare without case."""
    job = _verified()
    job["env"] = {"T": expression}
    assert_that(_derive(derivation, {"job": job})).is_equal_to({"job": expected})


@pytest.mark.parametrize(
    "expression",
    [
        "${{ 'secrets.NPM_TOKEN' }}",
        "${{ inputs.secrets }}",
        "${{ github.event.secrets.x }}",
    ],
)
def test_strings_and_properties_named_secrets_are_not_reads(
    derivation: ModuleType,
    expression: str,
) -> None:
    """A string literal or a property called secrets reads no secret."""
    job = _verified()
    job["env"] = {"T": expression}
    assert_that(_derive(derivation, {"job": job})).is_equal_to({"job": "false"})


def test_an_unreadable_expression_fails_the_derivation(derivation: ModuleType) -> None:
    """The generator refuses rather than deriving an ordinary job."""
    job = _verified()
    job["env"] = {"T": "${{ secrets.X "}
    unreadable = "job: cannot read an expression"
    with pytest.raises(derivation.DerivationError, match=unreadable):
        _derive(derivation, {"job": job})


# --- the generated value is output, not input ---------------------------------


def test_the_generated_value_is_not_read_back(derivation: ModuleType) -> None:
    """A presence check left from a removed secret does not keep itself alive."""
    stale = "${{ secrets.DEPLOY_TOKEN != '' }}"
    job = _verified({"EGRESS_BLOCK_REQUIRED": stale})
    assert_that(_derive(derivation, {"job": job})).is_equal_to({"job": "false"})


STALE = """jobs:
  job:
    permissions:
      contents: read
    steps:
      - name: Verify harden-runner agent
        env:
          LGTM_CI_REQUIRE_EGRESS_BLOCK: ${{ vars.LGTM_CI_REQUIRE_EGRESS_BLOCK }}
          EGRESS_BLOCK_REQUIRED: ${{ secrets.DEPLOY_TOKEN != '' }}
        run: true
"""


def test_sync_drops_a_check_whose_secret_is_gone(writer: ModuleType) -> None:
    """Regenerating after the last real use is removed writes "false"."""
    synced = writer.sync_text(STALE, "fixture.yml", WORKFLOWS)
    assert_that(synced).contains('EGRESS_BLOCK_REQUIRED: "false"')
    assert_that(synced).does_not_contain("DEPLOY_TOKEN")


# --- gates that tolerate failure ----------------------------------------------


def _gated(
    gate: dict[str, Any],
    dependent: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Return a gate and an unverified write dependent that needs it."""
    return {
        "gate": gate,
        "publish": dependent
        or {"needs": "gate", "permissions": "write-all", "steps": [{"run": "x"}]},
    }


@pytest.mark.parametrize("value", [True, "${{ inputs.tolerate }}", "true"])
def test_a_job_level_continue_on_error_gate_is_no_gate(
    derivation: ModuleType,
    value: Any,
) -> None:
    """A job that succeeds when its verification fails does not stop dependents."""
    jobs = _gated(_verified(**{"continue-on-error": value}))
    with pytest.raises(derivation.DerivationError, match=UNCOVERED):
        _derive(derivation, jobs)


@pytest.mark.parametrize(
    "extra",
    [{"continue-on-error": True}, {"if": "github.event_name != 'merge_group'"}],
)
def test_a_tolerant_or_skippable_verify_step_is_no_gate(
    derivation: ModuleType,
    extra: dict[str, Any],
) -> None:
    """A verify step that may fail softly or be skipped proves nothing."""
    gate = _verified()
    gate["steps"][0].update(extra)
    with pytest.raises(derivation.DerivationError, match=UNCOVERED):
        _derive(derivation, _gated(gate))


def test_continue_on_error_false_still_gates(derivation: ModuleType) -> None:
    """An explicit ``continue-on-error: false`` is the default and still gates."""
    gate = _verified()
    gate["continue-on-error"] = False
    jobs = _gated(gate)
    assert_that(_derive(derivation, jobs)).is_equal_to({"gate": "true"})


@pytest.mark.parametrize(
    "condition",
    ["${{ !success() }}", "SUCCESS() || inputs.force"],
)
def test_a_status_function_on_an_intermediate_job_breaks_the_gate(
    derivation: ModuleType,
    condition: str,
) -> None:
    """The implicit guard is lost anywhere on the path, not only on the dependent."""
    jobs = _gated(
        _verified(),
        {"needs": "middle", "permissions": "write-all", "steps": [{"run": "x"}]},
    )
    jobs["middle"] = {
        "needs": "gate",
        "if": condition,
        "permissions": {},
        "steps": [{"run": "y"}],
    }
    with pytest.raises(derivation.DerivationError, match=UNCOVERED):
        _derive(derivation, jobs)


@pytest.mark.parametrize("condition", ["${{ 'unterminated }}", "a # b"])
def test_an_unreadable_condition_breaks_the_gate(
    derivation: ModuleType,
    condition: str,
) -> None:
    """An ``if:`` that cannot be read counts as one that may skip the guard."""
    jobs = _gated(
        _verified(),
        {"needs": "gate", "if": condition, "permissions": "write-all", "steps": []},
    )
    with pytest.raises(derivation.DerivationError, match=UNCOVERED):
        _derive(derivation, jobs)

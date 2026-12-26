#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""What may run before an App token mint, exactly (#1630).

The reviewed lists of ``app_mint_ambient.py``: the actions with their inputs,
the repositories each mint may name (#2049), and the blocks, scripts and calls
with their ``env:`` keys, besides those of
``tooling_app_ambient.py``. A new entry is one reviewed edit: read the action
at its pin, or the script and what it sources, and add it only when it cannot
hand a later step a variable the mint, Node or bash reads.
"""

from __future__ import annotations

import tooling_app_credential as app
import tooling_app_pins as pin_sources
from tooling_token_yaml import TOOLING_PATH, WORKFLOW_REPOSITORY

THIS_FILE = "scripts/ci/quality/app_mint_allowed.py"
COMPOSITE_DIR = ".github/actions/checkout-and-harden"
COMPOSITE = f"./{TOOLING_PATH}/{COMPOSITE_DIR}"

# The inputs an action may take before a mint: None accepts any value, a text
# only that value. An action mapped to None is held by other rules of
# validate_tooling_token.py or the harden-runner validators. What each action
# exports to later steps, read at its pin: setup-uv only UV_* names and
# VIRTUAL_ENV; setup-node, without `registry-url`, nothing;
# download-artifact nothing; the composite nothing (checked here).
Inputs = dict[str, "str | None"]
ACTIONS: dict[str, Inputs | None] = {
    pin_sources.HARDEN_NAME: None,
    pin_sources.CHECKOUT_NAME: {
        "persist-credentials": "false",
        "sparse-checkout": None,
    },
    pin_sources.MINT_NAME: {
        "app-id": None,
        "client-id": None,
        "private-key": None,
        # `owner` and `repositories` are held per mint by MINT_SCOPES.
    },
    "astral-sh/setup-uv": {},
    "actions/setup-node": {"node-version": None},
    "actions/download-artifact": {
        "run-id": None,
        "pattern": None,
        "merge-multiple": "true",
        "github-token": "${{ github.token }}",
        "path": "ai-review-state",
    },
    # Checks the tooling out again, so its ref decides what later steps run.
    COMPOSITE: {
        "tooling-ref": "${{ inputs.tooling-ref != '' && inputs.tooling-ref "
        "|| job.workflow_sha }}",
        "tooling-repository": WORKFLOW_REPOSITORY,
        "tooling-ref-override": "${{ inputs.tooling-ref }}",
        "tooling-ref-allow-divergence": "${{ inputs.tooling-ref-allow-divergence }}",
        "workflow-sha": "${{ job.workflow_sha }}",
        "tooling-token": app.APP_FORWARD_EXPR,
        "sparse-checkout-extra": "scripts/ci/\n",
    },
}
# Inputs that must be given: without a path, an artifact unpacks into the
# workspace, over the tooling; without the others, the composite skips its
# check of the tooling commit or falls back to a default.
REQUIRED = {
    "actions/download-artifact": frozenset({"path"}),
    COMPOSITE: frozenset(ACTIONS[COMPOSITE] or {}) - {"sparse-checkout-extra"},
}
# The repositories each App mint asks for, exactly, by workflow file, job and
# step id: a mint sets the inputs named here with these values and no other
# scope input, and a mint without an entry is refused (#2049). What the action
# does with them: neither input means the workflow's own repository only;
# `owner` alone means every repository of that owner's installation.
OWN_REPOSITORY: Inputs = {}
NAMED_OWN_REPOSITORY: Inputs = {
    "owner": "${{ github.repository_owner }}",
    "repositories": "${{ github.event.repository.name }}",
}
MINT_SCOPES: dict[tuple[str, str, str], Inputs] = {
    # Installation-wide on purpose: the scan reads every repository of the
    # organisation.
    ("duplication-scan.yml", "duplication-scan", "read-token"): {"owner": "lgtm-hq"},
    ("external-consumer-canary.yml", "canary", "fixture-token"): {
        "owner": "TurboCoder13",
        "repositories": "lgtm-ci-consumer-fixture",
    },
    ("release-auto-merge.yml", "release", "app-token"): NAMED_OWN_REPOSITORY,
    ("reusable-ai-review.yml", "ai-review", "lintro-review-app"): OWN_REPOSITORY,
    ("reusable-release-auto-tag.yml", "auto-tag", "app-token"): NAMED_OWN_REPOSITORY,
    ("reusable-release-version-pr.yml", "prepare", "app-token"): NAMED_OWN_REPOSITORY,
    (
        "reusable-release-version-pr.yml",
        "version-pr",
        "app-token",
    ): NAMED_OWN_REPOSITORY,
    (
        "reusable-release-version-pr.yml",
        "hold-auto-merge",
        "app-token",
    ): NAMED_OWN_REPOSITORY,
    ("reusable-trivyignore-check.yml", "check", "app-token"): OWN_REPOSITORY,
    (
        "reusable-vuln-suppression-check.yml",
        "vuln-suppression-check",
        "app-token",
    ): OWN_REPOSITORY,
    # Installation-wide on purpose: it writes an organisation variable.
    ("runner-governor.yml", "governor", "token"): {"owner": "lgtm-hq"},
}
# The generated tooling mint, which any job may hold before its own mint.
TOOLING_SCOPE: Inputs = {
    "owner": "${{ steps." + app.TARGET_ID + ".outputs.owner }}",
    "repositories": "${{ steps." + app.TARGET_ID + ".outputs.repository }}",
}
# What a callable workflow's checkout of its caller may also set. Nothing it
# fetches is run before the mint.
CALLER_CHECKOUT: Inputs = {"path": "caller", "ref": "${{ github.sha }}"}
# The tooling checkout, exactly. validate_tooling_token.py holds its token.
TOOLING_CHECKOUT = {"path": TOOLING_PATH, "repository": WORKFLOW_REPOSITORY}
TOOLING_REFS = frozenset(
    {
        "${{ job.workflow_sha || inputs.tooling-ref || 'tooling-ref-required' }}",
        "${{ inputs.tooling-ref != '' && inputs.tooling-ref || job.workflow_sha "
        "|| 'tooling-ref-required' }}",
    },
)

# Generated blocks and inline scripts besides those of tooling_app_ambient.py,
# with their env: keys.
MORE_BLOCKS: dict[str, frozenset[str]] = {
    "refuse-diverging-tooling-ref": frozenset(
        {"ALLOW_DIVERGENCE", "TOOLING_REF_OVERRIDE", "WORKFLOW_SHA"},
    ),
}
MORE_SCRIPTS: dict[str, frozenset[str]] = {
    # The generated check step of the tooling mint.
    str(app.TARGET_STEP["run"]): frozenset(app.TARGET_STEP["env"]),
    # reusable-ai-review.yml: fails when the review App pair is not set.
    (
        '[[ -z "${APP_ID}" || "${APP_KEY_PRESENT}" != "true" ]] || exit 0\n'
        "printf '%s\\n' \"${MISSING_APP_ERRORS}\"\nexit 1\n"
    ): frozenset({"APP_ID", "APP_KEY_PRESENT", "MISSING_APP_ERRORS"}),
}
SCRIPTS_DIR = f"{TOOLING_PATH}/scripts/ci/actions"
REVIEW = f"{SCRIPTS_DIR}/run-ai-review.sh"
AUTH = f"python3 -I {SCRIPTS_DIR}/ai_review_auth.py"
# The nine scripts that run before a mint, by exact call and `STEP` value
# (empty without one), with their env: keys, STEP included.
PRE_MINT_CALLS: dict[tuple[str, str], frozenset[str]] = {
    # Read-only pull request checks; writes one step output.
    ("python3 -I scripts/ci/release/tool-pin-release-gate.py", ""): frozenset(
        {
            "DEFAULT_BRANCH",
            "GH_TOKEN",
            "HEAD_SHA",
            "PIN_AUTHOR",
            "RELEASE_BOT",
            "RELEASE_FILES",
        },
    ),
    # Installs one pinned, checksummed binary and adds it to the PATH
    # (GITHUB_PATH), as install-ai-review-cli.sh below does with its CLI.
    ("bash scripts/ci/runners/install-blacksmith.sh", ""): frozenset(),
    # Prints a warning.
    (f"bash {SCRIPTS_DIR}/warn-deprecated-workflow-input.sh", ""): frozenset(
        {"DEFAULT_VALUE", "INPUT_NAME", "INPUT_VALUE", "ISSUE", "REPLACEMENT"},
    ),
    (f"bash {SCRIPTS_DIR}/warn-tooling-ref-override.sh", ""): frozenset(
        {"TOOLING_REF_OVERRIDE", "WORKFLOW_SHA"},
    ),
    # Writes the tooling commit as a step output.
    (
        f"bash {TOOLING_PATH}/scripts/ci/release/resolve-tooling-ref.sh",
        "",
    ): frozenset({"GH_REPO", "GH_SHA", "TOOLING_REF", "WORKFLOW_SHA"}),
    # reusable-ai-review.yml. Only these steps of run-ai-review.sh: the review
    # itself (`run`) and its LINTRO_BIN come after the mint.
    (REVIEW, "preflight"): frozenset(
        {
            "AI_REVIEW_DEPTH",
            "AI_REVIEW_STRICTNESS",
            "BASE_REPO",
            "EVENT_NAME",
            "HEAD_REPO",
            "PR_NUMBER",
            "STEP",
        },
    ),
    (REVIEW, "size"): frozenset(
        {"GH_TOKEN", "GITHUB_REPOSITORY", "MAX_DIFF_LINES", "PR_NUMBER", "STEP"},
    ),
    (REVIEW, "install"): frozenset(
        {"LINTRO_VERSION", "PYTHON_VERSION", "STEP", "VENV_DIR"},
    ),
    (REVIEW, "locate"): frozenset(
        {"GH_TOKEN", "GITHUB_REPOSITORY", "GITHUB_RUN_ID", "PR_NUMBER", "STEP"},
    ),
    (f"{SCRIPTS_DIR}/resolve-ai-review-provider.sh", ""): frozenset(
        {
            "AUTH_INPUT",
            "CONFIG_PATH",
            "EGRESS_POLICY",
            "MAX_COST_INPUT",
            "MODEL_INPUT",
            "PROVIDER_INPUT",
            "TRANSPORT_INPUT",
            "VAR_AUTH",
            "VAR_MAX_COST",
            "VAR_MODEL",
            "VAR_PROVIDER",
            "VAR_TRANSPORT",
        },
    ),
    (f"{AUTH} --init-invocation", ""): frozenset(),
    (f"{AUTH} --prepare-execution", ""): frozenset({"AI_REVIEW_INVOCATION"}),
    (f"{SCRIPTS_DIR}/install-ai-review-cli.sh", ""): frozenset(
        {"AI_TOOLS_PREFIX", "PROVIDER", "TRANSPORT"},
    ),
}

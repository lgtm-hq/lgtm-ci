#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# For license details, see the repository root LICENSE file.
"""The registry of generated inline blocks (#1450, #1624).

Each entry names a tested source script, how many copies the workflows must
carry and why the copy is inline. ``sync_inline_blocks.py`` writes and checks
the copies; the inline-shell and tooling-token validators read the same
registry through it. Kept apart from the generator so that registering a
block does not grow the generator module (#1753).
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Block:
    """One generated inline block.

    Attributes:
        script: Source script path relative to the repository root.
        copies: Number of marker pairs the workflows must carry in total.
        reason: Why the copy is inline instead of a call to the script file,
            completing "Inline because ...". It goes into every copy's header
            and into docs/inline-shell.md.
    """

    script: str
    copies: int
    reason: str


BLOCKS: dict[str, Block] = {
    # The "Fail on unknown egress-preset" step right after the harden-runner
    # agent check of every reusable that takes egress-preset (#913, #1624).
    "fail-unknown-egress-preset": Block(
        script="scripts/ci/bootstrap/fail-unknown-egress-preset.sh",
        copies=107,
        reason=("it runs after harden-runner, before any checkout"),
    ),
    # The "Stop on GitHub Enterprise Server" step of every workflow that is
    # `no` there; scripts/ci/catalog/server_stop.py writes the step (#2102).
    "stop-on-enterprise-server": Block(
        script="scripts/ci/bootstrap/stop-on-enterprise-server.sh",
        copies=28,
        reason="it is the first step, before any checkout",
    ),
    # The "Decide repository visibility" step of the egress-preset job of
    # reusable-scorecards.yml, for any guard that must know "public" (#2173).
    "repository-visibility": Block(
        script="scripts/ci/bootstrap/repository_visibility.py",
        copies=1,
        reason="its job has no checkout or credential",
    ),
    # The "Decide Scorecard publication" step right after it (#2173).
    "scorecard-publication": Block(
        script="scripts/ci/bootstrap/scorecard_publication.py",
        copies=1,
        reason="its job has no checkout or credential",
    ),
    "prepare-trivyignore": Block(
        script="scripts/ci/bootstrap/prepare-trivyignore.sh",
        copies=4,
        reason="caller-selected tooling must not choose the policy checkout directory",
    ),
    "resolve-trivyignore": Block(
        script="scripts/ci/bootstrap/resolve-trivyignore.sh",
        copies=4,
        reason="caller-selected tooling must not decide which suppressions reach Trivy",
    ),
    "install-verified-trivy": Block(
        script="scripts/ci/bootstrap/install-verified-trivy.sh",
        copies=5,
        reason=(
            "on GHES the caller selects the tooling tree, which must not control "
            "Trivy's checksums"
        ),
    ),
    # The "Refuse an untrusted deploy trigger" step of the build and deploy
    # jobs of reusable-deploy-site-with-reports.yml, right before each job's
    # caller checkout (#1739).
    "refuse-untrusted-deploy-trigger": Block(
        script="scripts/ci/bootstrap/refuse-untrusted-deploy-trigger.sh",
        copies=2,
        reason=(
            "it runs before any checkout and must not be loaded from the "
            "commit it judges"
        ),
    ),
    "refuse-diverging-tooling-ref": Block(
        script=".github/actions/checkout-and-harden/check-tooling-ref-divergence.sh",
        copies=14,
        reason="it judges the tooling checkout, which must not supply its verdict",
    ),
    # The "Validate version update hook inputs" step of the prepare and
    # version-update-hook jobs of reusable-release-version-pr.yml (#1753).
    "validate-hook-inputs": Block(
        script="scripts/ci/bootstrap/validate-hook-inputs.sh",
        copies=2,
        reason="it runs before any checkout",
    ),
    # The "Validate package-manager inputs" step, the whole shell-only
    # validate-inputs job of reusable-test-python.yml (#1982).
    "validate-python-pm-inputs": Block(
        script="scripts/ci/bootstrap/validate-python-pm-inputs.sh",
        copies=1,
        reason="its job has no checkout, action or credential",
    ),
    # The "Fail if validation or collection did not succeed" step, the whole
    # shell-only aggregate-gate job of reusable-test-python.yml (#1982).
    "python-results-gate": Block(
        script="scripts/ci/bootstrap/python-results-gate.sh",
        copies=1,
        reason="its job has no checkout, action or credential",
    ),
    # The "Refuse files under the reserved tooling path" step right after the
    # caller checkout of the quality job of reusable-quality-lint.yml (the
    # one pull-request-time place) and of the prepare, version-update-hook
    # and version-pr jobs of reusable-release-version-pr.yml (#1830).
    # tests/python/test_reserved_tooling_path_steps.py pins exactly these.
    "refuse-reserved-tooling-path": Block(
        script=".github/actions/checkout-and-harden/refuse-reserved-tooling-path.sh",
        copies=4,
        reason="it runs before the tooling is on disk",
    ),
    # Four in the release reusables (the last in the hold-auto-merge job,
    # #910), one in the vuln-suppression cleanup job (#1687).
    "select-app-credential": Block(
        script="scripts/ci/bootstrap/select-app-credential.sh",
        copies=5,
        reason="it runs before the tooling checkout, which needs its token",
    ),
    # The "Check cleanup token credential" step of the vuln-suppression
    # cleanup job (#1687, #1691).
    "select-cleanup-token": Block(
        script="scripts/ci/bootstrap/select-cleanup-token.sh",
        copies=1,
        reason="it runs before the repository checkout, which needs its token",
    ),
    # The hook tooling in the version-update-hook job, and the tooling the
    # version-pr job moved out before PR creation (#1622), both in
    # reusable-release-version-pr.yml.
    "verify-extract-hook-tooling": Block(
        script="scripts/ci/bootstrap/verify-extract-hook-tooling.sh",
        copies=2,
        reason=("it puts the tooling on disk and must not run code from it"),
    ),
    # The optional tooling App credential (#1622): the presence flags in the
    # `env:` of each job that mints, and the check and mint steps right before
    # that job's first tooling consumer. One pair per such job;
    # validate_tooling_token.py pins their text and placement. Jobs in
    # every reusable with a tooling consumer: the pilot
    # reusable-semantic-pr-title.yml (1), the test family (34; read-only
    # variants included), the Docker, link-check, artifact-report and
    # validate reusables (14), the quality-gate, publish, deploy, security
    # and PR-automation reusables (40) and the build, release and package
    # publishing reusables (26).
    "tooling-app-flags": Block(
        script="scripts/ci/bootstrap/tooling-app-flags.yml",
        copies=115,
        reason=("job env: entries cannot call a script"),
    ),
    "tooling-app-mint": Block(
        script="scripts/ci/bootstrap/tooling-app-mint.yml",
        copies=115,
        reason=("they mint the token the tooling checkout uses"),
    ),
    # One after every step-security/harden-runner step except the Scorecard
    # job's (#1203), in .github/workflows and examples/.
    # tests/python/test_harden_runner_verify_contract.py pins the placement
    # and the exemption.
    "verify-harden-runner-agent": Block(
        script="scripts/ci/bootstrap/verify-harden-runner-agent.sh",
        copies=139,
        reason=("it runs after harden-runner, before any checkout"),
    ),
    # The last step of every job that carries the verify step above (#1203),
    # plus one right before each irreversible publish step (#1551).
    # The contract
    # test pins their positions and if:.
    "recheck-harden-runner-agent": Block(
        script="scripts/ci/bootstrap/recheck-harden-runner-agent.sh",
        copies=181,
        reason="not every job checks the tooling out, and job steps can change it",
    ),
}

# lgtm-ci documentation

Reusable CI/CD components for GitHub Actions: composite actions, reusable
workflows, shell libraries and Python tooling. Start with
[getting-started.md](getting-started.md) for a first caller, or jump
straight to a component index below.

## Component index

| Area               | Index                                            | Covers                                                                                             |
| ------------------ | ------------------------------------------------ | -------------------------------------------------------------------------------------------------- |
| Composite actions  | [actions/README.md](actions/README.md)           | Setup, security, testing, coverage, publishing, release, PR comments                               |
| Reusable workflows | [workflows/README.md](workflows/README.md)       | Full catalog + category deep-dives (testing, publishing, deployment)                               |
| Shell libraries    | [libraries/README.md](libraries/README.md)       | `scripts/ci/lib/` layout + [function reference](libraries/reference.md)                            |
| Python tooling     | [Python on the runner](contract/python.md)       | Interpreter selection, [script standard](source-standard.md), [shared helpers](../scripts/ci/lib/) |
| Package managers   | [Package managers](contract/package-managers.md) | `uv`/`bun` defaults, selecting npm, pnpm, Pipenv or Poetry, install options, caches                |

## Guides

**Breaking change in v0.125.** [Release SBOM uploads](migration/v0.125.md#sbom-release-uploads-require-signed-pairs)
require each SBOM and its signed `.bundle`. Use `mode: release-assets` and
`sign: true`. Pin both workflows to the same trusted release SHA or supply
the trusted producer pin in `producer-sha`. Keep the uploader's `sbom-upload`
preset so Cosign can fetch trust metadata.

- [See what leaves your repository](what-leaves-your-repository.md) before you
  use lgtm-ci in a private repository.
- [Choose an egress preset](contract/egress-presets.md) from the 28 composable
  presets. Each workflow accepts a subset.
- [Verify signed releases](release-security-policy.md#9-verification) with
  GitHub attestations, Cosign signatures and checksums for the artifact type.
- [Run the external consumer canary](contract/external-verification.md#the-canary)
  to test proposed changes from a separate repository before merging.

| Doc                                                      | Covers                                                                                                                                                         |
| -------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| [getting-started.md](getting-started.md)                 | Installation, versioning/pinning model, first caller                                                                                                           |
| [onboarding.md](onboarding.md)                           | Task-ordered consumer setup: starter examples, secrets, egress audit→block, SHA pinning                                                                        |
| [What leaves](what-leaves-your-repository.md)            | What can become public or go to an outside service, per workflow, and how to switch it off                                                                     |
| [catalog.md](catalog.md)                                 | Support tier, evidence, permissions, check names and deprecations of every workflow and action (generated)                                                     |
| [governance.md](governance.md)                           | Tier promises, exact-SHA pinning, deprecation lifecycle, known-consumer registry, removal gate                                                                 |
| [duplication-scan.md](duplication-scan.md)               | Scheduled cross-repository CI duplication audit, issue deduplication, privacy and rollout                                                                      |
| [workflow-contract.md](workflow-contract.md)             | Standard inputs, permissions by mode, egress presets, action pinning policy, org ruleset check names                                                           |
| [reusable-workflows.md](reusable-workflows.md)           | Full per-workflow inputs/outputs/examples                                                                                                                      |
| [pages-publishing.md](pages-publishing.md)               | GitHub Pages: the two ways, and who can read the site                                                                                                          |
| [python-release-publish.md](python-release-publish.md)   | Production tag-push layout, PyPI trusted publishing, Homebrew tap dispatch                                                                                     |
| [release-security-policy.md](release-security-policy.md) | Org-wide release policy: mandatory evidence per artifact class, build-then-publish ordering, blocking failures, partial states, recovery tiers, backfills      |
| [release-tag-protection.md](release-tag-protection.md)   | Who may create, move and delete release tags, the tag rulesets, immutable releases, recovery and exceptions (#1752)                                            |
| [reusable-splits.md](reusable-splits.md)                 | Permission/secret inventory of the high-branching reusables and their read-only variants (#1081)                                                               |
| [rust-testing.md](rust-testing.md)                       | Nextest config, fast-tests-vs-coverage, Rust workspace layouts                                                                                                 |
| [Migration guides](migration/README.md)                  | Breaking changes and upgrade instructions by release                                                                                                           |
| [Other servers](guides/other-github-servers.md)          | Which server the scripts ask on `<name>.ghe.com` and Enterprise Server, and which hosts to allow                                                               |
| [release-changelog.md](release-changelog.md)             | Keep a Changelog migration for `reusable-release-version-pr.yml`                                                                                               |
| [org-rulesets.md](org-rulesets.md)                       | Org ruleset registry, required check-name contract, sync tooling                                                                                               |
| [inline-shell.md](inline-shell.md)                       | Contributors: shell lives in script files; the two exceptions (generated copies, trivial steps) and the check that enforces them (#1624)                       |
| [source-standard.md](source-standard.md)                 | Contributors: Python or Bash, untested Bash, docstrings, the 400-line module limit and its exception list, the keyword-argument decision (#1626)               |
| [test-reports.md](test-reports.md)                       | What a test report looks like in every state; generated examples (#2123)                                                                                       |
| [comment-fields.md](comment-fields.md)                   | Callers: `comment-fields`, labelled values on every pull request comment: format, rules and messages, limits, placement, history (#1677)                       |
| [comment-sanitize.md](comment-sanitize.md)               | Contributors: the one sanitiser for untrusted text in pull request comments: modes, escaping rules, bash and Python use (#1676)                                |
| [junit-artifact.md](junit-artifact.md)                   | Callers: `junit-artifact` on `reusable-publish-test-summary.yml`, counting from JUnit XML: mapping, limits, untrusted XML, replacing a counting script (#1686) |

## Documentation conventions

### Caller snippets and permissions

Every YAML snippet that calls a reusable workflow is one of two classes,
enforced by `scripts/ci/docs/validate-caller-permissions.py` (CI job
`caller-permissions`):

- **Complete snippets** have a top-level `jobs:` key and are meant to be copied
  wholesale (`examples/**`, [getting-started.md](getting-started.md),
  [onboarding.md](onboarding.md), and the full examples in reference docs).
  Every reusable-workflow call in them carries the exact `permissions:` block
  the called workflow declares: the union of its job-level and workflow-level
  blocks (`write` outranks `read`), which GitHub validates statically before
  any job `if:` runs. Print it with
  `python3 scripts/ci/docs/validate-caller-permissions.py --union <file>.yml`.
- **Fragments** have no top-level `jobs:` key and demonstrate inputs, not a
  whole caller. They may omit `permissions:` only when the prose line directly
  above the fence marks them non-copyable:

  <!-- prettier-ignore -->
  `*Fragment: permissions omitted for brevity, not copyable as-is. See
  [Permissions by mode](workflow-contract.md#permissions-by-mode).*`

  An unmarked blockless fragment, or a complete snippet without the block,
  fails CI. A fragment that does carry a block is checked like a complete one.

Jobs whose steps use `lgtm-hq/lgtm-ci/.github/actions/detect-changes` must
grant `contents: read` and `pull-requests: read` (#669); the validator derives
that requirement as well.

## Versioning

lgtm-ci uses [semantic versioning](https://semver.org/) with
[conventional commits](https://www.conventionalcommits.org/) for automated
releases. [Resolve the release tag](onboarding.md#4-resolve-the-release-commit-sha)
and pin each `uses:` to its full 40-character commit SHA with a `# vX.Y.Z`
comment. The floating `@v0` tag is for trials only and can include breaking
changes. See the [pinning guide](getting-started.md#pinning).

## Development

Agents working in this repository load [AGENTS.md](../AGENTS.md) first: the commands, merge
contract and standing constraints in one page.

Workflow and action steps call script files under `scripts/`; inline shell is
limited to generated copies and trivial report-or-stop steps, enforced by the
`🐚 Inline Shell` CI job. See [inline-shell.md](inline-shell.md) for the rule,
both exceptions and the list of generated blocks.

Lintro formats and checks Python code at 88 columns.

See [Contributing](../CONTRIBUTING.md) for workflow reference generation
and the Python test baseline.

Python under `scripts/ci` has a docstring on every module, class and function and no module over
400 lines without a recorded reason, enforced by the `🐍 Source Standard` CI job. See
[source-standard.md](source-standard.md) for the rules, the exception list and the keyword-argument
decision.

Three guardrails hold the workflows and examples in place (#2277). Nested reusable calls forward
`runner-image`, `allowed-endpoints` and `allowed-endpoints-mode` (`🔁 Nested Egress Forwarding`);
every hardened reusable lets its caller set the egress allowlist (`🌐 Egress Input Coverage`);
every lgtm-ci reference in `examples/*.yml` resolves at its pin, read offline with `git cat-file`
(`🧷 Example Pins`). The first two keep their known gaps in exception lists beside the scripts in
`scripts/ci/workflows/`, which may only shrink: a stale entry fails. Run them locally:

```bash
uv run python scripts/ci/workflows/validate_nested_egress_forwarding.py
uv run python scripts/ci/workflows/validate_egress_input_coverage.py
uv run python scripts/ci/docs/validate_example_pins.py
```

CI and `reusable-quality-lint.yml` run **lintro inside the pinned
`ghcr.io/lgtm-hq/py-lintro` image** so every bundled tool is available.
Mirror CI locally:

```bash
export STEP=check
export LINTRO_IMAGE='ghcr.io/lgtm-hq/py-lintro@sha256:403da431d22e3cb46aca172d7c3665e17d3f27b051a85acb273807755723e905'
bash scripts/ci/quality/run-lintro-docker.sh
```

Quick iteration without Docker (optional tools may SKIP):

```bash
git clone https://github.com/lgtm-hq/lgtm-ci.git
cd lgtm-ci
uv sync --dev
STEP=check bash scripts/ci/quality/lint-check.sh
```

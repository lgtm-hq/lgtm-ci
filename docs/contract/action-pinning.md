# Action pinning policy

<!-- Begin guidance -->

Org repos must pin GitHub Actions to **commit SHAs only** and add a trailing
Renovate version comment on the same line. Tag refs (for example `@v4`) fail
`reusable-validate-action-pinning.yml` unless the action is listed in the narrow
`allow-tag-exceptions` input.

| Pin                                                       | Result                     |
| --------------------------------------------------------- | -------------------------- |
| `uses: org/action@sha`                                    | Fail — missing `# vX.Y.Z`  |
| `uses: org/action@v1.2.3`                                 | Fail — tag pin             |
| `uses: org/action@sha # v1.2.3`                           | Pass                       |
| `tooling-ref: 'sha'`                                      | Fail — missing `# vX.Y.Z`  |
| `tooling-ref: 'sha' # v0.18.4`                            | Pass                       |
| `ref: 'sha'` under `repository: lgtm-hq/lgtm-ci` checkout | Same rule as `tooling-ref` |

Use the **release commit SHA** for `tooling-ref` and lgtm-ci checkout `ref` pins, not the
annotated tag object SHA. For example, `v0.18.4` resolves to release commit
`d3736367191ddaf56c41804d2dd5174732ed2d2b`, not tag object `95e202ae…`.

Canonical examples:

```yaml
uses: actions/checkout@a5ac7e51b41094c92402da3b24376905380afc29 # v4
tooling-ref: "cb1e72832766e57d03440b666c40aba5cb6d3111" # v0.132.0
```

Template expressions (for example `${{ inputs.tooling-ref }}`) are ignored.
Bare SHA pins without version comments are invisible to Renovate and are blocked
by design.

## Tag verification (`verify-tags`)

`verify-tags` defaults to **true**: each `sha # vX.Y.Z` pin is checked by
resolving the commented tag with Git, or else the GitHub API, and comparing it to the
pinned SHA. A comment that resolves to a different SHA (a lying pin) fails
validation. So does a tag that GitHub gave no answer for, because nobody knows
whether that pin is right; the report says why there is no answer and what to do.
With `fail-on-error: false` the check stays green and says that it is not complete.
This requires a `GH_TOKEN` for API access — the action falls back
through the explicit `gh-token` input, a caller-set `GH_TOKEN` env var, then the
workflow token.

Offline/air-gapped runners, or environments where the GitHub API is
unreachable, opt out with `verify-tags: false` and leave `audit-transitive` off. The
report then says that no version was compared.

The report counts every place where a version is used:

| Number                           | Meaning                                                                          | Red                               |
| -------------------------------- | -------------------------------------------------------------------------------- | --------------------------------- |
| Checked                          | GitHub said which commit the version names                                       | When it is another commit         |
| No answer                        | GitHub was asked, and did not say                                                | Yes                               |
| Not asked about                  | Your own server does not show the action, and its name is not sent to github.com | No, but the check is not complete |
| Warnings about composite actions | From `audit-transitive`                                                          | No                                |

## Composite actions calling sibling lgtm-ci actions

Composite `action.yml` files must not call sibling lgtm-ci actions with a remote
template ref:

```yaml
uses: lgtm-hq/lgtm-ci/.github/actions/setup-python@${{ inputs.tooling-ref }}
```

GitHub validates nested composite `uses:` values before composite inputs are
available, so this pattern fails during workflow template validation. Workflows
and reusable workflows may still pass `${{ inputs.tooling-ref }}` to checkout
`ref:` values or reusable workflow inputs; this restriction is only for
composite action `uses:` fields.

A workspace-relative path is equally wrong:

```yaml
uses: ./.github/actions/setup-python
```

GitHub resolves `./` against `github.workspace`, which is the **caller's**
checkout. The reference only works when the caller happens to have lgtm-ci
checked out at the workspace root (lgtm-ci's own CI); from any other
repository it fails with
`Can't find 'action.yml' … under <workspace>/.github/actions/setup-python`
(#1075).

The GitHub.com **self-repository reference** `$/<path>` (resolves to the
repository and SHA of the file that contains it) is **not** used either, and
`tests/bats/contract/test_composite_references.bats` fails if any
`.github/actions/**/action.yml` contains `$/` (#1469). lgtm-ci must run on
GitHub Enterprise Server and on self-hosted runners older than 2.336.0, and
neither supports `$/` (see the
[self-repository references announcement](https://github.com/orgs/community/discussions/26245)).

Composite actions therefore pin the third-party actions their sibling would
have run and call the sibling's script through their own
`GITHUB_ACTION_PATH`, so `uses: lgtm-hq/lgtm-ci/.github/actions/<name>@<sha>`
works from a consumer workflow that checks out only its own source, on every
platform:

- `run-pytest` carries `setup-python`'s steps at its defaults (#1469):
  `astral-sh/setup-uv` with the same uv pin (asserted equal by
  `tests/bats/unit/renovate/test_tool_pins.bats`), the same `actions/cache`
  paths and key, and `scripts/ci/actions/setup-python.sh` for the uv, Python
  and `uv sync --frozen` steps. It writes nothing into the caller's workspace
  beyond what `setup-python` did.
- The Node runners `run-vitest`, `run-playwright`, and `run-lighthouse` pin
  `actions/setup-node`, `oven-sh/setup-bun`, and `pnpm/action-setup` directly
  and gate the last two on `package-manager` (#1077).

`validate-action-pinning` still exempts a plain `$/<path>` ref (a value
carrying `@ref` or a `..` segment is checked like any other ref) because such a
ref is pinned by construction; the contract test above is what keeps `$/` out
of lgtm-ci's own actions.

A composite action that needs a whole sibling action stages its own
repository's tooling into the workspace and calls the sibling by that local
path. The runner has already downloaded the action's whole repository for the
`uses:` pin, so `scripts/ci/actions/stage-action-tooling.sh` copies
`.github/actions`, `scripts` and (when the repository has it) `schemas` from
there into `.lgtm-ci-tooling` and exports `SCRIPTS_DIR`. `prepare-pypi-upload`
does this: it names no owner or repository, clones nothing, a fork or mirror
serves its own copy, and it carries no `$/` ref, so it runs on GitHub
Enterprise Server and on self-hosted runners older than 2.336.0 (#1451).
`pytest-results` stages the same way and runs the staged scripts directly,
with no sibling action (#1834).
`scripts/ci/quality/validate-results-schema-sparse-checkout.sh` fails when an
action that reaches `lib/testing/results.sh` stages its tooling and the
staging script does not copy `schemas`. `prepare-pypi-upload`'s
`tooling-ref` input is deprecated and ignored:

```yaml
- name: Stage tooling from the action's own repository
  shell: bash
  env:
    TOOLING_REF: ${{ inputs.tooling-ref }}
  run: bash "${GITHUB_ACTION_PATH}/../../../scripts/ci/actions/stage-action-tooling.sh"

- name: Setup Python
  uses: ./.lgtm-ci-tooling/.github/actions/setup-python
```

The staging step has to be invoked through `GITHUB_ACTION_PATH`, because the
staged copy does not exist yet. It derives the repository root from that path
alone, never from `git rev-parse`, which on a self-hosted runner can report an
unrelated repository that encloses the runner's `_actions` directory. An
existing `.lgtm-ci-tooling` is replaced as a whole (with a warning when the
action did not stage it), so the staged tree never mixes two commits; a
checkout the action itself was loaded from at that path is used in place. A
composite that checks tooling out into `.lgtm-ci-tooling` instead may likewise
call sibling actions by that local path, after the checkout.

`tests/bats/integration/test_composite_action_refs.bats` guards this contract
and fails if any `.github/actions/**/action.yml` uses
`lgtm-hq/lgtm-ci/...@${{ ... }}`;
`tests/bats/contract/test_composite_references.bats` additionally forbids
`uses: ./.github/actions/...` and requires every nested `uses:` in a composite
to be a SHA-pinned remote, `docker://`, or `./.lgtm-ci-tooling/` ref, the
last only after a staging step or a tooling checkout in the same action; it
rejects `$/` (#1469).
The external fixture `TurboCoder13/lgtm-ci-consumer-fixture`
(`actions-direct.yml`) exercises the direct path at a pinned lgtm-ci SHA with
no lgtm-ci checkout. Hardened caller jobs that run composites with
tooling checkout need egress for `codeload.github.com`, `astral.sh`, and
`releases.astral.sh`; see the PyPI egress examples above.

<!-- End guidance -->

<!-- Generated by scripts/ci/docs/render_workflows.py. -->

## Workflow reference

- [`reusable-validate-action-pinning`](../reference/reusable-validate-action-pinning.md)

[Back to Reusable Workflow Contract](../workflow-contract.md)

# Tooling App credential (#1622)

<!-- Begin guidance -->

See [registration, pin scope and troubleshooting](tooling-app-pins.md) for setup.

A caller can give the tooling checkout a GitHub App instead of a stored
token. Each job then mints its own installation token just before its first
tooling consumer: the tooling checkout or the `checkout-and-harden` call.
**Rollout:** every reusable with a tooling consumer accepts the App secrets,
and so do the two that have no tooling checkout of their own and only forward
them, `reusable-release-recover.yml` and `reusable-rust-build.yml`.
`tests/python/test_tooling_app_rollout.py` holds the workflows to this rule.

A reusable that calls another reusable of this repository forwards the pair
on every such call, so the secrets reach each nested tooling consumer; for
example the Docker, Rust release and release recovery reusables forward it to
the reusables they call. In the Docker build and smoke-test jobs, the
workflow readiness helper checkout reads the tooling repository too, so it
takes the same token as the tooling checkout. A release job that also mints
the release App token keeps the two apart: the tooling token goes only to
the tooling consumers, and the release token never goes to them.

<!-- markdownlint-disable MD013 -- expression lines exceed the limit -->

```yaml
jobs:
  semantic-title:
    uses: <owner>/<mirror>/.github/workflows/reusable-semantic-pr-title.yml@<sha>
    secrets:
      LGTM_CI_TOOLING_APP_CLIENT_ID: ${{ secrets.LGTM_CI_TOOLING_APP_CLIENT_ID }}
      LGTM_CI_TOOLING_APP_PRIVATE_KEY: ${{ secrets.LGTM_CI_TOOLING_APP_PRIVATE_KEY }}
```

<!-- markdownlint-enable MD013 -->

- **The registration is the limit, so it must be exact.** The App's
  registration and installation bound everything a token can hold; the
  `permission-contents: read` the mint asks for only narrows a token inside
  them. Register the App under the account that owns the tooling repository,
  and:
  - it **must** have the repository permission **Contents: Read-only** and no
    other permission (GitHub adds Metadata: Read-only), and no organisation or
    account permissions;
  - it **must** be installed on **only the tooling repository** ("Only select
    repositories");
  - it needs no webhook and no events;
  - store its client ID and a private key as the two secrets above, as
    repository or organisation secrets of the callers.
- **Prefer the App where you can register one.** Its tokens last at most an
  hour and cover one repository with one permission; a stored token lives
  until someone rotates it.
- **The private key is the long-lived secret.** Every job that takes the pair
  holds the key, not only a one-hour token, and code that can read what the
  runner holds can read the key. Pass the pair only from trusted callers to
  trusted runners. To rotate it, generate a new private key in the App's
  settings, update the secret, then delete the old key there. GitHub accepts
  either key until the old one is deleted, so nothing breaks in between.
- **When the App is requested, the consumers get the App token or nothing.**
  If either App secret is set, the tooling checkout and `checkout-and-harden`
  receive the minted token or the sentinel `no-tooling-app-token`, which
  cannot authenticate, so the checkout fails at git's authentication step. They
  never fall back to `LGTM_CI_TOOLING_TOKEN` or `github.token`, not even when
  the mint failed and a consumer runs anyway (for example under `always()`).
  If neither is set, the order is as before: `LGTM_CI_TOOLING_TOKEN`, then
  `github.token` (`checkout-and-harden` falls back to `github.token` itself):

  <!-- markdownlint-disable MD013 -- expression lines exceed the limit -->

  ```yaml
  token: ${{ (secrets.LGTM_CI_TOOLING_APP_CLIENT_ID != '' || secrets.LGTM_CI_TOOLING_APP_PRIVATE_KEY != '') && (steps.tooling-app-token.outputs.token || 'no-tooling-app-token') || secrets.LGTM_CI_TOOLING_TOKEN || github.token }}
  tooling-token: ${{ (secrets.LGTM_CI_TOOLING_APP_CLIENT_ID != '' || secrets.LGTM_CI_TOOLING_APP_PRIVATE_KEY != '') && (steps.tooling-app-token.outputs.token || 'no-tooling-app-token') || secrets.LGTM_CI_TOOLING_TOKEN }}
  ```

  <!-- markdownlint-enable MD013 -->

- **A caller that passes neither secret runs neither App step.** Both are
  skipped, no API is called, and the checkout behaves as before.
- **Every caller must be able to download the minting action.** A job that
  names an action has it resolved and downloaded while the job is set up,
  before any step's `if:` is evaluated, so this holds whether or not the App
  steps run. That is how the runner is written: `JobExtension.cs` prepares the
  actions of all the job's steps, and `ActionManager.cs` reports a failure as
  "Failed to resolve action download info" (both in `src/Runner.Worker/` of
  `actions/runner`, read at commit `7afce9ed`; not observed here). So an
  organisation that allows only listed actions must allow
  `actions/create-github-app-token` at the pinned commit, and a GitHub
  Enterprise Server instance must have that action available, or every job
  that takes the pair fails at "Set up job", including for callers that pass
  nothing.
- **One secret without the other fails the job** at "Check tooling App
  credential", before the tooling checkout, with the error "incomplete
  tooling App credential".
- **The mint runs only when a consumer will.** When every tooling consumer of
  a job has an `if:`, the job `env:` sets `LGTM_CI_TOOLING_APP_NEEDED` to a
  Boolean of those conditions: each in parentheses, joined by `||`, then
  `&& 'true' || 'false'`, so the value is always the string `true` or
  `false` and a condition whose value is `'false'` or `''` decides the mint
  as it decides the consumer. The two App steps run only when it is not
  `false`. In `reusable-semantic-pr-title.yml` it is
  `${{ (github.event_name != 'merge_group') && 'true' || 'false' }}`, so a
  merge-queue run mints nothing and does not depend on the App. When any
  consumer is unconditional, the variable is absent and the steps run whenever
  the job does. The validator holds the variable to the consumers' current
  conditions, compares string literals as written, and refuses a condition
  that reads the `steps`, `runner`, `env` or `job` context in any form, or a
  status function, because a job `env:` cannot evaluate it.
- **What the mint asks for.** The owner and name come from the same value the
  tooling checkout reads, `job.workflow_repository`, so a copy under another
  namespace mints for its own tooling repository. Where that value is empty
  (a GitHub Enterprise Server, for example), the fallback names the upstream
  repository; the mint then succeeds only if the App happens to be installed
  there, so do not rely on the App path there. The minting action is
  `actions/create-github-app-token`, pinned to the same commit as in the
  release workflows. It signs with the App key and needs no `permissions:` on
  the job. It runs on Node 24, so a self-hosted runner needs runner version
  2.327.0 or newer.
- **A token lasts at most an hour.** A job that runs longer than that and has
  a tooling consumer late in the job fails that checkout on an expired token.
  No reusable has one: the `version-pr` job of
  `reusable-release-version-pr.yml`, which used to check the tooling out
  again under `always()` after "Create or update version PR", now moves it
  out of the workspace into a tarball under `runner.temp` before that step
  (`scripts/ci/release/stash-tooling-checkout.sh`, which records the
  tarball's SHA-256 as a step output) and puts it back afterwards with the
  workflow-owned `verify-extract-hook-tooling` block. That block copies the
  tarball once into a private directory, checks the digest of the copy and
  extracts only from it, refuses a non-regular file and any absolute, `..`
  or link member, and never runs code from it. If the restore fails, no
  later step in the job runs anything from `.lgtm-ci-tooling`. The digest
  catches changes between steps and accidental changes, not a hostile action
  in the same job, which could already alter `PATH` or `BASH_ENV` through
  `GITHUB_ENV`; the old second checkout had the same exposure. The job checks
  out and mints once. Digests use `sha256sum` when present, else
  `shasum -a 256`.
- **What may reach the mint.** The action reads every `INPUT_PERMISSION-*`
  variable in its environment as a requested permission, and the check step
  before it is a bash script. The validator refuses the known ways in, and an
  allow-list bounds the rest:
  - The workflow `env:` and the `env:` of every job that mints may set only
    the names on a reviewed list in the validator (`ENV_KEYS` in
    `scripts/ci/quality/tooling_app_ambient.py`), each with its reason; any
    other name is refused, so a new one is one reviewed edit. Today the list
    is `LGTM_CI_EGRESS_PRESETS`, the two `LGTM_CI_EGRESS_RESULTS_STORAGE*`
    values beside it, the three `LGTM_CI_TOOLING_APP_*` variables,
    `GIT_DEPS_TOKEN_PRESENT`, the four `AI_REVIEW_*` choices,
    `LINTRO_IMAGE` and the three `CANARY_*` limits of the consumer canary. A
    deny-list cannot keep up: git reads its configuration from the environment
    (`GIT_CONFIG_*`, `GIT_CONFIG_GLOBAL`) and runs
    filters and hooks during the caller checkout, OpenSSL loads modules into
    the mint's Node process (`OPENSSL_CONF`, `OPENSSL_MODULES`), and bash, the
    dynamic loader, proxies and `HARDEN_RUNNER_*` all read their own
    variables. A job that does not mint keeps the narrower rule: plain
    upper-case names off a loader list. `GITHUB_*` and `RUNNER_*` defaults
    cannot be overridden at all: GitHub documents that such an assignment is
    ignored ("Variables" reference, "Default environment variables").
  - No `defaults.run` in the file, and no `container:` in a job that mints: a
    containerised job cannot take the App pair until its environment has a
    contract. Services are allowed.
  - Every step before the mint is a reviewed shape: an action on a short list,
    at its exact pin, with no `env:` (harden-runner, the caller checkout, the
    release App mint); a generated block on a short list with its reviewed
    body (the stop on GitHub Enterprise Server, the harden-runner
    verification, the release App credential selection); or one of four
    hand-written scripts that only print a message and exit, exactly as
    written. Only `shell: bash` or no `shell:`, and no `working-directory`,
    `continue-on-error` or other key. Anything else is refused, whatever its
    text says.
- **Who can read the token.** Only the tooling checkout's `token:` and
  `checkout-and-harden`'s `tooling-token:` read it; the validator rejects any
  other reference. The checkout does not persist it: with
  `persist-credentials: false` it removes the auth config when the step ends.
  The runner masks the token in logs. Code that runs later in the job, on the
  same runner, can with effort read what the runner holds.
- **Revocation.** The token is revoked at job end on a best-effort basis: the
  action's post step tries, and a failure there is only a warning. A runner
  that is killed never runs it. Otherwise the token expires within the hour.
  It is not revoked straight after the checkout: that would need one more step
  holding the token, and `checkout-and-harden` reads it again a few steps
  later.
- **Egress.** The mint and the revocation call `api.github.com`, which every
  egress preset already allows. If you replace the allow-list with
  `allowed-endpoints-mode: replace`, keep `api.github.com:443` in it.
- **Fork pull requests and Dependabot runs get no secret.** Neither App
  secret is set, nothing is minted, and the checkout falls back as described
  above.
- **The steps are generated.** The job's presence flags and the two steps
  come from `scripts/ci/bootstrap/tooling-app-flags.yml` and
  `scripts/ci/bootstrap/tooling-app-mint.yml`, copied into each job by
  `scripts/ci/bootstrap/sync_inline_blocks.py`. A step `if:` cannot read
  secrets, so the job `env:` says whether each secret is set (`true` or
  `false`, never the value). Rewriting those variables, or
  `LGTM_CI_TOOLING_APP_NEEDED`, through `$GITHUB_ENV` can only skip the mint,
  and the consumers then get the sentinel.

<!-- End guidance -->

<!-- Generated by scripts/ci/docs/render_workflows.py. -->

## Workflow reference

- [`reusable-release-recover`](../reference/reusable-release-recover.md)
- [`reusable-release-version-pr`](../reference/reusable-release-version-pr.md)
- [`reusable-rust-build`](../reference/reusable-rust-build.md)
- [`reusable-semantic-pr-title`](../reference/reusable-semantic-pr-title.md)

[Back to Reusable Workflow Contract](../workflow-contract.md)

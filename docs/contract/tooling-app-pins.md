# Pin scope (#1829)

<!-- Begin guidance -->

**The default is unchanged.** Every workflow in the checked directory must use
one commit per action for `actions/create-github-app-token`,
`actions/checkout` and `step-security/harden-runner`, and a step before the
tooling App mint must use that commit. That is the `global` scope: it applies
when `LGTM_CI_TOOLING_PIN_SCOPE` is unset, empty or `global`, with the same
messages and exit codes as before.

**The `tooling` scope is an opt-in** for a repository that keeps its own
workflows beside generated copies of these reusables, so that its own
workflows can follow its own dependency updates. No reusable workflow or
action runs this validator. To opt in, set the repository or organisation
variable `LGTM_CI_TOOLING_PIN_SCOPE` to `tooling` and call the script directly.
This step assumes the repository to check is in the workspace, the tooling
is checked out at `.lgtm-ci-tooling`, and Python 3.11 or newer has PyYAML.

```yaml
- name: Check tooling token and action pins
  env:
    REPO_ROOT: ${{ github.workspace }}
    LGTM_CI_TOOLING_PIN_SCOPE: ${{ vars.LGTM_CI_TOOLING_PIN_SCOPE || 'global' }}
  run: bash .lgtm-ci-tooling/scripts/ci/quality/validate-tooling-token.sh
```

Any value other than `global`, `tooling` or empty fails with exit 2. The
validator also exits 2 if either directory in the `tooling` scope resolves
to the tooling checkout's own workflows or actions, even through a symlink.
There is no command-line flag and no setting in the checked tree.
While it is on, the check prints one `::notice::` per run saying so.

In the `tooling` scope:

- **The accepted commits come from the tooling's own files**, never from the
  workflows being checked:

  | Action                            | Accepted commit read from                                                 |
  | --------------------------------- | ------------------------------------------------------------------------- |
  | `actions/create-github-app-token` | `scripts/ci/bootstrap/tooling-app-mint.yml` (the mint source)             |
  | `actions/checkout`                | `.github/actions/checkout-and-harden/action.yml`                          |
  | `step-security/harden-runner`     | `HARDEN_SHA` in `scripts/ci/actions/validate-harden-runner-action-ref.sh` |

  In the YAML sources every parsed `uses:` value that names the action must
  be exactly `<action>@<40 hex>`, all the same commit; in the shell source
  exactly one line `HARDEN_SHA='<40 hex>'`, optionally with a comment.
  Anything else, or a missing file, is an error naming that file.

- **Held jobs.** When a workflow step in a held job calls one of the three
  actions directly, its `uses:` must pin the accepted commit, before or
  after the mint. Steps before the tooling App mint keep their reviewed
  shapes and the generated mint step keeps its exact text.
  A file is tainted, and every job in it held, when it
  is callable (`on.workflow_call`) and reads the `secrets` context in any way
  or passes `secrets: inherit`, or when it is not callable and names either
  tooling App secret or reads the `secrets` context in a way no name
  resolves (a computed index, `toJSON(secrets)`, the bare context). In an
  untainted file a job is held when it contains a mint (a step using
  `actions/create-github-app-token`, or any action other than checkout and
  harden-runner whose inputs or environment receive anything from
  `secrets`), unless every mint takes `client-id` or `app-id` and
  `private-key` each as exactly one literal `${{ secrets.NAME }}` naming
  another App's secret.
- **Free, and only reported.** A workflow that cannot be called and does
  not touch the tooling App secrets, and a callable workflow that uses no
  secrets. Each of their uses of the three actions that is not the accepted
  commit is printed as a `::notice::` and a job-summary line naming the
  file, the job and both refs, escaped so a value cannot start another
  workflow command. It says "different", never "older" or "newer", and never
  fails the check.
- **A hand-written workflow that cannot be called** and takes the App
  credential other than by forwarding it is checked by every rule of the App
  credential, except the secret declarations and the presence flags, which
  exist because of `workflow_call`.

**What it does not cover.** The following cases pass the pin check in
both scopes, including the `global` default.

- A local composite action such as `./.github/actions/wrap` can run
  `actions/checkout` or lgtm-ci code at another commit.
- After the mint, a step can call another lgtm-ci action such as
  `post-pr-comment` at another commit.
- The tooling checkout can set its `ref:` input to a different literal
  commit even when the checkout action itself uses the accepted pin.
- A remote wrapper action can run code at another commit because the
  validator does not inspect its steps.

The check also cannot follow a key that a workflow author deliberately
encodes in a job output and passes to another workflow, carries through an
artifact, or stores under another secret name.

Migration: nothing changes unless a maintainer sets the variable to
`tooling`. With it set, a held job whose `actions/checkout` or harden-runner
is pinned by tag (for example `@v4`) fails, because the `global` count reads
only full commits; and a hand-written workflow that names the tooling App
secrets outside the generated block fails the `leak` rule even at the
accepted commits. In the `tooling` scope the workflows that stay free can
follow the repository's own updates, and the notice reports their
differences.

## Registering the tooling App, step by step

Do this as an owner of the account that owns the tooling repository.

1. Open the settings of that account (for an organisation: **Settings**;
   for a user: your profile's **Settings**), then **Developer settings** →
   **GitHub Apps** → **New GitHub App**.
2. Give it a name and any homepage URL. Under **Webhook**, clear **Active**.
3. Under **Permissions** → **Repository permissions**, set **Contents** to
   **Read-only**. Leave every other repository, organisation and account
   permission at **No access**; GitHub adds **Metadata: Read-only** itself.
4. Under **Where can this GitHub App be installed?**, choose **Only on this
   account**, then **Create GitHub App**.
5. On the App's page, copy the **Client ID**. Under **Private keys**, choose
   **Generate a private key**; the browser downloads a `.pem` file. Keep it
   as it is (the `BEGIN RSA PRIVATE KEY` format GitHub produces is accepted).
6. Choose **Install App**, pick the account, select **Only select
   repositories**, choose the tooling repository and nothing else, and
   **Install**.
7. In each caller repository (or once in the organisation, with access for
   the callers), under **Settings** → **Secrets and variables** → **Actions**,
   add `LGTM_CI_TOOLING_APP_CLIENT_ID` with the client ID and
   `LGTM_CI_TOOLING_APP_PRIVATE_KEY` with the whole content of the `.pem`
   file, then pass both as [tooling App secrets](tooling-app.md).

## When the App path fails

Errors from the minting action appear on the step **Mint tooling App token**
of the failing job; a message from GitHub's API is quoted as GitHub returns
it, followed by a link to the API documentation.

| Symptom                                                                                                                                                              | Cause                                                                                                                                                                                                   | Fix                                                                                                                   |
| -------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------- |
| **Check tooling App credential** fails: `incomplete tooling App credential::pass both LGTM_CI_TOOLING_APP_CLIENT_ID and LGTM_CI_TOOLING_APP_PRIVATE_KEY, or neither` | Only one of the two secrets reaches the reusable: a missing or misspelt secret, or one not passed in `secrets:`                                                                                         | Pass both, or neither                                                                                                 |
| **Mint tooling App token** fails with `Not Found - https://docs.github.com/rest/apps/apps#…`                                                                         | The App is not installed on the tooling repository (installed elsewhere, or under another account)                                                                                                      | Install it on the tooling repository (step 6 above)                                                                   |
| **Mint tooling App token** fails with `The permissions requested are not granted to this installation.` (GitHub's API message)                                       | The App does not hold **Contents: Read-only**, or the installation has not accepted it after a permission change                                                                                        | Set the permission (step 3) and accept the change on the installation                                                 |
| **Mint tooling App token** fails with `[universal-github-app-jwt] Private Key is in OpenSSH format, but only PKCS#8 is supported.`                                   | The secret holds an SSH key, not the App's private key                                                                                                                                                  | Store the `.pem` the App generated (step 5)                                                                           |
| **Mint tooling App token** fails with an OpenSSL decoder error, or GitHub's API answers 401                                                                          | The private key is cut short or reformatted, or it belongs to another App or does not match the client ID                                                                                               | Store the whole `.pem` content again, and the client ID of the same App                                               |
| **Checkout lgtm-ci tooling** fails with a git authentication error while the App secrets are set                                                                     | The consumer received the placeholder `no-tooling-app-token`: the mint did not produce a token. It failed or was skipped earlier in the job, and the checkout ran anyway (for example under `always()`) | Look at **Check tooling App credential** and **Mint tooling App token** above it in the same job; fix the error there |
| Every job fails at **Set up job** with `Failed to resolve action download info`                                                                                      | The organisation or GitHub Enterprise Server does not allow `actions/create-github-app-token` at the pinned commit                                                                                      | Allow that action at that commit (see above)                                                                          |

Contract enforcement: `scripts/ci/quality/validate-tooling-token.sh` (rules in
`validate_tooling_token.py`, `tooling_app_credential.py` and
`tooling_app_ambient.py` beside it; covered by pytest and BATS). It needs
PyYAML, as the catalog validator does.

The check allows a value only when it is exactly a permitted text at a
permitted place, and denies everything else. It does not parse expressions: a
scalar is compared, or searched, as a whole.

- **What it reads.** Every `*.yml` and `*.yaml` workflow, parsed as YAML with
  aliases expanded, so block style, flow style, anchors, quoted and folded
  scalars all read the same. A workflow that does not parse is an error
  whatever its name. The rules below apply to a workflow named `reusable-*`
  or with `on.workflow_call` (in the opt-in `tooling` [pin
  scope](#pin-scope-1829), also any other workflow that takes the tooling App
  credential other than by forwarding it); an empty file named `reusable-*`
  is an error.
  Every `action.yml` and `action.yaml` under `.github/actions` is read too.
- **Every reusable.** Each tooling checkout
  carries the exact `token:` expression and `persist-credentials: false`. Each
  `checkout-and-harden` call passes
  `tooling-token: ${{ secrets.LGTM_CI_TOOLING_TOKEN }}`. The secret is
  declared with `required: false`, and forwarded by name to each nested
  reusable that declares it.
- **Targets are known by identity, not by name.** A `checkout-and-harden`
  call is `./.lgtm-ci-tooling/.github/actions/checkout-and-harden`, with or
  without a trailing slash: the copy the tooling checkout staged, which is the
  file this check reads. Every other spelling is an error, and so is
  handing it the secret. That includes
  `<owner>/<repo>/.github/actions/checkout-and-harden@<ref>` for any owner: a
  remote reference runs what that repository holds at that ref, and the check
  cannot know this repository's own name without breaking mirrors. A nested
  reusable takes the secret only as `./.github/workflows/<file>`, where the
  file exists and declares it. Forwarding the secret to a remote workflow is a
  leak. In a reusable that names the secret, a nested call that is remote, or
  whose file does not exist, is an error because it cannot be read.
- **What it cannot classify fails.** A checkout whose `path` holds an
  expression is an error unless the last path component is a literal other
  than `.lgtm-ci-tooling` (`${{ runner.temp }}/report` passes,
  `${{ matrix.dir }}` does not). `.lgtm-ci-tooling` as the `path` of a step
  that is not `actions/checkout` is an error. A workflow that is nested more than 64
  levels deep, repeats a key or uses a merge key is an error.
- **Leaks, in every reusable that names the secret.** A value that names
  the secret, in any letter case, must be one of the three exact values above
  at its own place. Every value that holds `${{`, and every `if:`, is
  searched for the word `secrets`, and each one must be followed by `.NAME`.
  So `secrets.GIT_DEPS_TOKEN` passes, and `toJSON(secrets)`, `secrets[...]`,
  `secrets.*` and a bare `secrets` fail, wherever they sit in the value. The
  word inside a string literal fails too (`format('{0}', 'secrets')`), since
  telling a literal from code would need the parsing the check refuses to
  do. `secrets: inherit` fails.
- **Composites.** In `checkout-and-harden` the tooling checkout carries
  `token: ${{ inputs.tooling-token || github.token }}` and
  `persist-credentials: false`. In every value that holds `${{` and in every
  `if:`, `tooling-token` may appear only as that exact `token:` value, and
  each `inputs` must be followed by `.name` or `['name']`. No other composite
  may check out the tooling: a step with `path: .lgtm-ci-tooling` is an
  error, and so is a checkout whose `path` cannot be told apart from it. The
  one exception is the pass-through `path: ${{ inputs.path }}` of an input
  whose default is not the tooling directory (`secure-checkout`); the path is
  then the calling step's `with.path`. A step that uses `secure-checkout`
  is therefore held to the checkout rules: a `path` that is, or cannot be
  told apart from, `.lgtm-ci-tooling` is an error in every reusable.
- **Where a tooling checkout may point.** It may set only `path`,
  `persist-credentials`, `ref`, `repository`, `sparse-checkout`,
  `sparse-checkout-cone-mode` and `token`, in lower case. Any other input
  fails, `github-server-url` and `ssh-key` included, because the token goes
  wherever the checkout goes. `repository`, when set, must be exactly
  `${{ job.workflow_repository || 'lgtm-hq/lgtm-ci' }}` in a reusable and
  `${{ inputs.tooling-repository }}` in `checkout-and-harden`. A call to
  `checkout-and-harden` may pass `tooling-repository` only as that same
  workflow repository expression.
- **The App credential.** A reusable that names either App secret, in any
  letter case, takes the App credential. It declares both secrets with
  `required: false`. Every job with a tooling consumer carries both
  presence flags in its `env:` and the check and mint steps exactly as
  generated, as the two steps right before its first consumer, a tooling
  checkout or a `checkout-and-harden` call. `LGTM_CI_TOOLING_APP_NEEDED` is
  exactly the Boolean of the consumers' conditions when all are conditional
  and absent otherwise; a consumer condition that a job `env:` cannot
  evaluate is an error, and when the harden-runner verification is
  conditional every consumer carries its condition. The tooling checkout and
  the `checkout-and-harden` call carry the fail-closed App expressions above,
  on every consumer, a status-overriding one included. The workflow `env:`
  and every minting job's `env:` set only names on the reviewed list, there
  is no `defaults.run` and no container in a minting job, and every step before
  the mint is one of the reviewed shapes listed above. A mint step that
  differs in any way fails: another action or pin, other permissions,
  another owner or repository,
  `skip-token-revoke`, `github-api-url`, or another `if:`. So does a mint in
  a job without a tooling checkout, and a second mint. The secret names, the
  flag names and the step ids `tooling-app-target` and `tooling-app-token`
  may appear nowhere else. In such a reusable every `steps` of an expression
  must be `steps.NAME`, so `toJSON(steps)` and `steps[...]` fail. A wrapper
  forwards both secrets by name to a local reusable that declares them. In a
  reusable without the App credential, any of those names fails.
- **No exemptions.** Every rule applies to every checked file. A new
  reusable that checks out tooling without the token fails the check.
- **What it does not see.**
  - A checkout into another directory is a tooling checkout only when its
    `repository` is exactly `${{ job.workflow_repository }}` or
    `${{ job.workflow_repository || 'lgtm-hq/lgtm-ci' }}`; then it must
    carry the token like any other. One that names the tooling repository
    any other way, such as the literal `lgtm-hq/lgtm-ci`, is an ordinary
    checkout to this check.
  - A reusable that never names the secret is not searched for reads of the
    whole `secrets` context. It can still be called with
    `secrets: inherit`, and then holds the secret.
  - A `run:` script that clones the tooling by hand, in a workflow or in a
    composite.
  - Anything a called action does with the values it is given.
  - Which value the tooling checkout really used. lgtm-ci's own self-test
    (`semantic-pr-title.yml`) passes `github.token` as the secret, the same
    value the fallback gives, so a green run shows the secret is accepted
    and does not show it is the credential used.

<!-- End guidance -->

<!-- Generated by scripts/ci/docs/render_workflows.py. -->

[Back to Reusable Workflow Contract](../workflow-contract.md)

# AI code review (`reusable-ai-review.yml`)

<!-- Begin guidance -->

Org-wide AI code review. Installs a **pinned `lintro[ai]` from PyPI** (never
from the reviewed repo), runs `lintro review --pr --post`, and publishes one
sticky PR comment as **`lintro-review[bot]`**. Posting, round state, and the
verdict legend live in the published CLI — this reusable does not re-implement
comment markup.

**Trust model.** Use `pull_request` with the same-repo guard below. Forks skip.
The pinned published reviewer and tooling are trusted; the PR checkout is data.
Installation runs without provider credentials. The invocation runs from a clean
working directory and owner-only home: PR lintro settings, dotenv, CLI settings,
hooks, helpers, PATH entries and ambient runner sessions cannot execute or redirect
requests in credential scope. Only resolved provider/transport, model and cost-cap
scalars cross from the reviewed config; custom agents and other repo settings do
not. This is distinct from py-lintro's `pull_request_target` trusted-base workflow.

**Selection.** Provider and transport keep input → Actions variable → repo config
precedence, with no default. `auth` resolves input → `LINTRO_AI_AUTH` Actions
variable → the static tuple default below. There is no product `ai.auth` key and
secret presence never chooses authentication. Both Anthropic and OpenAI CLI
**default to OAuth subscription sessions**. In particular, OpenAI CLI does not
fall back to metered `CODEX_API_KEY` billing when a session is missing or expired.
API transports and Cursor CLI default to `api_key`. Unsupported/empty tuples fail
before provider invocation, listing supported choices. Selection outputs and the
job summary name requested/resolved tuples, auth/model sources and credential
purpose (`review`); these are selected policy, not observed billing or model facts.
Lintro 0.173.1+ supplies its existing credential/endpoint/model/cost provenance.

**Caller contract.** Keep the compatible generic reusable **slot** names. Map
metered slots from dedicated **review source secrets**, never the generic
`ANTHROPIC_API_KEY` / `OPENAI_API_KEY` GitHub secrets used by smoke tests. The
SDK/CLI's generic **environment variable** name is a separate layer. Provisioning
review sources in the consumer or a scoped org secret is an operator gate: a
py-lintro repository secret is not inherited by lgtm-ci or Podex. Missing sources
are hard failures, with no smoke-key fallback.

```yaml
"on":
  pull_request:

## Caller-owned: cancel the superseded review of the same PR (#893, #1352).
concurrency:
  group: >-
    ai-review-caller-${{ github.workflow_ref }}-${{ github.event_name }}-${{
    github.event_name == 'pull_request' && github.event.pull_request.number || github.run_id }}-${{
    github.event_name == 'pull_request' && 'pr' || github.run_attempt }}
  cancel-in-progress: ${{ github.event_name == 'pull_request' }}

jobs:
  ai-review:
    if: github.event.pull_request.head.repo.full_name == github.repository
    uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-ai-review.yml@<sha>
    permissions:
      contents: read
      pull-requests: read
      actions: read
    secrets:
      ANTHROPIC_API_KEY: ${{ secrets.ANTHROPIC_REVIEW_API_KEY }}
      OPENAI_API_KEY: ${{ secrets.OPENAI_REVIEW_API_KEY }}
      CODEX_API_KEY: ${{ secrets.OPENAI_REVIEW_API_KEY }}
      CLAUDE_CODE_OAUTH_TOKEN: ${{ secrets.CLAUDE_CODE_OAUTH_TOKEN }}
      CODEX_AUTH_JSON: ${{ secrets.CODEX_AUTH_JSON }}
      LINTRO_REVIEW_APP_ID: ${{ secrets.LINTRO_REVIEW_APP_ID }}
      LINTRO_REVIEW_APP_PRIVATE_KEY: ${{ secrets.LINTRO_REVIEW_APP_PRIVATE_KEY }}
      CURSOR_API_KEY: ${{ secrets.CURSOR_API_KEY }}
    with:
      # Match the workflow release pin when a tooling override is needed.
      # provider/transport/model/max-cost-usd: input → Actions var → repo config
      # auth: input → LINTRO_AI_AUTH → static default (no repo ai.auth key)
```

**Concurrency is part of the caller contract (#1352).** The reusable declares no
concurrency group, so the `concurrency:` block above is what stops two quick
pushes from starting two reviews of one PR. Without it both reviews run to the
end, the provider is billed twice, and both runs read and then upload the
PR's `lintro-review-state-pr-<N>-*` artifacts, so the next round resumes from
whichever finished last rather than from the newest head (#893). The group keys
a PR run on the PR number and cancels the one in progress; any other event gets
its run ID and attempt, so it never cancels anything.

This is deliberately not the [CI caller pattern](../workflows/testing.md#caller-concurrency).
CI gives each re-run attempt a group of its own so a re-run never cancels the
current commit's run (#1706). Here a re-run joins the PR group: it cancels
any review still running for that PR, and only one review per PR runs at a
time. Re-run the latest head's review, not an older one.

**Upgrading past #1352.** Before #1352 the reusable cancelled per PR itself.
A caller with no `concurrency:` of its own must add the block above when it
moves its pin to a release that includes #1352, or it loses that protection. A
caller that already sets a per-PR group needs no change.

Exactly one selected provider credential reaches the invocation, gated by literal
expressions on the full `(provider, transport, auth)` tuple. OAuth has a separate
invocation step with no API-key env slots, so `CODEX_API_KEY` is absent entirely.
Even its presence with an empty value under OAuth is refused. Competing effective
credentials and whitespace/missing credentials fail before invocation.

`secrets: inherit` remains compatible **only for OAuth-only callers** that pin or
verify an OAuth tuple. Only that tuple's OAuth slot is injected; inherited API keys
remain outside the invocation. API-key callers must use explicit source remapping;
inherit cannot express this contract. A called workflow cannot inspect an encrypted
value's original secret name: caller review and the known-consumer scan enforce
source policy, not a runtime provenance claim.

The known-consumer scan resolves each selector component (`provider`, `transport`,
`auth`) to either `KNOWN(value, source)` or `UNKNOWN`. Only a nonempty literal
workflow input or a readable Actions variable that is set establishes `KNOWN`.
Empty literals, dynamic expressions, readable-but-unset variables, unreadable
variables, and lookup errors leave the component `UNKNOWN`; repository lintro
config and matrix defaults do not establish a known selection. The scan filters
possible tuples using only known components. If any component is unknown, it
accepts a forwarded credential slot for any compatible tuple and emits an
informational "auth selection unverified" note listing those tuples. Forwarding
no compatible credential still fails. An exact missing-slot finding requires all
three components known; a fully known unsupported tuple also fails. API-key source
mappings are checked independently; dynamic source expressions remain unverified.

<!-- markdownlint-disable MD013 -- generated capability table -->

<!-- prettier-ignore-start -->
<!-- ai-review-capabilities:begin -->
| Provider | Transport | Auth | Default | Secret slot / child binding | CLI |
| --- | --- | --- | --- | --- | --- |
| anthropic | api | api_key | yes | `ANTHROPIC_API_KEY` | — |
| anthropic | cli | oauth | yes | `CLAUDE_CODE_OAUTH_TOKEN` + `LINTRO_CLI_BARE=never` | claude |
| anthropic | cli | api_key | — | `ANTHROPIC_API_KEY` + `LINTRO_CLI_BARE=always` | claude |
| cursor | cli | api_key | yes | `CURSOR_API_KEY` | agent |
| openai | api | api_key | yes | `OPENAI_API_KEY` | — |
| openai | cli | oauth | yes | `CODEX_AUTH_JSON` → isolated `CODEX_HOME/auth.json` | codex |
| openai | cli | api_key | — | `CODEX_API_KEY` | codex |
<!-- ai-review-capabilities:end -->
<!-- prettier-ignore-end -->

<!-- markdownlint-enable MD013 -->

The auth selector pins Anthropic CLI `LINTRO_CLI_BARE=never` for OAuth and `always`
for API-key auth. This overrides conflicting repo `cli_bare` settings; a conflicting
final environment policy refuses execution. Config files and cached credentials
are isolated for every tuple, including API-key CLI.

**Codex session operations.** On a trusted workstation, use `codex login` with
file-based credential storage and provision the base64 of its complete `auth.json`
as `CODEX_AUTH_JSON` through your normal secret manager. Never paste session data
into logs or issues. The workflow validates base64, size, JSON and nonempty OAuth
tokens, and rejects an API-key login object. It exclusively creates
`$HOME/.lgtm-ci-review-<run>-<attempt>-<job>/codex/auth.json` with directory mode
0700/file mode 0600. This avoids temporary CODEX_HOME bootstrap limitations of the
pinned Codex version and never overwrites `$HOME/.codex`. It sets file-only auth
storage and the selected login method. No container is used; container consumers
must mount this same isolated directory as `CODEX_HOME`, not an ambient home.

The review is bounded by GNU timeout. Cancellation forwards signals to the child
process group and reaps it before deleting the session; `finally` cleanup and a
separate `always()` step remove owned material on success, failure, timeout and
ordinary cancellation. Pre-existing paths/symlinks refuse creation or cleanup.
Abrupt runner loss/SIGKILL can prevent cleanup: discard hosted runners; on a
self-hosted runner, an operator removes the abandoned owned directory before reuse.
Session material is never cached, uploaded or written back to secrets.

Choose and record one authoritative consumer/org `CODEX_AUTH_JSON` source before
adoption. A base64 snapshot does not update when the disposable CLI refreshes its
copy. Concurrent jobs may race to refresh the same snapshot; serialize affected
reviews or provision separately managed sessions if refresh rotation invalidates
siblings. Missing/expired/revoked sessions require operator renewal of the
authoritative secret and a new completed review. A restored file, login-status
check or API health smoke does not prove the subscription review succeeded.

`LINTRO_REVIEW_APP_ID` / `LINTRO_REVIEW_APP_PRIVATE_KEY` are org-wide (all-repo)
and mint the posting token. That token is in scope **only** for the review
invocation or credential-free size-notice step (`GITHUB_TOKEN`); `GH_TOKEN`
stays the workflow token for fetching the
diff. The GitHub App **installation** must grant `issues: write` and
`pull-requests: write` — those are App permissions, not the caller's
`pull-requests: read` job grant. Token minting fails if the installation
lacks them.

`provider` / `transport` inputs and `LINTRO_AI_PROVIDER` /
`LINTRO_AI_TRANSPORT` and `LINTRO_AI_AUTH` variables must be lowercase. Harden-runner compares
the raw values and cannot fold case.

<!-- markdownlint-disable MD013 -- wide input reference table -->

| Input               | Notes                                                                                                                                                                                                            |
| ------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `provider`          | Overlay → `LINTRO_AI_PROVIDER`. No default.                                                                                                                                                                      |
| `transport`         | Overlay → `LINTRO_AI_TRANSPORT`. No default.                                                                                                                                                                     |
| `auth`              | Input → `LINTRO_AI_AUTH` → tuple default; `oauth` or `api_key`.                                                                                                                                                  |
| `lintro-version`    | Empty resolves `DEFAULT_LINTRO_VERSION` from `scripts/ci/versions.env` (Renovate-managed, #1096). Floor = 0.173.1 for isolated auth and provenance.                                                              |
| `python-version`    | Scratch venv for the pinned lintro install.                                                                                                                                                                      |
| `model`             | Overlay → `LINTRO_AI_MODEL` (input → `vars.LINTRO_AI_MODEL`).                                                                                                                                                    |
| `max-cost-usd`      | Overlay → `LINTRO_AI_MAX_COST_USD` (input → `vars.LINTRO_AI_MAX_COST_USD`).                                                                                                                                      |
| `blocking`          | When true, exit 2 (no review), a timed-out review, a size-skipped review (see `max-diff-lines`), or a changes-requested verdict fails the job. INCOMPLETE coverage-at-HEAD always reddens.                       |
| `max-diff-lines`    | Skip the review (PR comment; neutral unless `blocking`) when additions+deletions exceed this; `0` disables. `2000` is a sensible start: ~1,900-line diffs did not finish in 30 min on `anthropic`/`cli` (#1097). |
| `review-depth`      | `--depth` 1, 2 or 3 (input → `vars.LINTRO_REVIEW_DEPTH` → lintro default). Any other value fails the job before the review.                                                                                      |
| `review-strictness` | `--strictness` `focused`, `balanced` or `thorough` (input → `vars.LINTRO_REVIEW_STRICTNESS` → lintro default).                                                                                                   |
| `egress-preset`     | GitHub + PyPI/uv only. Provider hosts are appended from the visible pair.                                                                                                                                        |
| `timeout-minutes`   | Job cap; the review call is bounded to what remains of it (from preflight) minus 4 min. Raise for long CLI reviews.                                                                                              |
| `job-name`          | Check name.                                                                                                                                                                                                      |
| `concurrency-scope` | Deprecated no-op (#1352); a non-empty value only warns. Set concurrency on the caller.                                                                                                                           |

<!-- markdownlint-enable MD013 -->

**Lintro outputs.** The `lintro-version` output gives the installed PyPI
release. The `lintro-source` output is `workflow default` for an empty version
input and `caller override` for an explicit release. The job summary shows
the default alongside an override. An older supported release emits a notice.
Both outputs stay empty when installation is skipped or rejected and remain
available if the review later fails or times out.

**Hardening guarantees:**

- **Trusted install.** Pinned lintro from PyPI only. The job never installs or
  executes the PR's own code, so inference credentials and the App token are
  scoped to one mutually exclusive review invocation step.
- **Same-repo / fork skip.** Fork PRs skip (exit 0) because they cannot read
  org secrets. Put the same-repo `if:` on the caller as well.
- **Exit-code contract.** lintro exit `2` is "no review produced" (error
  envelope on stdout), not a crash. Exit `1` is a produced review with P1 /
  changes-requested. Default `blocking: false` keeps those outcomes
  non-blocking. **INCOMPLETE** coverage-at-HEAD and reported authentication failures always
  redden the check. Expired/revoked sessions require renewal; no billing fallback
  is attempted.
- **Timed-out is neutral.** The review call runs under GNU `timeout` with
  a budget of whatever remains of `timeout-minutes` — measured from the
  preflight step, so the CLI and lintro installs are already counted —
  minus a 4-minute margin. The margin absorbs the harden-runner and
  checkout steps that run before preflight (~15 s on the evidence run)
  plus everything after the bound fires: kill escalation, the notices,
  and the artifact upload (~110 s worst case). When the bound ends the
  review (GNU `timeout -v`'s "sending signal" diagnostic is the evidence;
  a 124/137 that lintro produced on its own stays `broken`) the step logs
  a `::warning`, adds a step-summary line, posts a "did not complete" PR
  comment as the bot (best effort: it edits its own earlier comment, and
  once a later round completes that comment says "AI review completed",
  which is no approval), and exits `0`
  (`outcome=timed-out`; fails only with `blocking: true`). If under 60 s
  remain the same outcome is recorded without running the model. The job
  cap is never what ends the review — a job cancelled at its cap records a
  failed check and flips the PR to `UNSTABLE`, which blocks
  `lgtm-ai gh pr merge` (#1098). Real errors (missing App secrets, resolve
  failures, unexpected exit codes including a 124/137 that lintro produced
  on its own, INCOMPLETE) still fail. A review killed by the bound may not
  persist resume state for the next round.
- **Concurrency is the caller's.** The reusable declares no concurrency
  group (#1352). Copy the per-PR `concurrency:` block from the caller example
  above: it cancels a superseded PR review, so overlapping pushes do not race
  on the review-state artifacts (#893), and gives every non-PR run a group of
  its own. Callers upgrading from a pin without it must add it.
- **Review resume.** `actions: read` on the caller job lets the reusable
  locate the newest completed trusted run that uploaded
  `lintro-review-state-pr-<N>-*` (conclusion irrelevant) and download it
  onto the consuming repo's next run. The final upload sets `overwrite: true`
  so a same-attempt retry does not 409. The App token is minted immediately
  before the review step. No wildcard over `blob.core.windows.net`.
- **Egress.** The `ai-review` preset has no provider hosts. Extra hosts come
  from the full `(provider, transport, auth)` tuple visible at harden time (input or
  `LINTRO_AI_*` variable). Repo-config-only resolution cannot expand that list
  before harden-runner, so under the default `egress-policy: block` the
  resolve step **fails the job with guidance** when the provider comes only
  from the repo config — set the input or the variable so the matching hosts
  are allowlisted (the `egress-policy: audit` input is not accepted, #1203;
  with the `LGTM_CI_EGRESS_POLICY=audit` opt-out, #1790, the check is skipped).
  A rotated Cursor
  shard appears in the failed run's harden-runner summary; add it to
  `ai_review_matrix.sh`, then regenerate workflow blocks with
  `scripts/ci/workflows/sync_ai_review_matrix.py`. No wildcards.

**The sticky comment.** `lintro review --post` owns the `<!-- lintro-ai-review -->`
marker, in-place updates, and telemetry. Author is `lintro-review[bot]`.

**Rollout.** The local pilot uses explicit review-source mappings. Review and release
this workflow through the normal process, then adopt it through separate consumer
PRs. Podex is the named adoption proof: update both workflow/tooling SHA pins,
verify actual selected-secret availability and obtain a completed posted review.
This implementation changes no variables, secrets, external pins or release gates.
Live canaries require provisioned credentials and operator approval; offline tests
alone do not prove live OAuth refresh, billing, endpoint or posted-review behavior.
See [the migration guide](../migration/v0.79.md).

## Keeping lintro current

With `lintro-version` unset, moving the `uses:` pin to a newer lgtm-ci release is
the only step needed to get a newer lintro; a set value freezes it. [Lintro version and source](../contract/lintro.md#keeping-lintro-current)
says what an adopter's Renovate needs so those pins move on their own (#1943).

<!-- End guidance -->

<!-- Generated by scripts/ci/docs/render_workflows.py. -->

## Workflow reference

- [`reusable-ai-review`](../reference/reusable-ai-review.md)

[Back to Reusable Workflows](../reusable-workflows.md)

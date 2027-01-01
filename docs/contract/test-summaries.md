# Migration: test summary publishing (#281)

<!-- Begin guidance -->

Breaking renames unify test/coverage PR comments behind **`publish-test-summary`**
and dedicated publish reusables. Transport (marker upsert) stays on
`post-pr-comment` action/script.

## Caller inputs and jobs

- `post-pr-comment: true` → `publish-test-summary: true`
- `post-pr-comment: false` → `publish-test-summary: false`
- `coverage-pr-comment: true` (with or without `post-pr-comment`) →
  `publish-test-summary: true` only
- `coverage-pr-comment: false` and `post-pr-comment: true` →
  `publish-test-summary: true`
- Caller job `quality-pr-comment` → `publish-quality-summary`
- `comment-on-failure` on `reusable-validate` → `publish-validation-report`
- `comment-on-pr` on `reusable-link-check` → `publish-link-check-report`

## Reusable workflows and scripts

- `reusable-test-pr-comment.yml` → `reusable-publish-test-summary.yml`
- `reusable-coverage-pr-comment.yml` → `reusable-publish-test-summary.yml`
- `reusable-quality-pr-comment.yml` → `reusable-publish-quality-summary.yml`
- `reusable-artifact-pr-comment.yml` → `reusable-publish-artifact-report.yml`
- `generate-coverage-pr-comment.sh` and `generate-test-comment.sh` →
  `scripts/ci/actions/results_report.py report`
- Input `prebuilt-comment-file` → `prebuilt-test-summary-file`
- Input `comment-file` on artifact report reusable → `report-file`
- Validation artifact `validation-comment` → `validation-report`

## What the comment says

Every comment of a test or coverage workflow is made from [its records](results-v2.md) by the
same code as the report on the page of the run. There is one form for all languages:

- a coloured box with the result and why it is so;
- the counts, and the coverage of every metric the tool measured with its threshold;
- what failed, with file, line and message, and each job of a matrix in a row of its own;
- details in closed folds.

Coverage never stands alone when tests ran: without their results the comment says that there is no
test report, and the run is red. A metric nobody measured has no number. A threshold on it is
not met. Which thresholds count, and in which order:
[Coverage thresholds](../actions/coverage.md#coverage-thresholds).

The comment of a commit that is no longer the head of its pull request is not written, so the
last jobs of a run that a new push cancelled never replace the newer result. The page of the run
says that a newer commit replaced it. A run that somebody cancelled on the current head says that the
job was cancelled before it finished.

## Coverage format integrity (#1078)

`reusable-coverage.yml` keeps the merged report in its input format unless
`output-format` requests another one; LCOV is preserved end-to-end (merge,
threshold, badge, comment). `collect-coverage` checks a detected format
against the file's content before merging and fails by name on a mismatch,
and exits 2 with `unsupported coverage conversion: <src> -> <dst>` when the
requested output has no converter — it never falls through to an empty
report. Line-only LCOV (no `BRF`/`BRH`/`FNF`/`FNH` records) is a supported
input: branch and function coverage are not measured, never `0%`. Coverage stays single-runtime; this
does not reintroduce matrix merging (#756). Artifact names and the
`merged-coverage.json` path for JSON inputs are unchanged; LCOV inputs now
produce `merged-coverage.lcov`.

## Compat vs coverage contract (#340)

Rust, Node, and Python test reusables share a **two-mode contract**:

<!-- markdownlint-disable MD013 -- compat/coverage table; column text exceeds default line length -->

| Mode         | Multi-runtime input                   | `coverage` | `publish-test-summary` | PR comment |
| ------------ | ------------------------------------- | ---------- | ---------------------- | ---------- |
| **Compat**   | `*-versions` / `rust-toolchains`      | `false`    | `false`                | none       |
| **Coverage** | single `*-version` / `rust-toolchain` | `true`     | `true` (optional)      | one        |

<!-- markdownlint-enable MD013 -->

Multi-runtime matrix inputs:

- Python: `python-versions` (comma-separated)
- Node: `node-versions` (comma-separated)
- Rust: `rust-toolchains` (comma-separated)

Single-runtime inputs (`python-version`, `node-version`, `rust-toolchain`, or
deprecated Rust `toolchain`) allow `coverage: true` and
`publish-test-summary: true`.

**Enforcement:** `validate-test-compat-coverage-contract.sh` runs in each
reusable `prepare` job and fails when a non-empty multi-version matrix is
combined with `coverage: true` or `publish-test-summary: true`.

**Permissions split:** test/matrix jobs use `contents: read` only; PR comments
run in a separate `publish-test-summary` job (`pull-requests: write`) that
delegates to `reusable-publish-test-summary.yml`.

## `draft-pr-skip`

All language test reusables (`reusable-rust-test`, `reusable-test-python`,
`reusable-test-node`, `reusable-test-node-custom`, `reusable-test-shell`) default
`draft-pr-skip: true` so draft PRs skip test and summary jobs unless callers set
`draft-pr-skip: false`.

A caller that keeps the default must list `ready_for_review` in its
`pull_request` types:

```yaml
on:
  pull_request:
    types: [opened, synchronize, reopened, ready_for_review]
```

The default types are `opened`, `synchronize` and `reopened`. Marking a
draft ready then starts no new run, the test jobs stay `skipped`, and a gate
that accepts skipped checks passes with no tests run (#1471).

## `pipeline-skip`

`reusable-test-python` accepts `pipeline-skip` (default `false`). Callers that
classify a pull request diff as pipeline-irrelevant (docs-only, verified
version-bump PRs) set `pipeline-skip: true` so prepare/test/aggregate/summary
jobs skip **inside** the running reusable. Those jobs still report their
required nested check contexts as skipped — unlike skipping the reusable caller
at the workflow level, which collapses nested contexts and deadlocks merges
(py-lintro#1359). Pair with an always-green `reusable-required-check` gate in
the caller when the org ruleset requires both nested and gate contexts.

## Frozen installs and private git dependencies (#1021)

`reusable-test-python` (and the `setup-python` composite) install with
`uv sync --frozen`. A plain `uv sync` first validates `uv.lock` against
`pyproject.toml`; when the lock is out of date (a version bump that skipped
`uv lock` is the usual cause) it re-resolves the project, and re-resolution
fetches **every** locked git source, including dependency groups the job never
installs. On a cold cache a private host with no credentials fails the install
with `could not read Username for 'https://github.com'`. `--frozen` installs
the committed lock verbatim: only the groups being installed are fetched, and
nothing is re-resolved.

Consequences for callers:

- **Commit `uv.lock` and keep it current.** The workflow does not refresh it;
  run `uv lock --check` in your own CI. A project with `pyproject.toml` but no
  `uv.lock` gets one `uv lock` in the job (with a warning) and then the frozen
  install.
- **Private git dependencies in groups you install** still need credentials.
  Pass the named optional secret `GIT_DEPS_TOKEN`; the workflow configures a
  host-scoped `url.https://<user>:<token>@<host>/.insteadOf https://<host>/`
  rewrite in a dedicated step immediately before the install and removes it
  right after. Both steps are skipped when the secret is empty.
  `git-deps-host` (default `github.com`, lower-cased) scopes the rewrite to
  one host; `git-deps-username` (default `x-access-token`, the username
  GitHub App installation tokens and fine-grained PATs expect) pairs with
  the token. Cleanup removes only entries for that user@host. The token
  must match `[A-Za-z0-9._~-]+`. Between the two steps the rewrite sits in
  the runner's global git config, so a build backend of a dependency being
  built during the install could read it; scope the token to the
  repositories the dependency lives in.
- **The `setup-python` composite** runs the same frozen install but has no
  `GIT_DEPS_TOKEN` path of its own; callers of the composite configure git
  auth in their own step when an installed extra is private.
- **Egress.** The host must be reachable under the job's allowlist.
  `github.com:443` is in the `pypi` preset; any other host goes through
  `allowed-endpoints` with `allowed-endpoints-mode: append`.
- **Never `secrets: inherit`.** The workflow declares exactly one optional
  secret for this purpose and no generic pre-sync hook; a caller forwards the
  token explicitly, scoped to the repositories the dependency lives in.

The workflow selects optional dependencies through `extras`, which maps to
`uv sync --extra` under uv, so a private git dependency the job must install has to
live in a `[project.optional-dependencies]` extra (not a
`[dependency-groups]` group, which `extras` cannot select):

```toml
[project.optional-dependencies]
engine = ["trading @ git+https://github.com/acme/trading@<sha>"]
```

```yaml
jobs:
  test:
    uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-test-python.yml@<sha>
    permissions:
      actions: read
      contents: read
      pull-requests: write
    with:
      extras: "engine" # the extra that pulls the private git dependency
      git-deps-host: github.com
    secrets:
      GIT_DEPS_TOKEN: ${{ secrets.ENGINE_REPO_TOKEN }}
```

The same frozen discipline applies to every `uv` invocation after the
install: `run-pytest.sh` uses `uv run --frozen`, because a plain `uv run`
re-locks and re-syncs the project on every call and would reintroduce the
cold-cache fetch the install step just avoided.

## PR comment fields (#1677)

- **2026-11-20 — new input** (additive, no migration): `comment-fields`
  (string, default empty) on the `post-pr-comment` action and on every
  reusable workflow that posts a comment: the test summary publisher and its
  facades, the quality, security, file breakdown, artifact preview and
  artifact report publishers, `reusable-link-check.yml`,
  `reusable-validate.yml` and `reusable-semantic-pr-title.yml`. The values
  show under the comment's heading
  ([rules](../comment-fields.md)). Callers that do not set it see no change: the
  comment is posted byte for byte as before.
- **Downgrading** after the input was used with `comment-history: true`: an
  older release does not recognise the `fields=` stamp, so its next run nests
  the whole previous comment, archive included, inside one "earlier run
  (unstamped)" entry, where the neutralised history lines show as visible text.
  Nothing is lost.
- **Shared sanitiser** (every comment): a link's visible text now shows a port
  other than 443 (`[example.com:8443](…)`); a URL whose host a browser reads as
  an IPv4 address other than a plain dotted quad (`0x08080808`,
  `010.010.010.010`, `134744072`) is no longer linked; and `/issues/N`-style
  GitHub paths in plain text are broken so they create no cross-reference.

## PR comment run history (#1346)

- **2027-01-01 — a repaired validation** (#2241): its comment now
  [says that the check passes](../guides/comment-history.md#when-the-problem-is-gone).
  With a `comment-marker` of your own the artifact of `reusable-validate.yml` has
  another name: [v0.136](../migration/v0.136.md).
- **2027-01-01 — edited, not deleted** (#2241): the comments of the title, an
  artifact preview and an artifact report now
  [say when their problem is gone](../guides/comment-history.md#when-the-problem-is-gone).
  New: `comment-history` and `comment-history-limit` on
  `reusable-semantic-pr-title.yml`, `resolved` on
  `reusable-publish-artifact-report.yml`, and
  [four inputs and `mode: settle`](../actions/pr-comments.md) on the action.
- **2027-01-01 — on by default** (#2241): `comment-history` on the sixteen
  workflows below and `history` on the `post-pr-comment` action now default to
  `true`, as does a direct call of `post-pr-comment.sh` without `HISTORY`. A
  caller that sets nothing sees:
  - its comment keeps its place and address, with up to three earlier runs under
    one closed "Previous runs" line; the result of the previous release is kept
    once, as "earlier run (unstamped)";
  - after an update, further comments of the same account with the same marker on
    that pull request are deleted. Two suites, or a `create` and an `upsert`
    step, that share one marker need two;
  - a late older run is filed under the newer result instead of replacing it.

  To keep the earlier behaviour set `comment-history: false` (action:
  `history: "false"`). A caller pinned to an earlier release keeps that
  release's default, and while two releases post to one comment the older one
  overwrites the archive. Nothing is published that was not published before.
  A `history-limit` of more than nine digits is now refused.

- **2026-11-05 — new inputs** (additive, no migration):
  `comment-history` (boolean, default `false`) and `comment-history-limit`
  (number, default `3`) on `reusable-publish-test-summary.yml` and its eight
  facades (`reusable-coverage`, `reusable-rust-test`, `reusable-site-quality`,
  `reusable-test-e2e-playwright`, `reusable-test-node`,
  `reusable-test-node-custom`, `reusable-test-python`, `reusable-test-shell`),
  `reusable-publish-quality-summary.yml`,
  `reusable-publish-security-audit-comment.yml`,
  `reusable-publish-file-breakdown.yml`,
  `reusable-publish-artifact-report.yml` and
  `reusable-publish-artifact-preview.yml`; `history`, `history-limit` and
  `history-summary` on the `post-pr-comment` action. With history on, the
  comment keeps earlier runs in a collapsible "Previous runs" archive under the
  latest result
  ([format](../actions/pr-comments.md#run-history-history-1346)). Callers that do
  not set them see no change: the comment is overwritten exactly as before. The
  read-only `*-run.yml` variants do not declare the inputs, since they publish
  no comment.

<!-- End guidance -->

<!-- Generated by scripts/ci/docs/render_workflows.py. -->

## Workflow reference

- [`reusable-coverage`](../reference/reusable-coverage.md)
- [`reusable-link-check`](../reference/reusable-link-check.md)
- [`reusable-publish-artifact-preview`](../reference/reusable-publish-artifact-preview.md)
- [`reusable-publish-artifact-report`](../reference/reusable-publish-artifact-report.md)
- [`reusable-publish-file-breakdown`](../reference/reusable-publish-file-breakdown.md)
- [`reusable-publish-quality-summary`](../reference/reusable-publish-quality-summary.md)
- [`reusable-publish-security-audit-comment`](../reference/reusable-publish-security-audit-comment.md)
- [`reusable-publish-test-summary`](../reference/reusable-publish-test-summary.md)
- [`reusable-required-check`](../reference/reusable-required-check.md)
- [`reusable-rust-test`](../reference/reusable-rust-test.md)
- [`reusable-semantic-pr-title`](../reference/reusable-semantic-pr-title.md)
- [`reusable-site-quality`](../reference/reusable-site-quality.md)
- [`reusable-test-e2e-playwright`](../reference/reusable-test-e2e-playwright.md)
- [`reusable-test-node`](../reference/reusable-test-node.md)
- [`reusable-test-node-custom`](../reference/reusable-test-node-custom.md)
- [`reusable-test-python`](../reference/reusable-test-python.md)
- [`reusable-test-shell`](../reference/reusable-test-shell.md)
- [`reusable-validate`](../reference/reusable-validate.md)

[Back to Reusable Workflow Contract](../workflow-contract.md)

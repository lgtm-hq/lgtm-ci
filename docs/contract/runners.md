# Runner selection

<!-- Begin guidance -->

See [runner policy tiers](runner-policy.md) for platform and egress restrictions.

Runner-pinnable reusables resolve their runner in this order:

1. A non-empty `runner-image` input supplied by the caller.
2. `vars.LGTM_CI_RUNNER`, visible to the caller repository.
3. The standard GitHub-hosted label, `ubuntu-26.04`.

The input defaults to `""`. In a called workflow, `vars` comes from the
caller repository and organization. An unset or invisible variable therefore
uses `ubuntu-26.04`. The catalog lists this resolved default rather than the
empty input. Existing explicit overrides keep taking precedence.

The generic control-plane workflows `reusable-semantic-pr-title.yml`,
`reusable-pr-labeler.yml`, and `reusable-dependency-review.yml` follow this
same contract. Their job IDs, check names, permissions, event guards and
steps are unchanged. Older immutable workflow pins still use their original
runner; consumers must upgrade to a release containing this repair.

Org administrators can switch consumers by changing `LGTM_CI_RUNNER` or its
selected-repositories access list. A consumer removed from that list falls
back to GitHub-hosted runners when it has no repository variable or explicit
input overriding the selection.

This switch also selects the runner for release, signing, attestation and
write-enabled jobs. The selected runner receives those jobs' credentials and
can request OIDC tokens where permitted. Administrators must trust the runner
provider for those operations before changing the variable or expanding its
access. Callers requiring GitHub-hosted infrastructure should pin
`runner-image`; live npm trusted publishing enforces that requirement.

See the [consumer runner example](../workflow-contract.md#consumer-owned-jobs).

The [runner governor runbook](../runner-governor.md) describes the automatic
switch between Blacksmith's free minutes and GitHub's runners, its set-up, and
how to turn it on and off. The governor changes only the org variable value;
administrators own repository selection and visibility.

## Runner pinning

Pin `runner-image` only when a job needs a specific runner (for example an
ARM label, a larger image, or an npm trusted-publishing job that requires
GitHub-hosted runners). Otherwise leave it empty so the org switch applies.
Matrix runner selections, macOS/Windows/ARM jobs, the action-only exceptions,
and fixed Docker coordinator jobs keep their existing runner rules.

Renovate tracks the expression fallbacks (including the consumer snippet above),
`STANDARD_RUNNER`, and the final reusable runner labels in `catalog/catalog.yml`
and `docs/catalog.md` with the `github-runners` datasource. They share the
`ubuntu` dependency and one update PR with literal `runs-on:` labels. Earlier
Docker runner-map fallbacks and composite-action evidence stay fixed. The runner
contract requires every `runner-image` default to be empty and fixed Docker
coordinators to match `STANDARD_RUNNER`.

Before enabling Blacksmith for a consumer, run a small reusable pinned to the
candidate lgtm-ci commit, such as `reusable-test-shell-run.yml`, in block mode
(the `egress-policy: audit` input is rejected, #1203; leave
`LGTM_CI_EGRESS_POLICY` unset). The pinned harden-runner supports Blacksmith
(supported since v2.19.0), but Blacksmith runners are self-hosted, so
`Verify harden-runner agent` only warns that hardening is not verified there.
On a private repository in an org without StepSecurity TLS enabled,
harden-runner logs `TLS_NOT_ENABLED`, skips its agent, and neither enforces
nor reports egress, so there is no blocked-endpoint report to read (accepted
in #1233; seen again in #1994). Where the agent does run, read blocked
endpoints from the harden-runner summary; add any required hosts to the
relevant presets in `scripts/ci/egress/presets.yml`, then run
`uv run python scripts/ci/egress/sync_workflow_presets.py`.

The auto-rerun matcher already recognizes
`The runner has received a shutdown signal` and
`lost communication with the server`, independent of the runner provider. It
also checks acquisition-failure annotations for jobs that ran no steps. A
Blacksmith loss matches if it emits one of those exact log strings. Empty or
late logs remain inconclusive (#794); provider-specific annotations or a mid-job
disappearance without a matching log are not covered by the current matcher.
Capture that evidence before adding another signature.

Multi-arch Docker builds use `runner-map` instead of `runner-image`. Pass a JSON
object mapping platform to runner label (for example
`{"linux/arm64":"ubuntu-24.04-arm"}`). On the per-platform (split) path,
platforms not in the map build on the fixed standard `ubuntu-26.04`, with QEMU
for non-amd64 platforms. The shared shell value in
`scripts/ci/lib/standard-runner.sh` is tracked by Renovate and used by both
`classify.sh` (via jq `--arg`) and `validate-runner-contract.sh`. The classifier's
fallback does not use `LGTM_CI_RUNNER`. Explicit mappings, including ARM labels, are
unchanged. The Docker family's fixed jobs run on `ubuntu-26.04` and are not
caller-pinnable (#1183; `ubuntu-24.04` before): the coordinators (`classify`,
`merge`, summaries, scan) and the `build` job of `reusable-docker-build.yml`,
which builds a single platform that has no `runner-map` entry, and builds
QEMU multi-platform when neither `push` nor `validate-on-pr` is set.

### Docker workflow family and migration path

Since #381 `reusable-docker.yml` is a thin orchestrator: its `classify` job
resolves the build strategy from `platforms`/`push`/`validate-on-pr` and
`runner-map`, then delegates to the focused reusables. See the runner fallback
rename below when upgrading across #1241.

<!-- markdownlint-disable MD013 -->

| Workflow                                     | Responsibility                                                                                                       | `runner-map`?                      |
| -------------------------------------------- | -------------------------------------------------------------------------------------------------------------------- | ---------------------------------- |
| `reusable-docker.yml`                        | Orchestrator: classify + delegate (supported entry point)                                                            | Yes (resolved by `classify`)       |
| `reusable-docker-build.yml`                  | Single-platform or QEMU multi-platform build + scan (non-split path)                                                 | No (fixed `ubuntu-26.04` + QEMU)   |
| `reusable-docker-multiplatform.yml`          | Per-platform matrix build + smoke/health gates + manifest merge + sign. Since #1081 a facade over the two rows below | No (takes classify `matrix` input) |
| `reusable-docker-multiplatform-validate.yml` | `push: false` path only: per-platform build, local smoke/health/scan, summary. Read-only (`contents: read`)          | No (takes classify `matrix` input) |
| `reusable-docker-multiplatform-publish.yml`  | Internal `push: true` path: staging pushes, gates, merge, attestation, signing, scan                                 | No (called by the facade)          |
| `reusable-docker-smoke-test.yml`             | Standalone validation of a published image by immutable digest                                                       | No (`runner-image` input)          |

<!-- markdownlint-enable MD013 -->

Migration: callers that only ever hit one path can pin the focused reusable
directly and skip the classify hop — single-platform (or QEMU) consumers call
`reusable-docker-build.yml`; multi-arch consumers that already know their
platform split call `reusable-docker-multiplatform.yml` and pass the matrix
JSON themselves (an array of
`{"platform": ..., "slug": ..., "runner": ..., "qemu": ...}` entries, the
same shape `classify` emits). Post-publish image validation is available
standalone via `reusable-docker-smoke-test.yml`. The staging-tag scheme
(`build-<run_id>-<slug>` children of the release index) is part of the
contract and must not change; the GHCR staging pruner depends on it.

Nested job names: when called through the orchestrator, GitHub prefixes check
names with the delegating job (for example
`<caller-job> / Docker build / Build and Push` or
`<caller-job> / Docker multi-platform / Publish / Merge Manifests`). Update branch
protection / merge-queue required checks accordingly when upgrading across
the #381 split. Since #1081 the multi-platform facade nests its jobs one
level deeper: `Docker multi-platform / Validate / …` on `push: false`,
`Docker multi-platform / Publish / …` on `push: true`, plus
`Docker multi-platform / Upload Trivy scan results (<platform>, <runner>, <slug>, <qemu>)`
for the validate-path SARIF. A direct caller of the facade sees
`<job> / Validate / Docker build per platform (linux/amd64, ubuntu-24.04, linux-amd64, false)`
where it used to see
`<job> / Docker build per platform (linux/amd64, ubuntu-24.04, linux-amd64, false)`
(all four matrix values are appended).

### Docker Trivy suppressions

With `scan: true`, both scan paths in `reusable-docker-build.yml`, each
multi-platform validation leg and the published manifest scan use the
caller repository's root `.trivyignore` at the triggering commit
(`github.sha`). Neither `source-ref` nor `tooling-ref` selects exceptions.
Each scan checks out only that file in a fresh `.lgtm-ci-trivy.*` directory
with credential persistence disabled. The directory remains until workspace
cleanup. Self-hosted runners that retain workspaces may accumulate these
directories across jobs. Later scans never reuse them.
Scans require Git 2.28 or newer to avoid
a full archive download on runners without sparse checkout support.
Build jobs still check out their build context separately.

The workflows pass a regular file to Trivy through `trivyignores`. A missing
file leaves the scan unsuppressed, even if a different build ref supplies a
file. Nested files have no effect. A symlink, directory or other non-regular
entry fails the job. The pinned action prints the file, so the gate rejects
the workflow command markers `::` and `##[` anywhere in the file, including
comments. The action writes to `trivyignores` in the workspace. The gate
also rejects an occupied output path.

Keep each exception specific and record the reason in a comment.
`ignore-unfixed` stays false and has no workflow input. Coordinate rollout
with #651 so that the audit flags entries that become fixable or stop
matching. The image scan alone cannot detect those stale exceptions.

### Docker runner fallback rename (#1241)

Upgrading to #1241 changes each unmapped split leg from `ubuntu-24.04` to
`ubuntu-26.04`. The emitted tuple order is `(platform, runner, slug, qemu)`.
For the observed Rustume publish check, the prefix stays
`🐳 Docker Build & Publish / Docker multi-platform / Publish /`. Its leaf
changes exactly from:

```text
Docker build per platform (linux/amd64, ubuntu-24.04, linux-amd64, false)
```

to:

```text
Docker build per platform (linux/amd64, ubuntu-26.04, linux-amd64, false)
```

Winnow's observed equivalent has the prefix `🐳 Docker Image` and the same
tuple replacement. Publish verify checks also rename; health checks and
validate-path SARIF matrix checks rename when emitted. The orchestrator
nests `<caller> / Docker multi-platform / Validate|Publish / <leaf>`; direct
facade callers omit `Docker multi-platform`, and direct leaf callers omit
both intermediate levels. A release wrapper adds its own outer prefix.
Coordinators, summaries, merge, scan and non-split build names stay stable.

The 2026-10-31 prerequisite inventory found eleven caller job definitions
across four public repositories that can use the old AMD64 fallback:
py-lintro (seven), Rustume (one), podex (two), and winnow (one). All explicitly
map ARM to `ubuntu-24.04-arm`; that mapping stays unchanged. Podex reaches
the split fallback only on version tags; its single-platform PR,
merge-group and ordinary main checks stay unchanged. Empty-map multi-platform
callers also move unmapped ARM legs to the standard with QEMU. Single
unmapped platforms still use the non-split path, and split builds still
require `push` or `validate-on-pr`.

That snapshot found zero affected required contexts among 101 definitions
across 22 repositories, so it indicated no required-check edits. The operator
must repeat the protection and consumer-pin inventory immediately before
merge and coordinate any newly affected required context before the rename.
Live canary validation of emitted contexts is still required. Immutable
consumer pins retain their old behavior until adoption; upgrade `uses` and
explicit `tooling-ref` together. No protection or consumer change is part of
this implementation.

### Opt-in runner disk and resource observability

Two boolean inputs (default `false`, so existing callers are unchanged) on
`reusable-docker.yml`, `reusable-docker-build.yml`, and
`reusable-docker-multiplatform.yml`:

<!-- markdownlint-disable MD013 MD060 -- wide input reference table -->

| Input              | Behavior                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| ------------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `free-disk-space`  | Before the build, run `scripts/ci/docker/free-disk-space.sh` on `github-hosted` runners only: print `df -h /` before/after and remove unused ubuntu-24.04 amd64 toolchains (`/usr/share/dotnet`, `/usr/local/lib/android`, `/opt/ghc`, `/usr/local/share/powershell`, and unused `$AGENT_TOOLSDIRECTORY` entries: CodeQL, go, Java_Temurin-Hotspot_jdk, PyPy, Python, Ruby, node). Existence-guarded; no-op on lean/ARM images.                                                     |
| `resource-monitor` | Before the build, start `scripts/ci/actions/resource-monitor.sh start` (30s loop of `date` + `free -m` + `df -h /`, each line prefixed `[resource-monitor]` and teed to stdout plus `$RUNNER_TEMP/resource-monitor.log`). Start is best-effort (`continue-on-error`) so a sampler fault does not skip the image build. Stdout is the kill-case signal: a VM shutdown cancels remaining steps, so the `if: always()` dump of the last ~100 lines only runs when the runner survives. |

<!-- markdownlint-enable MD013 MD060 -->

Scripts resolve from the `.lgtm-ci-tooling` checkout — callers do not vendor
them. Example consumer opt-in:

```yaml
with:
  free-disk-space: true
  resource-monitor: true
```

### Runner pinning exceptions

These reusables intentionally omit `runner-image`:

<!-- markdownlint-disable MD013 -->

| Reusable                   | Rationale                                         |
| -------------------------- | ------------------------------------------------- |
| `reusable-codeql.yml`      | Action-only wrapper (`github/codeql-action/*`)    |
| `reusable-scorecards.yml`  | Action-only wrapper                               |
| `reusable-publish-gem.yml` | OIDC publish; runner pin under attestation review |

<!-- markdownlint-enable MD013 -->

Contract enforcement: `scripts/ci/quality/validate-runner-contract.sh` (covered
by BATS). See [reusable-workflows.md](../guides/runners.md#runner-pinning) for
caller examples including `runner-map`.

## Job timeouts

Every reusable exposes a `timeout-minutes` input (type: number) wired to
`timeout-minutes:` on its primary job so callers can bound runtime. Defaults
are sized per workflow (small API wrappers 5–10, builds/tests 15–60;
scan-style workflows such as CodeQL and Scorecard get larger defaults). Jobs
that compose another reusable via `uses:` rely on the called workflow's own
`timeout-minutes` default instead.

Beyond the caller-facing input, **every job with `runs-on` must declare a
`timeout-minutes`** — either wired to `${{ inputs.timeout-minutes }}` (the
main workload) or a literal cap. Lightweight coordinator legs (matrix
`prepare`/`setup`, result `aggregate`/`merge`/`publish`, and pages-status
jobs) and the failure-reporter legs keep an **independent literal cap**
(`timeout-minutes: 10`): the caller's `timeout-minutes` bounds the main test
job, and lowering it must not silently uncap — or, for reporters, cancel —
these short-running legs. Only jobs that hand off to another reusable via
`uses:` are exempt, because they carry no `runs-on` of their own.

The one file-level exception is `reusable-release-recover-resume.yml`, the
internal resume stage of `reusable-release-recover.yml` (#1081). Its fixed
caps allow 55 minutes for npm downloads, publication and verification,
and 15, 5 and 10 minutes for the other jobs. The facade's
`timeout-minutes` bounds the plan stage, as it bounded the `resolve` job
before.

`scripts/ci/quality/validate-runner-contract.sh` enforces both the input's
presence and the per-job cap. It maintains two exception mechanisms mirroring
the runner-image exceptions: `TIMEOUT_MINUTES_EXCEPTIONS` (file-level, exempt
from exposing the input) and `TIMEOUT_PER_JOB_EXCEPTIONS` (job-level, keyed by
`<file>.yml:<job-id>`, exempt from the per-job cap).
`TIMEOUT_MINUTES_EXCEPTIONS` holds one entry,
`reusable-release-recover-resume.yml` (see above); `TIMEOUT_PER_JOB_EXCEPTIONS`
is empty. Add an entry here with justification before adding one to the script.

### Egress policy exceptions

`reusable-publish-rust-release.yml` exposes `egress-policy` with default
`block` and forwards it to `reusable-build-rust-binaries.yml`. Every job of
both, the tag verification and GitHub release jobs included, runs
harden-runner with the effective policy of #1790: `block` unless the caller
opted out with `LGTM_CI_EGRESS_POLICY=audit`
([Egress opt-out variable](egress-allowlists.md#egress-opt-out-variable)). The tag verification
and GitHub release jobs check the block-only input in their verify steps and
validate the runner policy at tier `strict`, passing the effective policy as
`effective-egress-policy`; with the opt-out the tier passes with a warning.
Callers can extend the allowlist of every job through `allowed-endpoints`
and `allowed-endpoints-mode` (#2287). The baselines stay fixed: `rust-release`
in the binary build job, `github-minimal` in tag verification and
`github-tooling` in the GitHub release job. In the default `append` mode each
job adds the caller's hosts to its baseline; in `replace` mode a non-empty list
is used alone in every job, so it must cover all three.

See [reusable-workflows.md](../reusable-workflows.md) (CodeQL build-mode) for
interpreted-language scanning guidance.

<!-- End guidance -->

<!-- Generated by scripts/ci/docs/render_workflows.py. -->

## Workflow reference

- [`reusable-build-rust-binaries`](../reference/reusable-build-rust-binaries.md)
- [`reusable-codeql`](../reference/reusable-codeql.md)
- [`reusable-dependency-review`](../reference/reusable-dependency-review.md)
- [`reusable-docker`](../reference/reusable-docker.md)
- [`reusable-docker-build`](../reference/reusable-docker-build.md)
- [`reusable-docker-multiplatform`](../reference/reusable-docker-multiplatform.md)
- [`reusable-docker-multiplatform-publish`](../reference/reusable-docker-multiplatform-publish.md)
- [`reusable-docker-multiplatform-validate`](../reference/reusable-docker-multiplatform-validate.md)
- [`reusable-docker-smoke-test`](../reference/reusable-docker-smoke-test.md)
- [`reusable-pr-labeler`](../reference/reusable-pr-labeler.md)
- [`reusable-publish-gem`](../reference/reusable-publish-gem.md)
- [`reusable-publish-rust-release`](../reference/reusable-publish-rust-release.md)
- [`reusable-release-recover`](../reference/reusable-release-recover.md)
- [`reusable-release-recover-resume`](../reference/reusable-release-recover-resume.md)
- [`reusable-scorecards`](../reference/reusable-scorecards.md)
- [`reusable-semantic-pr-title`](../reference/reusable-semantic-pr-title.md)
- [`reusable-test-shell-run`](../reference/reusable-test-shell-run.md)

[Back to Reusable Workflow Contract](../workflow-contract.md)

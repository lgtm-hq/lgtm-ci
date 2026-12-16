# Egress presets

<!-- Begin guidance -->

Reusable workflows default to `egress-policy: block` and
`allowed-endpoints-mode: replace`. Presets are defined in
`scripts/ci/lib/egress/presets.sh` and reach harden-runner's pre hook as the
literal map described in [Egress allowlists](egress-allowlists.md#egress-allowlists); since #913
`egress-preset` and `allowed-endpoints-mode` are **enforced**, not advisory.

There are 28 composable presets. The table below lists the 23 for reusable
workflows. Check the [accepted presets](../migration/v0.111.md#accepted-presets-per-reusable)
before choosing one. Five more serve repository maintenance jobs only.

- `duplication-scan` checks for shared CI patterns.
- `egress-dns-check` checks that allowed hosts resolve.
- `external-canary` runs the external consumer fixture.
- `results-hosts-drift` compares artifact storage hosts with GitHub metadata.
- `runner-governor` checks runner capacity.

## Pre-enforcement history (v0.50.0 → #913)

From [#467](https://github.com/lgtm-hq/lgtm-ci/issues/467) (v0.50.0) until
issue #913, reusables fed the caller's `allowed-endpoints` **verbatim** to the
job-start `step-security/harden-runner` step and resolved presets in a later,
non-enforcing step. A non-empty caller list therefore replaced the baseline
even under `append`, and `egress-preset` changed nothing (upgrade incidents
during org-wide v0.52.3 adoption,
[#510](https://github.com/lgtm-hq/lgtm-ci/issues/510):
[homebrew-tap#126](https://github.com/lgtm-hq/homebrew-tap/pull/126),
[podex#152](https://github.com/lgtm-hq/podex/pull/152),
[Rustume#385](https://github.com/lgtm-hq/Rustume/pull/385),
[turbo-themes#526](https://github.com/lgtm-hq/turbo-themes/pull/526),
[py-lintro#1281](https://github.com/lgtm-hq/py-lintro/pull/1281)). The
composition now happens inside the harden-runner step, so the table below is
what the agent enforces.

`step-security/harden-runner` splits `allowed-endpoints` on **spaces**. A
newline-separated `|` literal block (the common multiline YAML style) was
observed to be treated as one unrecognised token, blocking **all** egress
including the checkout (#510 incidents above). Use a folded scalar (`>-`) with
space-separated `host:port` tokens. The generated preset map is space-separated
for the same reason.

| Mode      | Enforced allowlist                                                                 |
| --------- | ---------------------------------------------------------------------------------- |
| `replace` | Non-empty `allowed-endpoints` is used alone; empty `allowed-endpoints` uses preset |
| `append`  | Preset + `allowed-endpoints`                                                       |

Use `append` to keep lgtm-ci defaults and add project-specific hosts. Empty
`allowed-endpoints` under either mode means preset-only. `audit` mode logs the
same list without blocking.

<!-- markdownlint-disable MD013 -->

| Preset               | Use case                                                                         |
| -------------------- | -------------------------------------------------------------------------------- |
| `github-minimal`     | PR summaries and reports (API, tooling checkout, workflow artifacts)             |
| `github-results`     | `github-minimal` + results blob storage (`reusable-auto-rerun-on-infra-failure`) |
| `github-tooling`     | Validate action pinning + GitHub raw/codeload/release-assets                     |
| `dependency-review`  | `github-tooling` + Scorecard/deps.dev APIs (`reusable-dependency-review.yml`)    |
| `github-pages`       | GitHub Pages deploy/publish (OIDC)                                               |
| `docker`             | Docker build/pull/push (`reusable-docker.yml`)                                   |
| `playwright`         | Playwright E2E + browser CDN downloads (`reusable-test-e2e*.yml`)                |
| `pypi`               | PyPI/TestPyPI publish and availability checks                                    |
| `python-dist`        | `pypi` + OIDC + Sigstore attestation (`reusable-build-python-dist.yml`)          |
| `rubygems`           | RubyGems publish                                                                 |
| `npm-publish`        | npm OIDC trusted publish + Sigstore + artifact download                          |
| `quality`            | Docker `lintro chk` (default on quality lint, Node/Rust tests)                   |
| `build-artifact`     | Every vetted toolchain's registry (`reusable-build-artifact.yml`)                |
| `shell-test`         | `github-tooling` + Ubuntu apt mirrors (`reusable-test-shell.yml`)                |
| `sbom`               | SBOM, Grype scan and Sigstore attestation/signing                                |
| `sbom-upload`        | `github-tooling` + `tuf-repo-cdn.sigstore.dev:443` for cosign verification       |
| `scorecard`          | OpenSSF Scorecard (`reusable-scorecards.yml`)                                    |
| `osv-scanner`        | GitHub tooling + release assets + OSV APIs                                       |
| `ai-review`          | GitHub tooling + PyPI/uv (`reusable-ai-review.yml`; provider hosts appended)     |
| `ghcr-cleanup`       | `github-tooling` + `ghcr.io` registry API (`reusable-ghcr-cleanup.yml`)          |
| `rust-release`       | Rust cross-compile releases (`reusable-build-rust-binaries.yml`)                 |
| `release-recover`    | Registry probes + npm resume (`reusable-release-recover.yml`)                    |
| `release-version-pr` | `github-tooling` + PyPI + rustup/crates.io (version-PR reusables, #1093)         |

<!-- markdownlint-enable MD013 -->

The presets of the workflows that attest (`docker`, `python-dist`, `sbom`,
`rust-release`) also carry `fulcio.githubapp.com` and `timestamp.githubapp.com`,
GitHub's own Sigstore instance, which `actions/attest` signs with when the
repository is not public. `npm-publish` and `release-recover` carry GitHub's
attestation store (`tmaproduction.blob.core.windows.net`), where
`gh attestation verify` fetches each bundle. Each host's evidence is in
`scripts/ci/lib/egress/presets.sh` (#1824).

```yaml
egress-policy: block
egress-preset: quality
```

`reusable-quality-lint.yml` defaults `egress-preset: quality` and
`timeout-minutes: 45`.

## Allow-list DNS check (#1548)

Under `egress-policy: block` the harden-runner agent resolves every
non-wildcard allowed host when it starts. If one does not resolve, it reverts
and the job runs unhardened (#1203; #1547 removed
`actions.githubusercontent.com`, which has no A record, from four presets).
The agent (step-security/agent v0.18.0, installed by harden-runner v2.22.3)
queries `https://dns.google/resolve?name=<host>.&type=a` and takes the first
A record after any CNAME chain; Cloudflare's `cloudflare-dns.com/dns-query` is
only its fallback when the Google request fails at the transport level, and
this check does not use it.
Entries with a `*` are not resolved at start-up. The agent also resolves
hosts it adds itself (GitHub's own endpoints and StepSecurity's API); those
are outside this repository's allow-lists and are not checked here.

`.github/workflows/egress-dns-check.yml` runs daily (and on
`workflow_dispatch`) and resolves the same way, through
`scripts/ci/maintenance/egress-dns-check.sh` and `check-egress-dns.py`:

- **Hosts:** every host of every preset in `egress_preset_names`, of
  `egress_github_results_storage_endpoints` and of
  `egress_ai_review_provider_endpoints` for every AI review matrix row, plus
  the hosts that documents tell users to allow-list. Duplicates are merged;
  each host keeps every place it is listed, so the report says what to
  edit. Wildcards are listed as skipped.
- **Documents:** the reader (`egress_allow_list_documents.py`) reads units:
  each whole `.yml` or `.yaml` file under `docs/` and `examples/`, and each
  fenced code block of a `.md` file there (any language tag, backtick or
  tilde fences, also inside list items and blockquotes nested in any order).
  A unit is read only if it contains `allowed-endpoints` anywhere: in a key,
  a comment, a command. From such a unit every `host:port` is checked,
  wherever it stands: any YAML shape, a comment, a shell or `yq` line, a
  `diff` line, JSON, a quoted string, a URL (`https://github.com:443/x`
  gives `github.com:443`). The host needs a dot and a last label starting
  with a letter, and the port is 1 to 65535; `${{ ... }}` expressions are
  removed first. An image reference such as `ghcr.io/o/img:1.2.3` or a
  version such as `0.99.0:1` is not a host. Markdown text outside fenced
  blocks (sentences, tables, indented code, inline code) and HTML blocks
  (`<pre>`, `<details>`) are not read. Nothing in a document's shape or
  content can fail the run; only a file that cannot be read or decoded as
  UTF-8 is an error. An entry that is not `host:port` is not seen: always
  write the port. The agent would take `github.com` without one (it defaults
  to 443), but the check does not collect bare names, which would sweep in
  file names. A `host:port` that is not an allow-list entry (for example
  `check.py:42` in a block that mentions the key) is checked like any other;
  if it is reported as failing, reword it or use a reserved name.
- **Hosts not meant to resolve:** in examples, use reserved names, which
  never resolve and are set aside with their reason: a name ending in
  `.invalid`, `.example`, `.test` or `.localhost`, or `example.com`,
  `example.org`, `example.net` and their subdomains (RFC 2606, RFC 6761),
  for example `registry.example.com:443`. Any other host in a read unit is
  checked. A real host that must stay in a document without resolving (a
  documented outage, say) needs an entry in `IGNORED_HOSTS` in
  `check-egress-dns.py`, with a reason naming the document. Reserved names
  and that list apply to documents only: a preset or an `extra-hosts` entry
  is always checked.
- **Verdict:** Google decides, as in the agent. A host fails only after three
  DNS-level negative answers (with backoff): NXDOMAIN, NOERROR without an A
  record, or another DNS status such as SERVFAIL. A resolver error (transport,
  HTTP, malformed answer, a body over 64 KiB) is not an answer and is
  retried, up to three times per host. Failing hosts are resolved again
  after 60 s and fail only if they fail again, so a short DNS outage does
  not open the issue. Answers are
  decoded as the agent's Go decoder does (`egress_dns_answer.py`): field
  names match without regard to ASCII case, integers must fit in 64 bits,
  and an answer the agent would reject is a resolver error. Where Go's
  behaviour is unclear the checker is stricter: an object key with a
  non-ASCII character, a key given twice (in any case), nesting deeper than
  64 or an integer over 4,300 digits makes the answer a resolver error.
- **Fail closed:** a host the resolver never answered, a run in which no host
  resolves, or the 240 s deadline is an error (exit 2) and touches no tracking
  issue. The deadline bounds every request, backoff and the recheck pause,
  and a watchdog ends the process with exit 2 fifteen seconds after it.
  Such a run, like one whose start-up hardening check fails or one that
  could not write the tracking issue, opens the main failure notifier's
  issue (`workflow-key: egress-dns-check`) instead. A document under
  `docs/` or `examples/` that cannot be read or decoded is such an error
  too.
- **Tracking issue:** a failing host opens, or updates, one issue opened by
  the Actions bot with the marker `<!-- lgtm-ci:egress-dns-check -->` and
  fails the run; a clean run closes it. The mechanics are shared with
  `results-hosts-drift.yml` in `scripts/ci/lib/github/tracking_issue.sh`.
- **Resolver address:** requests go to `dns.google` by address
  (`egress_dns_transport.py`), with the certificate still verified against
  that name. Under block mode the agent's DNS proxy always answers
  `dns.google` with 8.8.8.8, while its firewall opens only the address the
  agent itself resolved at start-up (8.8.8.8 or 8.8.4.4), so a request by
  name is often refused (#1585). Both addresses are tried and the one that
  works is remembered. If neither is open, the run fails closed.
- **Own egress:** the dedicated `egress-dns-check` preset allows only
  `github.com`, `api.github.com` and `dns.google`, never a host under test,
  which could unharden the check itself.
- **Live proof:** dispatch with `extra-hosts` (space-separated lower-case
  `host:port`, for example `dns-check-proof.invalid:443`). The input reaches
  the script through `env:` and is validated there. Such a run only reports:
  it exits 1 on a failing host but never opens, edits or closes the tracking
  issue.

<!-- End guidance -->

<!-- Generated by scripts/ci/docs/render_workflows.py. -->

## Workflow reference

- [`reusable-ai-review`](../reference/reusable-ai-review.md)
- [`reusable-auto-rerun-on-infra-failure`](../reference/reusable-auto-rerun-on-infra-failure.md)
- [`reusable-build-artifact`](../reference/reusable-build-artifact.md)
- [`reusable-build-python-dist`](../reference/reusable-build-python-dist.md)
- [`reusable-build-rust-binaries`](../reference/reusable-build-rust-binaries.md)
- [`reusable-dependency-review`](../reference/reusable-dependency-review.md)
- [`reusable-docker`](../reference/reusable-docker.md)
- [`reusable-ghcr-cleanup`](../reference/reusable-ghcr-cleanup.md)
- [`reusable-quality-lint`](../reference/reusable-quality-lint.md)
- [`reusable-release-recover`](../reference/reusable-release-recover.md)
- [`reusable-scorecards`](../reference/reusable-scorecards.md)
- [`reusable-test-e2e`](../reference/reusable-test-e2e.md)
- [`reusable-test-shell`](../reference/reusable-test-shell.md)

[Back to Reusable Workflow Contract](../workflow-contract.md)

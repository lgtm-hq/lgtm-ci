# Push (publish to registry)

<!-- Begin guidance -->

```yaml
jobs:
  docker:
    uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-docker.yml@<sha>
    permissions:
      actions: read
      contents: read
      packages: write
      id-token: write
      attestations: write
      security-events: write
    with:
      push: true
      scan: true
      scan-exit-code: "1"
      cosign-sign: true
      cache-registry-ref: ghcr.io/org/repo:cache
      no-cache: ${{ startsWith(github.ref, 'refs/tags/v') }}
      runner-map: '{"linux/arm64":"ubuntu-24.04-arm"}'
```

## PR validation (build-only, no push)

```yaml
jobs:
  docker:
    uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-docker.yml@<sha>
    permissions:
      actions: read
      contents: read
      security-events: write
      # Declared by the push/sign/attest jobs this call never runs; reusable
      # permission requests are validated statically, before `if:`.
      packages: write
      id-token: write
      attestations: write
    with:
      file: docker/Dockerfile
      push: false
      validate-on-pr: true
      runner-map: '{"linux/arm64":"ubuntu-24.04-arm"}'
      scan: true
      scan-exit-code: "1"
      smoke-test: --version
```

## Push with runtime health check

```yaml
jobs:
  docker:
    uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-docker.yml@<sha>
    permissions:
      actions: read
      contents: read
      packages: write
      id-token: write
      attestations: write
      security-events: write
    with:
      push: true
      runner-map: '{"linux/arm64":"ubuntu-24.04-arm"}'
      health-check-cmd: curl -f http://127.0.0.1:8080/health
      health-check-port: "8080"
      health-check-timeout: "30s"
```

When `health-check-cmd` is set, the workflow loads or pulls the built image,
starts a detached container, waits for `health-check-port` on `127.0.0.1`, runs
the command on the runner, and only then publishes the final manifest/tags.
The command runs with your repository checked out (at `source-ref`, else the
triggering commit) on the single-platform and the multi-platform path alike,
so it can be a script from the repository, such as `bash scripts/health.sh`.

## Combined push and PR validation

```yaml
jobs:
  docker:
    uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-docker.yml@<sha>
    permissions:
      actions: read
      contents: read
      packages: write
      id-token: write
      attestations: write
      security-events: write
    with:
      push: ${{ github.event_name != 'pull_request' }}
      validate-on-pr: ${{ github.event_name == 'pull_request' }}
      scan: true
      scan-exit-code: "1"
      cosign-sign: true
      cache-registry-ref: ghcr.io/org/repo:cache
      no-cache: ${{ startsWith(github.ref, 'refs/tags/v') }}
      runner-map: '{"linux/arm64":"ubuntu-24.04-arm"}'

  sbom:
    uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-sbom.yml@<sha>
    permissions:
      actions: read
      # Read since #770: the release-asset upload moved to
      # reusable-sbom-release-upload.yml. The other three are declared by the
      # unconditional `sbom` job.
      contents: read
      security-events: write
      id-token: write
      attestations: write

  coverage:
    uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-coverage.yml@<sha>
    permissions:
      actions: read
      contents: read
      # Declared by the `publish-test-summary` job. The Pages scopes moved out
      # with the publish job in #770.
      pull-requests: write

  ghcr-cleanup:
    uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-ghcr-cleanup.yml@<sha>
    permissions:
      contents: read
      packages: write
    with:
      package-name: my-image
    secrets: inherit
```

## Docker workflow inputs

With `scan: true`, local and published image scans honor the caller's optional
root `.trivyignore` from the triggering commit (`github.sha`). Commit one
finding ID per line and explain each exception in a comment. Trivy still
reports unfixed findings unless explicitly listed.
Coordinate rollout with the [suppression audit](../contract/runners.md#docker-trivy-suppressions)
in #651.

On GitHub-hosted Linux, Docker setup gives harden-runner's
`/home/agent/agent.status` 60 seconds to report exactly `Initialized`, then checks
Docker once with a 10-second deadline. Setup verifies GNU coreutils, preferring
`gnutimeout` over `timeout`, and fails before service or Docker checks if neither
is GNU. Both deadlines use that same verified binary: TERM at the deadline, then
KILL after a 2-second grace period. The service/status phase
can therefore take up to 62 seconds and the Docker check up to 12 seconds (74
seconds combined, plus scheduling overhead). Timeout exits 124 and 137 both
produce setup failure exit 1. Forced termination covers signal-ignoring
processes in the monitored group; Linux tasks stuck in uninterruptible kernel
sleep cannot be guaranteed to terminate within that bound.

On GitHub-hosted Linux, the readiness helper is checked out separately from the
workflow's own immutable
`job.workflow_repository` and `job.workflow_sha`, even when `tooling-ref` selects
older scripts. This checkout includes only the helper, disables credential
persistence, and uses `.lgtm-ci-readiness`; normal tooling and app-source overrides
remain independent. Hosted Linux fails closed if the workflow repository or full
commit SHA is unavailable. The identity guard, helper checkout and barrier all run
only on GitHub-hosted Linux. Other platforms and self-hosted runners skip these
three readiness steps and continue normal Docker setup without requiring the
helper or workflow identity. GHES callers can continue to supply an explicit
`tooling-ref` as described in the [workflow contract](../workflow-contract.md).

The hardener can continue initialization after its own initial wait times out,
including a Docker restart. A responsive Docker
socket before that restart does not establish readiness. A stopped agent,
unexpected status, timeout or unavailable Docker fails setup before QEMU or
Buildx starts. Other platforms and host-managed self-hosted agents retain their
existing setup path.

Hosted Linux setup fails closed even when harden-runner deliberately skips agent
installation or cannot install it. This includes container jobs, `ubuntu-slim`,
the `skip-harden-runner` custom property, custom VM images, and StepSecurity API
unavailability, download or checksum failures. An already installed agent must
still satisfy the same service and status checks. This applies in both audit and
block mode; a StepSecurity outage can therefore fail Docker setup.

The completion signal is verified against the pinned OSS agent v0.18.0. Owners
with TLS enabled receive agent-ebpf v1.9.5; its status protocol has not been
verified here. A missing or inactive `agent.service`, an unexpected status or a
missing completion signal fails closed rather than bypassing the barrier.

This barrier addresses the startup overlap in #1269. A registry download timeout
or blocked endpoint remains a separate failure requiring its own evidence and
policy review; readiness does not change egress enforcement or allowlists.

`runner-map` defaults to `{}`. Unmapped split platforms use the fixed
`ubuntu-26.04` standard (QEMU for non-amd64), independently of `LGTM_CI_RUNNER`.
Explicit mappings and single-platform selection are unchanged. Upgrades
across #1241 rename fallback-derived matrix checks; see the
[rename notice](../contract/runners.md#docker-runner-fallback-rename-1241).

| Input                | Description                                                   |
| -------------------- | ------------------------------------------------------------- |
| `validate-on-pr`     | Use native split builds on PRs without pushing staging images |
| `scan-exit-code`     | Trivy exit code; set `"1"` to block PRs on CRITICAL/HIGH CVEs |
| `cache-registry-ref` | Registry cache fallback (e.g. `ghcr.io/org/repo:cache`)       |
| `cosign-sign`        | Keyless Cosign signature on pushed manifests                  |
| `no-cache`           | Disable GHA/registry cache for clean release builds           |
| `free-disk-space`    | Reclaim unused ubuntu-24.04 amd64 toolchains before the build |
| `resource-monitor`   | Sample memory/disk every 30s; tee into the live job log       |
| `provenance`         | Generate provenance attestation (only when `push: true`)      |
| `sbom`               | Generate SBOM attestation (only when `push: true`)            |

`sbom` and `provenance` only apply when `push: true`. PR validation
(`validate-on-pr` with `scan`) loads images locally via `--load`; buildx cannot
export manifest lists from SBOM attestations, so attestations are intentionally
skipped on that path. The publish path (main/tags with `push: true`) still
receives full SBOM and provenance attestations.

A single-platform push fails when the digest of the pushed image cannot be
read. The image can then be in the registry without a signature: recover and
verify that image instead of building it again.

The `type=gha` cache export is best-effort and never release-blocking.
`type=gha` is always read from (`cache-from`), but it is only written to on
PR/non-push builds or when no `cache-registry-ref` is configured — on push
builds the registry cache is the durable, cross-run source of truth and the
extra GitHub Actions Cache write is redundant. Where the `type=gha` export does
run it carries `ignore-error=true`, so a transient Actions Cache fault degrades
the next build's cache hit rate instead of failing an image that has already
been built and pushed.

The `type=registry` export is deliberately **not** tolerated the same way: it
writes to the same GHCR repository the release itself publishes to, so a
failure there is a credential or registry problem worth failing on rather than
a transient cache fault to shrug off. `no-cache: true` still suppresses every
cache import and export.

`cosign-sign` signing retries a bounded number of times with exponential backoff
when — and only when — cosign fails while fetching its ambient OIDC credentials,
the transient flake class that otherwise fails a whole tag publish. Every other
signing failure (registry error, rejected signature, policy failure) stays fatal
on the first attempt. Tune with `COSIGN_SIGN_MAX_ATTEMPTS` (default `3`) and
`COSIGN_SIGN_MAX_DELAY` (default `30` seconds) in the job environment. The same
retry (from `scripts/ci/lib/cosign.sh`) covers the `cosign sign-blob` paths in
the `sign-artifact` action and `reusable-sbom.yml`'s `release-assets` signing,
applied per blob so an already-signed artifact is never re-signed. When the
in-step retry gives up, the line it prints, ending the step, is a built-in
signature of
[`reusable-auto-rerun-on-infra-failure.yml`](reruns.md#auto-re-run-on-infra-failure), so a
flake that outlives the in-step retry still gets the failed jobs re-run. The
markers on their own, anywhere else in a log, are not (#1706).

`free-disk-space: true` runs only on `github-hosted` runners. It removes
unused hosted-image toolchains (`/usr/share/dotnet`,
`/usr/local/lib/android`, `/opt/ghc`, `/usr/local/share/powershell`, and
unused `$AGENT_TOOLSDIRECTORY` entries: CodeQL, go,
Java_Temurin-Hotspot_jdk, PyPy, Python, Ruby, node) and prints `df -h /`
before and after. Missing paths are skipped, so ARM/lean runners are a
no-op. `resource-monitor: true` backgrounds a 30s `date` / `free -m` /
`df -h /` sampler. Each line is prefixed `[resource-monitor]` and teed
to stdout (live job log, retained up to a VM kill) and
`$RUNNER_TEMP/resource-monitor.log` (flushed each iteration). Start is
best-effort (`continue-on-error`) so a sampler fault does not skip the
image build. The last ~100 lines still dump with `if: always()` when
the runner survives; do not treat that dump as the kill-case signal.

```yaml
with:
  free-disk-space: true
  resource-monitor: true
```

All inputs are opt-in; existing callers keep current behavior without changes.

<!-- End guidance -->

<!-- Generated by scripts/ci/docs/render_workflows.py. -->

## Workflow reference

- [`reusable-auto-rerun-on-infra-failure`](../reference/reusable-auto-rerun-on-infra-failure.md)
- [`reusable-coverage`](../reference/reusable-coverage.md)
- [`reusable-docker`](../reference/reusable-docker.md)
- [`reusable-ghcr-cleanup`](../reference/reusable-ghcr-cleanup.md)
- [`reusable-sbom`](../reference/reusable-sbom.md)
- [`reusable-sbom-release-upload`](../reference/reusable-sbom-release-upload.md)

[Back to Reusable Workflows](../reusable-workflows.md)

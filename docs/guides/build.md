# Build, Coverage, And Supply Chain

<!-- Begin guidance -->

## Build artifact (`reusable-build-artifact.yml`)

Generic build + artifact upload for cross-job handoff, for any of the vetted
toolchains. Callers supply the build command; dependency install belongs in that
command or a wrapper script.

`toolchain` is an enum (`node` | `rust` | `python` | `none`), not a free-form
action ref: every value maps to a setup action pinned by digest inside lgtm-ci,
so `validate-action-pinning` keeps covering the toolchain and consumers never
carry that burden. Adding an ecosystem is a PR here.

<!-- markdownlint-disable MD013 -->

| `toolchain` | Setup                                                 | Version input                          | Matrix field     |
| ----------- | ----------------------------------------------------- | -------------------------------------- | ---------------- |
| `node`      | `actions/setup-node`                                  | `node-version`                         | `node-version`   |
| `rust`      | `.github/actions/setup-rust` (dtolnay/rust-toolchain) | `toolchain-version` (default `stable`) | `rust-toolchain` |
| `python`    | `.github/actions/setup-python` (astral-sh/setup-uv)   | `toolchain-version` (default `3.12`)   | `python-version` |
| `none`      | nothing installed                                     | —                                      | —                |

<!-- markdownlint-enable MD013 -->

With `toolchain: rust`, a `target` field on a matrix entry is installed as a
rustup target, so cross-compilation matrices need no extra input. Neither the
Python nor the Rust setup installs project dependencies — that stays in
`build-command`.

```yaml
jobs:
  build:
    uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-build-artifact.yml@<sha>
    permissions:
      contents: read
    with:
      job-name: "🏗️ Build & Quality Checks"
      build-command: ./scripts/build.sh --quick
      # node-version-matrix: '["20","22"]' still works but is deprecated
      matrix: '[{"node-version":"20"},{"node-version":"22"}]'
      artifact-name: js-dist
      artifact-path: dist

  validate-examples:
    needs: build
    runs-on: ubuntu-24.04
    steps:
      - uses: actions/download-artifact@<sha>
        with:
          # Matrix legs upload js-dist-20 / js-dist-22
          name: js-dist-20
          path: dist
```

Single-version (holy-grail style build + test):

```yaml
jobs:
  build:
    uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-build-artifact.yml@<sha>
    permissions:
      contents: read
    with:
      job-name: "🏗️ Build & Test"
      build-command: bun run build
      post-build-test-command: bun test
      node-version: "22"
      artifact-name: app-dist
      artifact-path: dist
```

Non-Node example — a Rust cross-compile matrix with per-target runners. `matrix`
is the general form of `node-version-matrix`, and `runner-map` routes each entry
to a runner exactly like `reusable-docker`'s `platforms` + `runner-map` pair:

```yaml
jobs:
  build:
    uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-build-artifact.yml@<sha>
    permissions:
      contents: read
    with:
      job-name: "🦀 Build binaries"
      toolchain: rust
      toolchain-version: stable
      matrix: >-
        [{"target":"x86_64-unknown-linux-musl"},
         {"target":"aarch64-apple-darwin"},
         {"target":"x86_64-pc-windows-msvc"}]
      runner-map: >-
        {"aarch64-apple-darwin":"macos-15",
         "x86_64-pc-windows-msvc":"windows-2025"}
      build-command: cargo build --release --target "$MATRIX_TARGET"
      artifact-name: rustume
      artifact-path: target/release
      # Optional: the default build-artifact preset already covers rustup and
      # crates.io. A leg that builds with `cross` also pulls the cross images
      # (ghcr.io and Docker Hub) and musl-tools (Ubuntu archive); append those
      # hosts. Without allowed-endpoints-mode: append, a non-empty list
      # replaces the preset instead of extending it.
      allowed-endpoints-mode: append
      allowed-endpoints: >-
        ghcr.io:443 pkg-containers.githubusercontent.com:443
        docker.io:443 registry-1.docker.io:443 auth.docker.io:443
        production.cloudflare.docker.com:443 production.cloudfront.docker.com:443
        docker-images-prod.s3.dualstack.us-east-1.amazonaws.com:443
        archive.ubuntu.com:80 archive.ubuntu.com:443 azure.archive.ubuntu.com:80
        security.ubuntu.com:80 security.ubuntu.com:443
```

`reusable-build-artifact.yml` accepts only its default `egress-preset`
(`build-artifact`); any other name, such as `rust-release`, fails the
unknown-preset guard (#1623). The list above is the part of the `rust-release`
preset that `cross` uses and `build-artifact` lacks, host for host, from
`egress_preset_own_endpoints` in `scripts/ci/lib/egress/presets.sh`. Every
host is exact: the Docker Hub blob redirect is named, not covered by an
`*.amazonaws.com` wildcard. `rust-release` also carries hosts this example does
not need: `aka.ms:443` and `download.visualstudio.microsoft.com:443`, where
`cargo-xwin` fetches the Windows SDK for an MSVC target built on Linux, and the
Sigstore hosts `fulcio.sigstore.dev:443`, `rekor.sigstore.dev:443`,
`timestamp.sigstore.dev:443` and `tuf-repo-cdn.sigstore.dev:443` for build
attestation. Append
those only when a build does the same.

Every matrix field reaches `build-command` and `post-build-test-command` as
`MATRIX_<FIELD>` (`target` → `$MATRIX_TARGET`, `rust-toolchain` →
`$MATRIX_RUST_TOOLCHAIN`), which is how a cross-compile leg knows its target.

Legs upload `rustume-x86_64-unknown-linux-musl-stable`, … — the suffix is the
leg's matrix values (the injected `runner` is excluded). The unmapped
`x86_64-unknown-linux-musl` entry falls back to `runner-image` with a `::notice::`,
mirroring `reusable-docker`'s runner-map. When entries carry more than one field,
set `runner-map-key` to name the lookup field; an entry missing that field is a
hard error rather than a silent default.

<!-- markdownlint-disable MD013 -->

| Input                     | Notes                                                 |
| ------------------------- | ----------------------------------------------------- |
| `build-command`           | Shell build command                                   |
| `artifact-name`           | Upload name; matrix appends the leg's values          |
| `artifact-path`           | Relative to `working-directory`                       |
| `toolchain`               | `node` \| `rust` \| `python` \| `none`                |
| `toolchain-version`       | Toolchain version; alias of `node-version` for `node` |
| `matrix`                  | JSON array of objects (or `{"include": [...]}`)       |
| `runner-map`              | Matrix value → runner label; unmapped falls back      |
| `runner-map-key`          | Lookup field; auto when entries have one field        |
| `node-version`            | Single version; not with `matrix`                     |
| `node-version-matrix`     | **Deprecated** — use `matrix`; warns when set         |
| `post-build-test-command` | Optional post-build test                              |
| `retention-days`          | Artifact retention                                    |
| `working-directory`       | Build cwd                                             |
| `job-name`                | Static inner name; GitHub adds matrix leg             |

<!-- markdownlint-enable MD013 -->

Outputs: `artifact-name`, `artifact-id`, `artifact-url`. GitHub appends a matrix
leg's fields to the check context, so a legacy Node caller still gets
`{caller_job_id} / {job-name} ({node-version})` while an arbitrary `matrix` gets
the fields it declares (`(x86_64-apple-darwin, stable)`), plus the injected
`runner` when `runner-map` is non-empty. A caller that sets none of the toolchain
inputs keeps exactly the Node behaviour it had before #760, including job names
and required-check contexts — `runner` is only added to matrix legs when
`runner-map` is non-empty. See
[workflow-contract.md](../contract/build-artifact.md#build-artifact).

<!-- End guidance -->

<!-- Generated by scripts/ci/docs/render_workflows.py. -->

## Workflow reference

- [`reusable-build-artifact`](../reference/reusable-build-artifact.md)
- [`reusable-docker`](../reference/reusable-docker.md)

[Back to Reusable Workflows](../reusable-workflows.md)

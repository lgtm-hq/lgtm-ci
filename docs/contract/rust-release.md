# Rust release contract

<!-- Begin guidance -->

`reusable-build-rust-binaries.yml` (tier `strict`) cross-compiles from Linux
runners under block mode. `reusable-publish-rust-release.yml` orchestrates
tag verification → binary build → GitHub release.

**Default target matrix (v1):** `x86_64-unknown-linux-musl` (`builder: native`),
`aarch64-unknown-linux-gnu` (`builder: cross`), `x86_64-pc-windows-msvc`
(`builder: xwin`). Darwin targets are excluded from the default matrix; pass a
JSON `targets` override for unsigned macOS binaries.

## Windows targets and runner tiers

Every `targets` entry names its builder:
`{"target": ..., "builder": "native|cross|xwin", "archive": ...}`. The legacy
`"cross": true` key still selects `cross`.
`scripts/ci/release/build-rust-binary.sh` validates the pair before cargo runs
and exits 2 with
`cross cannot build MSVC targets; use builder=xwin or a native Windows runner`
for `cross` + `*-msvc`; `xwin` is accepted only for `*-pc-windows-msvc`. The
previous default paired `x86_64-pc-windows-msvc` with `cross`, which ships no
MSVC toolchain and never compiled (#1076).

<!-- markdownlint-disable MD013 MD060 -- wide tier table -->

| Tier (strict Linux unless noted)                 | Target / builder                                                         | What it proves                                                                                                                                                                          |
| ------------------------------------------------ | ------------------------------------------------------------------------ | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Default                                          | `x86_64-pc-windows-msvc` / `xwin` on `ubuntu-26.04`                      | Block-mode egress, digest-verified `cargo-xwin`, attested archive; the consumer fixture's `rust-release-build.yml` executes the `.exe` on `windows-latest` on every lgtm-ci pin (#1076) |
| Alternative, strict                              | `x86_64-pc-windows-gnu` / `cross`                                        | MinGW binary from the `cross` Docker image; no Microsoft SDK download                                                                                                                   |
| Opt-in, hardened (`reusable-build-artifact.yml`) | `x86_64-pc-windows-msvc` / `native` on `windows-latest` via `runner-map` | Native MSVC link; `harden-runner` cannot block egress on Windows, so the leg runs without block-mode egress and is never the silent default (#313)                                      |

<!-- markdownlint-enable MD013 MD060 -->

`xwin` builds run under the `rust-release` preset, which allows `aka.ms:443`
and `download.visualstudio.microsoft.com:443` for the Windows SDK and CRT
manifest and payloads. The SDK cache (`~/.cache/cargo-xwin`) is restored from
the Actions cache keyed on the `cargo-xwin` pin, and the build restricts the
download to the target's architecture (`XWIN_ARCH` derived from the target
triple; export it to override). `cargo-xwin` itself is pinned in
`scripts/ci/versions.env` and installed from a release archive whose sha256 is
committed there (`scripts/ci/release/install-cargo-xwin.sh`).

The first download of the SDK takes 7 to 17 minutes, a restored cache seconds.
A build reads the caches of its own branch or tag and of the default branch, and
a pull request also those of its base branch. A build on a tag cannot read what
a build on another tag or branch saved. So let the
calling workflow also run on the default branch, on `push` or on a `schedule`.
That run saves the SDK, and every tag and branch build restores it. A new
`cargo-xwin` pin needs one new run there.

`reusable-build-rust-binaries.yml` is strict-only: its tier is baked in and
`validate-runner-policy` hard-fails on a GitHub-hosted Windows runner, so it
cannot run a native Windows leg at all. The native tier is a deliberate,
separate call to `reusable-build-artifact.yml` (tier `hardened`) with
`toolchain: rust`, a `matrix` entry for `x86_64-pc-windows-msvc` and a
`runner-map` that sends it to `windows-latest`; see the Rustume example in
[reusable-workflows.md](../reusable-workflows.md). Switching this reusable's
default to a native leg needs an owner decision recorded in the PR that makes
it.

Caller `build-script` overrides should read `BUILDER` (`native`, `cross` or
`xwin`); `USE_CROSS` is still exported, and is `true` whenever the effective
builder is `cross`, whichever key selected it.

**Artifact naming:** `{artifact-prefix}-{target}` per matrix leg. Each artifact
contains `{package}-{version}-{target}.tar.gz` or `.zip` with the binary at the
archive root (`cargo-binstall` compatible) plus a `SHA256SUMS` manifest.

_Fragment: permissions omitted for brevity, not copyable as-is. See
[Permissions by mode](permissions.md#permissions-by-mode)._

```yaml
release:
  uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-publish-rust-release.yml@<sha>
  with:
    packages: "my-cli,my-server"
```

<!-- End guidance -->

<!-- Generated by scripts/ci/docs/render_workflows.py. -->

## Workflow reference

- [`reusable-build-artifact`](../reference/reusable-build-artifact.md)
- [`reusable-build-rust-binaries`](../reference/reusable-build-rust-binaries.md)
- [`reusable-publish-rust-release`](../reference/reusable-publish-rust-release.md)

[Back to Reusable Workflow Contract](../workflow-contract.md)

# Setup actions

Environment setup composites. Each installs a toolchain and enables caching;
combine with [security actions](security.md) (`secure-checkout`,
`harden-runner`) in a real workflow — see
[Usage example](README.md#usage-example).

## setup-env

Configure common CI environment variables and PATH.

```yaml
- uses: lgtm-hq/lgtm-ci/.github/actions/setup-env@<sha> # vX.Y.Z
  with:
    bin-dir: "${{ github.workspace }}/.local/bin" # optional
    add-to-path: "/custom/path1, /custom/path2" # optional
```

**Outputs:** `platform`, `os`, `arch`, `bin-dir`.

**Environment variables set:** `CI=true`, `NONINTERACTIVE=1`,
`DO_NOT_TRACK=1`, and telemetry opt-outs for common tools.

## setup-python

Setup Python with [uv](https://github.com/astral-sh/uv).

```yaml
- uses: lgtm-hq/lgtm-ci/.github/actions/setup-python@<sha> # vX.Y.Z
  with:
    python-version: "3.12" # optional, default: 3.12
    cache: "true" # optional, default: true
    install-dependencies: "true" # optional, default: true
```

Omit `uv-version` to use the Renovate-managed action default.

**Outputs:** `python-version`, `uv-version`, `cache-hit`.

The action uses [astral-sh/setup-uv](https://github.com/astral-sh/setup-uv) and installs
dependencies from `pyproject.toml`, `uv.lock`, or `requirements.txt`. It caches only
`~/.cache/uv`. Each fresh workspace creates its own virtual environment.
Self-hosted macOS and Windows runners without an image identity skip the uv cache.

Before a cache save, `uv cache prune --ci` keeps wheels built from source and drops
pre-built wheels, which the next run downloads again. The action skips pruning with
`UV_LINK_MODE=symlink` because the environment links to files in the cache.
With `install-dependencies: "false"`, the action leaves pruning to the caller, so later
installs can save an unpruned cache until restore and save are split (#1442).

## setup-node

Setup Node.js with [bun](https://bun.sh).

```yaml
- uses: lgtm-hq/lgtm-ci/.github/actions/setup-node@<sha> # vX.Y.Z
  with:
    node-version: "22" # optional, default: 22
    cache: "true" # optional, default: true
    install-dependencies: "true" # optional, default: true
    frozen-lockfile: "true" # optional, default: true
```

Omit `bun-version` to use the Renovate-managed action default.

**Outputs:** `node-version`, `bun-version`, `cache-hit`.

By default, the action runs `bun install --frozen-lockfile` when `working-directory`
contains `bun.lock` or `bun.lockb`. With only `package.json` or with
`frozen-lockfile: "false"`, it runs `bun install`. If all three files are
absent, it skips installation.

The action caches Bun's cache directory and `node_modules`. By default,
`cache-dependency-path` matches `**/bun.lock` and `**/bun.lockb` across the workspace.
To replace those defaults, supply one pattern per line. If caching is enabled
and no file matches, the action warns once that the cache key will not track
dependencies. Set `cache: "false"` to skip caching and the warning.

## setup-rust

Setup Rust toolchain with cargo caching.

```yaml
- uses: lgtm-hq/lgtm-ci/.github/actions/setup-rust@<sha> # vX.Y.Z
  with:
    toolchain: "stable" # optional, default: stable
    components: "clippy, rustfmt" # optional
    targets: "wasm32-unknown-unknown" # optional
    cache: "true" # optional, default: true
```

**Outputs:** `rustc-version`, `cargo-version`, `cache-hit`.

Installs cargo-binstall for faster binary installs, enables the sparse
registry protocol, and caches the cargo registry, git deps, and target
directory. Uses
[dtolnay/rust-toolchain](https://github.com/dtolnay/rust-toolchain).

## setup-ruby

Setup Ruby with Bundler and gem caching.

```yaml
- uses: lgtm-hq/lgtm-ci/.github/actions/setup-ruby@<sha> # vX.Y.Z
  with:
    ruby-version: "3.3" # optional, default: 3.3
    bundler-version: "latest" # optional
    cache: "true" # optional, default: true
    cache-dependency-path: "**/Gemfile.lock" # optional
    working-directory: "." # optional
    install-dependencies: "true" # optional, default: true
```

**Outputs:** `ruby-version`, `bundler-version`.

Runs `bundle install` in `working-directory` when `install-dependencies` is
true; caches gems keyed on `cache-dependency-path`.

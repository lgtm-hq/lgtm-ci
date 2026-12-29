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

Setup Python with [uv](https://github.com/astral-sh/uv), or with Pipenv or
Poetry on a uv-installed interpreter.

```yaml
- uses: lgtm-hq/lgtm-ci/.github/actions/setup-python@<sha> # vX.Y.Z
  with:
    python-version: "3.12" # optional, default: 3.12
    cache: "true" # optional, default: true
    install-dependencies: "true" # optional, default: true
    package-manager: "uv" # optional, uv (default), pipenv or poetry
```

Omit `uv-version` to use the Renovate-managed action default.

**Outputs:** `python-version`, `uv-version`, `cache-hit`, `package-manager`,
`package-manager-version`, `run-prefix` (`uv run --frozen` with uv, empty with
Pipenv or Poetry) and `venv-path` (the Pipenv or Poetry environment, empty with
uv).

The action uses [astral-sh/setup-uv](https://github.com/astral-sh/setup-uv) and installs
dependencies from `pyproject.toml`, `uv.lock`, or `requirements.txt`. It caches only
`~/.cache/uv`. Each fresh workspace creates its own virtual environment.
Self-hosted macOS and Windows runners without an image identity skip the uv cache.

Before a cache save, `uv cache prune --ci` keeps wheels built from source and drops
pre-built wheels, which the next run downloads again. The action skips pruning with
`UV_LINK_MODE=symlink` because the environment links to files in the cache.
With `install-dependencies: "false"`, the action leaves pruning to the caller, so later
installs can save an unpruned cache until restore and save are split (#1442).

### Pipenv

```yaml
- uses: lgtm-hq/lgtm-ci/.github/actions/setup-python@<sha> # vX.Y.Z
  with:
    python-version: "3.12"
    package-manager: "pipenv"
    working-directory: "service" # holds Pipfile and Pipfile.lock
    cache-mode: "read-write" # optional: read-write (default), restore-only or off
```

With `package-manager: pipenv` the interpreter still comes from the pinned
`uv python install`, and Pipenv itself installs from hash-locked requirements
into a directory under `RUNNER_TEMP`. The install runs `pipenv verify`, then
`pipenv sync --dev`, so a stale `Pipfile.lock` fails and no lockfile is
rewritten; a `.env` file in the checkout is not loaded, and Pipenv does not see
`VIRTUALENV_*` variables that your job sets. The environment is put
on `PATH` as `VIRTUAL_ENV` for later steps. `install-extras` must be empty
with Pipenv: `pipenv sync` has no extras flag, so declare a dependency's
extras on its entry in the `Pipfile` and lock them. A non-empty value fails,
as does any `package-manager` other than `uv`, `pipenv` or `poetry` (`auto`
included), before anything is downloaded.

The Pipenv cache holds pip's and Pipenv's download caches in a fixed directory
under `RUNNER_TEMP`, never the virtual environment, keyed
`pipenv-v1-<platform>-<pipenv>-<python>-<sha256 of Pipfile.lock>`. Only a
successful push to the default branch saves it; pull requests restore only.
`cache: "false"` or `cache-mode: off` skips it, and so does a missing
`Pipfile.lock`. `restore-only` and `off` apply to Pipenv only. A symlink at
the cache directory or at its `pip/` or `pipenv/` fails the job before the
restore. When the cache is restored, `PIP_CACHE_DIR` and `PIPENV_CACHE_DIR`
inside it go to `GITHUB_ENV`, so a later install of your own (with
`install-dependencies: "false"`, say) uses them. A Pipenv job never restores,
saves or prunes the uv cache. See the
[package-manager contract](../contract/package-managers.md).

### Poetry

```yaml
- uses: lgtm-hq/lgtm-ci/.github/actions/setup-python@<sha> # vX.Y.Z
  with:
    python-version: "3.12"
    package-manager: "poetry"
    working-directory: "service" # holds pyproject.toml and poetry.lock
    install-extras: "postgres,redis" # optional: extras of the project
    cache-mode: "read-write" # optional: read-write (default), restore-only or off
```

With `package-manager: poetry` the setup matches Pipenv's: the interpreter
comes from the pinned `uv python install` and is bound with `poetry env use`,
and Poetry 2 installs from hash-locked requirements into a directory under
`RUNNER_TEMP`. The install runs `poetry check --lock`, then `poetry sync`,
which installs the main group and every non-optional group; a stale
`poetry.lock` fails and no lockfile is rewritten. Poetry runs with
`--no-plugins`, and its `POETRY_*` settings outrank the project's
`poetry.toml`, so the environment is never placed in the checkout or skipped.
A `poetry.toml` whose `[virtualenvs.options]` sets anything but `always-copy`,
`no-pip` or `system-site-packages`, or sets one of those to anything but
`true` or `false`, fails the step before Poetry runs: Poetry
passes those keys to virtualenv, and `app-data`, for one, would put
virtualenv's cache in the checkout.
`install-extras` names extras of the project
(`[project.optional-dependencies]` or `[tool.poetry.extras]`), installed with
one `poetry sync --extras <name>` flag each; dependency groups are not extras.
Each name is checked before anything is downloaded: letters, digits, `.`, `_`
and `-`, starting and ending with a letter or digit. A flag, any other
character or an empty element (`a,,b`, a trailing comma) fails with exit 2,
and an extra the project does not define fails in Poetry. The cache holds
`POETRY_CACHE_DIR` under `RUNNER_TEMP`, keyed
`poetry-v1-<platform>-<poetry>-<python>-<sha256 of poetry.lock>`, with
`_extras-<sha256 of the names>` after the Python version when extras are set,
and the same save rules as Pipenv's; `POETRY_CACHE_DIR` goes to `GITHUB_ENV`
when it is restored.

## setup-node

Setup Node.js with [bun](https://bun.sh) (default), npm or pnpm.

```yaml
- uses: lgtm-hq/lgtm-ci/.github/actions/setup-node@<sha> # vX.Y.Z
  with:
    node-version: "22" # optional, default: 22
    package-manager: "bun" # optional, bun (default), npm or pnpm
    cache: "true" # optional, default: true
    install-dependencies: "true" # optional, default: true
    frozen-lockfile: "true" # optional, default: true
```

Omit `bun-version` to use the Renovate-managed action default.

**Outputs:** `node-version`, `bun-version` (empty with npm and pnpm), `cache-hit`.

By default, the action runs `bun install --frozen-lockfile` when `working-directory`
contains `bun.lock` or `bun.lockb`. With only `package.json` or with
`frozen-lockfile: "false"`, it runs `bun install`. If all three files are
absent, it skips installation.

The action caches Bun's cache directory and `node_modules`. By default,
`cache-dependency-path` matches `**/bun.lock` and `**/bun.lockb` across the workspace.
To replace those defaults, supply one pattern per line. If caching is enabled
and no file matches, the action warns once that the cache key will not track
dependencies. Set `cache: "false"` to skip caching and the warning.

### npm

```yaml
- uses: lgtm-hq/lgtm-ci/.github/actions/setup-node@<sha> # vX.Y.Z
  with:
    package-manager: "npm"
    omit-dev: "true" # optional, default: false -> npm ci --omit=dev
    ignore-scripts: "true" # optional, default: false -> --ignore-scripts
    cache-mode: "read-write" # optional: read-write, restore-only or off
```

With `package-manager: npm` the action never installs Bun. It runs `npm ci`
in `working-directory` and fails when neither `package-lock.json` nor
`npm-shrinkwrap.json` exists; with `frozen-lockfile: "false"` it runs
`npm install`. `omit-dev` and `ignore-scripts` take only `true` or `false`;
there is no free-form argument input. Any other `package-manager` value,
including `auto`, an empty or non-boolean option, or an npm-only option or
`cache-mode` with Bun fails in the first step with exit code 2, before
Node.js is downloaded.

The npm cache holds npm's download cache in `$RUNNER_TEMP/lgtm-ci-npm-cache`,
never `node_modules`, and replaces the implicit cache of `actions/setup-node`.
The install is pinned to that directory with `--cache`, so neither a `cache=`
line in the project's `.npmrc` nor an inherited `NPM_CONFIG_CACHE` can change
what is saved. The action also sets `npm_config_cache` and `NPM_CONFIG_CACHE`
to that directory for later steps in the job, so a caller that sets
`install-dependencies: "false"` and runs `npm ci` itself uses the restored
cache. Its key is `npm-v1-<os>-<arch>-<node-version>-omit-dev-<bool>-ignore-scripts-<bool>-`
followed by the hash of `package-lock.json` and `npm-shrinkwrap.json` in
`working-directory`, so jobs that differ in an option never share an entry.
Without either lockfile the cache is skipped with a warning. Both modes
restore the exact key only, with no prefix fallback. `read-write` saves a
new entry only after a successful install on a push to the default branch,
when the restore missed; `restore-only` never saves; `"off"` and
`cache: "false"` skip it. See the
[package-manager contract](../contract/package-managers.md).

### pnpm

```yaml
- uses: lgtm-hq/lgtm-ci/.github/actions/setup-node@<sha> # vX.Y.Z
  with:
    package-manager: "pnpm"
    omit-dev: "true" # optional, default: false -> pnpm install --prod
    ignore-scripts: "true" # optional, default: false -> --ignore-scripts
    cache-mode: "read-write" # optional: read-write, restore-only or off
```

With `package-manager: pnpm` the action never installs Bun. pnpm comes from
the SHA-pinned `pnpm/action-setup`, at the version that `packageManager`
names in `working-directory`'s `package.json` (for example
`"packageManager": "pnpm@10.12.1"`). The whole value must be `pnpm@` and an
exact SemVer version (no leading `v`, no leading zeros, an optional
pre-release such as `-rc.1`), optionally followed by `+sha256.` and 64 or
`+sha512.` and 128 lowercase hex digits, the integrity suffix Corepack
checks; nothing else may follow, not even whitespace or a newline. A missing
value, a range, a tag, a flag or a truncated hash fails the first step with
exit code 2. A `devEngines.packageManager` that names another
manager or another version fails the same way, because `pnpm/action-setup`
would install that one instead. After setup, the action runs `pnpm --version`
in `working-directory` and fails with exit code 2 unless it prints the
declared version. That check and the global-virtual-store probe below run
with `npm_config_ignore_pnpmfile=true`, so a project `.pnpmfile.cjs` does
not run before the install; the install loads it as usual. The install runs
`pnpm install --frozen-lockfile` and fails without `pnpm-lock.yaml` or when
the lockfile no longer matches
`package.json`; with `frozen-lockfile: "false"` it runs `pnpm install`.

The cache holds the pnpm store in `$RUNNER_TEMP/lgtm-ci-pnpm-store`, never
`node_modules`. The install is pinned to it with `--store-dir`, which
outranks a `store-dir` in the project's configuration, and later steps get
`npm_config_store_dir` and `pnpm_config_store_dir`. Its key is
`pnpm-v1-<pnpm-version>_<os>-<arch>-<node-version>-omit-dev-<bool>-ignore-scripts-<bool>-`
followed by the hash of `pnpm-lock.yaml`. The pnpm version is the one the
action verified, ended by `_`, which no version contains, so a store written
by one pnpm version is never restored for another. `cache-mode` works as for
npm.

**Exact key, no prune.** For both managers the restore asks for the exact
key only, as `actions/setup-node` does for pnpm. A lockfile change (or a new
pnpm, Node version or option) therefore misses, installs cold and saves a
fresh entry on the next default-branch push; an entry never accumulates
packages from older lockfiles, so nothing runs `pnpm store prune`. The cost
is one cold install per lockfile change on each branch until the default
branch saves the new key; old entries age out under GitHub's cache
eviction.

For both managers, the rule is: **a restored npm cache or pnpm store holds
no symlinks and no FIFOs, sockets or devices.** npm's cache has none. pnpm's
store has one kind of symlink, its project registry (`v<digits>/projects/`),
which records the projects that used the store for `pnpm store prune`. The
action removes it after every install it runs, on every event and on an
exact hit too, so a second `setup-node` call in the same job, for the same
project or another, finds a store with no link. The key step also removes
one before its check, in case a caller ran its own install in between. Only
direct links inside a real `v<digits>/projects` directory under a real
`v<digits>` directory are removed, and none is followed; any other symlink
(`vendor/projects/x`, a linked `v11` or `projects`) stays and fails. Before
the restore, right after it, before the install and before the save, the job
fails with exit code 2 if the directory holds any symlink, whatever it
points to, or any special file. The cache directory must also be a real
directory directly inside `RUNNER_TEMP`, with no control character (a
newline, say) in its path or in `RUNNER_TEMP`; a `RUNNER_TEMP` that is
itself a symlink (`/var` on macOS) works.

pnpm's opt-in global virtual store (`enable-global-virtual-store`) keeps
links inside the store by design. The key step asks pnpm for the setting in
`working-directory` (`pnpm config get enable-global-virtual-store`); unless
the answer is `false`, `undefined` or empty, the step prints a warning naming
the setting and skips the pnpm cache for that call (pnpm 10 echoes `yes`,
`on` or `1` as written, and unexpected output counts as on): no restore, no
save, and the install uses pnpm's own store. The setting is never guessed
from links in the store. Not covered:
hardlinks, a swap after a check, and Windows runners, where the check does
not detect NTFS junctions.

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

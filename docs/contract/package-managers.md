# Package managers across Python and Node (#1982)

<!-- Begin guidance -->

Every consumer-facing Python or Node action and reusable workflow in lgtm-ci
follows one contract for choosing a package manager. `uv` (Python) and `bun`
(Node) stay the house defaults; mainstream alternatives are opt-in, one
named input at a time. The Node runner details are in
[Node package-manager contract](node.md); internal scripts that run Python
are in [Python on the runner](python.md).

## Selecting a manager

- **One input name.** A surface that installs for one ecosystem takes
  `package-manager`. A surface that installs for both keeps
  `package-manager` for Node and adds `python-package-manager` for Python.
  There are no aliases.
- **Values.** Python: `uv`, `pipenv`, `poetry`. Node: `bun`, `npm`, `pnpm`.
  `pip` and Yarn are not in the contract.
- **Defaults never move silently.** Each entry point keeps the default it
  shipped with: `uv` on every Python surface, `bun` on `setup-node` and
  `reusable-site-quality`, `npm` on the Node test, e2e and deploy reusables.
  The direct runners `run-vitest`, `run-playwright` and `run-lighthouse`
  require the input. Changing a default is a breaking change.
- **No `auto`.** The manager is never inferred from lockfiles (#181). A
  repository with two lockfiles, or a monorepo, would otherwise switch
  installer and cache without a diff. A frozen install needs the selected
  manager's own lockfile and fails without it, naming the files it accepts;
  other managers' lockfiles are ignored. The one exception is the legacy
  default Bun path of `setup-node`: without `bun.lock` or `bun.lockb` it
  still runs an unlocked `bun install`.
- **Fail fast.** An unknown value exits 2 before any download, cache restore,
  secret-bearing step or network access. Reusable workflow inputs cannot be
  enums, so the first step validates them. `reusable-test-python` does it in
  a shell-only `validate-inputs` job with `permissions: {}` and no action,
  checkout or secret. A step inside a job that uses harden-runner cannot come
  first: its pre hook downloads the agent with `github.token` before any
  step runs. `prepare` waits for `validate-inputs` and every other job waits
  for `prepare`. An explicit empty `package-manager` fails there too, since
  the input already defaults to `uv` when omitted.

## Install options

- **Named booleans only.** Options are `true`/`false` inputs with a default of
  `false`, such as `omit-dev` (`npm ci --omit=dev`, `pnpm install --prod`)
  and `ignore-scripts` (`--ignore-scripts`). There is no free-form argument input: raw arguments
  would let a caller pass a registry, a config file or a script. Any other
  value exits 2.
- **Arrays, not strings.** Scripts build install arguments in a Bash array
  and expand it quoted; never `eval` and never an unquoted string.
  `pm_install_flags` in `scripts/ci/lib/node/pm.sh` is the shared builder.
- **Only where they fit.** Production-install options exist on setup
  surfaces, not on test workflows, where `--omit=dev` would remove the test
  runner. A manager that does not support an option rejects it instead of
  ignoring it.
- **Extras.** Python `extras` (`install-extras` on `setup-python` and
  `run-pytest`) name the project's own optional dependency sets (PEP 508
  extras) and apply to `uv` and `poetry`: `uv sync --extra <name>` and
  `poetry sync --extras <name>`, one flag per name, built as a quoted array.
  They are not Poetry dependency groups, which `poetry sync` selects
  separately (#2003). `pipenv` rejects any non-empty value (exit 2):
  `pipenv sync` has no extras flag, because Pipenv records a dependency's
  extras in that dependency's entry in the `Pipfile` and locks them into
  `Pipfile.lock`, so put them there.
- **Extra names are checked before any download.** A name holds ASCII
  letters, digits, `.`, `_` and `-`, and starts and ends with a letter or
  digit, so it can never read as a flag; anything else exits 2. With
  `poetry` an empty element (`a,,b`, a trailing comma, only blanks) exits 2
  too, so a mistyped value never passes as no extras, and spaces around a
  name are dropped. `uv` keeps the split it always had (spaces removed,
  blank elements skipped). A name that fails this check, which `uv sync`
  refuses too, now fails before any download.

## Caching

- **Existing keys are frozen.** The `uv-v3-` keys and the Bun keys of
  `setup-node` stay byte-for-byte as they are; golden tests pin them.
- **Download caches only.** A new manager caches its download or wheel cache,
  never a virtual environment or `node_modules`:

  | Manager | Cached path                         | Key                                                                    |
  | ------- | ----------------------------------- | ---------------------------------------------------------------------- |
  | npm     | `$RUNNER_TEMP/lgtm-ci-npm-cache`    | `npm-v1-<os>-<arch>-<node>-<options>-<hash(package-lock, shrinkwrap)>` |
  | pnpm    | `$RUNNER_TEMP/lgtm-ci-pnpm-store`   | `pnpm-v1-<pnpm>_<os>-<arch>-<node>-<options>-<hash(pnpm-lock.yaml)>`   |
  | Pipenv  | `$RUNNER_TEMP/lgtm-ci-pipenv-cache` | `pipenv-v1-<platform>-<pipenv>-<python>-<hash(Pipfile.lock)>`          |
  | Poetry  | `$RUNNER_TEMP/lgtm-ci-poetry-cache` | `poetry-v1-<platform>-<poetry>-<python>-<hash(poetry.lock)>`           |

  With extras the Poetry key is
  `poetry-v1-<platform>-<poetry>-<python>_extras-<hash(extras)>-<hash(poetry.lock)>`,
  and its restore prefix ends after `<hash(extras)>-`. The hash is the
  sha256 of the names in normalised form (lower case, runs of `.`, `_` and
  `-` as one `-`), sorted, without duplicates, so one set of extras has one
  key whatever its order or spelling. Without extras the key and the prefix
  keep the bytes above, and since that prefix ends in `-` after the Python
  version it never matches an entry saved with extras.

- **The surface owns the cache path.** It is never read from project
  config: a `.npmrc` with `cache=node_modules` would otherwise make a save
  archive the installed tree. The install is pinned to the cached path
  with `--cache`, which outranks every `.npmrc` and an inherited
  `NPM_CONFIG_CACHE`. Both spellings of the variable go to `GITHUB_ENV`, so
  a later caller install uses the restored path too. pnpm gets
  `--store-dir` the same way, which outranks a project `store-dir`, and
  `npm_config_store_dir` (pnpm 10 and older) and `pnpm_config_store_dir`
  (newer) go to `GITHUB_ENV`. Pipenv gets
  `PIP_CACHE_DIR` and `PIPENV_CACHE_DIR` inside its cached path on every
  call, overriding any job value; both go to `GITHUB_ENV` when the cache
  is restored, as npm's do. Poetry gets `POETRY_CACHE_DIR` the same way.
  A symlink at the cached path or at one of its subdirectories (`pip/` and
  `pipenv/`, or `artifacts/` and `cache/`) fails the job before the restore,
  and again before an install. The npm cache and the pnpm store must be real
  directories directly inside `$RUNNER_TEMP`, with no control character in
  either path, and **hold no symlinks and no FIFOs, sockets or devices**.
  npm's cache has none; pnpm's only links are its project registry
  (`v<digits>/projects/<name>`), which the install step removes after every
  pnpm install it runs (every event, exact hits included) and the key step
  removes before its check. Only direct links in a real `projects` directory
  under a real `v<digits>` directory go, none is followed, and any other
  link stays and fails. The key step (before the restore extracts), the step
  right after the restore, the install and the step just before the save
  each check the whole tree and fail with exit 2 otherwise; no link is
  allowed because of where it points, and there is no job-wide "already
  checked" shortcut. The pnpm version in the key ends with `_`. Hardlinks
  and a swap after a check are not covered. Windows runners are out of
  scope for the npm and pnpm caches: the check does not detect NTFS
  junctions.
- **npm and pnpm restore the exact key only.** There is no restore-keys
  prefix, as with `actions/setup-node`'s pnpm cache, and setup never runs
  `pnpm store prune`: prune follows links and deletes files in a tree that
  had not been validated, and with exact keys an entry never collects
  packages from older lockfiles. A lockfile change costs one cold install per
  branch until a default-branch push saves the new key.
- **pnpm's global virtual store skips the cache.** With
  `enable-global-virtual-store` on, the store holds links by design. The key
  step reads the effective setting from `pnpm config get` in the working
  directory, after the pinned pnpm is installed, and unless the answer is
  `false`, `undefined` or empty (pnpm 10 echoes `yes`, `on` or `1` as
  written; any other output counts too) warns and sets no key: no restore,
  no save, and the install uses pnpm's own store. The setting is never
  inferred from links found in the store. This probe and the
  `pnpm --version` check run with `npm_config_ignore_pnpmfile=true`, so a
  project `.pnpmfile.cjs` does not run before the install; the install loads
  it as usual.
- **One manager per cache.** A job restores, saves and prunes only its own
  manager's cache: a Pipenv or Poetry job never runs the uv cache or its
  prune, so it cannot claim a uv key (both lockfiles present) or save one in
  `restore-only` or `off` mode.
- **Options are part of the key**, so two jobs that differ only in an install
  option never share an entry.
- **Split restore and save.** `cache-mode` takes `read-write` (default),
  `restore-only` or `off`. Only a successful push to the default branch saves
  (`scripts/ci/actions/default-branch-push.sh` compares case-sensitively);
  pull requests restore only. A manager's own implicit cache (for example
  `actions/setup-node`'s npm cache) is turned off so that `cache: false` and
  `cache-mode` are the only controls.
- **No lockfile, no cache.** An empty lockfile hash skips the cache with a
  warning instead of writing an entry that never invalidates.

## Python managers

These rules bind the Pipenv and Poetry adapters of `setup-python`,
`run-pytest`, `run-tests` and `reusable-test-python`. The other Python
surfaces accept only `uv` until their adapters ship (#1982).

- **Interpreter.** The pinned `uv python install` provisions the interpreter
  for every manager, so one tool and one cache identity serve all three and
  a Pipenv or Poetry project needs no uv setup of its own. Pipenv and Poetry
  are bound to that interpreter (`poetry env use`) and the environment's
  version is checked.
- **Provisioning.** Pipenv and Poetry install from hash-locked requirements
  (`--require-hashes --only-binary :all:`), recorded in
  [supplier pins](supplier-pins.md), into an isolated environment under
  `$RUNNER_TEMP`. There is no caller-chosen, unhashed version input.
- **Frozen installs.** Pipenv runs `pipenv verify` then `pipenv sync --dev`
  with `PIPENV_DONT_LOAD_ENV=1`, so a pull request's `.env` file cannot change
  the job's environment, and without the caller's `VIRTUALENV_*` variables.
  Poetry runs `poetry check --lock` then `poetry sync` (the main group and
  every non-optional group, plus the requested extras) with `--no-plugins`,
  and with `POETRY_*` variables that outrank a project's `poetry.toml`: the
  environment is always created, never in the project and never with system
  site-packages. A `poetry.toml` whose `[virtualenvs.options]` sets anything
  but `always-copy`, `no-pip` or `system-site-packages`, or one of those to
  anything but `true` or `false`, fails before Poetry runs, since Poetry
  hands those keys to virtualenv (`app-data` would put its cache in the
  checkout); virtualenv's app data stays in the job directory.
  Lockfiles are never rewritten.
- **Test plugins fail closed.** `pytest`, `pytest-json-report` and, with
  coverage, `pytest-cov` must be in the consumer's lockfile. A missing one
  fails naming the package; lgtm-ci never installs an unpinned package into
  a locked environment.

## Status

| Surface                                          | Today                                            |
| ------------------------------------------------ | ------------------------------------------------ |
| `setup-node`                                     | `bun` (default), `npm` (#1835), `pnpm`           |
| Node test, e2e and deploy reusables              | `npm` (default), `bun`, `pnpm`                   |
| `run-vitest`, `run-playwright`, `run-lighthouse` | `bun`, `npm`, `pnpm` (required)                  |
| `setup-python`, `run-pytest`, `run-tests`        | `uv` (default), `pipenv`, `poetry`               |
| `reusable-test-python`                           | `uv` (default), `pipenv`, `poetry`               |
| Other Python actions and reusables               | `uv` only; Pipenv and Poetry planned under #1982 |

The Node test reusables (`reusable-test-node`, `-custom`, `-run`) and both
install jobs of `reusable-site-quality` use the same npm and pnpm split cache
as `setup-node`, with the options at `false`. The test reusables honour their
`cache-mode`; `reusable-site-quality` has no `cache-mode` and always runs
`read-write`. Bun keeps its existing cache steps and keys there, and only Bun
keeps the implicit cache of `actions/setup-node`.

The Playwright e2e reusable launches the installed CLI through the selected
manager (`npx --no-install`, `bun x --no-install`, `pnpm exec`) for the
version probe, the browser install and the default `test-command`.

Egress needs no new preset: the `pypi` preset already allows PyPI and the
Node presets allow `registry.npmjs.org:443`. The `github-tooling` preset
allows neither, so a `reusable-site-quality` caller that installs packages
lists the registry hosts in `allowed-endpoints`.

<!-- End guidance -->

<!-- Generated by scripts/ci/docs/render_workflows.py. -->

## Workflow reference

- [`reusable-site-quality`](../reference/reusable-site-quality.md)
- [`reusable-test-node`](../reference/reusable-test-node.md)
- [`reusable-test-python`](../reference/reusable-test-python.md)

[Back to Reusable Workflow Contract](../workflow-contract.md)

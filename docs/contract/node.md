# Node package-manager contract (#1077)

<!-- Begin guidance -->

The Node family (`reusable-test-node`, `reusable-test-node-custom`,
`reusable-test-e2e`, `reusable-test-e2e-matrix`, `reusable-test-e2e-playwright`)
takes one `package-manager` input: `npm` (default), `bun`, or `pnpm`. The
value is **never inferred from lockfiles** (#181) and Yarn is not in the
contract. It drives three things in one job:

1. **Toolchain setup** — `actions/setup-node` always; `oven-sh/setup-bun` only
   for `bun`; `pnpm/action-setup` only for `pnpm` (reads the pnpm version from
   the project's `package.json` `packageManager` field). An npm consumer never
   gets Bun on the runner.
2. **Install** — `scripts/ci/actions/setup-package-manager.sh` with
   `FROZEN_LOCKFILE=true`: `bun install --frozen-lockfile`, `npm ci`, or
   `pnpm install --frozen-lockfile`, failing when the matching lockfile is
   absent. No manager touches another manager's lockfile.
3. **Execution** — the runner scripts `run-vitest.sh`, `run-playwright.sh`,
   and `run-lighthouse.sh` dispatch through `scripts/ci/lib/node/pm.sh`
   (`pm_run`, `pm_exec`, `pm_add_dev`, `pm_has`). `pm_exec` only runs
   binaries already in the project tree (`bun x --no-install <bin>`,
   `npx --no-install <bin>`, `pnpm exec <bin>`) and never installs a missing
   one (npx may still query the registry to resolve the name before it
   refuses, so under an egress block a missing binary can surface as a
   network error); an empty `PACKAGE_MANAGER` fails with
   `package-manager is required for execution actions`.

**Bun needs one more host.** With `package-manager: bun`, `setup-bun` downloads
Bun from `release-assets.githubusercontent.com:443` whenever the Actions cache
has no copy. The default network list contains that host. A caller that
replaces the list with its own `allowed-endpoints` must add it, or the job fails
with `ECONNREFUSED` on some runs and passes on others. With
`allowed-endpoints-mode: append` the default list stays, so nothing is missing.

**Test tooling is a consumer prerequisite.** The runners never install into
the project: `vitest` (plus `@vitest/coverage-v8` or
`@vitest/coverage-istanbul` when `coverage: true`), `@playwright/test`, and
`@lhci/cli` (unless `lhci` is already on `PATH`) must be devDependencies in
the committed lockfile, or the setup step fails naming the package to add.

The same inputs exist on the direct composites `run-vitest`, `run-playwright`,
and `run-lighthouse`, where `package-manager` is **required** and
`install-dependencies` (default `true`) runs the frozen install before the
tests. The generic `run-tests` composite forwards an optional
`package-manager` to its Vitest/Playwright branches.

The direct composites do **not** cache dependencies: the Bun/`node_modules`
cache that the former `setup-node` nesting restored is gone, deliberately —
one composite cannot key a cache correctly for three managers, and npm/pnpm
never had one there. Callers that want install caching should either call
`reusable-test-node.yml` / `reusable-test-node-custom.yml` (which keep their
Bun cache; the e2e reusables go through `run-playwright` and only cache
Playwright browsers) or add their own `actions/cache` step in front and pass
`install-dependencies: "false"`.

## Node test cache mode

`reusable-test-node.yml`, `reusable-test-node-custom.yml` and
`reusable-test-node-run.yml` accept three literal values for `cache-mode`.
The prepare job rejects any other value before tool setup. Every mode still
runs the frozen install, including on a cache hit.

- `read-write` (default) keeps the existing Bun restores and post-job saves,
  and for npm and pnpm restores the split dependency cache by its exact key
  (no prefix fallback, no `pnpm store prune`) and saves it only on a
  default-branch push that missed; a lockfile change means one cold install
  ([package-manager contract](package-managers.md)).
  Bun caches its executable separately from its install cache and
  `<working-directory>/node_modules`. The dependency key includes runner OS,
  matrix Node version and the hash of all `bun.lock` and `bun.lockb` files.
  On a miss it tries the OS and Node version prefix, then the OS prefix.
- `restore-only` requests only the exact Bun dependency, npm or pnpm keys.
  A miss proceeds to installation without a fallback or a save. Bun executable
  caching is disabled because its setup action would save on a miss.
- `"off"` skips all shared cache restores and saves by these workflows.
  Quote the value so YAML readers treat it as a string.

With `package-manager: npm` or `pnpm`, the implicit cache of
`actions/setup-node` is off and the split cache keys on the selected
manager's lockfile in `working-directory` (`package-lock.json` and
`npm-shrinkwrap.json`, or `pnpm-lock.yaml`); no lockfile means no cache.
With `bun`, `actions/setup-node` still detects npm from the workspace root's
`packageManager` or `devEngines.packageManager`, and `restore-only` uses that
same detection and the npm cache directory, runner OS, architecture and hash
of the first root lockfile in order (`package-lock.json`,
`npm-shrinkwrap.json`, `yarn.lock`). The workflows do not cache Yarn.

Uploading Pages coverage leaves the default unchanged. A shared cache can
contain files written by another run, possibly on another branch. An exact
key does not establish who wrote those files. For published HTML that must
be independent of shared caches, set `cache-mode: "off"` on the test call.
The setting does not control caller commands or clean persistent runner disks.

## Migration (#1077)

- `reusable-test-e2e.yml` and `reusable-test-e2e-matrix.yml` now honour
  `package-manager` (default `npm`). Before #1077 the e2e path always ran
  Bun regardless of the input, so a Bun project that never set it must now
  pass `package-manager: bun` or the frozen `npm ci` fails for want of a
  `package-lock.json`.
- The direct `run-vitest`, `run-playwright`, `run-lighthouse` composites
  require `package-manager`; `run-tests` needs it whenever the vitest or
  playwright runner is selected.
- Test tooling (`vitest`, a coverage provider, `@playwright/test`,
  `@lhci/cli`) must be a committed devDependency; nothing is installed.

## Tested runtime matrix

<!-- markdownlint-disable MD013 -- matrix table -->

| Runtime | Default                                                           | Tested                                           | Source of truth                                                                          |
| ------- | ----------------------------------------------------------------- | ------------------------------------------------ | ---------------------------------------------------------------------------------------- |
| Node    | `node-version: "22"` (active LTS)                                 | 22, 24                                           | `actions/setup-node`; override per call or via `node-versions` for a compat matrix       |
| Bun     | exact pin (`# renovate: datasource=npm depName=bun`), no `latest` | the pinned release                               | `bun-version` default in the e2e reusables and the three composites; grouped by Renovate |
| npm     | bundled with the Node release                                     | npm 10 (Node 22), npm 11 (Node 24)               | `actions/setup-node`                                                                     |
| pnpm    | `packageManager` field in the consumer's `package.json`           | pnpm 9 and 10 (via `pnpm/action-setup`/Corepack) | `pnpm/action-setup`                                                                      |

<!-- markdownlint-enable MD013 -->

The external fixture `TurboCoder13/lgtm-ci-consumer-fixture` runs
`node-npm.yml`, `node-bun.yml`, and `node-pnpm.yml` against one project that
carries all three lockfiles, and each ends with
`test -z "$(git status --porcelain)"` so a runner that writes another
manager's lockfile fails the fixture.

<!-- End guidance -->

<!-- Generated by scripts/ci/docs/render_workflows.py. -->

## Workflow reference

- [`reusable-test-e2e`](../reference/reusable-test-e2e.md)
- [`reusable-test-e2e-matrix`](../reference/reusable-test-e2e-matrix.md)
- [`reusable-test-e2e-playwright`](../reference/reusable-test-e2e-playwright.md)
- [`reusable-test-node`](../reference/reusable-test-node.md)
- [`reusable-test-node-custom`](../reference/reusable-test-node-custom.md)
- [`reusable-test-node-run`](../reference/reusable-test-node-run.md)

[Back to Reusable Workflow Contract](../workflow-contract.md)

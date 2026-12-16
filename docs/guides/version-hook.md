# Version update hook (`version-update-script`)

<!-- Begin guidance -->

`reusable-release-version-pr.yml` runs the caller's `version-update-script`
in its own job, `version-update-hook`, with `permissions: contents: read`, no secrets and no
token of any kind (#849). The jobs that mint the App installation token
(`prepare`, `version-pr`) execute lgtm-ci code only; a hook can never edit
tooling that later runs with the token. Callers without a hook skip both
extra jobs.

The hook job does not check out the lgtm-ci tooling, since that may need
`LGTM_CI_TOOLING_TOKEN` (#1451). `prepare` packs `scripts/ci` from its own
tooling checkout, after the tooling-ref divergence guard, into a tarball,
uploads it as `release-<workflow>-tooling-<key>` and passes its SHA-256 as
the `tooling-digest` job output. The hook job downloads the tarball outside
the workspace, checks it against that digest and extracts it into
`.lgtm-ci-tooling` before any step that reads or runs the caller's code.

The hook receives:

- `NEXT_VERSION` — the version being prepared.
- `RELEASE_METADATA_PATH` — a read-only JSON file written by lgtm-ci code in
  the `prepare` job, so a hook needing API data does not need a token:

```json
{
  "schema": 1,
  "repository": "owner/name",
  "next_version": "1.3.0",
  "tag_prefix": "v",
  "latest_release": {
    "tag": "v1.2.2",
    "version": "1.2.2",
    "published_at": "...",
    "url": "..."
  },
  "container": {
    "package": "name",
    "version": "1.2.2",
    "digest": "sha256:..."
  }
}
```

`latest_release` is `null` when the repository has no release. `container`
is the highest bare `major.minor.patch`-tagged version (no `v` prefix;
`sha-*`, `latest` and the like are ignored) of the GitHub Packages container
named by `release-metadata-container-package`; it is `null` when that input
is empty, the package is unreadable, or no release tag exists. Setting the
input makes the `prepare` job request `Packages: read` on its token, so the
App must hold that permission or the token step fails. A hook that re-pins a
published image
reads this instead of calling the API.

The hook sees the prepared workspace (changelog and ecosystem/manifest
updates already applied) and its own edits — tracked changes and new files —
travel to the privileged job as a `git diff` artifact. That job rejects the
diff if it touches `.github/**` (workflows, composite actions, CODEOWNERS),
the tooling checkout, `.git/`, any path outside the repository (matched
case-insensitively), or adds a symlink or submodule pointer; it also refuses
a diff built for a different version than it resolved itself. It then
`git apply --check`s and applies the diff before PR creation. A hook that writes
into `.lgtm-ci-tooling/` or exits non-zero fails the run before any branch,
commit or PR exists.

The isolation assumes ephemeral runners (GitHub-hosted, or self-hosted with
a fresh machine per job): the hook job and the privileged job share nothing
but the artifact. On a persistent self-hosted runner, state the hook leaves
in `$HOME`, the tool cache or a lingering process would carry over, and the
guarantee does not hold. Artifacts are named per `tag-prefix` through a
filesystem-safe key (`release-version-pr-hook-changes-<key>`, where
`cli/v` becomes `cli_v-<digest>`), so two calls of one reusable in a single
run must use distinct prefixes, as the version PR title and concurrency
group already require.

## Toolchain, extra hosts and path list (#1753)

A hook that builds release artifacts with Bun or Node can have the hook job
install the toolchain and reach the npm registry, without widening any job
that holds a token. Every input below is optional; a caller that sets none
of them runs exactly the steps it ran before, with the same allow-lists, and
its hook diff is checked exactly as before (no path list, no cap).

| Input                    | What it does                                                                                            |
| ------------------------ | ------------------------------------------------------------------------------------------------------- |
| `hook-bun-version`       | Exact Bun version `X.Y.Z`, installed in the hook job before the script                                  |
| `hook-bun-version-file`  | Instead: a `package.json`, `.bun-version`, `.tool-versions` or `.bumrc` in the checkout                 |
| `hook-node-version`      | Exact Node.js version `X.Y.Z`, installed in the hook job before the script                              |
| `hook-allowed-endpoints` | Approved hosts added to the hook job's allow-list only                                                  |
| `hook-allowed-paths`     | Exact files the hook may change, one per line; required with `hook-allowed-endpoints`                   |
| `hook-max-diff-bytes`    | Largest hook patch `version-pr` applies, at most 16777216 (16 MiB); empty means 4194304 when caps apply |
| `hook-max-diff-files`    | Most paths a hook diff may touch, a rename counting twice, at most 500; empty means 50 when caps apply  |

**Toolchain.** `oven-sh/setup-bun` and `actions/setup-node`, at the SHAs
`reusable-test-node.yml` pins, run in the hook job only, after the trusted
changelog and updater steps and right before the hook. Bun runs with
`no-cache: true`, Node with `package-manager-cache: false`, and both with
`token: ""`: an exact version downloads from GitHub's release assets without
an `Authorization` header, so the job token is not handed to either action.
Node first looks in the runner's tool cache; a version not there is fetched
through the `actions/node-versions` manifest (unauthenticated GitHub API,
`raw.githubusercontent.com`) and its release asset. The default
`release-version-pr` preset has those hosts; `github-minimal` or a
replacement list may not. On any manifest error, a version missing from
the manifest or an unauthenticated call rate-limited on a shared runner
address alike, setup-node falls back to `nodejs.org`, which no list here
allows, so the step fails instead; re-run it after a rate-limit failure.
`hook-bun-version-file` must name a regular file inside the checkout,
reached without a symlink, that yields an exact Bun version `X.Y.Z`, read
the way setup-bun reads that file (`packageManager: "bun@1.3.5"` or
`engines.bun` in `package.json`, the `bun` line of `.tool-versions`, the
content of `.bun-version` or `.bumrc`). `scripts/ci/release/check-hook-version-file.sh`
checks this after the checkout and refuses no value, a range, an alias such
as `latest`, a `v` prefix or a build suffix. setup-bun then gets that version
as `bun-version` and never reads the file, so it cannot fall back to another
file or the latest release. The two Bun inputs are mutually exclusive. The
toolchain inputs work on any runner.

**Extra hosts.** `hook-allowed-endpoints` takes only exact entries of the
approved list kept with the egress presets (`egress_hook_approved_endpoints`
in `scripts/ci/lib/egress/presets.sh`), separated by spaces or newlines:

- `registry.npmjs.org:443`, for `bun install` / `npm ci` of the lockfile;
- `release-assets.githubusercontent.com:443`, the Bun and Node downloads
  (already in the default `release-version-pr` preset; needed with
  `github-minimal` or a replacement list).

Wildcards, IP literals, other ports, schemes, paths, userinfo, spellings
that are not canonical (uppercase, trailing dot), duplicates, control
characters, more entries than the list holds, input over 512 bytes and input
that is only whitespace are refused. **Adding a host to the approved list is an owner decision**: open
an issue with the measured need (the host a block-mode run of the hook
reported) and what else the host accepts. The hosts are added to the hook
job's allow-list (its base list, from `egress-preset`, `allowed-endpoints`
and `allowed-endpoints-mode` exactly as for every job, followed by the hook
hosts) and to no other job, in both modes and for every preset; they never
select or revive a preset. The input is refused when no
`version-update-script` is set, without `hook-allowed-paths`, and on a
runner where block mode is not enforced: anything but a GitHub-hosted Linux
runner (self-hosted, macOS and Windows runners only warn about harden-runner
today, so the hosts there would not bound anything). A caller that opted out
with `LGTM_CI_EGRESS_POLICY=audit` (#1790, owner decision of 2026-12-11)
enforces no host list on any runner: the runner is not refused, a warning
says the host list is not enforced, and the path restriction and the diff
caps still apply.

**Where the checks run.** A generated inline step validates every input in
`prepare`, after the harden-runner checks and before the App token is minted
or any caller-dependent step runs, and again in the hook job before its
checkout, on the hook's own runner. Both run only when an input differs
from its default. Without a hook neither job runs, so `version-pr` refuses
any hook input before its token. The `egress-policy: audit` input stays
rejected. The
path list and caps are checked twice: in the hook job right after the hook,
as an early, readable failure, and in `version-pr`, which is the authority
(the hook can change anything in its own job).

**Path list and caps.** The hook's diff is its own delta on top of the
workspace the trusted changelog and updater steps prepared, and `version-pr`
re-runs those steps before applying it. So `hook-allowed-paths` lists only
what the hook itself writes: a file only `changelog`, `ecosystems` or
`manifests` change needs no entry, while a file the hook edits after them
(for example `package.json`, or `CHANGELOG.md` with `changelog: false`)
does. Entries are exact repository-relative file paths (letters, digits,
`. _ - + @ = , ~` and `/`; no `.` or `..` segment, no leading or trailing
slash, nothing under `.github`, `.git` or `.lgtm-ci-tooling`, no
`.gitattributes` or `.gitmodules`, no duplicates, at most 500, at least
one: a list of only blank lines is refused, never read as "no list").
Directory prefixes and globs are not supported: exact paths are simpler to
check and to review, and a regenerated bundle keeps its name. `version-pr`
refuses, before `git apply --check`, a diff that touches any other path
(both sides of a rename or copy, with git's quoted names decoded byte for
byte; a deleted file is a touched path; a path holding a control character
is never on the list), in addition to the scope rules above. The list is
optional without hook hosts and enforced whenever it is set.

The caps apply when `hook-allowed-endpoints`, `hook-allowed-paths` or a cap
input is set; a cap left empty then takes its default (4194304 bytes, 50
paths), which fits a hook that rewrites minified bundles and source maps
(about 1.5 MB in 18 files) with room to spare. With none of those set, a
hook diff is checked exactly as before #1753, without a cap. When the caps
apply, binary hunks (any line starting `GIT binary patch` or `Binary files`)
and copies (`copy from`) are refused before the patch is parsed: a binary
literal is compressed, and a copy writes a whole file the patch does not
carry, so either lets a patch of a few hundred bytes or kilobytes write
gigabytes. What remains is text hunks, renames (with or without edits),
deletions and mode changes. Of these, only the `+` lines of text hunks add
bytes, and the patch carries every one of them, so the repository grows by
at most `hook-max-diff-bytes` when the diff is applied. A rename moves an
existing file without copying it, and a mode change or a deletion adds
nothing. What the cap does not bound is the size of files that already
exist: a one-line edit to a large listed file rewrites that whole file on
disk, and a rename moves a large file, but neither makes the repository
larger by more than the patch. Minified bundles and source maps are text
with long lines, so a hook that regenerates them is not affected; ship them
as new or edited files, not as copies. A malformed cap fails the step.

**Recommended install.** Install from the lockfile with lifecycle scripts
off, for example `bun install --frozen-lockfile --ignore-scripts` or
`npm ci --ignore-scripts`. This is documented, not enforced: the hook is the
caller's script.

**What this does not protect against.**

- Third-party code runs in the hook job: whatever the install fetches, and
  whatever the build imports, runs with the hook's access to the checkout,
  the release metadata and the network the job allows. The registry also
  accepts publishes made with an attacker's own token, so it is an outbound
  channel, as the GitHub hosts in every preset already are.
- The hook job's read-only workflow token (`contents: read`) is not in the
  hook's environment, but treat it as recoverable by hook code: on a hosted
  runner the hook can read runner memory or alter a later post step.
- `hook-allowed-paths` bounds **where** the hook writes, not **what** it
  writes: a listed file (a bundle, a lockfile) can carry anything. The
  version PR still needs the review your branch rules require; keep
  `auto-merge` off or require a human review when the hook installs
  packages.
- The caps bound how many bytes the hook adds (text `+` lines; binary
  hunks and copies are refused) and how many paths it touches, not what
  those bytes say.

A caller that builds with Bun and writes its own changelog would set, for
example:

```yaml
with:
  changelog: false
  version-update-script: scripts/release/update-version.sh
  hook-bun-version-file: package.json
  hook-node-version: 24.11.1
  hook-allowed-endpoints: registry.npmjs.org:443
  hook-allowed-paths: |
    VERSION
    package.json
    CHANGELOG.md
    dist/app.min.js
    dist/app.min.js.map
```

**App token scope.** Every `create-github-app-token` step in the release
reusables passes `repositories: ${{ github.event.repository.name }}`, so an
App installed org-wide still yields a token for the calling repository only.
No lgtm-ci reusable writes to a second repository; a future one that must
(for example a Homebrew tap dispatch) takes that repository as an explicit
input rather than widening this default.

<!-- End guidance -->

<!-- Generated by scripts/ci/docs/render_workflows.py. -->

## Workflow reference

- [`reusable-release-version-pr`](../reference/reusable-release-version-pr.md)
- [`reusable-test-node`](../reference/reusable-test-node.md)

[Back to Reusable Workflows](../reusable-workflows.md)

/**
 * Builders for the agent entry points: /llms.txt (a short router),
 * /llms/adopt.txt (a single-fetch adoption packet) and /catalog.json. Each is
 * a pure function of the content layer's data, so the endpoints and the tests
 * render the same text. Budgets: contract.mjs TOKEN_BUDGETS, checked after the
 * build by scripts/verify-agent-artifacts.mjs.
 */
import { EGRESS_PRESETS_PATH } from "./catalog-source.mjs";
import { REPO_URL, SITE_URL } from "./contract.mjs";

/** Absolute URL of a base-prefixed site path. */
export function absolute(path) {
  return new URL(path, SITE_URL).href;
}

/** The provenance lines every text artifact starts with. */
export function provenanceBlock(prov) {
  return [
    `schema_version: ${prov.schema_version}`,
    `version: ${prov.version}`,
    `commit_sha: ${prov.commit_sha}`,
    `channel: ${prov.channel}`,
  ].join("\n");
}

/** Rules that hold for every caller; shared by llms.txt and adopt.txt. */
export function rules(version) {
  return {
    always: [
      `Pin every \`uses: lgtm-hq/lgtm-ci/...@<ref>\` to the full 40-character commit SHA of a release, with the version as a comment: \`@<sha> # v${version}\`.`,
      "Reusable workflows and composite actions are pinned the same way; Renovate updates the SHA and the comment together.",
      "Egress is `block`: each job reaches only the exact hosts of its egress preset plus `allowed-endpoints`.",
      "A reusable workflow gets only the permissions its caller job grants; grant exactly the catalog permissions for that entry.",
      "Support tiers: `stable` keeps its interface and changes only through deprecation; `preview` may change; `internal` is not for callers.",
      "Breaking changes are listed per release in the migration notes, newest first.",
    ],
    never: [
      "Do not pin to a tag (`@vX.Y.Z`), the floating `@v0`, a branch such as `@main`, or a short SHA.",
      "Do not call `internal`-tier entries from another repository.",
      "Do not pass `tooling-ref`; it is deprecated and the tooling checkout follows the `uses:` pin.",
      "Do not set `egress-policy: audit` or add wildcard hosts; append exact hosts with `allowed-endpoints-mode: append`.",
      "Do not grant `write-all` or permissions the catalog does not list for the entry.",
      "Do not invent inputs, outputs or check names; read them from the reference docs or catalog.json.",
    ],
  };
}

/** Commands that resolve a release tag to the commit to pin. */
export function verifyCommands(version) {
  return [
    `git ls-remote ${REPO_URL} 'refs/tags/v${version}^{}'`,
    `gh api repos/lgtm-hq/lgtm-ci/git/ref/tags/v${version} --jq .object.sha | xargs -I{} gh api repos/lgtm-hq/lgtm-ci/git/tags/{} --jq .object.sha`,
  ];
}

const bullet = (lines) => lines.map((line) => `- ${line}`).join("\n");

/**
 * /llms.txt: what lgtm-ci is, the rules, how to verify a pin, and where each
 * kind of question is answered. Links are absolute and point at Markdown.
 */
export function buildLlmsTxt({ prov, docs, counts, presetCount }) {
  const md = (path) => docs.find((doc) => doc.path === path);
  const link = (doc, label = doc.title) => `- [${label}](${absolute(doc.markdownHref)})`;
  const pick = (paths) =>
    paths
      .map(md)
      .filter(Boolean)
      .map((doc) => link(doc));
  const migrations = docs
    .filter((doc) => doc.section === "migrations")
    .slice(0, 3)
    .map((doc) => link(doc));
  const r = rules(prov.version);
  return `# lgtm-ci

> Reusable GitHub Actions workflows (${counts.workflows}) and composite actions (${counts.actions}) for lgtm-hq repositories and adopters. Callers pin a release commit SHA; jobs run with egress blocked to ${presetCount} named host presets.

${provenanceBlock(prov)}

## Always true

${bullet(r.always)}

## Do not

${bullet(r.never)}

## Verify

Resolve the release tag to the commit SHA to pin (annotated tags peel with \`^{}\`):

\`\`\`bash
${verifyCommands(prov.version)[0]}
\`\`\`

## Adopt

- [Adoption packet](${absolute("llms/adopt.txt")}): everything needed to add a first pinned caller, in one fetch. Start here when changing a repository.
- [catalog.json](${absolute("catalog.json")}): every entry with tier, permissions, check names and accepted egress presets; schema at ${absolute("schemas/catalog.schema.json")}.

## Docs (Markdown)

${pick(["README.md", "getting-started.md", "onboarding.md", "governance.md", "workflow-contract.md", "reusable-workflows.md", "workflows/README.md", "actions/README.md", "libraries/README.md"]).join("\n")}

## Latest migrations

${migrations.join("\n")}

Every page has a Markdown twin: replace the trailing \`/\` of a docs URL with \`.md\`.
`;
}

const BASE_PRESET = "github-minimal";
const RESULTS_STORAGE = /^productionresultssa\d+\.blob\.core\.windows\.net:443$/;

/**
 * Preset host lists, shortened for the adoption packet's token budget: hosts
 * of the base preset are named once, and GitHub's numbered results storage
 * shards are counted rather than listed. catalog.json keeps the full lists.
 */
export function compactPresets(presets) {
  const base = presets.find((preset) => preset.name === BASE_PRESET)?.endpoints ?? [];
  return presets.map((preset) => {
    const extendsBase =
      preset.name !== BASE_PRESET &&
      base.length > 0 &&
      base.every((host) => preset.endpoints.includes(host));
    const own = extendsBase
      ? preset.endpoints.filter((host) => !base.includes(host))
      : preset.endpoints;
    const shards = own.filter((host) => RESULTS_STORAGE.test(host)).length;
    const hosts = own.filter((host) => !RESULTS_STORAGE.test(host));
    if (shards) hosts.push(`results-storage(${shards})`);
    return `- ${preset.name}: ${extendsBase ? `${BASE_PRESET} + ` : ""}${hosts.join(" ")}`.trimEnd();
  });
}

/** The reusable workflow both example callers use: the home page and adopt.txt. */
export const CALLER_EXAMPLE_ID = "reusable-test-python";

/**
 * The catalog entry of the example caller. Throws when it is missing or not
 * stable, so an example can never show an entry callers should not use.
 * @param {import('./catalog-source.mjs').CatalogEntry[]} entries
 */
export function callerEntry(entries) {
  const entry = entries.find((candidate) => candidate.id === CALLER_EXAMPLE_ID);
  if (!entry || entry.tier !== "stable" || entry.kind !== "reusable-workflow") {
    throw new Error(
      `${CALLER_EXAMPLE_ID} is not a stable reusable workflow in catalog/catalog.yml`,
    );
  }
  return entry;
}

/**
 * A complete caller workflow for one reusable workflow, its job granting
 * exactly the permissions catalog/catalog.yml lists for the entry.
 * @param {import('./catalog-source.mjs').CatalogEntry} entry
 * @param {string} version
 */
export function callerWorkflow(entry, version) {
  const permissions = Object.entries(entry.permissions)
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([scope, level]) => `      ${scope}: ${level}`);
  return [
    "name: CI",
    "",
    "on:",
    "  pull_request:",
    "  push:",
    "    branches: [main]",
    "",
    "permissions: {}",
    "",
    "jobs:",
    "  test:",
    ...(permissions.length ? ["    permissions:", ...permissions] : ["    permissions: {}"]),
    `    uses: lgtm-hq/lgtm-ci/.github/workflows/${entry.id}.yml@<sha> # v${version}`,
  ].join("\n");
}

/** One stable entry as a compact Markdown block for the adoption packet. */
function entryBlock(entry, version) {
  const uses =
    entry.kind === "reusable-workflow"
      ? `lgtm-hq/lgtm-ci/.github/workflows/${entry.id}.yml@<sha> # v${version}`
      : `lgtm-hq/lgtm-ci/.github/actions/${entry.id}@<sha> # v${version}`;
  const lines = [`### ${entry.id}`, "", `- uses: \`${uses}\``];
  if (entry.description) lines.push(`- does: ${entry.description}`);
  const perms = Object.entries(entry.permissions).map(([scope, level]) => `${scope}: ${level}`);
  lines.push(`- permissions: ${perms.length ? perms.join(", ") : "none"}`);
  if (entry.checkNames.length)
    lines.push(`- check names: ${entry.checkNames.map((n) => `\`${n}\``).join(", ")}`);
  if (entry.egressPresets.length) lines.push(`- egress presets: ${entry.egressPresets.join(", ")}`);
  if (entry.prerequisites.length) lines.push(`- prerequisites: ${entry.prerequisites.join("; ")}`);
  if (entry.limitations.length) lines.push(`- limitations: ${entry.limitations.join("; ")}`);
  return lines.join("\n");
}

/**
 * /llms/adopt.txt: a self-contained adoption packet. It restates the rules,
 * gives a complete caller with a pinned SHA placeholder, lists every stable
 * entry with what a caller must grant and expect, and every egress preset.
 */
export function buildAdoptTxt({ prov, entries, presets, docs }) {
  const r = rules(prov.version);
  const stable = entries.filter((entry) => entry.tier === "stable");
  const caller = callerEntry(entries);
  const onboarding = docs.find((doc) => doc.path === "onboarding.md");
  const contract = docs.find((doc) => doc.path === "workflow-contract.md");
  const presetLines = compactPresets(presets);
  return `# lgtm-ci adoption packet

${provenanceBlock(prov)}

This packet is complete for adding a first lgtm-ci caller to a repository: rules, a working caller, every stable entry point and every egress preset. Docs: ${SITE_URL}

## Always true

${bullet(r.always)}

## Do not

${bullet(r.never)}

## 1. Resolve the release commit

Pin the commit a release tag points to, never the tag. lgtm-ci tags are annotated, so peel them:

\`\`\`bash
${verifyCommands(prov.version).join("\n")}
\`\`\`

Both print the same 40-character SHA. If the first prints nothing (a lightweight tag), \`git ls-remote ${REPO_URL} refs/tags/v${prov.version}\` already names the commit.

## 2. Add a caller

A complete workflow (replace \`<sha>\` with the SHA from step 1; keep the comment):

\`\`\`yaml
${callerWorkflow(caller, prov.version)}
\`\`\`

Top-level \`permissions: {}\` denies everything; each job grants exactly the permissions its entry lists below. A required status check uses the caller job name as a prefix: \`test / <check name>\`.

## 3. Egress

Every job runs step-security/harden-runner with \`egress-policy: block\`. A reusable workflow accepts only its own presets (listed per entry). To reach one more host, pass it exactly:

\`\`\`yaml
    with:
      allowed-endpoints: registry.example.com:443
      allowed-endpoints-mode: append
\`\`\`

Opting a whole repository out of blocking is an owner decision: the repository or organisation variable \`LGTM_CI_EGRESS_POLICY=audit\`. Never wildcard a domain others can register.

## 4. Stable entry points (${stable.length})

Stable entries keep their inputs, outputs, permissions and check names; anything else in catalog.json may change. Inputs and outputs: the reference docs for each entry.

${stable.map((entry) => entryBlock(entry, prov.version)).join("\n\n")}

## 5. Egress presets (${presets.length})

Hosts are \`host:port\`. \`${BASE_PRESET} +\` means that preset's hosts plus the ones listed; \`results-storage(N)\` means GitHub's N results storage hosts \`productionresultssa<0..N-1>.blob.core.windows.net:443\`. catalog.json lists every host in full.

${presetLines.join("\n")}

## 6. Further reading (Markdown)

${[onboarding, contract]
  .filter(Boolean)
  .map((doc) => `- [${doc.title}](${absolute(doc.markdownHref)})`)
  .join("\n")}
- [Catalog JSON](${absolute("catalog.json")})
- [Router](${absolute("llms.txt")})
`;
}

/**
 * /catalog.json document; scripts/verify-agent-artifacts.mjs validates it
 * against src/schemas/catalog.schema.json.
 * @param {{
 *   prov: Record<string, unknown>,
 *   entries: import('./catalog-source.mjs').CatalogEntry[],
 *   presets: import('./catalog-source.mjs').EgressPreset[],
 *   deprecations: import('./catalog-source.mjs').Deprecation[],
 *   docs: { path: string, href: string, markdownHref: string }[],
 *   counts: { total: number, workflows: number, actions: number, byTier: Record<string, number> },
 * }} input
 */
export function buildCatalogJson({ prov, entries, presets, deprecations, docs, counts }) {
  const docFor = (id) => docs.find((doc) => doc.path.split("/").at(-1) === `${id}.md`);
  const accepted = new Map(presets.map((preset) => [preset.name, []]));
  for (const entry of entries) {
    for (const name of entry.egressPresets) accepted.get(name)?.push(entry.id);
  }
  const toJson = (entry) => {
    const doc = docFor(entry.id);
    const ref =
      entry.kind === "reusable-workflow"
        ? `.github/workflows/${entry.id}.yml`
        : `.github/actions/${entry.id}`;
    return {
      id: entry.id,
      kind: entry.kind,
      tier: entry.tier,
      title: entry.title,
      description: entry.description,
      uses: `lgtm-hq/lgtm-ci/${ref}@<sha>`,
      source: entry.source,
      source_url: `${REPO_URL}/blob/main/${entry.source}`,
      docs_url: doc ? absolute(doc.href) : null,
      docs_markdown_url: doc ? absolute(doc.markdownHref) : null,
      reason: entry.reason || null,
      replacement: entry.replacement || null,
      evidence: entry.evidence
        ? {
            fixture: entry.evidence.fixture,
            last_green: entry.evidence.lastGreen,
            run: entry.evidence.run,
          }
        : null,
      platforms: entry.platforms,
      enterprise_server_lacks: entry.serverGaps,
      permissions: entry.permissions,
      runners: entry.runners,
      package_managers: entry.packageManagers,
      prerequisites: entry.prerequisites,
      limitations: entry.limitations,
      check_names: entry.checkNames,
      egress_presets: entry.egressPresets,
    };
  };
  return {
    $schema: absolute("schemas/catalog.schema.json"),
    ...prov,
    source: { catalog: "catalog/catalog.yml", egress_presets: EGRESS_PRESETS_PATH },
    counts: {
      total: counts.total,
      workflows: counts.workflows,
      actions: counts.actions,
      by_tier: counts.byTier,
      egress_presets: presets.length,
    },
    workflows: entries.filter((entry) => entry.kind === "reusable-workflow").map(toJson),
    actions: entries.filter((entry) => entry.kind === "composite-action").map(toJson),
    egress_presets: presets.map((preset) => ({
      name: preset.name,
      endpoints: preset.endpoints,
      accepted_by: accepted.get(preset.name) ?? [],
    })),
    deprecations: deprecations.map((record) => ({
      id: record.id,
      kind: record.kind,
      name: record.name,
      entries: record.entries,
      since: record.since,
      issue: record.issue,
      replacement: record.replacement,
    })),
  };
}

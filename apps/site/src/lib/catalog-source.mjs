/**
 * Read the support catalog and the egress presets straight from the
 * repository: catalog/catalog.yml for the entries, each entry's workflow or
 * action file for its display name, description and accepted egress presets,
 * catalog/enterprise-server-gaps.yml for what a server lacks,
 * and scripts/ci/lib/egress/presets.sh (through bash, the only reader the
 * presets have) for the preset host lists. Nothing here is copied into the
 * site; the content loader and scripts/verify-agent-artifacts.mjs both call it.
 */
import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { parse } from "yaml";
import { CATALOG_FILE, REPO_ROOT } from "./contract.mjs";

export const TIERS = Object.freeze(["stable", "preview", "internal", "deprecated"]);
export const KINDS = Object.freeze(["reusable-workflow", "composite-action"]);

/** Keys of an entry's `platforms` line, with the name a reader knows. */
export const PLATFORMS = Object.freeze({
  "github.com": "github.com",
  "enterprise-cloud": "Enterprise Cloud",
  "enterprise-server": "Enterprise Server",
});

/** Repository path of the file that defines a catalog entry. */
export function entrySourcePath(id, kind) {
  return kind === "composite-action"
    ? `.github/actions/${id}/action.yml`
    : `.github/workflows/${id}.yml`;
}

/** Collapse YAML folded whitespace into one line. */
function oneLine(value) {
  return typeof value === "string" ? value.replace(/\s+/g, " ").trim() : "";
}

/** Name, description and accepted egress presets of one entry's source file. */
export function readEntrySource(id, kind, root = REPO_ROOT) {
  const path = entrySourcePath(id, kind);
  const text = readFileSync(join(root, path), "utf8");
  const doc = parse(text, { uniqueKeys: false }) ?? {};
  const accepts = [...text.matchAll(/^\s*#\s*lgtm-ci-egress-accepts:\s*(.+)$/gm)]
    .flatMap((match) => match[1].trim().split(/[\s,]+/))
    .filter(Boolean);
  return {
    source: path,
    title: oneLine(doc.name) || id,
    description: oneLine(doc.description),
    egressPresets: [...new Set(accepts)].sort(),
  };
}

/**
 * What an entry marked `no` needs that GitHub Enterprise Server lacks: the rows
 * of the gap list named by the message its generated first step prints there
 * (scripts/ci/catalog/server_stop.py), so page and message cannot differ.
 * @returns {ServerGap[]}
 */
export function readServerGaps(id, kind, root = REPO_ROOT) {
  const doc = parse(readFileSync(join(root, entrySourcePath(id, kind)), "utf8"));
  const owner = doc.runs ?? Object.values(doc.jobs)[0];
  const message = oneLine(owner.steps?.[0]?.env?.SERVER_LACKS);
  const list = parse(readFileSync(join(root, "catalog", "enterprise-server-gaps.yml"), "utf8"));
  const gaps = list.gaps
    .map((/** @type {any} */ gap) => ({
      name: String(gap.name).replaceAll("`", ""),
      since: gap.since === "none" ? null : String(gap.since),
      source: String(gap.source),
    }))
    .filter((/** @type {ServerGap} */ gap) => message.includes(gap.name));
  if (gaps.length === 0) throw new Error(`${id}: no Enterprise Server message to show`);
  return gaps;
}

/** The parsed catalog/catalog.yml document. */
export function readCatalogDocument(file = CATALOG_FILE) {
  const doc = parse(readFileSync(file, "utf8"));
  if (!doc || !Array.isArray(doc.entries)) throw new Error(`${file}: no entries list`);
  return doc;
}

/** @typedef {{ name: string, since: string | null, source: string }} ServerGap */

/**
 * @typedef {object} CatalogEntry
 * @property {string} id
 * @property {string} kind
 * @property {string} tier
 * @property {string} reason
 * @property {string} replacement
 * @property {{ fixture: string, lastGreen: string, run: string } | null} evidence
 * @property {Record<string, string>} platforms
 * @property {ServerGap[]} serverGaps
 * @property {Record<string, string>} permissions
 * @property {string[]} runners
 * @property {string[]} packageManagers
 * @property {string[]} prerequisites
 * @property {string[]} limitations
 * @property {string[]} checkNames
 * @property {string} source
 * @property {string} title
 * @property {string} description
 * @property {string[]} egressPresets
 */

/**
 * @typedef {object} Deprecation
 * @property {string} id
 * @property {string} kind
 * @property {string | null} name
 * @property {string[]} entries
 * @property {string} since
 * @property {number} issue
 * @property {string} replacement
 */

/** @typedef {{ name: string, endpoints: string[] }} EgressPreset */

/**
 * Every catalog entry, normalised, with its source metadata.
 * @returns {CatalogEntry[]}
 */
export function readCatalogEntries(root = REPO_ROOT, file = CATALOG_FILE) {
  const doc = readCatalogDocument(file);
  return doc.entries.map((/** @type {any} */ raw) => {
    if (!TIERS.includes(raw.tier)) throw new Error(`${raw.id}: unknown tier ${raw.tier}`);
    if (!KINDS.includes(raw.kind)) throw new Error(`${raw.id}: unknown kind ${raw.kind}`);
    const source = readEntrySource(raw.id, raw.kind, root);
    return {
      id: raw.id,
      kind: raw.kind,
      tier: raw.tier,
      reason: oneLine(raw.reason),
      replacement: oneLine(raw.replacement),
      evidence: raw.evidence
        ? {
            fixture: String(raw.evidence.fixture),
            lastGreen: String(raw.evidence["last-green"]),
            run: String(raw.evidence.run),
          }
        : null,
      platforms: Object.fromEntries(
        Object.keys(PLATFORMS).map((key) => [key, String(raw.platforms[key])]),
      ),
      serverGaps:
        raw.platforms["enterprise-server"] === "no" ? readServerGaps(raw.id, raw.kind, root) : [],
      permissions: Object.fromEntries(
        Object.entries(raw.permissions ?? {}).map(([scope, level]) => [scope, String(level)]),
      ),
      runners: (raw.runners ?? []).map(String),
      packageManagers: (raw["package-managers"] ?? []).map(String),
      prerequisites: (raw.prerequisites ?? []).map(oneLine),
      limitations: (raw.limitations ?? []).map(oneLine),
      checkNames: (raw["check-names"] ?? []).map(String),
      ...source,
    };
  });
}

/**
 * Deprecation records of the catalog, as written.
 * @returns {Deprecation[]}
 */
export function readDeprecations(file = CATALOG_FILE) {
  return (readCatalogDocument(file).deprecations ?? []).map((/** @type {any} */ record) => ({
    id: String(record.id),
    kind: String(record.kind),
    name: record.name ? String(record.name) : null,
    entries: (record.entries ?? []).map(String),
    since: String(record.since),
    issue: Number(record.issue),
    replacement: oneLine(record.replacement),
  }));
}

/**
 * Every named egress preset and its hosts, read by sourcing presets.sh in
 * bash and calling its own functions, so the list cannot drift from it.
 * @returns {EgressPreset[]}
 */
export function readEgressPresets(root = REPO_ROOT) {
  const library = join(root, "scripts", "ci", "lib", "egress", "presets.sh");
  // Every step is checked: a library that does not load, an empty preset
  // list, or a preset whose lookup fails or lists no host exits nonzero, so
  // execFileSync throws instead of returning a short or empty list.
  const script = [
    "set -euo pipefail",
    'source "$1" || { echo "cannot load $1" >&2; exit 1; }',
    'names="$(egress_preset_names)" || { echo "egress_preset_names failed" >&2; exit 1; }',
    '[[ -n "$names" ]] || { echo "egress_preset_names listed no preset" >&2; exit 1; }',
    "while IFS= read -r name; do",
    '  hosts="$(egress_preset_endpoints "$name")" || { echo "preset $name: lookup failed" >&2; exit 1; }',
    '  [[ -n "$hosts" ]] || { echo "preset $name: no hosts" >&2; exit 1; }',
    '  printf "%s\\t%s\\n" "$name" "${hosts//$\'\\n\'/ }"',
    'done <<<"$names"',
  ].join("\n");
  let output;
  try {
    output = execFileSync("bash", ["-c", script, "presets", library], {
      encoding: "utf8",
      env: { PATH: process.env.PATH ?? "/usr/bin:/bin" },
      stdio: ["ignore", "pipe", "pipe"],
    });
  } catch (error) {
    const detail = /** @type {{ stderr?: string }} */ (error).stderr?.trim() ?? String(error);
    throw new Error(`cannot read egress presets from ${library}: ${detail}`);
  }
  const presets = output
    .split("\n")
    .filter(Boolean)
    .map((line) => {
      const [name = "", hosts = ""] = line.split("\t");
      return { name, endpoints: [...new Set(hosts.trim().split(/\s+/).filter(Boolean))] };
    });
  const bad = presets.filter((preset) => !preset.name || preset.endpoints.length === 0);
  if (presets.length === 0 || bad.length > 0) {
    throw new Error(
      `incomplete egress presets from ${library}: ${bad.map((p) => p.name).join(", ")}`,
    );
  }
  return presets;
}

/**
 * Counts by kind and tier, for headings and the agent artifacts.
 * @param {{ tier: string, kind: string }[]} entries
 * @returns {{ total: number, workflows: number, actions: number, byTier: Record<string, number> }}
 */
export function catalogCounts(entries) {
  /** @type {Record<string, number>} */
  const byTier = Object.fromEntries(TIERS.map((tier) => [tier, 0]));
  let workflows = 0;
  let actions = 0;
  for (const entry of entries) {
    byTier[entry.tier] = (byTier[entry.tier] ?? 0) + 1;
    if (entry.kind === "reusable-workflow") workflows += 1;
    else actions += 1;
  }
  return { total: entries.length, workflows, actions, byTier };
}

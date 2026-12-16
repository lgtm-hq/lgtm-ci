#!/usr/bin/env node
/**
 * Post-build check of what the site publishes for agents and readers, run
 * against dist/ and the repository sources (not the site code that built it):
 *
 * - llms.txt and llms/adopt.txt stay within their token budgets and carry the
 *   provenance header, the rule lists and the verify command;
 * - every published doc has exactly one HTML page and one raw Markdown mirror,
 *   the mirror is the source file byte for byte, the page links its mirror as
 *   rel="alternate", and no excluded document is published;
 * - catalog.json validates against src/schemas/catalog.schema.json and its
 *   counts equal catalog/catalog.yml, the catalog page rows and the egress
 *   presets in scripts/ci/lib/egress/presets.sh.
 *
 * Usage: node scripts/verify-agent-artifacts.mjs [dist-dir]
 */
import { existsSync, readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative, resolve, sep } from "node:path";
import { fileURLToPath } from "node:url";
import Ajv2020 from "ajv/dist/2020.js";
import addFormats from "ajv-formats";
import { readCatalogDocument, readEgressPresets } from "../src/lib/catalog-source.mjs";
import {
  DOCS_DIR,
  SITE_BASE,
  SITE_URL,
  TOKEN_BUDGETS,
  docRouteSegment,
  estimateTokens,
  isExcludedDoc,
} from "../src/lib/contract.mjs";

/**
 * Every file under a directory, as paths relative to it with forward slashes.
 * @param {string} dir
 * @param {string} [root]
 * @returns {string[]}
 */
export function walk(dir, root = dir) {
  if (!existsSync(dir)) return [];
  return readdirSync(dir).flatMap((name) => {
    const full = join(dir, name);
    if (statSync(full).isDirectory()) return walk(full, root);
    return [relative(root, full).split(sep).join("/")];
  });
}

/** docs-relative paths of every Markdown file under docs/, published or not. */
export function sourceDocs(docsDir = DOCS_DIR) {
  return walk(docsDir).filter((path) => path.toLowerCase().endsWith(".md"));
}

const PROVENANCE =
  /^schema_version: (\d+)\nversion: (\d+\.\d+\.\d+)\ncommit_sha: ([0-9a-f]{40})\nchannel: (production|preview|local)$/m;

/** Check one text artifact; returns problems found. */
export function checkTextArtifact(name, text, budget) {
  const problems = [];
  const tokens = estimateTokens(text);
  if (tokens > budget) problems.push(`${name}: about ${tokens} tokens, over the ${budget} budget`);
  if (!PROVENANCE.test(text)) problems.push(`${name}: provenance header missing or malformed`);
  for (const heading of ["## Always true", "## Do not"]) {
    if (!text.includes(`\n${heading}\n`)) problems.push(`${name}: no "${heading}" section`);
  }
  if (
    !/git ls-remote https:\/\/github\.com\/lgtm-hq\/lgtm-ci 'refs\/tags\/v\d+\.\d+\.\d+\^\{\}'/.test(
      text,
    )
  ) {
    problems.push(`${name}: no verify command`);
  }
  if (!/full 40-character commit SHA/.test(text))
    problems.push(`${name}: does not require full SHA pins`);
  return problems;
}

/** Problems with HTML and Markdown parity of the doc routes. */
export function checkDocParity(dist, docsDir = DOCS_DIR) {
  const problems = [];
  const files = new Set(walk(dist));
  const published = sourceDocs(docsDir).filter((path) => !isExcludedDoc(path));
  const excluded = sourceDocs(docsDir).filter((path) => isExcludedDoc(path));
  const expectedSegments = new Set(published.map(docRouteSegment));

  for (const path of published) {
    const segment = docRouteSegment(path);
    const html = `${segment}/index.html`;
    const md = `${segment}.md`;
    if (!files.has(html)) problems.push(`docs/${path}: no HTML page ${html}`);
    if (!files.has(md)) {
      problems.push(`docs/${path}: no Markdown mirror ${md}`);
    } else if (!readFileSync(join(dist, md)).equals(readFileSync(join(docsDir, path)))) {
      problems.push(`${md}: differs from docs/${path}`);
    }
    if (files.has(html)) {
      const page = readFileSync(join(dist, html), "utf8");
      const alternate = `<link rel="alternate" type="text/markdown" href="${SITE_BASE}/${md}">`;
      if (!page.includes(alternate)) problems.push(`${html}: no rel="alternate" link to ${md}`);
      if (!page.includes(`data-copy-markdown="${SITE_BASE}/${md}"`)) {
        problems.push(`${html}: no Copy for AI control for ${md}`);
      }
    }
  }
  for (const file of files) {
    const html = /^(docs(?:\/.+)?)\/index\.html$/.exec(file);
    const md = /^(docs(?:\/.+)?)\.md$/.exec(file);
    const segment = html?.[1] ?? md?.[1];
    if (segment && !expectedSegments.has(segment))
      problems.push(`${file}: published without a source in docs/`);
  }
  for (const path of excluded) {
    const segment = docRouteSegment(path);
    if (files.has(`${segment}/index.html`) || files.has(`${segment}.md`)) {
      problems.push(`docs/${path}: excluded but published`);
    }
  }
  return problems;
}

/** Problems with catalog.json against its schema and the sources. */
export function checkCatalogJson(dist, schemaPath) {
  const problems = [];
  const jsonPath = join(dist, "catalog.json");
  if (!existsSync(jsonPath)) return ["catalog.json: missing"];
  const catalog = JSON.parse(readFileSync(jsonPath, "utf8"));
  const ajv = new Ajv2020({ allErrors: true, strict: true });
  addFormats(ajv);
  const validate = ajv.compile(JSON.parse(readFileSync(schemaPath, "utf8")));
  if (!validate(catalog)) {
    for (const error of validate.errors ?? []) {
      problems.push(`catalog.json${error.instancePath}: ${error.message}`);
    }
  }
  const source = readCatalogDocument().entries;
  const sourceWorkflows = source.filter((entry) => entry.kind === "reusable-workflow").length;
  const sourceActions = source.filter((entry) => entry.kind === "composite-action").length;
  const presets = readEgressPresets();
  const compare = (label, actual, expected) => {
    if (actual !== expected) problems.push(`${label}: ${actual}, expected ${expected}`);
  };
  compare("catalog.json workflows", catalog.workflows?.length, sourceWorkflows);
  compare("catalog.json actions", catalog.actions?.length, sourceActions);
  compare("catalog.json counts.total", catalog.counts?.total, source.length);
  compare("catalog.json counts.workflows", catalog.counts?.workflows, sourceWorkflows);
  compare("catalog.json counts.actions", catalog.counts?.actions, sourceActions);
  compare("catalog.json egress_presets", catalog.egress_presets?.length, presets.length);
  compare("catalog.json counts.egress_presets", catalog.counts?.egress_presets, presets.length);
  const ids = new Set(
    [...(catalog.workflows ?? []), ...(catalog.actions ?? [])].map((entry) => entry.id),
  );
  for (const entry of source) {
    if (!ids.has(entry.id)) problems.push(`catalog.json: no entry ${entry.id}`);
  }
  for (const tier of ["stable", "preview", "internal", "deprecated"]) {
    compare(
      `catalog.json counts.by_tier.${tier}`,
      catalog.counts?.by_tier?.[tier],
      source.filter((entry) => entry.tier === tier).length,
    );
  }
  const page = join(dist, "catalog", "index.html");
  if (existsSync(page)) {
    const rows = readFileSync(page, "utf8").match(/<tr id="[a-z0-9-]+" data-tier=/g) ?? [];
    compare("catalog page rows", rows.length, source.length);
  } else {
    problems.push("catalog/index.html: missing");
  }
  return problems;
}

/** Provenance fields must agree across the three artifacts. */
export function checkProvenanceAgreement(llms, adopt, catalog) {
  const fields = (text) => PROVENANCE.exec(text)?.slice(1, 5).join(" ");
  const json = `${catalog.schema_version} ${catalog.version} ${catalog.commit_sha} ${catalog.channel}`;
  const all = new Set([fields(llms), fields(adopt), json]);
  return all.size === 1
    ? []
    : [
        `provenance differs between llms.txt, llms/adopt.txt and catalog.json: ${[...all].join(" | ")}`,
      ];
}

/** Run every check; returns the list of problems. */
export function verify(dist, schemaPath) {
  const problems = [];
  const read = (name) =>
    existsSync(join(dist, name)) ? readFileSync(join(dist, name), "utf8") : null;
  const texts = {};
  for (const [name, budget] of Object.entries(TOKEN_BUDGETS)) {
    const text = read(name);
    if (text === null) {
      problems.push(`${name}: missing`);
      continue;
    }
    texts[name] = text;
    problems.push(...checkTextArtifact(name, text, budget));
  }
  const llms = texts["llms.txt"];
  if (llms && !llms.includes(`${SITE_URL}llms/adopt.txt`))
    problems.push("llms.txt: does not route to llms/adopt.txt");
  problems.push(...checkDocParity(dist));
  problems.push(...checkCatalogJson(dist, schemaPath));
  const catalogText = read("catalog.json");
  if (llms && texts["llms/adopt.txt"] && catalogText) {
    problems.push(
      ...checkProvenanceAgreement(llms, texts["llms/adopt.txt"], JSON.parse(catalogText)),
    );
  }
  return problems;
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const siteDir = fileURLToPath(new URL("..", import.meta.url));
  const dist = resolve(process.argv[2] ?? join(siteDir, "dist"));
  const problems = verify(dist, join(siteDir, "src", "schemas", "catalog.schema.json"));
  if (problems.length) {
    console.error(`Agent artifact check failed (${problems.length}):\n- ${problems.join("\n- ")}`);
    process.exit(1);
  }
  const sizes = Object.keys(TOKEN_BUDGETS)
    .map(
      (name) =>
        `${name} ~${estimateTokens(readFileSync(join(dist, name), "utf8"))}/${TOKEN_BUDGETS[name]} tokens`,
    )
    .join(", ");
  console.log(
    `Agent artifacts OK: ${sizes}; doc HTML/Markdown parity and catalog.json counts match.`,
  );
}

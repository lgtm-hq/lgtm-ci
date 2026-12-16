#!/usr/bin/env node
/**
 * Post-build check of what the site publishes for agents and readers, run
 * against dist/ and the repository sources (not the site code that built it):
 *
 * - llms.txt and llms/adopt.txt stay within their token budgets and carry the
 *   provenance header, the rule lists and the verify command;
 * - every published doc has exactly one HTML page and one raw Markdown mirror,
 *   the mirror is the source file with only link destinations changed, every
 *   link in it is absolute, the page links its mirror as rel="alternate", and
 *   no excluded document is published;
 * - the provenance stamps (version, commit_sha, channel) agree with each other
 *   and with the checkout: CHANGELOG.md and the repository's HEAD commit;
 * - every link in the HTML pages, the mirrors, llms.txt, llms/adopt.txt,
 *   catalog.json, the sitemap and robots.txt that stays on the site resolves
 *   from the document's public URL, stays under the /lgtm-ci/ base, names a
 *   built file (decoded), and its #fragment names an id on the target page;
 * - catalog.json validates against src/schemas/catalog.schema.json and its
 *   counts equal catalog/catalog.yml, the catalog page rows and the egress
 *   presets in scripts/ci/lib/egress/presets.sh.
 *
 * Usage: node scripts/verify-agent-artifacts.mjs [dist-dir]
 */
import { execFileSync } from "node:child_process";
import { existsSync, readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative, resolve, sep } from "node:path";
import { fileURLToPath } from "node:url";
import Ajv2020 from "ajv/dist/2020.js";
import addFormats from "ajv-formats";
import remarkGfm from "remark-gfm";
import remarkParse from "remark-parse";
import { unified } from "unified";
import { readCatalogDocument, readEgressPresets } from "../src/lib/catalog-source.mjs";
import { expectedChannel } from "../src/lib/provenance.mjs";
import {
  DOCS_DIR,
  REPO_ROOT,
  REPO_URL,
  SITE_BASE,
  SITE_ORIGIN,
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

const markdownParser = unified().use(remarkParse).use(remarkGfm);

/** Parse trees by text: each mirror is read by several checks, parsing dominates. */
const parseCache = new Map();

/** The mdast tree of a Markdown text, parsed once per distinct text. */
function parseMarkdown(text) {
  let tree = parseCache.get(text);
  if (!tree) {
    tree = markdownParser.parse(text);
    parseCache.set(text, tree);
  }
  return tree;
}

/** Destinations of every link, image and definition in Markdown (code excluded). */
export function markdownLinks(text) {
  /** @type {string[]} */
  const urls = [];
  const visit = (/** @type {any} */ node) => {
    if (["link", "image", "definition"].includes(node.type) && typeof node.url === "string") {
      urls.push(node.url);
    }
    for (const child of node.children ?? []) visit(child);
  };
  visit(parseMarkdown(text));
  return urls;
}

/**
 * The parsed Markdown with link, image and definition URLs and all source
 * positions dropped, as JSON. A mirror and its source have the same shape
 * exactly when they differ in nothing but destinations: code blocks, inline
 * code (link-shaped text included), escapes, titles, text and frontmatter
 * all stay in the comparison.
 */
export function markdownShape(text) {
  const strip = (/** @type {any} */ node) => {
    const { position, url, children, ...rest } = node;
    void position;
    void url;
    return children ? { ...rest, children: children.map(strip) } : rest;
  };
  return JSON.stringify(strip(parseMarkdown(text)));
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
    } else {
      const mirror = readFileSync(join(dist, md), "utf8");
      const source = readFileSync(join(docsDir, path), "utf8");
      if (!mirror.trim()) {
        problems.push(`${md}: empty`);
      } else if (markdownShape(mirror) !== markdownShape(source)) {
        problems.push(`${md}: differs from docs/${path} beyond link destinations`);
      }
      for (const url of markdownLinks(mirror)) {
        if (!/^(https?:|mailto:|#)/.test(url)) problems.push(`${md}: relative link ${url}`);
      }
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

/**
 * What the stamps must say for this checkout: the newest released version in
 * CHANGELOG.md and the repository's HEAD commit, read here rather than through
 * the site's provenance module, and the channel this build must stamp
 * (SITE_EXPECTED_CHANNEL when the workflow names one).
 * @returns {{ version: string, commitSha: string, channel: string }}
 */
export function checkoutFacts(root = REPO_ROOT, env = process.env) {
  const changelog = readFileSync(join(root, "CHANGELOG.md"), "utf8");
  const version = /^## \[(\d+\.\d+\.\d+)\]/m.exec(changelog)?.[1] ?? "";
  const commitSha = execFileSync("git", ["rev-parse", "HEAD"], {
    cwd: root,
    encoding: "utf8",
  }).trim();
  return { version, commitSha, channel: expectedChannel(env) };
}

/** Stamped version, commit and channel must be the checkout's. */
export function checkProvenanceFacts(name, stamp, facts) {
  const problems = [];
  if (facts.channel && stamp.channel !== facts.channel) {
    problems.push(`${name}: channel ${stamp.channel}, but this build must stamp ${facts.channel}`);
  }
  if (stamp.version !== facts.version) {
    problems.push(`${name}: version ${stamp.version}, but CHANGELOG.md releases ${facts.version}`);
  }
  if (stamp.commit_sha !== facts.commitSha) {
    problems.push(
      `${name}: commit_sha ${stamp.commit_sha}, but the checkout is ${facts.commitSha}`,
    );
  }
  return problems;
}

/** Provenance fields of a text artifact, or null. */
function textProvenance(text) {
  const match = PROVENANCE.exec(text);
  return match
    ? {
        schema_version: Number(match[1]),
        version: match[2],
        commit_sha: match[3],
        channel: match[4],
      }
    : null;
}

/** Public URL of a built file: `docs/x/index.html` -> `https://.../lgtm-ci/docs/x/`. */
export function publicUrl(file) {
  const path = file === "index.html" ? "" : file.replace(/(^|\/)index\.html$/, "$1");
  return new URL(`${SITE_BASE}/${path}`, SITE_ORIGIN).href;
}

/** Decode the few entities an attribute value can carry. */
function decodeAttribute(value) {
  return value
    .replace(/&amp;/g, "&")
    .replace(/&quot;/g, '"')
    .replace(/&#39;/g, "'")
    .replace(/&lt;/g, "<")
    .replace(/&gt;/g, ">");
}

/** Every string value in a JSON document. */
function jsonStrings(value) {
  if (typeof value === "string") return [value];
  if (Array.isArray(value)) return value.flatMap(jsonStrings);
  if (value && typeof value === "object") return Object.values(value).flatMap(jsonStrings);
  return [];
}

/** Links of one built file, by its type. */
export function linksOf(file, text) {
  if (file.endsWith(".html")) {
    return [...text.matchAll(/\s(?:href|src)="([^"]*)"/g)].map((match) =>
      decodeAttribute(match[1] ?? ""),
    );
  }
  if (file.endsWith(".md") || (file.endsWith(".txt") && file !== "robots.txt")) {
    return markdownLinks(text);
  }
  if (file.endsWith(".json"))
    return jsonStrings(JSON.parse(text)).filter((value) => value.startsWith(SITE_ORIGIN));
  if (file.endsWith(".xml"))
    return [...text.matchAll(/<loc>([^<]+)<\/loc>/g)].map((match) => match[1] ?? "");
  if (file === "robots.txt")
    return [...text.matchAll(/^Sitemap:\s*(\S+)/gim)].map((match) => match[1] ?? "");
  return [];
}

/**
 * Every link of the built site that stays on it must resolve: under the
 * project base, to a built file, with a fragment that names an id on the
 * target page (a .md mirror's fragments name ids on its HTML page).
 */
export function checkLinks(dist) {
  const problems = [];
  const files = new Set(walk(dist));
  const idCache = new Map();
  const ids = (file) => {
    if (!idCache.has(file)) {
      const html = readFileSync(join(dist, file), "utf8");
      idCache.set(
        file,
        new Set(
          [...html.matchAll(/\sid="([^"]+)"/g)].map((match) => decodeAttribute(match[1] ?? "")),
        ),
      );
    }
    return idCache.get(file);
  };
  const targetFile = (rel) => {
    if (rel === "" || rel.endsWith("/"))
      return files.has(`${rel}index.html`) ? `${rel}index.html` : null;
    if (files.has(rel)) return rel;
    return files.has(`${rel}/index.html`) ? `${rel}/index.html` : null;
  };
  const documents = [...files].filter(
    (file) =>
      !file.startsWith("pagefind/") &&
      !file.startsWith("_astro/") &&
      (/\.(html|md|xml)$/.test(file) ||
        ["llms.txt", "llms/adopt.txt", "catalog.json", "robots.txt"].includes(file)),
  );
  for (const file of documents) {
    const base = publicUrl(file);
    let links;
    try {
      links = linksOf(file, readFileSync(join(dist, file), "utf8"));
    } catch (error) {
      problems.push(`${file}: cannot read links (${error})`);
      continue;
    }
    for (const href of links) {
      if (!href || /^(mailto:|data:|javascript:)/i.test(href)) continue;
      let url;
      try {
        url = new URL(href, base);
      } catch {
        problems.push(`${file}: malformed link ${href}`);
        continue;
      }
      if (url.origin !== SITE_ORIGIN) continue;
      if (url.pathname !== SITE_BASE && !url.pathname.startsWith(`${SITE_BASE}/`)) {
        problems.push(`${file}: ${href} leaves the ${SITE_BASE}/ base`);
        continue;
      }
      let rel;
      let fragment;
      try {
        rel = decodeURIComponent(url.pathname.slice(SITE_BASE.length + 1));
        fragment = url.hash ? decodeURIComponent(url.hash.slice(1)) : "";
      } catch {
        problems.push(`${file}: ${href} does not decode`);
        continue;
      }
      const target = targetFile(rel);
      if (!target) {
        problems.push(`${file}: ${href} -> no built file ${rel || "index.html"}`);
        continue;
      }
      if (!fragment || fragment.startsWith(":~:")) continue;
      const page = target.endsWith(".md") ? `${target.slice(0, -3)}/index.html` : target;
      if (!page.endsWith(".html") || !files.has(page)) continue;
      if (!ids(page).has(fragment)) problems.push(`${file}: ${href} -> no #${fragment} on ${page}`);
    }
  }
  return problems;
}

const REPOSITORY_LINK = new RegExp(
  `^${REPO_URL.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}/(blob|tree|raw)/main/([^?#]+)`,
);

/**
 * Every link to this repository's main branch (blob, tree or raw) in the
 * built pages, mirrors and agent artifacts must name a file (blob, raw) or
 * directory (tree) that exists in the checkout. The site rewrites links to
 * repository files that are not published docs into such URLs, and a
 * missing source file would otherwise become a GitHub 404 that the
 * offline link check cannot see.
 */
export function checkRepositoryLinks(dist, root = REPO_ROOT) {
  const problems = [];
  const documents = walk(dist).filter(
    (file) =>
      !file.startsWith("pagefind/") &&
      !file.startsWith("_astro/") &&
      (/\.(html|md)$/.test(file) || ["llms.txt", "llms/adopt.txt", "catalog.json"].includes(file)),
  );
  for (const file of documents) {
    const text = readFileSync(join(dist, file), "utf8");
    const links = file.endsWith(".json")
      ? jsonStrings(JSON.parse(text))
      : file.endsWith(".html")
        ? linksOf(file, text)
        : markdownLinks(text);
    for (const href of new Set(links)) {
      const match = REPOSITORY_LINK.exec(href);
      if (!match) continue;
      const [, view, encoded = ""] = match;
      let path;
      try {
        path = decodeURIComponent(encoded).replace(/\/$/, "");
      } catch {
        problems.push(`${file}: ${href} does not decode`);
        continue;
      }
      const full = join(root, path);
      const kind = existsSync(full) ? (statSync(full).isDirectory() ? "tree" : "blob") : null;
      const wanted = view === "tree" ? "tree" : "blob";
      if (kind !== wanted) {
        problems.push(
          `${file}: ${href} -> ${path} is ${kind ? `a ${kind === "tree" ? "directory" : "file"}` : "missing"} in the checkout`,
        );
      }
    }
  }
  return problems;
}

/** Run every check; returns the list of problems. */
export function verify(dist, schemaPath, facts = checkoutFacts()) {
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
    const stamp = textProvenance(text);
    if (stamp) problems.push(...checkProvenanceFacts(name, stamp, facts));
  }
  const llms = texts["llms.txt"];
  if (llms && !llms.includes(`${SITE_URL}llms/adopt.txt`))
    problems.push("llms.txt: does not route to llms/adopt.txt");
  problems.push(...checkDocParity(dist));
  problems.push(...checkCatalogJson(dist, schemaPath));
  const catalogText = read("catalog.json");
  if (catalogText) {
    try {
      problems.push(...checkProvenanceFacts("catalog.json", JSON.parse(catalogText), facts));
    } catch {
      problems.push("catalog.json: not valid JSON");
    }
  }
  problems.push(...checkLinks(dist));
  problems.push(...checkRepositoryLinks(dist));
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

/**
 * The site's routing and publishing contract, in plain JavaScript so the
 * Astro build, the unit tests and scripts/verify-agent-artifacts.mjs (which
 * runs on the built output with plain Node) share one definition.
 */
import { existsSync } from "node:fs";
import { dirname, join, resolve } from "node:path";

/** Public origin and project base of the GitHub Pages deployment. */
export const SITE_ORIGIN = "https://lgtm-hq.github.io";
export const SITE_BASE = "/lgtm-ci";
export const SITE_URL = `${SITE_ORIGIN}${SITE_BASE}/`;

/** Source repository, for links to files that are not documentation pages. */
export const REPO_SLUG = "lgtm-hq/lgtm-ci";
export const REPO_URL = `https://github.com/${REPO_SLUG}`;

/**
 * Repository root: the nearest directory at or above the working directory
 * that holds catalog/catalog.yml. Resolved from the working directory, not
 * import.meta.url, because Astro bundles this module before it runs.
 */
function findRepoRoot(start) {
  let dir = resolve(start);
  for (;;) {
    if (existsSync(join(dir, "catalog", "catalog.yml")) && existsSync(join(dir, "docs"))) {
      return dir;
    }
    const parent = dirname(dir);
    if (parent === dir) throw new Error(`no lgtm-ci checkout at or above ${start}`);
    dir = parent;
  }
}

/** Repository root and the trees the site reads at build time. */
export const REPO_ROOT = findRepoRoot(process.cwd());
export const DOCS_DIR = join(REPO_ROOT, "docs");
export const CATALOG_FILE = join(REPO_ROOT, "catalog", "catalog.yml");

/**
 * Documents under docs/ that are not published, as globs relative to docs/.
 * internal/ holds working notes (#1919 moves the remaining ones there);
 * until it does, the notes still at the top level are listed by name.
 * catalog.md is generated from catalog/catalog.yml, which the site renders
 * itself at /catalog/, so its links are sent there.
 */
export const EXCLUDED_DOC_GLOBS = Object.freeze([
  "internal/**",
  "catalog.md",
  "control-plane-runner-inventory.md",
  "duplication-scan-audit.md",
  "duplication-scan-*-1237.md",
]);

/** Token budgets of the agent entry points (estimateTokens below). */
export const TOKEN_BUDGETS = Object.freeze({ "llms.txt": 2000, "llms/adopt.txt": 15000 });

/**
 * Conservative token estimate: one token per 3.5 characters. Tokenizers for
 * English prose and code average about 4 characters per token, so a text
 * under budget here is under budget for them too.
 */
export function estimateTokens(text) {
  return Math.ceil(text.length / 3.5);
}

/** Turn one docs-relative glob into an anchored regular expression. */
function globToRegExp(glob) {
  let source = "";
  for (let i = 0; i < glob.length; i += 1) {
    const char = glob[i];
    if (char === "*" && glob[i + 1] === "*") {
      source += ".*";
      i += 1;
    } else if (char === "*") {
      source += "[^/]*";
    } else {
      source += char.replace(/[.+?^${}()|[\]\\]/g, "\\$&");
    }
  }
  return new RegExp(`^${source}$`);
}

const EXCLUDED = EXCLUDED_DOC_GLOBS.map(globToRegExp);

/** Whether a docs-relative Markdown path (e.g. `internal/x.md`) stays off the site. */
export function isExcludedDoc(docPath) {
  return EXCLUDED.some((pattern) => pattern.test(docPath));
}

/** Glob patterns for Astro's glob() loader: every published Markdown file. */
export const DOC_LOADER_PATTERNS = Object.freeze([
  "**/*.md",
  ...EXCLUDED_DOC_GLOBS.map((glob) => `!${glob}`),
]);

/**
 * Route segment of a docs-relative Markdown path, without base or slashes:
 * `README.md` -> `docs`, `workflows/README.md` -> `docs/workflows`,
 * `getting-started.md` -> `docs/getting-started`.
 */
export function docRouteSegment(docPath) {
  const withoutExt = docPath.replace(/\.md$/i, "");
  const parts = withoutExt.split("/");
  if (parts.at(-1)?.toLowerCase() === "readme") parts.pop();
  return ["docs", ...parts].join("/");
}

/** Site path (with base) of a doc page: `/lgtm-ci/docs/getting-started/`. */
export function docRoute(docPath) {
  return `${SITE_BASE}/${docRouteSegment(docPath)}/`;
}

/** Site path (with base) of a doc page's raw Markdown mirror: `/lgtm-ci/docs/getting-started.md`. */
export function markdownRoute(docPath) {
  return `${SITE_BASE}/${docRouteSegment(docPath)}.md`;
}

/** Prefix a root-relative site path with the project base. */
export function withBase(path) {
  const clean = path.startsWith("/") ? path : `/${path}`;
  return `${SITE_BASE}${clean}`;
}

/**
 * Static checks of the built site (dist/). Run after `bun run build`; the
 * suite is skipped when dist/ does not exist so unit tests run on their own.
 */
import { existsSync, readFileSync } from "node:fs";
import { join, posix } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import { SITE_BASE } from "../src/lib/contract.mjs";
import { verify, walk } from "../scripts/verify-agent-artifacts.mjs";

const siteDir = fileURLToPath(new URL("..", import.meta.url));
const dist = join(siteDir, "dist");
const built = existsSync(join(dist, "index.html"));
const pages = built ? walk(dist).filter((file) => file.endsWith(".html")) : [];
const read = (file: string) => readFileSync(join(dist, file), "utf8");

/** Every id attribute in an HTML document. */
const idsOf = (html: string) =>
  new Set([...html.matchAll(/\sid="([^"]+)"/g)].map((match) => match[1]));

/** dist-relative HTML file a site path resolves to, or null when nothing is there. */
function targetFile(path: string): string | null {
  if (!path.startsWith(`${SITE_BASE}/`)) return null;
  const rel = decodeURIComponent(path.slice(SITE_BASE.length + 1));
  for (const candidate of [rel, posix.join(rel, "index.html")]) {
    if (candidate && existsSync(join(dist, candidate)) && !candidate.endsWith("/")) {
      try {
        readFileSync(join(dist, candidate));
        return candidate;
      } catch {
        // a directory; try the next candidate
      }
    }
  }
  return null;
}

describe.skipIf(!built)("built site", () => {
  it("passes the agent artifact checks", () => {
    expect(verify(dist, join(siteDir, "src", "schemas", "catalog.schema.json"))).toEqual([]);
  });

  it("resolves every internal link and fragment", () => {
    const idCache = new Map<string, Set<string | undefined>>();
    const ids = (file: string) => {
      if (!idCache.has(file)) idCache.set(file, idsOf(read(file)));
      return idCache.get(file) ?? new Set();
    };
    const broken: string[] = [];
    for (const page of pages) {
      const html = read(page);
      for (const [, href = ""] of html.matchAll(/\s(?:href|src)="([^"]+)"/g)) {
        if (/^(https?:|mailto:|data:)/.test(href)) continue;
        const [path = "", fragment] = href.split("#");
        const file = path ? targetFile(path) : page;
        if (!file) {
          broken.push(`${page}: ${href} (no such page)`);
          continue;
        }
        if (fragment && file.endsWith(".html") && !ids(file).has(decodeURIComponent(fragment))) {
          broken.push(`${page}: ${href} (no #${fragment})`);
        }
      }
    }
    expect(broken).toEqual([]);
  });

  it("gives every page a language, title, description, one h1 and a main landmark", () => {
    const problems: string[] = [];
    for (const page of pages) {
      const html = read(page);
      if (!/<html lang="en"/.test(html)) problems.push(`${page}: no lang`);
      if (!/<title>[^<]+<\/title>/.test(html)) problems.push(`${page}: no title`);
      if (!/<meta name="description" content="[^"]+"/.test(html))
        problems.push(`${page}: no description`);
      if ((html.match(/<h1[\s>]/g) ?? []).length !== 1)
        problems.push(`${page}: not exactly one h1`);
      if (!/<main id="main"/.test(html)) problems.push(`${page}: no main#main`);
      if (!/<a class="skip-link" href="#main">/.test(html)) problems.push(`${page}: no skip link`);
    }
    expect(problems).toEqual([]);
  });

  it("keeps ids unique within each page", () => {
    const problems: string[] = [];
    for (const page of pages) {
      const all = [...read(page).matchAll(/\sid="([^"]+)"/g)].map((match) => match[1]);
      const dupes = all.filter((id, index) => all.indexOf(id) !== index);
      if (dupes.length) problems.push(`${page}: ${[...new Set(dupes)].join(", ")}`);
    }
    expect(problems).toEqual([]);
  });

  it("hides every decorative svg from assistive technology", () => {
    const problems: string[] = [];
    for (const page of pages) {
      for (const [svg] of read(page).matchAll(/<svg\b[^>]*>/g)) {
        if (!/aria-hidden="true"/.test(svg)) problems.push(`${page}: ${svg.slice(0, 80)}`);
      }
    }
    expect(problems).toEqual([]);
  });

  it("loads nothing from other hosts", () => {
    const problems: string[] = [];
    for (const file of walk(dist).filter((name) => /\.(html|css|js)$/.test(name))) {
      const text = read(file);
      const remote = text.match(
        /(?:<script[^>]+src|<link[^>]+href|@import\s+url\(|url\()\s*=?\s*["']?https?:\/\/(?!lgtm-hq\.github\.io)[^"')\s]+/g,
      );
      if (remote && !/<link rel="(canonical|alternate)"/.test(remote.join(""))) {
        problems.push(`${file}: ${remote.join(" ")}`);
      }
    }
    expect(problems).toEqual([]);
  });

  it("self-hosts Sora and JetBrains Mono", () => {
    const fonts = walk(dist).filter((file) => file.endsWith(".woff2"));
    expect(fonts.some((file) => /sora/i.test(file))).toBe(true);
    expect(fonts.some((file) => /jetbrains/i.test(file))).toBe(true);
  });

  it("publishes a sitemap of absolute URLs under the project base", () => {
    const sitemap = read("sitemap-0.xml");
    const urls = [...sitemap.matchAll(/<loc>([^<]+)<\/loc>/g)].map((match) => match[1] ?? "");
    expect(urls.length).toBeGreaterThan(40);
    expect(urls.every((url) => url.startsWith("https://lgtm-hq.github.io/lgtm-ci/"))).toBe(true);
    expect(urls.some((url) => url.endsWith("/search/"))).toBe(false);
    expect(read("robots.txt")).toContain("https://lgtm-hq.github.io/lgtm-ci/sitemap-index.xml");
  });

  it("builds the Pagefind index", () => {
    expect(existsSync(join(dist, "pagefind", "pagefind.js"))).toBe(true);
  });

  it("keeps search, heading links and page actions out of the search index", () => {
    const doc = read("docs/getting-started/index.html");
    expect(doc).toContain("data-pagefind-body");
    expect(doc).toMatch(/class="doc-actions" data-pagefind-ignore/);
    expect(doc).toMatch(/aria-live="polite"/);
  });
});

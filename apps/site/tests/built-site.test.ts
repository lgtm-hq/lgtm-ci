/**
 * Static checks of the built site (dist/). Run after `bun run build`; the
 * suite is skipped when dist/ does not exist so unit tests run on their own.
 */
import { cpSync, existsSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import { checkoutFacts, verify, walk } from "../scripts/verify-agent-artifacts.mjs";

const siteDir = fileURLToPath(new URL("..", import.meta.url));
const dist = join(siteDir, "dist");
const built = existsSync(join(dist, "index.html"));
const pages = built ? walk(dist).filter((file) => file.endsWith(".html")) : [];
const read = (file: string) => readFileSync(join(dist, file), "utf8");

// The verifier reads the whole build (200+ pages); each mutation case copies it first.
describe.skipIf(!built)("built site", { timeout: 60_000 }, () => {
  it("passes the agent artifact checks", () => {
    expect(verify(dist, join(siteDir, "src", "schemas", "catalog.schema.json"))).toEqual([]);
  });

  it("names every task-list checkbox (WCAG 4.1.2)", () => {
    const unnamed: string[] = [];
    let checkboxes = 0;
    for (const page of pages) {
      for (const [input] of read(page).matchAll(/<input[^>]*type="checkbox"[^>]*>/g)) {
        checkboxes += 1;
        if (!/aria-label="[^"]+"/.test(input)) unnamed.push(`${page}: ${input}`);
      }
    }
    expect(checkboxes).toBeGreaterThanOrEqual(12);
    expect(unnamed).toEqual([]);
  });

  describe("verifier catches broken copies of the build", () => {
    const schema = join(siteDir, "src", "schemas", "catalog.schema.json");
    const facts = checkoutFacts();
    const copy = () => {
      const dir = mkdtempSync(join(tmpdir(), "site-copy-"));
      cpSync(dist, dir, { recursive: true });
      return dir;
    };
    const edit = (dir: string, file: string, change: (text: string) => string) =>
      writeFileSync(join(dir, file), change(readFileSync(join(dir, file), "utf8")));

    it("the same wrong commit in all three artifacts", () => {
      const dir = copy();
      const wrong = "0".repeat(40);
      for (const file of ["llms.txt", "llms/adopt.txt", "catalog.json"]) {
        edit(dir, file, (text) => text.replaceAll(facts.commitSha, wrong));
      }
      const problems = verify(dir, schema, facts).join("\n");
      expect(problems).toMatch(/llms\.txt: commit_sha 0{40}, but the checkout is/);
      expect(problems).toMatch(/catalog\.json: commit_sha 0{40}/);
    });

    it("a router target that was not built", () => {
      const dir = copy();
      rmSync(join(dir, "docs", "onboarding.md"));
      expect(verify(dir, schema, facts).join("\n")).toMatch(
        /llms\.txt: https:\/\/lgtm-hq\.github\.io\/lgtm-ci\/docs\/onboarding\.md -> no built file/,
      );
    });

    it("a same-site anchor that names no id", () => {
      const dir = copy();
      edit(dir, "docs/getting-started/index.html", (text) =>
        text.replace(
          'href="/lgtm-ci/docs/governance/#pinning"',
          'href="/lgtm-ci/docs/governance/#no-such-section"',
        ),
      );
      expect(verify(dir, schema, facts).join("\n")).toMatch(
        /docs\/getting-started\/index\.html: \/lgtm-ci\/docs\/governance\/#no-such-section -> no #no-such-section/,
      );
    });

    it("a .md#fragment that names no heading on the HTML page", () => {
      const dir = copy();
      edit(
        dir,
        "llms/adopt.txt",
        (text) =>
          `${text}\n- [x](https://lgtm-hq.github.io/lgtm-ci/docs/onboarding.md#no-such-step)\n`,
      );
      edit(
        dir,
        "llms.txt",
        (text) =>
          `${text}\n- [ok](https://lgtm-hq.github.io/lgtm-ci/docs/onboarding.md#4-resolve-the-release-commit-sha)\n`,
      );
      const problems = verify(dir, schema, facts).join("\n");
      expect(problems).toMatch(
        /llms\/adopt\.txt: .*onboarding\.md#no-such-step -> no #no-such-step on docs\/onboarding\/index\.html/,
      );
      expect(problems).not.toMatch(/4-resolve-the-release-commit-sha/);
    });

    it("an absolute link outside the project base", () => {
      const dir = copy();
      edit(dir, "llms.txt", (text) => `${text}\n- [x](https://lgtm-hq.github.io/other/)\n`);
      expect(verify(dir, schema, facts).join("\n")).toMatch(
        /llms\.txt: https:\/\/lgtm-hq\.github\.io\/other\/ leaves the \/lgtm-ci\/ base/,
      );
    });

    it("a mirror that kept a relative link or changed text", () => {
      const dir = copy();
      edit(dir, "docs.md", (text) =>
        text.replace(
          "https://lgtm-hq.github.io/lgtm-ci/docs/getting-started.md",
          "getting-started.md",
        ),
      );
      edit(dir, "docs/onboarding.md", (text) =>
        text.replace("Consumer onboarding", "Consumer onboard"),
      );
      const problems = verify(dir, schema, facts).join("\n");
      expect(problems).toMatch(/docs\.md: relative link getting-started\.md/);
      expect(problems).toMatch(
        /docs\/onboarding\.md: differs from docs\/onboarding\.md beyond link destinations/,
      );
    });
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

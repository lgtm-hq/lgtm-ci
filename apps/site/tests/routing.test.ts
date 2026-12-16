import remarkGfm from "remark-gfm";
import remarkParse from "remark-parse";
import { unified } from "unified";
import { describe, expect, it } from "vitest";
import {
  DOC_LOADER_PATTERNS,
  REPO_URL,
  docRoute,
  docRouteSegment,
  estimateTokens,
  isExcludedDoc,
  markdownRoute,
} from "../src/lib/contract.mjs";
import { resolveDocHref, resolveMirrorHref } from "../src/lib/doc-links.mjs";
import { mirrorMarkdown } from "../src/lib/markdown-mirror.mjs";

const files: Record<string, "file" | "dir"> = {
  "docs/getting-started.md": "file",
  "docs/workflows": "dir",
  "docs/workflows/README.md": "file",
  "docs/workflows/testing.md": "file",
  "docs/internal": "dir",
  "docs/internal/notes.md": "file",
  "docs/duplication-scan-audit.md": "file",
  "docs/reference/reusable-test-python.md": "file",
  "docs/guides/sbom-signing.md": "file",
  "docs/migration/README.md": "file",
  ".github/workflows": "dir",
  ".github/workflows/ci.yml": "file",
  "README.md": "file",
};
const kindOf = (path: string) => files[path] ?? null;

describe("doc routes", () => {
  it("maps README files to their directory and others to their name", () => {
    expect(docRouteSegment("README.md")).toBe("docs");
    expect(docRouteSegment("workflows/README.md")).toBe("docs/workflows");
    expect(docRouteSegment("getting-started.md")).toBe("docs/getting-started");
    expect(docRoute("migration/v0.125.md")).toBe("/lgtm-ci/docs/migration/v0.125/");
    expect(markdownRoute("README.md")).toBe("/lgtm-ci/docs.md");
    expect(markdownRoute("workflows/README.md")).toBe("/lgtm-ci/docs/workflows.md");
  });

  it("routes the layout #1919 introduces", () => {
    expect(docRoute("reference/reusable-test-python.md")).toBe(
      "/lgtm-ci/docs/reference/reusable-test-python/",
    );
    expect(docRoute("contract/egress.md")).toBe("/lgtm-ci/docs/contract/egress/");
    expect(docRoute("guides/sbom-signing.md")).toBe("/lgtm-ci/docs/guides/sbom-signing/");
    expect(docRoute("migration/README.md")).toBe("/lgtm-ci/docs/migration/");
  });

  it("excludes internal notes and the generated catalog page", () => {
    for (const path of [
      "internal/notes.md",
      "internal/deep/more.md",
      "catalog.md",
      "control-plane-runner-inventory.md",
      "duplication-scan-audit.md",
      "duplication-scan-coverage-1237.md",
      "duplication-scan-tuning-1237.md",
    ]) {
      expect(isExcludedDoc(path), path).toBe(true);
    }
    for (const path of ["duplication-scan.md", "getting-started.md", "guides/internal-notes.md"]) {
      expect(isExcludedDoc(path), path).toBe(false);
    }
    expect(DOC_LOADER_PATTERNS).toContain("!internal/**");
  });

  it("estimates tokens conservatively", () => {
    expect(estimateTokens("")).toBe(0);
    expect(estimateTokens("x".repeat(35))).toBe(10);
  });
});

describe("doc link rewriting", () => {
  const from = "docs/workflows/README.md";

  it("keeps external links and same-page fragments", () => {
    expect(resolveDocHref("https://example.com/a", from, kindOf)).toBe("https://example.com/a");
    expect(resolveDocHref("#inputs", from, kindOf)).toBe("#inputs");
    expect(resolveDocHref("mailto:a@example.com", from, kindOf)).toBe("mailto:a@example.com");
  });

  it("sends published docs to their route, keeping the fragment", () => {
    expect(resolveDocHref("testing.md#matrix", from, kindOf)).toBe(
      "/lgtm-ci/docs/workflows/testing/#matrix",
    );
    expect(resolveDocHref("../getting-started.md", from, kindOf)).toBe(
      "/lgtm-ci/docs/getting-started/",
    );
    expect(resolveDocHref("./", from, kindOf)).toBe("/lgtm-ci/docs/workflows/");
    expect(resolveDocHref("../reference/reusable-test-python.md", from, kindOf)).toBe(
      "/lgtm-ci/docs/reference/reusable-test-python/",
    );
  });

  it("sends the generated catalog page to the site catalog", () => {
    expect(resolveDocHref("../catalog.md#deprecations", from, kindOf)).toBe(
      "/lgtm-ci/catalog/#deprecations",
    );
    expect(resolveDocHref("../../catalog/catalog.yml", from, kindOf)).toBe("/lgtm-ci/catalog/");
  });

  it("sends excluded notes and other repository files to GitHub", () => {
    expect(resolveDocHref("../internal/notes.md", from, kindOf)).toBe(
      `${REPO_URL}/blob/main/docs/internal/notes.md`,
    );
    expect(resolveDocHref("../duplication-scan-audit.md", from, kindOf)).toBe(
      `${REPO_URL}/blob/main/docs/duplication-scan-audit.md`,
    );
    expect(resolveDocHref("../../.github/workflows/ci.yml", from, kindOf)).toBe(
      `${REPO_URL}/blob/main/.github/workflows/ci.yml`,
    );
    expect(resolveDocHref("../../.github/workflows/", from, kindOf)).toBe(
      `${REPO_URL}/tree/main/.github/workflows`,
    );
    expect(resolveDocHref("../../README.md#quick-start", from, kindOf)).toBe(
      `${REPO_URL}/blob/main/README.md#quick-start`,
    );
  });

  it("leaves links that climb out of the repository alone", () => {
    expect(resolveDocHref("../../../outside.md", from, kindOf)).toBe("../../../outside.md");
  });
});

describe("Markdown mirror links", () => {
  const site = "https://lgtm-hq.github.io/lgtm-ci";

  it("resolves from the source path, not the mirror URL", () => {
    // docs/README.md is served at /docs.md, docs/workflows/README.md at /docs/workflows.md.
    expect(resolveMirrorHref("getting-started.md", "docs/README.md", kindOf)).toBe(
      `${site}/docs/getting-started.md`,
    );
    expect(resolveMirrorHref("testing.md#matrix", "docs/workflows/README.md", kindOf)).toBe(
      `${site}/docs/workflows/testing.md#matrix`,
    );
    expect(resolveMirrorHref("README.md", "docs/workflows/testing.md", kindOf)).toBe(
      `${site}/docs/workflows.md`,
    );
    expect(resolveMirrorHref("workflows/README.md", "docs/README.md", kindOf)).toBe(
      `${site}/docs/workflows.md`,
    );
  });

  it("sends unpublished and non-doc files to their canonical GitHub URL", () => {
    expect(resolveMirrorHref("internal/notes.md", "docs/README.md", kindOf)).toBe(
      `${REPO_URL}/blob/main/docs/internal/notes.md`,
    );
    expect(resolveMirrorHref("../.github/workflows/ci.yml", "docs/README.md", kindOf)).toBe(
      `${REPO_URL}/blob/main/.github/workflows/ci.yml`,
    );
    expect(resolveMirrorHref("catalog.md#tiers", "docs/README.md", kindOf)).toBe(
      `${site}/catalog/#tiers`,
    );
    expect(resolveMirrorHref("https://example.com/x", "docs/README.md", kindOf)).toBe(
      "https://example.com/x",
    );
    expect(resolveMirrorHref("#local", "docs/README.md", kindOf)).toBe("#local");
  });

  it("rewrites only link destinations, never code or text", () => {
    const source = [
      "# Title",
      "",
      "See [getting started](getting-started.md) and ![logo](workflows/README.md).",
      "Nested [`code` [x]](workflows/testing.md#matrix 'title').",
      "",
      "`[not a link](getting-started.md)`",
      "",
      "```md",
      "[example](getting-started.md)",
      "```",
      "",
      "Autolink <https://example.com/a> stays.",
      "",
      "[ref]: <workflows/README.md>",
      "",
    ].join("\n");
    const { text, edits } = mirrorMarkdown(source, "docs/README.md", kindOf);
    expect(edits.map((edit) => edit.from)).toEqual([
      "getting-started.md",
      "workflows/README.md",
      "workflows/testing.md#matrix",
      "workflows/README.md",
    ]);
    expect(text).toContain(`[getting started](${site}/docs/getting-started.md)`);
    expect(text).toContain(`![logo](${site}/docs/workflows.md)`);
    expect(text).toContain(`[\`code\` [x]](${site}/docs/workflows/testing.md#matrix 'title')`);
    expect(text).toContain("`[not a link](getting-started.md)`");
    expect(text).toContain("[example](getting-started.md)\n```");
    expect(text).toContain("<https://example.com/a>");
    expect(text).toContain(`[ref]: <${site}/docs/workflows.md>`);
  });
});

describe("Round 3 link regressions", () => {
  const site = "https://lgtm-hq.github.io/lgtm-ci";

  it("keeps queries on doc and catalog links, in HTML and in the mirror", () => {
    expect(resolveDocHref("catalog.md?kind=action", "docs/README.md", kindOf)).toBe(
      "/lgtm-ci/catalog/?kind=action",
    );
    expect(resolveDocHref("catalog.md?kind=action#tiers", "docs/README.md", kindOf)).toBe(
      "/lgtm-ci/catalog/?kind=action#tiers",
    );
    expect(resolveDocHref("getting-started.md?x=1#pin", "docs/README.md", kindOf)).toBe(
      "/lgtm-ci/docs/getting-started/?x=1#pin",
    );
    expect(resolveMirrorHref("catalog.md?kind=action", "docs/README.md", kindOf)).toBe(
      `${site}/catalog/?kind=action`,
    );
    expect(resolveMirrorHref("workflows/README.md?a=b#c", "docs/README.md", kindOf)).toBe(
      `${site}/docs/workflows.md?a=b#c`,
    );
  });

  it("rewrites an image whose description holds nested brackets", () => {
    const source =
      "# T\n\n![diagram [overview]](workflows/README.md) and ![a `]` b](getting-started.md)\n";
    const { text, edits } = mirrorMarkdown(source, "docs/README.md", kindOf);
    expect(edits.map((edit) => edit.from)).toEqual(["workflows/README.md", "getting-started.md"]);
    expect(text).toContain(`![diagram [overview]](${site}/docs/workflows.md)`);
    expect(text).toContain(`![a \`]\` b](${site}/docs/getting-started.md)`);
  });

  it("consumes a destination with nested parentheses whole", () => {
    const nested = (path: string) => (path === "docs/guide(a(b)c).md" ? "file" : null);
    const { text, edits } = mirrorMarkdown("[guide](guide(a(b)c).md)", "docs/README.md", nested);
    expect(edits.map((edit) => edit.from)).toEqual(["guide(a(b)c).md"]);
    expect(text).toBe(`[guide](${site}/docs/guide(a(b)c).md)`);
    // With a title and an escaped parenthesis, only the destination changes.
    const titled = mirrorMarkdown('[g](guide(a(b)c).md "Guide (x)")', "docs/README.md", nested);
    expect(titled.text).toBe(`[g](${site}/docs/guide(a(b)c).md "Guide (x)")`);
    // An escaped parenthesis belongs to the destination; the scan takes it whole.
    const escaped = mirrorMarkdown("[e](getting-started.md\\)) after", "docs/README.md", kindOf);
    expect(escaped.edits.map((edit) => edit.from)).toEqual(["getting-started.md)"]);
    expect(escaped.text.endsWith(") after")).toBe(true);
  });

  /** Destinations of the links, images and definitions remark reads from `text`. */
  const reparsed = (text: string): string[] => {
    const urls: string[] = [];
    const walk = (node: { url?: unknown; children?: unknown[] }) => {
      if (typeof node.url === "string") urls.push(node.url);
      for (const child of node.children ?? []) walk(child as typeof node);
    };
    walk(unified().use(remarkParse).use(remarkGfm).parse(text) as never);
    return urls;
  };

  it("resolves the parsed destination, escapes removed, and writes one that parses back", () => {
    const files =
      (...paths: string[]) =>
      (path: string) =>
        paths.includes(path) ? "file" : null;
    // guide\).md is the file guide).md; guide\(a\).md is guide(a).md.
    const close = mirrorMarkdown("[g](guide\\).md)", "docs/README.md", files("docs/guide).md"));
    expect(close.edits.map((edit) => edit.from)).toEqual(["guide).md"]);
    expect(reparsed(close.text)).toEqual([`${site}/docs/guide).md`]);
    expect(close.text).toBe(`[g](<${site}/docs/guide).md>)`);
    const pair = mirrorMarkdown(
      "[g](guide\\(a\\).md)",
      "docs/README.md",
      files("docs/guide(a).md"),
    );
    expect(reparsed(pair.text)).toEqual([`${site}/docs/guide(a).md`]);
    expect(pair.text).toBe(`[g](${site}/docs/guide(a).md)`);
    // A title and the rest of the line stay as written.
    const titled = mirrorMarkdown(
      '[g](guide\\).md "Guide (x)") tail',
      "docs/README.md",
      files("docs/guide).md"),
    );
    expect(titled.text).toBe(`[g](<${site}/docs/guide).md> "Guide (x)") tail`);
    expect(reparsed(titled.text)).toEqual([`${site}/docs/guide).md`]);
    // An unpublished target becomes a GitHub URL that still parses whole.
    const missing = mirrorMarkdown("[m](odd\\(.md)", "docs/README.md", () => null);
    expect(reparsed(missing.text)).toEqual([`${REPO_URL}/blob/main/docs/odd(.md`]);
    // Author angle brackets are kept.
    const angled = mirrorMarkdown("[a](<getting started.md>)", "docs/README.md", () => null);
    expect(reparsed(angled.text)).toEqual([`${REPO_URL}/blob/main/docs/getting%20started.md`]);
    expect(angled.text.startsWith("[a](<")).toBe(true);
    // Character references in queries survive a Markdown round trip in both bare and bracketed forms.
    const bareEntity = mirrorMarkdown(
      "[g](guide.md?q=&amp;copy;)",
      "docs/README.md",
      files("docs/guide.md"),
    );
    expect(reparsed(bareEntity.text)).toEqual([`${site}/docs/guide.md?q=&copy;`]);
    const bracketedEntity = mirrorMarkdown(
      "[g](<guide.md?q=&amp;copy;>)",
      "docs/README.md",
      files("docs/guide.md"),
    );
    expect(reparsed(bracketedEntity.text)).toEqual([`${site}/docs/guide.md?q=&copy;`]);
    const parenEntity = mirrorMarkdown(
      "[g](guide\\).md?q=&amp;copy;)",
      "docs/README.md",
      files("docs/guide).md"),
    );
    expect(reparsed(parenEntity.text)).toEqual([`${site}/docs/guide).md?q=&copy;`]);
  });

  it("rewrites destinations after CRLF or a lone CR in links, images and definitions", () => {
    for (const eol of ["\r\n", "\r"]) {
      const source = [
        `[link](${eol}  getting-started.md)`,
        `![image](${eol}workflows/README.md)`,
        `[ref]:${eol}  workflows/testing.md${eol}`,
      ].join(`${eol}${eol}`);
      const { text, edits } = mirrorMarkdown(source, "docs/README.md", kindOf);
      expect(
        edits.map((edit) => edit.from),
        JSON.stringify(eol),
      ).toEqual(["getting-started.md", "workflows/README.md", "workflows/testing.md"]);
      expect(reparsed(text)).toEqual([
        `${site}/docs/getting-started.md`,
        `${site}/docs/workflows.md`,
        `${site}/docs/workflows/testing.md`,
      ]);
      // Only the destinations changed: the line endings are still there.
      expect(text.split(eol).length).toBe(source.split(eol).length);
    }
  });

  it("gives a missing source file a blob URL the verifier can reject", () => {
    expect(resolveMirrorHref("missing-guide.md", "docs/README.md", kindOf)).toBe(
      `${REPO_URL}/blob/main/docs/missing-guide.md`,
    );
  });
});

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
import { resolveDocHref } from "../src/lib/doc-links.mjs";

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

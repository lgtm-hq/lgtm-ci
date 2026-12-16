import { describe, expect, it, vi } from "vitest";

vi.mock("astro:content", () => ({}));

const {
  descriptionOf,
  proseLines,
  migrationVersion,
  plainText,
  sectionOf,
  titleOf,
  docInfo,
  navGroups,
  sectionLinks,
  compareDocs,
} = await import("../src/lib/docs");

type Entry = Parameters<typeof docInfo>[0];
const entry = (id: string, body: string) =>
  ({ id, body, collection: "docs", data: {} }) as unknown as Entry;

describe("doc metadata", () => {
  it("takes the title from the first H1 outside code", () => {
    const body = "```bash\n# not a title\n```\n\n# Getting `started`\n\nIntro.";
    expect(titleOf(body, "x")).toBe("Getting started");
    expect(titleOf("no heading", "fallback")).toBe("fallback");
  });

  it("describes a page with its first paragraph", () => {
    const body =
      "# T\n\n<!-- note -->\n\n| a | b |\n\nFirst [line](x.md)\nsecond **bold**.\n\nNext.";
    expect(descriptionOf(body)).toBe("First line second bold.");
    expect(descriptionOf(`# T\n\n${"word ".repeat(80)}`).length).toBeLessThanOrEqual(158);
  });

  it("closes a fence only with the same character, at least as long", () => {
    const body = [
      "````md",
      "```",
      "# Example heading inside the outer fence",
      "```",
      "~~~~",
      "# Still inside",
      "````",
      "",
      "# Real title",
      "",
      "Real description.",
    ].join("\n");
    expect(titleOf(body, "x")).toBe("Real title");
    expect(descriptionOf(body)).toBe("Real description.");
    expect(
      proseLines("~~~\n# in\n```\n# still in\n~~~ \n# out").filter((line) => line.startsWith("#")),
    ).toEqual(["# out"]);
  });

  it("strips inline Markdown", () => {
    expect(plainText("A [link](x) and `code` and _em_")).toBe("A link and code and em");
  });
});

describe("sections", () => {
  it("sorts documents by path, including #1919 directories", () => {
    expect(sectionOf("README.md")).toBe("start");
    expect(sectionOf("getting-started.md")).toBe("start");
    expect(sectionOf("pages-publishing.md")).toBe("guides");
    expect(sectionOf("guides/sbom-signing.md")).toBe("guides");
    expect(sectionOf("migration/v0.125.md")).toBe("migrations");
    expect(sectionOf("migration/README.md")).toBe("migrations");
    expect(sectionOf("libraries/reference.md")).toBe("libraries");
    expect(sectionOf("reference/reusable-test-python.md")).toBe("reference");
    expect(sectionOf("contract/egress.md")).toBe("reference");
    expect(sectionOf("workflow-contract.md")).toBe("reference");
  });

  it("orders migrations newest first with the index on top", () => {
    const docs = [
      "migration/v0.76",
      "migration/v0.125",
      "migration/README",
      "migration/v0.100",
    ].map((id) => docInfo(entry(id, `# ${id}`)));
    expect(docs.sort(compareDocs).map((doc) => doc.path)).toEqual([
      "migration/README.md",
      "migration/v0.125.md",
      "migration/v0.100.md",
      "migration/v0.76.md",
    ]);
    expect(migrationVersion("migration/v0.125.md")).toEqual([0, 125]);
    expect(migrationVersion("migration/README.md")).toBeNull();
  });

  it("groups reference documents by directory", () => {
    const docs = [
      "workflow-contract",
      "workflows/README",
      "reference/reusable-test-python",
      "contract/egress",
    ].map((id) => docInfo(entry(id, `# ${id}`)));
    expect(navGroups(docs, "reference").map((group) => group.label)).toEqual([
      "Contracts and policy",
      "Reusable workflows",
      "Workflow reference",
      "Contract",
    ]);
  });

  it("links each section to its landing page, falling back to its first page", () => {
    const docs = ["README", "getting-started", "migration/v0.125", "workflow-contract"].map((id) =>
      docInfo(entry(id, `# ${id}`)),
    );
    const links = Object.fromEntries(sectionLinks(docs).map((link) => [link.id, link.href]));
    expect(links.start).toBe("/lgtm-ci/docs/getting-started/");
    expect(links.catalog).toBe("/lgtm-ci/catalog/");
    expect(links.migrations).toBe("/lgtm-ci/docs/migration/v0.125/");
    expect(links.reference).toBe("/lgtm-ci/docs/workflow-contract/");
    expect(links.guides).toBeUndefined();
  });
});

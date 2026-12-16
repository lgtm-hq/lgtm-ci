import { mkdtempSync, mkdirSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import {
  buildAdoptTxt,
  buildCatalogJson,
  buildLlmsTxt,
  compactPresets,
} from "../src/lib/agent-artifacts.mjs";
import {
  catalogCounts,
  readCatalogEntries,
  readDeprecations,
  readEgressPresets,
} from "../src/lib/catalog-source.mjs";
import { TOKEN_BUDGETS, estimateTokens } from "../src/lib/contract.mjs";
import { buildChannel } from "../src/lib/provenance.mjs";
import { checkDocParity, checkTextArtifact } from "../scripts/verify-agent-artifacts.mjs";

const prov = {
  schema_version: 1,
  version: "0.124.0",
  commit_sha: "a".repeat(40),
  channel: "local",
};
const entries = readCatalogEntries();
const presets = readEgressPresets();
const doc = (path: string, section = "reference") => ({
  path,
  title: path,
  section,
  href: `/lgtm-ci/docs/${path.replace(/\.md$/, "")}/`,
  markdownHref: `/lgtm-ci/docs/${path.replace(/\.md$/, "")}.md`,
});
const docs = [
  doc("README.md", "start"),
  doc("getting-started.md", "start"),
  doc("onboarding.md", "start"),
  doc("workflow-contract.md"),
  doc("migration/v0.125.md", "migrations"),
];

describe("catalog source", () => {
  it("reads every entry with its source file metadata", () => {
    expect(entries.length).toBeGreaterThan(100);
    const counts = catalogCounts(entries);
    expect(counts.workflows + counts.actions).toBe(counts.total);
    for (const entry of entries) {
      expect(entry.title.length, entry.id).toBeGreaterThan(0);
      expect(entry.source).toMatch(/^\.github\//);
    }
  });

  it("splits comma-separated egress-accepts markers", () => {
    const names = new Set(presets.map((preset) => preset.name));
    for (const entry of entries) {
      for (const preset of entry.egressPresets)
        expect(names.has(preset), `${entry.id}: ${preset}`).toBe(true);
    }
  });

  it("reads the presets from presets.sh", () => {
    expect(presets.map((preset) => preset.name)).toContain("github-pages");
    expect(presets.every((preset) => preset.endpoints.every((host) => /:\d+$/.test(host)))).toBe(
      true,
    );
  });
});

describe("llms.txt", () => {
  const text = buildLlmsTxt({
    prov,
    docs,
    counts: catalogCounts(entries),
    presetCount: presets.length,
  });

  it("passes its own checks within budget", () => {
    expect(checkTextArtifact("llms.txt", text, TOKEN_BUDGETS["llms.txt"])).toEqual([]);
    expect(estimateTokens(text)).toBeLessThanOrEqual(2000);
  });

  it("routes adopters to the adoption packet", () => {
    expect(text).toContain("https://lgtm-hq.github.io/lgtm-ci/llms/adopt.txt");
  });
});

describe("llms/adopt.txt", () => {
  const text = buildAdoptTxt({ prov, entries, presets, docs });

  it("passes its own checks within budget", () => {
    expect(checkTextArtifact("llms/adopt.txt", text, TOKEN_BUDGETS["llms/adopt.txt"])).toEqual([]);
  });

  it("contains a complete pinned caller and every stable entry", () => {
    expect(text).toMatch(/^on:\n {2}pull_request:/m);
    expect(text).toMatch(
      /uses: lgtm-hq\/lgtm-ci\/\.github\/workflows\/reusable-test-python\.yml@<sha> # v0\.124\.0/,
    );
    for (const entry of entries.filter((candidate) => candidate.tier === "stable")) {
      expect(text).toContain(`### ${entry.id}`);
    }
    for (const entry of entries.filter((candidate) => candidate.tier === "internal")) {
      expect(text).not.toContain(`### ${entry.id}`);
    }
  });

  it("names every egress preset", () => {
    for (const preset of presets) expect(text).toContain(`- ${preset.name}:`);
  });
});

describe("compactPresets", () => {
  it("names the base preset once and counts results storage shards", () => {
    const lines = compactPresets([
      { name: "github-minimal", endpoints: ["github.com:443"] },
      {
        name: "x",
        endpoints: [
          "github.com:443",
          "productionresultssa0.blob.core.windows.net:443",
          "productionresultssa1.blob.core.windows.net:443",
          "pypi.org:443",
        ],
      },
      { name: "y", endpoints: ["api.github.com:443"] },
    ]);
    expect(lines).toEqual([
      "- github-minimal: github.com:443",
      "- x: github-minimal + pypi.org:443 results-storage(2)",
      "- y: api.github.com:443",
    ]);
  });
});

describe("catalog.json", () => {
  it("splits workflows from actions and maps presets to the entries that accept them", () => {
    const json = buildCatalogJson({
      prov,
      entries,
      presets,
      deprecations: readDeprecations(),
      docs,
      counts: catalogCounts(entries),
    });
    expect(json.workflows.every((entry) => entry.kind === "reusable-workflow")).toBe(true);
    expect(json.actions.every((entry) => entry.kind === "composite-action")).toBe(true);
    const pages = json.egress_presets.find((preset) => preset.name === "github-pages");
    expect(pages?.accepted_by).toContain("reusable-deploy-pages");
  });
});

describe("provenance channel", () => {
  it("is production only for main pushes and dispatches", () => {
    expect(buildChannel({})).toBe("local");
    expect(
      buildChannel({
        GITHUB_ACTIONS: "true",
        GITHUB_EVENT_NAME: "push",
        GITHUB_REF: "refs/heads/main",
      }),
    ).toBe("production");
    expect(
      buildChannel({
        GITHUB_ACTIONS: "true",
        GITHUB_EVENT_NAME: "pull_request",
        GITHUB_REF: "refs/pull/1/merge",
      }),
    ).toBe("preview");
  });
});

describe("doc parity check", () => {
  it("catches a missing mirror, a changed mirror and a published excluded note", () => {
    const root = mkdtempSync(join(tmpdir(), "parity-"));
    const docsDir = join(root, "docs");
    const dist = join(root, "dist");
    mkdirSync(join(docsDir, "internal"), { recursive: true });
    writeFileSync(join(docsDir, "a.md"), "# A\n");
    writeFileSync(join(docsDir, "b.md"), "# B\n");
    writeFileSync(join(docsDir, "internal", "n.md"), "# N\n");
    mkdirSync(join(dist, "docs", "a"), { recursive: true });
    mkdirSync(join(dist, "docs", "b"), { recursive: true });
    mkdirSync(join(dist, "docs", "internal", "n"), { recursive: true });
    const page = (md: string) =>
      `<link rel="alternate" type="text/markdown" href="/lgtm-ci/${md}"><button data-copy-markdown="/lgtm-ci/${md}">`;
    writeFileSync(join(dist, "docs", "a", "index.html"), page("docs/a.md"));
    writeFileSync(join(dist, "docs", "a.md"), "# A\n");
    writeFileSync(join(dist, "docs", "b", "index.html"), page("docs/b.md"));
    writeFileSync(join(dist, "docs", "internal", "n", "index.html"), "");
    const problems = checkDocParity(dist, docsDir).join("\n");
    expect(problems).toMatch(/docs\/b\.md: no Markdown mirror/);
    expect(problems).toMatch(/docs\/internal\/n\.md: excluded but published/);
    writeFileSync(join(dist, "docs", "b.md"), "# changed\n");
    expect(checkDocParity(dist, docsDir).join("\n")).toMatch(
      /docs\/b\.md: differs from docs\/b\.md/,
    );
  });
});

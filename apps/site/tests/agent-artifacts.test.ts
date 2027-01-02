import { mkdtempSync, mkdirSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import {
  CALLER_EXAMPLE_ID,
  buildAdoptTxt,
  buildCatalogJson,
  buildLlmsTxt,
  callerEntry,
  callerWorkflow,
  compactPresets,
} from "../src/lib/agent-artifacts.mjs";
import {
  catalogCounts,
  readCatalogEntries,
  readDeprecations,
  readEgressPresets,
  readServerGaps,
} from "../src/lib/catalog-source.mjs";
import { REPO_URL, TOKEN_BUDGETS, estimateTokens } from "../src/lib/contract.mjs";
import { buildChannel, expectedChannel } from "../src/lib/provenance.mjs";
import {
  checkDocParity,
  checkProvenanceFacts,
  checkTextArtifact,
  checkoutFacts,
  checkRepositoryLinks,
} from "../scripts/verify-agent-artifacts.mjs";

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

  it("says for every entry where it runs, and what a server lacks for each no", () => {
    for (const entry of entries) {
      const server = entry.platforms["enterprise-server"];
      expect(Object.values(entry.platforms), entry.id).toHaveLength(3);
      expect(entry.serverGaps.length > 0, entry.id).toBe(server === "no");
    }
    const build = entries.find((entry) => entry.id === "reusable-build-rust-binaries");
    expect(build?.serverGaps.map((gap) => gap.name)).toEqual([
      "actions/upload-artifact and actions/download-artifact v4 and later",
      "artifact attestations",
    ]);
    expect(() => readServerGaps("reusable-all-checks-gate", "reusable-workflow")).toThrow(
      /no Enterprise Server message/,
    );
  });

  it("splits comma-separated egress-accepts markers", () => {
    const names = new Set(presets.map((preset) => preset.name));
    for (const entry of entries) {
      for (const preset of entry.egressPresets)
        expect(names.has(preset), `${entry.id}: ${preset}`).toBe(true);
    }
  });

  it("reads the presets from presets.json in render order", () => {
    expect(presets.map((preset) => preset.name)).toContain("github-pages");
    expect(presets[0]?.name).toBe("github-minimal");
    expect(presets.every((preset) => preset.endpoints.every((host) => /:\d+$/.test(host)))).toBe(
      true,
    );
  });

  it("rejects mixed malformed host lists instead of dropping bad entries", () => {
    const root = mkdtempSync(join(tmpdir(), "bad-presets-"));
    mkdirSync(join(root, "scripts", "ci", "egress"), { recursive: true });
    writeFileSync(
      join(root, "scripts", "ci", "egress", "presets.json"),
      JSON.stringify({ presets: { broken: ["a.example:443", 7, ""] } }),
    );
    expect(() => readEgressPresets(root)).toThrow(/preset broken: invalid host/);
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
      /docs\/b\.md: differs from docs\/b\.md beyond link destinations/,
    );
    writeFileSync(join(dist, "docs", "b.md"), "");
    expect(checkDocParity(dist, docsDir).join("\n")).toMatch(/docs\/b\.md: empty/);
  });

  it("catches a truncated mirror and a mirror that lost its frontmatter", () => {
    const root = mkdtempSync(join(tmpdir(), "parity-cut-"));
    const docsDir = join(root, "docs");
    const dist = join(root, "dist");
    mkdirSync(docsDir, { recursive: true });
    for (const name of ["a", "b"]) mkdirSync(join(dist, "docs", name), { recursive: true });
    const page = (md: string) =>
      `<link rel="alternate" type="text/markdown" href="/lgtm-ci/${md}"><button data-copy-markdown="/lgtm-ci/${md}">`;
    writeFileSync(join(docsDir, "a.md"), "# A\n\nFirst paragraph.\n\nSecond paragraph.\n");
    writeFileSync(join(docsDir, "b.md"), "---\ntitle: B\n---\n\n# B\n");
    writeFileSync(join(dist, "docs", "a", "index.html"), page("docs/a.md"));
    writeFileSync(join(dist, "docs", "b", "index.html"), page("docs/b.md"));
    writeFileSync(join(dist, "docs", "a.md"), "# A\n\nFirst paragraph.\n");
    writeFileSync(join(dist, "docs", "b.md"), "\n# B\n");
    const problems = checkDocParity(dist, docsDir).join("\n");
    expect(problems).toMatch(/docs\/a\.md: differs from docs\/a\.md beyond link destinations/);
    expect(problems).toMatch(/docs\/b\.md: differs from docs\/b\.md beyond link destinations/);
  });

  it("accepts a mirror whose only change is absolute link destinations", () => {
    const root = mkdtempSync(join(tmpdir(), "parity-links-"));
    const docsDir = join(root, "docs");
    const dist = join(root, "dist");
    mkdirSync(docsDir, { recursive: true });
    mkdirSync(join(dist, "docs", "a"), { recursive: true });
    writeFileSync(join(docsDir, "a.md"), "# A\n\nSee [b](b.md#x) and\n\n[ref]: b.md\n");
    writeFileSync(
      join(dist, "docs", "a", "index.html"),
      '<link rel="alternate" type="text/markdown" href="/lgtm-ci/docs/a.md"><button data-copy-markdown="/lgtm-ci/docs/a.md">',
    );
    writeFileSync(
      join(dist, "docs", "a.md"),
      "# A\n\nSee [b](https://lgtm-hq.github.io/lgtm-ci/docs/b.md#x) and\n\n[ref]: https://lgtm-hq.github.io/lgtm-ci/docs/b.md\n",
    );
    expect(checkDocParity(dist, docsDir)).toEqual([]);
  });
});

describe("provenance against the checkout", () => {
  it("flags a stamp from another commit or release", () => {
    const facts = { version: "0.124.0", commitSha: "a".repeat(40) };
    expect(
      checkProvenanceFacts("x", { version: "0.124.0", commit_sha: "a".repeat(40) }, facts),
    ).toEqual([]);
    const problems = checkProvenanceFacts(
      "x",
      { version: "0.1.0", commit_sha: "b".repeat(40) },
      facts,
    );
    expect(problems.join("\n")).toMatch(/x: version 0\.1\.0, but CHANGELOG\.md releases 0\.124\.0/);
    expect(problems.join("\n")).toMatch(/x: commit_sha b{40}, but the checkout is a{40}/);
  });

  it("reads the checkout's HEAD and newest release", () => {
    const facts = checkoutFacts();
    expect(facts.commitSha).toMatch(/^[0-9a-f]{40}$/);
    expect(facts.version).toMatch(/^\d+\.\d+\.\d+$/);
  });
});

describe("egress preset failures", () => {
  const fakeRoot = (body: string) => {
    const root = mkdtempSync(join(tmpdir(), "presets-"));
    mkdirSync(join(root, "scripts", "ci", "egress"), { recursive: true });
    writeFileSync(join(root, "scripts", "ci", "egress", "presets.json"), body);
    return root;
  };

  it("throws when the snapshot is missing or not JSON", () => {
    expect(() => readEgressPresets(mkdtempSync(join(tmpdir(), "nopresets-")))).toThrow(
      /cannot read egress presets/,
    );
    expect(() => readEgressPresets(fakeRoot("{not json"))).toThrow(/cannot read egress presets/);
    expect(() => readEgressPresets(fakeRoot('{"presets": []}'))).toThrow(/no presets object/);
  });

  it("throws when a preset lists no host or something other than hosts", () => {
    const empty = fakeRoot('{"presets": {"good": ["a.example:443"], "bad": []}}');
    expect(() => readEgressPresets(empty)).toThrow(/preset bad: no hosts/);
    const junk = fakeRoot('{"presets": {"good": ["a.example:443"], "bad": [1, ""]}}');
    expect(() => readEgressPresets(junk)).toThrow(/preset bad: invalid host/);
  });

  it("throws when no preset is named, and reads a good snapshot in file order", () => {
    expect(() => readEgressPresets(fakeRoot('{"presets": {}}'))).toThrow(/listed no preset/);
    const good = fakeRoot('{"presets": {"b": ["b.example:443"], "a": ["a.example:443"]}}');
    expect(readEgressPresets(good)).toEqual([
      { name: "b", endpoints: ["b.example:443"] },
      { name: "a", endpoints: ["a.example:443"] },
    ]);
  });
});

describe("example caller", () => {
  it("grants exactly the catalog permissions of the stable entry it calls", () => {
    const entry = callerEntry(entries);
    const yaml = callerWorkflow(entry, "0.124.0");
    for (const [scope, level] of Object.entries(entry.permissions)) {
      expect(yaml).toContain(`      ${scope}: ${level}`);
    }
    expect(yaml.match(/^ {6}[a-z-]+: (read|write|none)$/gm)?.length).toBe(
      Object.keys(entry.permissions).length,
    );
    expect(yaml).toMatch(/^permissions: \{\}$/m);
    expect(buildAdoptTxt({ prov, entries, presets, docs })).toContain(yaml);
  });

  it("refuses an example entry that is not stable", () => {
    const demoted = entries.map((entry) =>
      entry.id === CALLER_EXAMPLE_ID ? { ...entry, tier: "preview" } : entry,
    );
    expect(() => callerEntry(demoted)).toThrow(/not a stable reusable workflow/);
  });
});

describe("Round 3 verifier regressions", () => {
  const repoBlob = `${REPO_URL}/blob/main`;
  const pageFor = (md: string) =>
    `<link rel="alternate" type="text/markdown" href="/lgtm-ci/${md}"><button data-copy-markdown="/lgtm-ci/${md}">`;
  const fixture = (source: string, mirror: string) => {
    const root = mkdtempSync(join(tmpdir(), "parity-code-"));
    mkdirSync(join(root, "docs"), { recursive: true });
    mkdirSync(join(root, "dist", "docs", "a"), { recursive: true });
    writeFileSync(join(root, "docs", "a.md"), source);
    writeFileSync(join(root, "dist", "docs", "a", "index.html"), pageFor("docs/a.md"));
    writeFileSync(join(root, "dist", "docs", "a.md"), mirror);
    return checkDocParity(join(root, "dist"), join(root, "docs")).join("\n");
  };

  it("catches changed link-shaped text inside fenced code, inline code and escapes", () => {
    const fenced = "# A\n\n```sh\necho '[example](original)'\n```\n";
    expect(fixture(fenced, fenced.replace("original", "modified"))).toMatch(
      /differs from docs\/a\.md beyond link destinations/,
    );
    const inline = "# A\n\nUse `[x](original)` here.\n";
    expect(fixture(inline, inline.replace("original", "modified"))).toMatch(
      /differs from docs\/a\.md beyond link destinations/,
    );
    const escaped = "# A\n\nNot a link: \\[x\\](original).\n";
    expect(fixture(escaped, escaped.replace("original", "modified"))).toMatch(
      /differs from docs\/a\.md beyond link destinations/,
    );
  });

  it("still accepts a mirror that changed only real destinations", () => {
    const source = "# A\n\n[x](b.md) and `[y](b.md)`\n";
    const mirror = "# A\n\n[x](https://lgtm-hq.github.io/lgtm-ci/docs/b.md) and `[y](b.md)`\n";
    expect(fixture(source, mirror)).toBe("");
  });

  it("rejects a generated repository URL whose file is missing from the checkout", () => {
    const root = mkdtempSync(join(tmpdir(), "repo-links-"));
    const dist = join(root, "dist");
    mkdirSync(join(dist, "docs"), { recursive: true });
    // What docs/README.md's [Guide](missing-guide.md) becomes in the mirror.
    writeFileSync(
      join(dist, "docs.md"),
      `# Docs\n\n[Guide](${repoBlob}/docs/missing-guide.md)\n` +
        `[Ok](${repoBlob}/docs/getting-started.md#pinning)\n` +
        `[Dir](${REPO_URL}/tree/main/scripts/ci)\n` +
        `[Not a dir](${REPO_URL}/tree/main/README.md)\n`,
    );
    writeFileSync(join(dist, "page.html"), `<a href="${repoBlob}/docs/missing-guide.md">x</a>`);
    const problems = checkRepositoryLinks(dist).join("\n");
    expect(problems).toMatch(
      /docs\.md: .*docs\/missing-guide\.md -> docs\/missing-guide\.md is missing in the checkout/,
    );
    expect(problems).toMatch(/page\.html: .*missing-guide\.md is missing/);
    expect(problems).toMatch(/README\.md -> README\.md is a file in the checkout/);
    expect(problems).not.toMatch(/getting-started|scripts\/ci/);
  });

  it("stamps and requires production for the guarded Pages build", () => {
    const deploy = {
      GITHUB_ACTIONS: "true",
      GITHUB_EVENT_NAME: "workflow_run",
      GITHUB_REF: "refs/heads/main",
    };
    expect(buildChannel(deploy)).toBe("production");
    expect(buildChannel({ ...deploy, GITHUB_REF: "refs/heads/feature" })).toBe("preview");
    expect(expectedChannel({ ...deploy, SITE_EXPECTED_CHANNEL: "production" })).toBe("production");
    expect(() => expectedChannel({ SITE_EXPECTED_CHANNEL: "prod" })).toThrow(/must be one of/);
    const facts = { version: "0.125.0", commitSha: "a".repeat(40), channel: "production" };
    expect(
      checkProvenanceFacts(
        "llms.txt",
        { version: "0.125.0", commit_sha: "a".repeat(40), channel: "preview" },
        facts,
      ),
    ).toEqual(["llms.txt: channel preview, but this build must stamp production"]);
  });
});

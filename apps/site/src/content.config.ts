import { defineCollection } from "astro:content";
import { glob, type Loader } from "astro/loaders";
import { z } from "astro/zod";
import { readCatalogEntries, readEgressPresets, TIERS, KINDS } from "./lib/catalog-source.mjs";
import { DOC_LOADER_PATTERNS, DOCS_DIR } from "./lib/contract.mjs";

/**
 * Every published document under the repository's docs/ directory, read in
 * place. The id keeps the docs-relative path without `.md`
 * (`workflows/README`), which lib/docs.ts turns into routes. Excluded notes
 * (contract.mjs EXCLUDED_DOC_GLOBS) never enter the collection.
 */
const docs = defineCollection({
  loader: glob({
    base: DOCS_DIR,
    pattern: [...DOC_LOADER_PATTERNS],
    generateId: ({ entry }) => entry.replace(/\.md$/i, ""),
  }),
});

/** catalog/catalog.yml entries with their source file metadata. */
function catalogLoader(): Loader {
  return {
    name: "lgtm-ci-catalog",
    load: async ({ store, parseData, generateDigest }) => {
      store.clear();
      for (const entry of readCatalogEntries()) {
        const data = await parseData({ id: entry.id, data: entry });
        store.set({ id: entry.id, data, digest: generateDigest(entry) });
      }
    },
  };
}

/** Named egress presets from scripts/ci/egress/presets.json, in presets.yml order. */
function egressLoader(): Loader {
  return {
    name: "lgtm-ci-egress-presets",
    load: async ({ store, parseData, generateDigest }) => {
      store.clear();
      for (const [order, preset] of readEgressPresets().entries()) {
        const data = await parseData({ id: preset.name, data: { ...preset, order } });
        store.set({ id: preset.name, data, digest: generateDigest(preset) });
      }
    },
  };
}

const catalog = defineCollection({
  loader: catalogLoader(),
  schema: z.object({
    id: z.string(),
    kind: z.enum(KINDS as unknown as [string, ...string[]]),
    tier: z.enum(TIERS as unknown as [string, ...string[]]),
    reason: z.string(),
    replacement: z.string(),
    evidence: z.object({ fixture: z.string(), lastGreen: z.string(), run: z.string() }).nullable(),
    platforms: z.record(z.string(), z.enum(["yes", "untested", "no"])),
    serverGaps: z.array(
      z.object({ name: z.string(), since: z.string().nullable(), source: z.string() }),
    ),
    permissions: z.record(z.string(), z.string()),
    runners: z.array(z.string()),
    packageManagers: z.array(z.string()),
    prerequisites: z.array(z.string()),
    limitations: z.array(z.string()),
    checkNames: z.array(z.string()),
    source: z.string(),
    title: z.string(),
    description: z.string(),
    egressPresets: z.array(z.string()),
  }),
});

const egressPresets = defineCollection({
  loader: egressLoader(),
  schema: z.object({
    name: z.string(),
    endpoints: z.array(z.string()),
    order: z.number(),
  }),
});

export const collections = { docs, catalog, egressPresets };

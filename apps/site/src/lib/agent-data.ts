/**
 * The content-layer data every agent artifact is built from, gathered once.
 */
import { buildAdoptTxt, buildCatalogJson, buildLlmsTxt } from "./agent-artifacts.mjs";
import { catalogCounts, readDeprecations } from "./catalog-source.mjs";
import { compareDocs } from "./docs";
import { provenance } from "./provenance.mjs";
import { allDocs, catalogEntries, egressPresets } from "./site-data";

async function inputs() {
  const docs = await allDocs();
  const entries = await catalogEntries();
  const presets = await egressPresets();
  const sectionOrder = ["start", "guides", "reference", "migrations", "libraries"];
  const ordered = [...docs].sort(
    (a, b) =>
      sectionOrder.indexOf(a.section) - sectionOrder.indexOf(b.section) || compareDocs(a, b),
  );
  return {
    prov: provenance(),
    docs: ordered,
    entries,
    presets,
    counts: catalogCounts(entries),
    deprecations: readDeprecations(),
  };
}

export async function llmsTxt(): Promise<string> {
  const data = await inputs();
  return buildLlmsTxt({ ...data, presetCount: data.presets.length });
}

export async function adoptTxt(): Promise<string> {
  return buildAdoptTxt(await inputs());
}

export async function catalogJson(): Promise<unknown> {
  return buildCatalogJson(await inputs());
}

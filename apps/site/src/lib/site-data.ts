/**
 * Collection reads shared by pages and endpoints, so every route sees the
 * same documents, catalog entries and presets in the same order.
 */
import { getCollection } from "astro:content";
import { compareDocs, docInfo, type DocInfo } from "./docs";

let docsCache: Promise<DocInfo[]> | undefined;

/** Every published document with its metadata, in section order. */
export function allDocs(): Promise<DocInfo[]> {
  docsCache ??= getCollection("docs").then((entries) =>
    entries.map(docInfo).sort((a, b) => a.section.localeCompare(b.section) || compareDocs(a, b)),
  );
  return docsCache;
}

/** Catalog entries sorted by tier (stable first), then id. */
export async function catalogEntries() {
  const tierOrder = ["stable", "preview", "deprecated", "internal"];
  const entries = await getCollection("catalog");
  return entries
    .map((entry) => entry.data)
    .sort(
      (a, b) => tierOrder.indexOf(a.tier) - tierOrder.indexOf(b.tier) || a.id.localeCompare(b.id),
    );
}

/** Egress presets in presets.yml order. */
export async function egressPresets() {
  const presets = await getCollection("egressPresets");
  return presets.map((preset) => preset.data).sort((a, b) => a.order - b.order);
}

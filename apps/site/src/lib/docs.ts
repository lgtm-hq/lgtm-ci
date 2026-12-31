/**
 * Navigation and metadata for the docs collection. Sections are decided by a
 * document's path, so new files land in a section without a code change:
 * docs/guides/** are guides, docs/migration/** migrations, docs/libraries/**
 * shell libraries, and every other published document is reference
 * (workflows/, actions/, reference/, contract/ and the top-level contracts).
 */
import type { CollectionEntry } from "astro:content";
import { docRoute, docRouteSegment, markdownRoute, withBase } from "./contract.mjs";

export type DocEntry = CollectionEntry<"docs">;

export type SectionId = "start" | "catalog" | "guides" | "reference" | "migrations" | "libraries";

export interface NavLink {
  label: string;
  href: string;
}

export interface DocInfo {
  entry: DocEntry;
  /** docs-relative source path, e.g. `workflows/README.md`. */
  path: string;
  /** Route segment without base, e.g. `docs/workflows`. */
  segment: string;
  /** Rest parameter for src/pages/docs/[...slug].astro; undefined for docs/README.md. */
  slug: string | undefined;
  href: string;
  markdownHref: string;
  title: string;
  navLabel: string;
  description: string;
  section: SectionId;
  /** First directory under docs/, or '' for top-level documents. */
  group: string;
}

/** Top-level documents that make up Get started, in reading order. */
const START = [
  "README.md",
  "getting-started.md",
  "onboarding.md",
  "what-leaves-your-repository.md",
];

/** Top-level task guides, in nav order. docs/guides/** joins them automatically. */
const GUIDES = [
  "pages-publishing.md",
  "release-changelog.md",
  "release-recovery.md",
  "release-security-policy.md",
  "python-release-publish.md",
  "rust-testing.md",
  "junit-artifact.md",
  "comment-fields.md",
  "comment-sanitize.md",
  "runner-governor.md",
  "duplication-scan.md",
];

/** Reference documents listed first, in this order; the rest follow by title. */
const REFERENCE_FIRST = [
  "workflows/README.md",
  "actions/README.md",
  "workflow-contract.md",
  "reusable-workflows.md",
  "governance.md",
  "org-rulesets.md",
  "reusable-splits.md",
  "inline-shell.md",
  "source-standard.md",
];

/** Guide links into sections of reference documents. */
export const GUIDE_ANCHORS: readonly NavLink[] = [
  { label: "Egress presets", href: `${docRoute("workflow-contract.md")}#egress-presets` },
  { label: "SBOM and attestation", href: `${docRoute("workflow-contract.md")}#sbom--attestation` },
];

/** Labels for the reference groups (first directory under docs/). */
const GROUP_LABELS: Record<string, string> = {
  "": "Contracts and policy",
  workflows: "Reusable workflows",
  actions: "Composite actions",
  reference: "Workflow reference",
  contract: "Contract",
};

export const SECTIONS: readonly { id: SectionId; label: string; landing?: string }[] = [
  { id: "start", label: "Get started", landing: "getting-started.md" },
  { id: "catalog", label: "Catalog" },
  { id: "guides", label: "Guides" },
  { id: "reference", label: "Reference", landing: "workflow-contract.md" },
  { id: "migrations", label: "Migrations", landing: "migration/README.md" },
  { id: "libraries", label: "Shell libraries" },
];

/**
 * Header links, one per section: the section's landing document when it is
 * published, else its first document in nav order.
 */
export function sectionLinks(all: DocInfo[]): (NavLink & { id: SectionId })[] {
  return SECTIONS.flatMap((section): (NavLink & { id: SectionId })[] => {
    if (section.id === "catalog") {
      return [{ id: section.id, label: section.label, href: withBase("/catalog/") }];
    }
    const docs = all.filter((doc) => doc.section === section.id).sort(compareDocs);
    const target = docs.find((doc) => doc.path === section.landing) ?? docs[0];
    return target ? [{ id: section.id, label: section.label, href: target.href }] : [];
  });
}

/** Strip inline Markdown (code, emphasis, links) down to plain text. */
export function plainText(markdown: string): string {
  return markdown
    .replace(/!?\[([^\]]*)\]\([^)]*\)/g, "$1")
    .replace(/`([^`]*)`/g, "$1")
    .replace(/(\*\*|__|\*|_)(.*?)\1/g, "$2")
    .replace(/<[^>]+>/g, "")
    .replace(/\s+/g, " ")
    .trim();
}

/** Lines of a Markdown body outside fenced code blocks. */
export function proseLines(body: string): string[] {
  const lines: string[] = [];
  // The opening fence, e.g. "````". CommonMark closes it only with the same
  // character, at least as many times, followed by nothing but whitespace;
  // a shorter or different fence inside is content.
  let fence: string | null = null;
  for (const line of body.split("\n")) {
    if (fence === null) {
      const open = /^ {0,3}(`{3,}|~{3,})/.exec(line)?.[1];
      if (open) {
        fence = open;
        continue;
      }
      lines.push(line);
      continue;
    }
    const close = /^ {0,3}(`{3,}|~{3,})\s*$/.exec(line)?.[1];
    if (close && close[0] === fence[0] && close.length >= fence.length) fence = null;
  }
  return lines;
}

/** Text of the first level-one heading outside code blocks. */
export function titleOf(body: string, fallback: string): string {
  const heading = proseLines(body).find((line) => /^# \S/.test(line));
  return heading ? plainText(heading.slice(2)) : fallback;
}

/** First prose paragraph after the title, shortened for meta descriptions. */
export function descriptionOf(body: string, max = 158): string {
  const paragraph: string[] = [];
  let seenTitle = false;
  for (const line of proseLines(body)) {
    const trimmed = line.trim();
    if (!seenTitle) {
      seenTitle = /^# \S/.test(trimmed);
      continue;
    }
    if (!trimmed) {
      if (paragraph.length) break;
      continue;
    }
    if (/^(#|\||<|>|[-*+] |\d+\. |_Fragment)/.test(trimmed)) {
      if (paragraph.length) break;
      continue;
    }
    paragraph.push(trimmed);
  }
  const text = plainText(paragraph.join(" "));
  if (text.length <= max) return text;
  const cut = text.slice(0, max - 1);
  return `${cut.slice(0, cut.lastIndexOf(" ") > 80 ? cut.lastIndexOf(" ") : cut.length)}…`;
}

/** Section a docs-relative path belongs to. */
export function sectionOf(path: string): SectionId {
  if (START.includes(path)) return "start";
  if (path.startsWith("migration/")) return "migrations";
  if (path.startsWith("libraries/")) return "libraries";
  if (path.startsWith("guides/") || GUIDES.includes(path)) return "guides";
  return "reference";
}

/** `[0, 125]` for `migration/v0.125.md`; null for other files. */
export function migrationVersion(path: string): number[] | null {
  const match = /^migration\/v(\d+(?:\.\d+)*)\.md$/i.exec(path);
  return match?.[1] ? match[1].split(".").map(Number) : null;
}

/** Short sidebar label: migrations by version, the docs index as Overview. */
function navLabelOf(path: string, title: string): string {
  if (path === "README.md") return "Overview";
  if (path === "migration/README.md") return "All migrations";
  const version = migrationVersion(path);
  if (version) return `v${version.join(".")}`;
  return title.replace(/\s*\(#\d+\)\s*$/, "").replace(/,?\s*#\d+\)?$/, "");
}

/** Metadata for one docs collection entry. */
export function docInfo(entry: DocEntry): DocInfo {
  const path = `${entry.id}.md`;
  const segment = docRouteSegment(path);
  const body = entry.body ?? "";
  const title = titleOf(body, path);
  const rest = segment.slice("docs".length).replace(/^\//, "");
  return {
    entry,
    path,
    segment,
    slug: rest || undefined,
    href: docRoute(path),
    markdownHref: markdownRoute(path),
    title,
    navLabel: navLabelOf(path, title),
    description: descriptionOf(body) || title,
    section: sectionOf(path),
    group: path.includes("/") ? (path.split("/")[0] ?? "") : "",
  };
}

function compareVersionsDesc(a: number[], b: number[]): number {
  for (let i = 0; i < Math.max(a.length, b.length); i += 1) {
    const diff = (b[i] ?? 0) - (a[i] ?? 0);
    if (diff !== 0) return diff;
  }
  return 0;
}

function orderIndex(list: string[], path: string): number {
  const index = list.indexOf(path);
  return index === -1 ? Number.POSITIVE_INFINITY : index;
}

/** Sort documents within a section: curated order first, then by title or version. */
export function compareDocs(a: DocInfo, b: DocInfo): number {
  if (a.section === "migrations") {
    const va = migrationVersion(a.path);
    const vb = migrationVersion(b.path);
    if (!va || !vb) return va ? 1 : vb ? -1 : a.title.localeCompare(b.title);
    return compareVersionsDesc(va, vb);
  }
  const list = a.section === "start" ? START : a.section === "guides" ? GUIDES : REFERENCE_FIRST;
  const byOrder = orderIndex(list, a.path) - orderIndex(list, b.path);
  if (Number.isFinite(byOrder) && byOrder !== 0) return byOrder;
  if (Number.isFinite(orderIndex(list, a.path)) !== Number.isFinite(orderIndex(list, b.path))) {
    return Number.isFinite(orderIndex(list, a.path)) ? -1 : 1;
  }
  const readme = Number(b.path.endsWith("README.md")) - Number(a.path.endsWith("README.md"));
  return readme || a.navLabel.localeCompare(b.navLabel);
}

export interface NavGroup {
  label: string;
  docs: DocInfo[];
}

/** Sidebar groups for a section; reference is grouped by directory. */
export function navGroups(all: DocInfo[], section: SectionId): NavGroup[] {
  const docs = all.filter((doc) => doc.section === section).sort(compareDocs);
  if (section !== "reference") return [{ label: "", docs }];
  const groups = new Map<string, DocInfo[]>();
  for (const doc of docs) {
    const list = groups.get(doc.group) ?? [];
    list.push(doc);
    groups.set(doc.group, list);
  }
  return [...groups.entries()]
    .sort(([a], [b]) => {
      const order = ["", "workflows", "actions", "reference", "contract"];
      const ia = order.includes(a) ? order.indexOf(a) : order.length;
      const ib = order.includes(b) ? order.indexOf(b) : order.length;
      return ia - ib || a.localeCompare(b);
    })
    .map(([group, list]) => ({ label: GROUP_LABELS[group] ?? group, docs: list }));
}

/**
 * Doc page for a catalog entry, when one exists: a document whose file name
 * is the entry id (docs/reference/<id>.md once #1919 generates them).
 */
export function docForCatalogEntry(all: DocInfo[], id: string): DocInfo | undefined {
  return all.find((doc) => doc.path.split("/").at(-1) === `${id}.md`);
}

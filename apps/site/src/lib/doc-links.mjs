/**
 * Rehype plugins for Markdown read straight from docs/.
 *
 * The documents are written for GitHub: they link to each other as relative
 * `.md` files and to repository files outside docs/. rehypeDocLinks rewrites
 * those links to site routes (published docs) or to the file on GitHub
 * (everything else, excluded notes included), so the Markdown needs no copy
 * or edit for the site. The other plugins add the presentation GitHub gives
 * the same Markdown: alert callouts, scrollable tables and heading links.
 */
import { existsSync, statSync } from "node:fs";
import { posix } from "node:path";
import {
  DOCS_DIR,
  REPO_ROOT,
  REPO_URL,
  SITE_ORIGIN,
  docRoute,
  isExcludedDoc,
  markdownRoute,
  withBase,
} from "./contract.mjs";

const SCHEME = /^[a-z][a-z\d+.-]*:/i;

/** The repository-relative path of the file a vfile was read from, or null. */
function sourcePath(file) {
  const path = file?.path ?? file?.history?.[0];
  if (!path) return null;
  const relative = posix.relative(
    REPO_ROOT.split("\\").join("/"),
    String(path).split("\\").join("/"),
  );
  return relative.startsWith("..") ? null : relative;
}

/** Default filesystem probe: 'dir', 'file' or null for a repository path. */
function probe(repoPath) {
  const full = posix.join(REPO_ROOT.split("\\").join("/"), repoPath);
  if (!existsSync(full)) return null;
  return statSync(full).isDirectory() ? "dir" : "file";
}

/**
 * @typedef {(
 *   | { kind: "keep" }
 *   | { kind: "doc", docPath: string, suffix: string }
 *   | { kind: "catalog", suffix: string }
 *   | { kind: "repo", url: string, repoPath: string, view: "blob" | "tree" }
 * )} DocTarget
 * `suffix` is the link's query and fragment as written (`?kind=action#x`).
 */

/**
 * Where one link of the document at `fromRepoPath` (repository relative,
 * e.g. `docs/workflows/README.md`) points, resolved from that source path:
 * a published doc, the catalog, another repository file (its GitHub URL), or
 * "keep" for external links, same-page fragments and paths that leave the
 * checkout.
 * @returns {DocTarget}
 */
export function resolveDocTarget(href, fromRepoPath, kindOf = probe) {
  const keep = /** @type {DocTarget} */ ({ kind: "keep" });
  if (!href || href.startsWith("#") || href.startsWith("//") || SCHEME.test(href)) return keep;
  const match = /^([^?#]*)(\?[^#]*)?(#.*)?$/.exec(href);
  const [, rawPath = "", query = "", fragment = ""] = match ?? [];
  if (!rawPath) return keep;
  let decoded;
  try {
    decoded = decodeURI(rawPath);
  } catch {
    return keep;
  }
  const target = decoded.startsWith("/")
    ? posix.normalize(decoded.slice(1))
    : posix.normalize(posix.join(posix.dirname(fromRepoPath), decoded));
  if (target === ".." || target.startsWith("../")) return keep;
  const clean = target.replace(/\/$/, "");
  const suffix = `${query}${fragment}`;

  if (clean === "docs/catalog.md" || clean === "catalog/catalog.yml") {
    return { kind: "catalog", suffix };
  }
  if (clean.startsWith("docs/") && clean.toLowerCase().endsWith(".md")) {
    const docPath = clean.slice("docs/".length);
    if (!isExcludedDoc(docPath) && kindOf(clean) === "file")
      return { kind: "doc", docPath, suffix };
  }
  const kind = kindOf(clean);
  if ((clean === "docs" || clean.startsWith("docs/")) && kind === "dir") {
    const docPath = clean === "docs" ? "README.md" : `${clean.slice("docs/".length)}/README.md`;
    if (!isExcludedDoc(docPath) && kindOf(`docs/${docPath}`) === "file") {
      return { kind: "doc", docPath, suffix };
    }
  }
  // Missing files get a blob URL too; scripts/verify-agent-artifacts.mjs
  // fails the build when a generated repository URL names no file.
  const view = kind === "dir" ? "tree" : "blob";
  const encoded = clean.split("/").map(encodeURIComponent).join("/");
  return {
    kind: "repo",
    url: `${REPO_URL}/${view}/main/${encoded}${suffix}`,
    repoPath: clean,
    view,
  };
}

/** href for the HTML page: site routes for docs and the catalog. */
export function resolveDocHref(href, fromRepoPath, kindOf = probe) {
  const target = resolveDocTarget(href, fromRepoPath, kindOf);
  if (target.kind === "doc") return `${docRoute(target.docPath)}${target.suffix}`;
  if (target.kind === "catalog") return `${withBase("/catalog/")}${target.suffix}`;
  if (target.kind === "repo") return target.url;
  return href;
}

/**
 * href for the raw Markdown mirror: absolute URLs, published docs as their
 * own .md mirror, so a link works wherever the text is read (the mirror of
 * docs/README.md lives at /docs.md, one level above its relative links).
 */
export function resolveMirrorHref(href, fromRepoPath, kindOf = probe) {
  const target = resolveDocTarget(href, fromRepoPath, kindOf);
  if (target.kind === "doc")
    return `${SITE_ORIGIN}${markdownRoute(target.docPath)}${target.suffix}`;
  if (target.kind === "catalog") return `${SITE_ORIGIN}${withBase("/catalog/")}${target.suffix}`;
  if (target.kind === "repo") return target.url;
  return href;
}

/** Visit every element node of a hast tree, parents first. */
function visitElements(node, visitor, parent = null, index = 0) {
  if (node.type === "element") visitor(node, parent, index);
  if (Array.isArray(node.children)) {
    for (let i = 0; i < node.children.length; i += 1)
      visitElements(node.children[i], visitor, node, i);
  }
}

/** Plain text content of a hast node. */
export function textOf(node) {
  if (node.type === "text") return node.value;
  return (node.children ?? []).map(textOf).join("");
}

/** Rehype plugin: rewrite relative links and image sources (see resolveDocHref). */
export function rehypeDocLinks() {
  return (tree, file) => {
    const from = sourcePath(file);
    if (!from) return;
    visitElements(tree, (node) => {
      if (node.tagName === "a" && typeof node.properties?.href === "string") {
        const next = resolveDocHref(node.properties.href, from);
        node.properties.href = next;
        if (/^https?:/.test(next) && !next.startsWith(withBase("/"))) {
          node.properties.rel = ["noopener"];
        }
      }
      if (node.tagName === "img" && typeof node.properties?.src === "string") {
        const next = resolveDocHref(node.properties.src, from);
        node.properties.src = next.replace(`${REPO_URL}/blob/`, `${REPO_URL}/raw/`);
      }
    });
  };
}

/** Text of a list item without its nested lists. */
function ownText(node) {
  if (node.type === "text") return node.value;
  if (node.type === "element" && (node.tagName === "ul" || node.tagName === "ol")) return "";
  return (node.children ?? []).map(ownText).join("");
}

/**
 * Rehype plugin: GFM task list checkboxes get their task text as accessible
 * name (WCAG 4.1.2). GitHub renders them as bare disabled inputs, which a
 * screen reader announces as an unnamed checkbox.
 */
export function rehypeTaskListLabels() {
  return (tree) => {
    visitElements(tree, (node) => {
      if (node.tagName !== "li") return;
      const className = node.properties?.className;
      if (!Array.isArray(className) || !className.includes("task-list-item")) return;
      let input = null;
      visitElements(node, (child) => {
        if (!input && child.tagName === "input" && child.properties?.type === "checkbox")
          input = child;
      });
      if (!input || input.properties.ariaLabel || input.properties.ariaLabelledBy) return;
      const label = ownText(node).replace(/\s+/g, " ").trim();
      if (label)
        input.properties.ariaLabel = label.length > 200 ? `${label.slice(0, 199)}…` : label;
    });
  };
}

const CUSTOM_ID = /\s*\{#([A-Za-z][\w-]*)\}\s*$/;

/**
 * Rehype plugin: a heading ending in `{#some-id}` (the docs use this for
 * stable anchors) gets that id and loses the marker. Runs before the default
 * heading ids, which keep an id that is already set.
 */
export function rehypeCustomHeadingIds() {
  return (tree) => {
    visitElements(tree, (node) => {
      if (!/^h[1-6]$/.test(node.tagName)) return;
      const last = node.children.at(-1);
      if (!last || last.type !== "text") return;
      const match = CUSTOM_ID.exec(last.value);
      if (!match) return;
      last.value = last.value.slice(0, match.index);
      node.properties = { ...node.properties, id: match[1] };
    });
  };
}

const ALERT = /^\s*\[!(NOTE|TIP|IMPORTANT|WARNING|CAUTION)\]\s*/;
const ALERT_TITLES = {
  NOTE: "Note",
  TIP: "Tip",
  IMPORTANT: "Important",
  WARNING: "Warning",
  CAUTION: "Caution",
};

/** Rehype plugin: GitHub `> [!NOTE]` alerts become labelled callouts. */
export function rehypeAlerts() {
  return (tree) => {
    visitElements(tree, (node) => {
      if (node.tagName !== "blockquote") return;
      const first = node.children.find((child) => child.type === "element");
      if (!first || first.tagName !== "p") return;
      const lead = first.children[0];
      if (!lead || lead.type !== "text") return;
      const match = ALERT.exec(lead.value);
      if (!match) return;
      const kind = match[1];
      lead.value = lead.value.slice(match[0].length);
      if (first.children[1]?.type === "element" && first.children[1].tagName === "br") {
        first.children.splice(1, 1);
      }
      node.tagName = "aside";
      node.properties = { className: ["callout", `callout-${kind.toLowerCase()}`] };
      node.children.unshift({
        type: "element",
        tagName: "p",
        properties: { className: ["callout-title"] },
        children: [{ type: "text", value: ALERT_TITLES[kind] }],
      });
    });
  };
}

/**
 * Rehype plugin: wrap each table in a keyboard-focusable scroll region so a
 * wide table scrolls inside the page instead of widening it.
 */
export function rehypeTableScroll() {
  return (tree) => {
    let count = 0;
    visitElements(tree, (node, parent, index) => {
      if (node.tagName !== "table" || !parent) return;
      if (parent.properties?.className?.includes?.("table-scroll")) return;
      count += 1;
      const header = node.children
        .find((child) => child.tagName === "thead")
        ?.children?.find((child) => child.tagName === "tr");
      const firstHeader = header?.children?.find((child) => child.tagName === "th");
      const label = firstHeader ? textOf(firstHeader).trim() : "";
      parent.children[index] = {
        type: "element",
        tagName: "div",
        properties: {
          className: ["table-scroll"],
          tabIndex: 0,
          role: "region",
          ariaLabel: label ? `Table ${count}: ${label}` : `Table ${count}`,
        },
        children: [node],
      };
    });
  };
}

/**
 * Rehype plugin: give each h2-h4 with an id a link to itself. The link sits
 * beside the heading, not inside it, so the heading's accessible name and the
 * table of contents stay the heading text. Runs after heading ids exist.
 */
export function rehypeHeadingLinks() {
  return (tree) => {
    visitElements(tree, (node, parent, index) => {
      if (!parent || !/^h[2-4]$/.test(node.tagName) || !node.properties?.id) return;
      const text = textOf(node).trim();
      parent.children[index] = {
        type: "element",
        tagName: "div",
        properties: { className: ["heading-wrapper", `level-${node.tagName}`] },
        children: [
          node,
          {
            type: "element",
            tagName: "a",
            properties: {
              className: ["heading-link"],
              href: `#${node.properties.id}`,
              dataPagefindIgnore: "",
            },
            children: [
              {
                type: "element",
                tagName: "span",
                properties: { className: ["visually-hidden"] },
                children: [{ type: "text", value: `Link to section: ${text}` }],
              },
              {
                type: "element",
                tagName: "span",
                properties: { ariaHidden: "true" },
                children: [{ type: "text", value: "#" }],
              },
            ],
          },
        ],
      };
    });
  };
}

export { DOCS_DIR };
